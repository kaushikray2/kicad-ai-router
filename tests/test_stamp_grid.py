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
"""#259 phase 2: the native rasteriser (air_stamp_grid, binding
ai_router/astar_kernel.try_stamp) must produce BYTE-IDENTICAL
(blocked, via_block) to worker.Grid.build's Python loops for the
same grid state — every pad kind and rotation, segments (incl.
zero-length and window-crossing), via discs, keepout polygons
with every flag combination, skeleton corridors, and every
target/ignore filtering combination. The Python loops are the
reference; the kernel is a pure accelerator and fails soft to
them (AIR_STAMP_KERNEL=0 forces the Python path).

Run: python3 tests/test_stamp_grid.py  (needs pcbnew for the
worker import; skips cleanly without it)"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))

_PKG_SO = os.path.join(os.path.dirname(__file__), '..', 'ai_router', '_astar_kernel.so')
_CPP = os.path.join(os.path.dirname(__file__), '..', 'native', 'astar_kernel.cpp')


def _skip(why):
    # Under pytest a skip must show as one (#318): a printed line
    # counted as a pass, so these tests passed with no kernel at all.
    if 'pytest' in sys.modules: sys.modules['pytest'].skip(why)
    print('SKIP ' + why)


def _ensure_stamper(ak):
    if ak.stamp_available():
        return True
    import platform, shutil, subprocess, tempfile
    if platform.libc_ver()[0] != 'glibc' or not shutil.which('g++'):
        return False  # the stamper is off here by design, or can't be built
    assert not os.path.isfile(_PKG_SO), ak.status()  # present but unusable
    out = os.path.join(tempfile.mkdtemp(prefix='air-stamp-'), '_astar_kernel.so')
    subprocess.run(['g++', '-O2', '-std=c++17', '-ffp-contract=off',
                    '-fno-fast-math', '-fPIC', '-shared', _CPP, '-o', out],
                   check=True, capture_output=True, timeout=120)
    os.environ['AIR_ASTAR_KERNEL_SO'] = out
    ak.reset_for_tests()
    assert ak.stamp_available(), ak.status()
    return True


def _grid(np, w, nx, ny, nl, x0=0.0, y0=0.0, inf=0.35, via_r=0.3, clr=0.23):
    g = w.Grid.__new__(w.Grid)
    g.NX, g.NY, g.nl = nx, ny, nl
    g.X0, g.Y0 = x0, y0
    g.gx = x0 + np.arange(nx) * w.PITCH
    g.gy = y0 + np.arange(ny) * w.PITCH
    g.inf, g.via_r, g.clr_plan = inf, via_r, clr
    g.pads = []; g.vias = []; g.segs = []; g.keepouts = []; g.skeletons = []
    return g


def _both(np, w, ak, g, ignore, target, skeleton_on):
    saved_sk = w.SKELETON_ON
    saved_env = os.environ.get('AIR_STAMP_KERNEL')
    try:
        w.SKELETON_ON = skeleton_on
        os.environ.pop('AIR_STAMP_KERNEL', None)
        ak.reset_for_tests()
        real, answers = ak.try_stamp, []
        def spy(*a):
            r = real(*a); answers.append(r is not None); return r
        ak.try_stamp = spy
        try: rk = g.build(set(ignore), target=target)
        finally: ak.try_stamp = real
        assert answers and all(answers), 'the stamper did not answer'
        os.environ['AIR_STAMP_KERNEL'] = '0'
        rp = g.build(set(ignore), target=target)
    finally:
        w.SKELETON_ON = saved_sk
        if saved_env is None: os.environ.pop('AIR_STAMP_KERNEL', None)
        else: os.environ['AIR_STAMP_KERNEL'] = saved_env
        ak.reset_for_tests()
    assert rk[0].dtype == bool and rk[1].dtype == bool
    assert np.array_equal(rk[0], rp[0]), 'blocked differs'
    assert np.array_equal(rk[1], rp[1]), 'via_block differs'
    return rk


def test_stamp_grid_identity():
    try:
        import pcbnew  # noqa: F401
        import numpy as np
        import worker as w
        import astar_kernel as ak
    except Exception:
        _skip('stamp grid identity: no pcbnew'); return
    if not _ensure_stamper(ak):
        _skip('stamp grid identity: stamper unavailable'); return
    import math
    cases = 0
    # segments: orientations, zero-length, window-crossing, clipped
    g = _grid(np, w, 60, 50, 3)
    g.segs = [
        ('A', 0, 1.0, 1.0, 5.0, 1.0, 0.15),
        ('A', 1, 1.0, 4.5, 1.0, 0.5, 0.1),
        ('B', 2, 0.5, 0.5, 5.5, 4.5, 0.2),
        ('B', 0, 3.0, 2.5, 3.0, 2.5, 0.12),      # zero length
        ('C', 1, -2.0, 2.0, 8.0, 2.0, 0.18),     # crosses the whole window
        ('C', 2, 5.8, -1.0, 5.9, 6.0, 0.1),      # clipped at the edges
        ('D', 0, 2.0, 2.0, 4.0, 3.0, 0.25),
    ]
    g.vias = [('A', 2.0, 2.0, 0.3), ('B', 5.9, 4.9, 0.45), ('C', 0.0, 0.0, 0.2), ('D', 3.3, 3.3, 0.0)]
    for ignore, target in (({'D'}, None), (set(), 'A'), ({'A', 'B'}, None), (set(), None)):
        _both(np, w, ak, g, ignore, target, False); cases += 1
    # pads: every kind, rotations, layer subsets, grid-edge centres
    g = _grid(np, w, 70, 60, 4)
    g.pads = [
        ('A', [0], 2.0, 2.0, 'disc', 0.5, 0.5, 0.0, 0.0),
        ('A', [0, 2], 4.0, 2.0, 'oval', 0.9, 0.35, 0.0, 0.0),
        ('B', [1, 3], 4.0, 4.0, 'oval', 0.3, 0.85, math.pi / 3, 0.0),
        ('B', [2], 6.0, 3.0, 'rect', 0.8, 0.45, math.pi / 6, 0.0),
        ('C', [0, 1, 2, 3], 3.0, 5.0, 'rect', 0.7, 0.7, math.pi / 4, 0.2),
        ('C', [3], 0.0, 0.0, 'rect', 0.6, 0.4, 0.31, 0.1),
        ('D', [1], 6.9, 5.9, 'disc', 1.1, 1.1, 0.0, 0.0),   # trapezoid-style disc
        ('D', [0, 3], 5.0, 5.5, 'oval', 0.55, 0.55, 1.1, 0.0),
    ]
    for ignore, target in (({'D'}, None), (set(), 'B'), ({'A'}, None)):
        _both(np, w, ak, g, ignore, target, False); cases += 1
    # keepouts: square, concave, clipped, off-grid; every flag pair
    g = _grid(np, w, 50, 50, 2)
    sq = [(1.0, 1.0), (3.0, 1.0), (3.0, 3.0), (1.0, 3.0)]
    ell = [(3.5, 3.5), (4.8, 3.5), (4.8, 4.0), (4.0, 4.0), (4.0, 4.8), (3.5, 4.8)]
    g.keepouts = [
        (sq, {0, 1}, True, True),
        (ell, {1}, True, False),
        ([(4.5, 0.2), (5.5, 0.2), (5.5, 1.2), (4.5, 1.2)], {0}, False, True),
        ([(20.0, 20.0), (21.0, 20.0), (21.0, 21.0), (20.0, 21.0)], {0, 1}, True, True),
        (sq, {0}, False, False),
    ]
    _both(np, w, ak, g, set(), None, False); cases += 1
    # skeletons: own-net skip under both target modes, foreign stamp
    g = _grid(np, w, 60, 40, 2)
    g.skeletons = [
        {'net': 'GND', 'layer_idx': 0, 'width': 0.5, 'segs': [(0.5, 0.5, 5.5, 0.5), (5.5, 0.5, 5.5, 3.5)]},
        {'net': '3V3', 'layer_idx': 1, 'width': 0.3, 'segs': [(0.5, 3.5, 5.5, 3.5)]},
    ]
    for ignore, target, on in ((set(), 'GND', True), ({'GND'}, None, True),
                               (set(), None, True), (set(), None, False)):
        _both(np, w, ak, g, ignore, target, on); cases += 1
    # empty grid state
    g = _grid(np, w, 20, 20, 2)
    _both(np, w, ak, g, set(), None, False); cases += 1
    print(f'stamp grid identity OK: {cases} directed cases')


def test_stamp_grid_fuzz():
    try:
        import pcbnew  # noqa: F401
        import numpy as np
        import worker as w
        import astar_kernel as ak
    except Exception:
        _skip('stamp grid fuzz: no pcbnew'); return
    if not _ensure_stamper(ak):
        _skip('stamp grid fuzz: stamper unavailable'); return
    import math
    nets = ['A', 'B', 'C', 'GND']
    for seed in range(4):
        r = np.random.default_rng(100 + seed)
        nl = int(r.integers(1, 5))
        g = _grid(np, w, 90, 70, nl, x0=-1.0, y0=-0.5,
                  inf=float(r.uniform(0.2, 0.5)), via_r=float(r.uniform(0.2, 0.45)),
                  clr=float(r.uniform(0.15, 0.35)))
        for _ in range(40):
            g.segs.append((str(r.choice(nets)), int(r.integers(0, nl)),
                           float(r.uniform(-1, 10)), float(r.uniform(-1, 8)),
                           float(r.uniform(-1, 10)), float(r.uniform(-1, 8)),
                           float(r.uniform(0.05, 0.4))))
        for _ in range(15):
            g.vias.append((str(r.choice(nets)), float(r.uniform(0, 9)), float(r.uniform(0, 7)),
                           float(r.uniform(0.0, 0.6))))
        for _ in range(30):
            kind = str(r.choice(['disc', 'oval', 'rect']))
            layers = sorted(r.choice(nl, size=int(r.integers(1, nl + 1)), replace=False).tolist())
            a = float(r.uniform(0.1, 1.2)); bb = float(r.uniform(0.1, 1.2))
            cr = float(r.uniform(0, min(a, bb) / 2)) if kind == 'rect' else 0.0
            if kind == 'disc': a = bb = max(a, bb)
            g.pads.append((str(r.choice(nets)), layers, float(r.uniform(-0.5, 9.5)),
                           float(r.uniform(-0.5, 7.5)), kind, a, bb,
                           float(r.uniform(0, math.pi)), cr))
        for _ in range(5):
            x, y = float(r.uniform(0, 7)), float(r.uniform(0, 5))
            wd, ht = float(r.uniform(0.3, 2.5)), float(r.uniform(0.3, 2.5))
            layers = sorted(r.choice(nl, size=int(r.integers(1, nl + 1)), replace=False).tolist())
            g.keepouts.append(([(x, y), (x + wd, y), (x + wd, y + ht), (x, y + ht)],
                                set(layers), bool(r.integers(0, 2)), bool(r.integers(0, 2))))
        g.skeletons = [{'net': 'GND', 'layer_idx': 0, 'width': 0.4,
                        'segs': [(0.5, 0.5, 8.5, 0.5)]}]
        for ignore, target, on in ((set(), None, True), ({'B'}, None, True), (set(), 'A', True)):
            _both(np, w, ak, g, ignore, target, on)
    print('stamp grid fuzz OK: 4 seeds x 3 filter modes')


def test_stamp_fallback_paths():
    try:
        import pcbnew  # noqa: F401
        import numpy as np
        import worker as w
        import astar_kernel as ak
    except Exception:
        _skip('stamp fallback: no pcbnew'); return
    g = _grid(np, w, 20, 20, 2)
    g.segs = [('A', 0, 0.2, 0.2, 1.8, 1.8, 0.15)]
    saved = {k: os.environ.get(k) for k in ('AIR_ASTAR_KERNEL', 'AIR_STAMP_KERNEL', 'AIR_ASTAR_KERNEL_SO')}
    try:
        os.environ.pop('AIR_ASTAR_KERNEL', None)
        os.environ['AIR_STAMP_KERNEL'] = '0'
        ak.reset_for_tests()
        assert ak.try_stamp(g, set(), None, False, w.PITCH) is None
        os.environ.pop('AIR_STAMP_KERNEL', None)
        os.environ['AIR_ASTAR_KERNEL'] = '0'
        ak.reset_for_tests()
        assert ak.try_stamp(g, set(), None, False, w.PITCH) is None
        os.environ.pop('AIR_ASTAR_KERNEL', None)
        os.environ['AIR_ASTAR_KERNEL_SO'] = '/nonexistent/_astar_kernel.so'
        ak.reset_for_tests()
        assert ak.try_stamp(g, set(), None, False, w.PITCH) is None
    finally:
        for k, v in saved.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        ak.reset_for_tests()
    print('stamp fallback OK')


if __name__ == '__main__':
    test_stamp_grid_identity()
    test_stamp_grid_fuzz()
    test_stamp_fallback_paths()
    print('stamp grid OK')
