# Copyright (C) 2026 SiliconBrane Inc.
#
# This file is part of KiCad AI Router.
#
# KiCad AI Router is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# KiCad AI Router is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with KiCad AI Router. If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""P2.7b (#248): ctypes binding for the native 3D grid A* kernel
(native/astar_kernel.cpp, built by native/build.sh and by the
backend Docker image into ai_router/_astar_kernel.so).

The kernel replicates worker.Grid.astar's semantics exactly — same
pop order, same costs, same path out for the same grid in (proven by
tests/test_astar_kernel.py). It is a pure accelerator: the Python
implementation stays the reference and the fallback. This module
fails SOFT — any problem (no .so, bad shape, kernel error) makes
try_search return None and the caller runs the Python search exactly
as before. Kill switch: AIR_ASTAR_KERNEL=0 (also off/no/false)
forces the Python path; AIR_ASTAR_KERNEL_SO points at a specific
.so, overriding the search paths.
"""
import ctypes
import os
import platform
import sys

import numpy as np

_LIB = None
_TRIED = False
_REASON = None  # #318: why the native kernel is off, None while it is on
_WARNED = False


def _disabled():
    return os.environ.get('AIR_ASTAR_KERNEL', '').strip().lower() in (
        '0', 'off', 'no', 'false')


def _candidates():
    # AIR_ASTAR_KERNEL_SO is an explicit override: when set it is the
    # ONLY candidate — an operator pointing at a specific .so gets
    # that .so or the Python fallback, never a silent substitution.
    env = os.environ.get('AIR_ASTAR_KERNEL_SO')
    if env:
        yield env
        return
    here = os.path.dirname(os.path.abspath(__file__))
    # #255(c): the library name follows the platform.
    if os.name == 'nt':
        name = '_astar_kernel.dll'
    elif sys.platform == 'darwin':
        name = '_astar_kernel.dylib'
    else:
        name = '_astar_kernel.so'
    yield os.path.join(here, name)
    yield os.path.join(os.path.dirname(here), 'native', name)


def _load():
    global _LIB, _TRIED, _REASON
    # #255(a): the kill switch is consulted BEFORE the load
    # cache, so AIR_ASTAR_KERNEL=0 takes effect mid-process too
    # (the cached library is kept, just not handed out while
    # the switch is set).
    if _disabled():
        return None
    if _TRIED:
        return _LIB
    _TRIED = True
    _REASON = 'library not found'
    for path in _candidates():
        try:
            if not os.path.isfile(path):
                continue
            lib = ctypes.CDLL(path)
            lib.air_astar.restype = ctypes.c_int
            lib.air_astar.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.c_void_p, ctypes.c_int,
                ctypes.c_void_p, ctypes.c_int,
                ctypes.c_int, ctypes.c_int,
                ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_int64, ctypes.POINTER(ctypes.c_double)]
            lib.air_astar_path.restype = ctypes.c_int
            lib.air_astar_path.argtypes = [ctypes.c_void_p, ctypes.c_int]
            if not _self_check(lib):
                _REASON = 'self-check failed: %s' % os.path.basename(path)
                continue
            _LIB = lib; _REASON = None
            return lib
        except Exception as e:
            _REASON = 'load failed: %s' % str(e)[:200]
            continue
    return None


def _self_check(lib):
    # #318: one search with a single cheapest answer, so a library
    # built for another ABI or with fast-math is refused at load.
    blocked = np.zeros((1, 3, 3), dtype=np.uint8); blocked[0, 0, 1] = 1
    got = _search(lib, blocked, np.zeros((3, 3), dtype=np.uint8),
                  [(0, 0, 0)], [(0, 0, 2)], 0, 2, [1.1], {0}, None)
    return got == ([(0, 0, 0), (0, 1, 0), (0, 1, 1), (0, 1, 2), (0, 0, 2)],
                   1.1 + 1.1 + 1.1 + 1.1)


def status():
    """What this process will use, for the run record and /health
    (#318): the results are the same either way, but the Python
    paths are many times slower, and a slow search can hit a time
    limit."""
    on = _load() is not None
    out = {'search': 'native' if on else 'python',
           'stamp': 'native' if stamp_available() else 'python'}
    if not on:
        out['reason'] = 'switched off (AIR_ASTAR_KERNEL)' if _disabled() else _REASON
    elif out['stamp'] == 'python':
        out['reason'] = 'stamper off (AIR_STAMP_KERNEL, or not glibc)'
    return out


def available():
    return _load() is not None


def reset_for_tests():
    global _LIB, _TRIED, _STAMP_FN, _REASON, _WARNED
    _LIB = None
    _TRIED = False
    _REASON = None
    _WARNED = False
    _STAMP_FN = None


def _u8(arr):
    # numpy bool is stored as 0/1 bytes — a contiguous bool array IS
    # the kernel's byte layout, so hand it over without the cast copy
    # (the full-grid copy otherwise dominates small searches).
    if arr.dtype == np.bool_ and arr.flags['C_CONTIGUOUS']:
        return arr
    return np.ascontiguousarray(arr, dtype=np.uint8)


def _flat_triples(nodes):
    arr = np.empty(3 * len(nodes), dtype=np.int32)
    for k, (l, j, i) in enumerate(nodes):
        arr[3 * k] = l
        arr[3 * k + 1] = j
        arr[3 * k + 2] = i
    return arr


def try_search(blocked, via_block, starts, goals, goal_j, goal_i,
               costfac, allowed, max_pops):
    """Run the kernel search. Returns (path, dist) where path is the
    node list [(li, j, i), ...] start -> goal and dist its cost;
    (None, None) when the kernel definitively finds no path (incl.
    the max_pops abort, exactly as the Python search); or None when
    the kernel is unavailable or errored — the caller must then run
    the Python search (fail-soft)."""
    lib = _load()
    if lib is None:
        return None
    return _search(lib, blocked, via_block, starts, goals, goal_j, goal_i,
                   costfac, allowed, max_pops)


def _budget(max_pops):
    # Grid.astar gives up once pops > max_pops: a negative budget
    # stops at the first pop, and one past int64 never binds.
    if max_pops is None: return -1
    m = int(max_pops)
    return 0 if m < 0 else -1 if m > 2 ** 63 - 1 else m


def _search(lib, blocked, via_block, starts, goals, goal_j, goal_i,
            costfac, allowed, max_pops):
    global _WARNED
    try:
        if blocked.ndim != 3 or via_block.ndim != 2:
            return None
        nl, ny, nx = blocked.shape
        if via_block.shape != (ny, nx) or len(costfac) != nl:
            return None
        b = _u8(blocked)
        vb = _u8(via_block)
        s = _flat_triples(list(starts))
        g = _flat_triples(list(goals))
        cf = np.ascontiguousarray(costfac, dtype=np.float64)
        al = np.zeros(nl, dtype=np.uint8)
        for l in allowed:
            if 0 <= l < nl:
                al[l] = 1
        dist = ctypes.c_double(0.0)
        rc = lib.air_astar(
            b.ctypes.data_as(ctypes.c_void_p),
            vb.ctypes.data_as(ctypes.c_void_p),
            nl, ny, nx,
            s.ctypes.data_as(ctypes.c_void_p), len(starts),
            g.ctypes.data_as(ctypes.c_void_p), len(goals),
            int(goal_j), int(goal_i),
            cf.ctypes.data_as(ctypes.c_void_p),
            al.ctypes.data_as(ctypes.c_void_p),
            _budget(max_pops),
            ctypes.byref(dist))
        if rc == 0:
            return (None, None)
        if rc == -2 and not _WARNED:
            _WARNED = True
            print('native A* kernel: out of memory; using the Python search', file=sys.stderr)
        if rc != 1:
            return None
        n = lib.air_astar_path(None, 0)
        if n <= 0:
            return None
        buf = np.empty(3 * n, dtype=np.int32)
        if lib.air_astar_path(buf.ctypes.data_as(ctypes.c_void_p), n) != n:
            return None
        path = [(int(buf[3 * k]), int(buf[3 * k + 1]), int(buf[3 * k + 2]))
                for k in range(n)]
        return (path, float(dist.value))
    except Exception:
        return None

_STAMP_FN = None


def _stamp_disabled():
    # Unset, the stamper runs on glibc only: elsewhere the C library's
    # hypot can differ from Python's on an exact tie (#318).
    # AIR_STAMP_KERNEL=1 forces it on, for tests.
    v = os.environ.get('AIR_STAMP_KERNEL', '').strip().lower()
    if v: return v in ('0', 'off', 'no', 'false')
    return platform.libc_ver()[0] != 'glibc'


def _load_stamp():
    """The air_stamp_grid entry point of the loaded library, or
    None when the library predates it or fails to bind."""
    global _STAMP_FN
    if _STAMP_FN is not None:
        return _STAMP_FN
    lib = _load()
    if lib is None:
        return None
    try:
        fn = lib.air_stamp_grid
    except Exception:
        return None
    fn.restype = ctypes.c_int
    fn.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_double, ctypes.c_double, ctypes.c_double,
        ctypes.c_double, ctypes.c_double, ctypes.c_double,
        ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_void_p]
    _STAMP_FN = fn
    return fn


def stamp_available():
    return not _disabled() and not _stamp_disabled() and _load_stamp() is not None


def _rows(rows, width):
    if not rows:
        return np.zeros((0, width), dtype=np.float64)
    return np.ascontiguousarray(np.array(rows, dtype=np.float64).reshape(len(rows), width))


def try_stamp(grid, ignore_nets, target, skeleton_on, pitch):
    """#259 phase 2: native equivalent of worker.Grid.build —
    rasterise the grid's pads / vias / segs / keepouts / skeleton
    corridors into (blocked, via_block) bool arrays, byte-
    identical to the Python loops (proven in
    tests/test_stamp_grid.py). Grid.build's net filtering is
    applied here while flattening, in build's own order of rules.
    Fails SOFT like try_search: any problem returns None and the
    caller runs the Python loops. Kill switches:
    AIR_ASTAR_KERNEL=0 disables the whole kernel;
    AIR_STAMP_KERNEL=0 disables only the stamper."""
    if _disabled() or _stamp_disabled():
        return None
    fn = _load_stamp()
    if fn is None:
        return None
    try:
        nl, ny, nx = grid.nl, grid.NY, grid.NX
        if nl > 64:
            return None
        ignore = set(ignore_nets)
        seg_rows = []; seg_layers = []
        for (net, li, x1, y1, x2, y2, hr) in grid.segs:
            if net not in ignore:
                # #270: the native stamper trusts seg_layer blindly
                # (an out-of-range index would write outside the
                # output buffers); pad/keepout layers are validated
                # below, so validate seg/skeleton layers too and
                # fail soft to the Python loops on a violation.
                if not 0 <= li < nl:
                    return None
                seg_rows.append((x1, y1, x2, y2, hr)); seg_layers.append(li)
        if skeleton_on:
            for sk in grid.skeletons:
                if target is not None:
                    if sk['net'] == target: continue
                elif sk['net'] in ignore: continue
                if not 0 <= sk['layer_idx'] < nl:
                    return None
                for (x1, y1, x2, y2) in sk['segs']:
                    seg_rows.append((x1, y1, x2, y2, sk['width'] / 2))
                    seg_layers.append(sk['layer_idx'])
        disc_rows = []; disc_masks = []
        all_mask = (1 << nl) - 1
        for (net, cx, cy, r) in grid.vias:
            if net not in ignore:
                disc_rows.append((cx, cy, r)); disc_masks.append(all_mask)
        pad_rows = []; pad_kinds = []; pad_masks = []
        kinds = {'disc': 0, 'oval': 1, 'rect': 2}
        for (net, layers, cx, cy, kind, a, bb, rot, cr) in grid.pads:
            if target is not None:
                if net == target: continue
            elif net in ignore: continue
            if kind not in kinds:
                return None
            m = 0
            for li in layers:
                if not 0 <= li < nl:
                    return None
                m |= 1 << li
            pad_rows.append((cx, cy, a, bb, rot, cr))
            pad_kinds.append(kinds[kind]); pad_masks.append(m)
        pts = []; pfirst = []; pcount = []; pmask = []; pflags = []
        for (kpts, klayers, no_tracks, no_vias) in grid.keepouts:
            m = 0
            for li in klayers:
                if not 0 <= li < nl:
                    return None
                m |= 1 << li
            pfirst.append(len(pts)); pcount.append(len(kpts)); pmask.append(m)
            pflags.append((1 if no_tracks else 0) | (2 if no_vias else 0))
            pts.extend(kpts)
        gx = np.ascontiguousarray(grid.gx, dtype=np.float64)
        gy = np.ascontiguousarray(grid.gy, dtype=np.float64)
        rows = [_rows(seg_rows, 5), _rows(disc_rows, 3), _rows(pad_rows, 6), _rows(pts, 2)]
        # #318: the C code turns coordinate / pitch into an int, which
        # is undefined for NaN or a huge value. Leave those to Python.
        lim = 2.5e8 * float(pitch)
        env = np.array([grid.X0, grid.Y0, grid.inf, grid.via_r, grid.clr_plan], dtype=np.float64)
        if not lim > 0 or not all(bool(np.all(np.abs(r) < lim)) for r in rows + [env]):
            return None
        blocked = np.zeros((nl, ny, nx), dtype=bool)
        via_block = np.zeros((ny, nx), dtype=bool)
        vp = ctypes.c_void_p
        rc = fn(nx, ny, nl,
                float(grid.X0), float(grid.Y0), float(pitch),
                float(grid.inf), float(grid.via_r), float(grid.clr_plan),
                gx.ctypes.data_as(vp), gy.ctypes.data_as(vp),
                rows[0].ctypes.data_as(vp),
                np.array(seg_layers, dtype=np.int32).ctypes.data_as(vp), len(seg_rows),
                rows[1].ctypes.data_as(vp),
                np.array(disc_masks, dtype=np.uint64).ctypes.data_as(vp), len(disc_rows),
                rows[2].ctypes.data_as(vp),
                np.array(pad_kinds, dtype=np.int32).ctypes.data_as(vp),
                np.array(pad_masks, dtype=np.uint64).ctypes.data_as(vp), len(pad_rows),
                rows[3].ctypes.data_as(vp),
                np.array(pfirst, dtype=np.int32).ctypes.data_as(vp),
                np.array(pcount, dtype=np.int32).ctypes.data_as(vp),
                np.array(pmask, dtype=np.uint64).ctypes.data_as(vp),
                np.array(pflags, dtype=np.uint8).ctypes.data_as(vp), len(pfirst),
                blocked.ctypes.data_as(vp), via_block.ctypes.data_as(vp))
        if rc != 1:
            return None
        return blocked, via_block
    except Exception:
        return None
