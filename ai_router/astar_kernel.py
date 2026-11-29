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
import sys

import numpy as np

_LIB = None
_TRIED = False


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
    global _LIB, _TRIED
    # #255(a): the kill switch is consulted BEFORE the load
    # cache, so AIR_ASTAR_KERNEL=0 takes effect mid-process too
    # (the cached library is kept, just not handed out while
    # the switch is set).
    if _disabled():
        return None
    if _TRIED:
        return _LIB
    _TRIED = True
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
            _LIB = lib
            return lib
        except Exception:
            continue
    return None


def available():
    return _load() is not None


def reset_for_tests():
    global _LIB, _TRIED
    _LIB = None
    _TRIED = False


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
            -1 if max_pops is None else int(max_pops),
            ctypes.byref(dist))
        if rc == 0:
            return (None, None)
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
