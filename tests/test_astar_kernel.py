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
"""P2.7b (#248): the native A* kernel (native/astar_kernel.cpp,
ctypes binding ai_router/astar_kernel.py) must return IDENTICAL
(simplified path, cost) to the Python Grid.astar for identical
grids in — same cells, same order, same cost — across ties, layer
changes, priced layers, extra layers, max_pops aborts, corner-cut
checkerboards and no-path cases. The Python implementation is the
reference and the fail-soft fallback: with the kill switch set or
the .so missing, Grid.astar must behave exactly as before.

Run: python3 tests/test_astar_kernel.py  (needs pcbnew; builds the
.so with g++ into a temp dir when the package copy is absent, and
skips cleanly when neither is possible)"""
import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))

_PKG_SO = os.path.join(os.path.dirname(__file__), '..', 'ai_router', '_astar_kernel.so')
_CPP = os.path.join(os.path.dirname(__file__), '..', 'native', 'astar_kernel.cpp')
# Windows doesn't look on PATH for the DLLs a library needs, so MinGW's
# runtime has to go inside it (#320).
STATIC = ['-static'] if os.name == 'nt' else []


def _skip(why):
    # Under pytest a skip must show as one (#318): a printed line
    # counted as a pass, so these tests passed with no kernel at all.
    if 'pytest' in sys.modules: sys.modules['pytest'].skip(why)
    print('SKIP ' + why)


def _ensure_kernel(ak):
    """Make the kernel loadable or return False (skip). Builds the
    .so into a temp dir when the package copy is absent."""
    if ak.available():
        return True
    assert not os.path.isfile(_PKG_SO), ak.status()  # present but unusable
    if not shutil.which('g++'):
        return False
    out = os.path.join(tempfile.mkdtemp(prefix='air-astar-'), '_astar_kernel.so')
    subprocess.run(['g++', '-O2', '-std=c++17', '-ffp-contract=off',
                    '-fno-fast-math', '-fPIC', '-shared', *STATIC, _CPP, '-o', out],
                   check=True, capture_output=True, timeout=120)
    os.environ['AIR_ASTAR_KERNEL_SO'] = out
    ak.reset_for_tests()
    assert ak.available(), ak.status()
    return True


def _grid(np, w, nx, ny, nl, lfac=None):
    g = w.Grid.__new__(w.Grid)
    g.NX, g.NY, g.nl = nx, ny, nl
    g.X0, g.Y0 = 0.0, 0.0
    g.gx = np.arange(nx) * 0.1
    g.gy = np.arange(ny) * 0.1
    g.routable = set(range(nl))
    g._lfac = lfac if lfac is not None else [1.0] * nl
    return g


def _both(np, w, ak, g, blocked, via_block, sxy, gxy, sl, gl, extra=(), max_pops=None):
    os.environ.pop('AIR_ASTAR_KERNEL', None)
    ak.reset_for_tests()
    real, answers = ak.try_search, []
    def spy(*a):
        r = real(*a); answers.append(r is not None); return r
    ak.try_search = spy
    try: rk = g.astar(blocked, via_block, sxy, gxy, sl, gl, extra_layers=extra, max_pops=max_pops)
    finally: ak.try_search = real
    assert all(answers), 'the kernel did not answer'  # Python against itself proves nothing
    os.environ['AIR_ASTAR_KERNEL'] = '0'
    ak.reset_for_tests()
    try:
        rp = g.astar(blocked, via_block, sxy, gxy, sl, gl, extra_layers=extra, max_pops=max_pops)
    finally:
        os.environ.pop('AIR_ASTAR_KERNEL', None)
        ak.reset_for_tests()
    return rk, rp


def test_kernel_identity_synthetic():
    try:
        import pcbnew  # noqa: F401
        import numpy as np
        import worker as w
        import astar_kernel as ak
    except Exception:
        _skip('astar kernel identity: no pcbnew'); return
    if not _ensure_kernel(ak):
        _skip('astar kernel identity: kernel unavailable'); return
    cases = []
    # open grids: maximal equal-cost tie pressure, 1/2/4 layers,
    # same-layer, via-required and multi-start/multi-goal forms
    for nl in (1, 2, 4):
        g = _grid(np, w, 30, 30, nl)
        b = np.zeros((nl, 30, 30), dtype=bool); vb = np.zeros((30, 30), dtype=bool)
        cases.append((g, b, vb, (0.1, 0.1), (2.8, 2.8), (0,), (0,), (), None))
        cases.append((g, b, vb, (0.1, 0.1), (2.8, 2.8), (0,), (nl - 1,), (), None))
        cases.append((g, b, vb, (0.1, 0.1), (2.8, 2.8), tuple(range(nl)), tuple(range(nl)), (), None))
    # random obstacle fields
    for seed in range(6):
        r = np.random.default_rng(seed)
        g = _grid(np, w, 40, 35, 3)
        b = r.random((3, 35, 40)) < 0.25; vb = r.random((35, 40)) < 0.1
        b[:, 2, 2] = False; b[:, 33, 38] = False
        cases.append((g, b, vb, (0.2, 0.2), (3.8, 3.3), (0,), (2,), (), None))
        cases.append((g, b, vb, (0.2, 0.2), (3.8, 3.3), (0,), (2,), (), 200))
    # wall with a gap, wall without (no path), wall crossed by via
    g = _grid(np, w, 20, 20, 2)
    b = np.zeros((2, 20, 20), dtype=bool); b[:, :, 10] = True; b[:, 5, 10] = False
    vb = np.zeros((20, 20), dtype=bool)
    cases.append((g, b, vb, (0.2, 1.0), (1.8, 1.0), (0,), (0,), (), None))
    b2 = b.copy(); b2[:, 5, 10] = True
    cases.append((g, b2, vb, (0.2, 1.0), (1.8, 1.0), (0,), (0,), (), None))
    cases.append((g, b2, vb, (0.2, 1.0), (1.8, 1.0), (0,), (1,), (), None))
    # blocked goal cell
    g = _grid(np, w, 15, 15, 2)
    b = np.zeros((2, 15, 15), dtype=bool); b[:, 14, 14] = True
    cases.append((g, b, np.zeros((15, 15), dtype=bool), (0.1, 0.1), (1.4, 1.4), (0,), (0, 1), (), None))
    # priced layer, and the same layer vouched via extra_layers
    g = _grid(np, w, 25, 25, 2, lfac=[1.0, 3.25])
    b = np.zeros((2, 25, 25), dtype=bool); vb = np.zeros((25, 25), dtype=bool)
    cases.append((g, b, vb, (0.1, 0.1), (2.4, 2.4), (0,), (1,), (), None))
    cases.append((g, b, vb, (0.1, 0.1), (2.4, 2.4), (0,), (1,), (1,), None))
    # max_pops abort boundaries
    g = _grid(np, w, 30, 30, 2)
    b = np.zeros((2, 30, 30), dtype=bool); vb = np.zeros((30, 30), dtype=bool)
    for mp in (1, 5, 50, 500, 5000):
        cases.append((g, b, vb, (0.1, 0.1), (2.8, 2.8), (0,), (0,), (), mp))
    # checkerboard: diagonal corner-cut guard decides everything
    g = _grid(np, w, 16, 16, 1)
    b = (np.indices((16, 16)).sum(axis=0) % 2 == 0)[None, :, :].copy()
    b[0, 0, 0] = False; b[0, 15, 15] = False
    cases.append((g, b, np.zeros((16, 16), dtype=bool), (0.0, 0.0), (1.5, 1.5), (0,), (0,), (), None))
    # start == goal
    cases.append((g, np.zeros((1, 16, 16), dtype=bool), np.zeros((16, 16), dtype=bool),
                  (0.5, 0.5), (0.5, 0.5), (0,), (0,), (), None))
    for idx, (g, b, vb, sxy, gxy, sl, gl, extra, mp) in enumerate(cases):
        rk, rp = _both(np, w, ak, g, b, vb, sxy, gxy, sl, gl, extra=extra, max_pops=mp)
        assert rk == rp, f'case {idx}: kernel {rk!r} != python {rp!r}'
    print(f'astar kernel identity OK: {len(cases)} synthetic cases')


def test_kernel_fallback_paths():
    try:
        import pcbnew  # noqa: F401
        import numpy as np
        import worker as w
        import astar_kernel as ak
    except Exception:
        _skip('astar kernel fallback: no pcbnew'); return
    g = _grid(np, w, 12, 12, 2)
    b = np.zeros((2, 12, 12), dtype=bool); vb = np.zeros((12, 12), dtype=bool)
    saved = {k: os.environ.get(k) for k in ('AIR_ASTAR_KERNEL', 'AIR_ASTAR_KERNEL_SO')}
    try:
        # kill switch: kernel reported unavailable, Python result correct
        os.environ['AIR_ASTAR_KERNEL'] = '0'
        ak.reset_for_tests()
        assert not ak.available()
        simp, dist = g.astar(b, vb, (0.1, 0.1), (1.0, 1.0), (0,), (0,))
        assert simp is not None and dist > 0
        # missing .so: same fail-soft behaviour
        os.environ.pop('AIR_ASTAR_KERNEL', None)
        os.environ['AIR_ASTAR_KERNEL_SO'] = '/nonexistent/_astar_kernel.so'
        # the env path is an explicit override (sole candidate): a
        # bad one means unavailable even when a package .so exists
        ak.reset_for_tests()
        assert not ak.available()
        simp2, dist2 = g.astar(b, vb, (0.1, 0.1), (1.0, 1.0), (0,), (0,))
        assert (simp2, dist2) == (simp, dist)
    finally:
        for k, v in saved.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        ak.reset_for_tests()
    print('astar kernel fallback OK')


def test_kill_switch_takes_effect_without_reset():
    # #255(a): AIR_ASTAR_KERNEL=0 must be honoured even after the
    # library has been loaded and cached -- the switch is checked
    # before the load cache, so no reset is needed for it to bite.
    try:
        import pcbnew  # noqa: F401
        import astar_kernel as ak
    except Exception:
        _skip('kill switch: no pcbnew'); return
    if not _ensure_kernel(ak):
        _skip('kill switch: kernel unavailable'); return
    saved = os.environ.get('AIR_ASTAR_KERNEL')
    try:
        os.environ.pop('AIR_ASTAR_KERNEL', None)
        assert ak.available()
        os.environ['AIR_ASTAR_KERNEL'] = '0'
        assert not ak.available(), 'kill switch ignored once the library is cached'
        os.environ.pop('AIR_ASTAR_KERNEL', None)
        assert ak.available()
    finally:
        if saved is None: os.environ.pop('AIR_ASTAR_KERNEL', None)
        else: os.environ['AIR_ASTAR_KERNEL'] = saved
        ak.reset_for_tests()


def test_candidates_carry_platform_library_names():
    # #255(c): the candidate list follows the platform -- .dll on
    # Windows, .dylib on macOS, .so elsewhere. #257: pin BOTH
    # os.name and sys.platform for every case -- the first case
    # used to run unpinned and inherited the host platform (on
    # Windows it produced the .dll list and the .so assertion
    # failed), and the macOS case restored os.name first, so on
    # a Windows host the 'nt' branch still won and the .dylib
    # assertion failed too.
    try:
        import astar_kernel as ak
    except Exception:
        _skip('candidates: no astar_kernel'); return
    saved = os.environ.pop('AIR_ASTAR_KERNEL_SO', None)
    saved_name, saved_platform = os.name, sys.platform
    try:
        for name_, platform_, lib in (('posix', 'linux', '_astar_kernel.so'),
                                      ('nt', 'win32', '_astar_kernel.dll'),
                                      ('posix', 'darwin', '_astar_kernel.dylib')):
            os.name, sys.platform = name_, platform_
            names = [os.path.basename(p) for p in ak._candidates()]
            assert lib in names, (name_, platform_, names)
    finally:
        os.name, sys.platform = saved_name, saved_platform
        if saved is not None: os.environ['AIR_ASTAR_KERNEL_SO'] = saved


def test_max_pops_beyond_32_bits():
    # #255(b): max_pops travels as int64 end to end. A budget of
    # 2**33 must behave exactly like the Python search given the
    # same budget (effectively unlimited on this grid). This is a
    # portability guard for Windows LLP64, where c_long is
    # 32-bit -- on Linux LP64 the old binding already passed 64
    # bits, so it guards rather than discriminates on this bench.
    try:
        import pcbnew  # noqa: F401
        import numpy as np
        import worker as w
        import astar_kernel as ak
    except Exception:
        _skip('max_pops int64: no pcbnew'); return
    if not _ensure_kernel(ak):
        _skip('max_pops int64: kernel unavailable'); return
    g = _grid(np, w, 30, 30, 2)
    b = np.zeros((2, 30, 30), dtype=bool); vb = np.zeros((30, 30), dtype=bool)
    rk, rp = _both(np, w, ak, g, b, vb, (0.1, 0.1), (2.8, 2.8), (0,), (1,), max_pops=2 ** 33)
    assert rk == rp and rk[0], (rk, rp)


def _ref_search(np, blocked, via_block, starts, goals, goal_j, goal_i, costfac, allowed, max_pops):
    """Independent miniature of the documented kernel semantics
    (#248 agent notes), used where Grid.astar cannot produce the
    call shape — multi-XY goal sets reach the kernel only through
    try_search directly. Returns (path, dist) in raw (l, j, i)
    node form, (None, None) for no path / budget abort."""
    import heapq
    nl, ny, nx = blocked.shape
    goalset = set(goals)
    def h(j, i):
        dx, dy = abs(i - goal_i), abs(j - goal_j)
        return max(dx, dy) + 0.41421356 * min(dx, dy)
    dist = {s: 0.0 for s in starts}; prev = {}
    pq = [(h(s[1], s[2]), 0.0, s) for s in starts]; heapq.heapify(pq)
    pops = 0; found = None
    while pq:
        _f, dcur, node = heapq.heappop(pq)
        pops += 1
        if max_pops is not None and pops > max_pops: return None, None
        if dcur > dist.get(node, 1e18): continue
        if node in goalset: found = node; break
        l, j, i = node
        for dj, di in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            nj, ni = j + dj, i + di
            if 0 <= nj < ny and 0 <= ni < nx and not blocked[l, nj, ni]:
                if dj and di and (blocked[l, j + dj, i] or blocked[l, j, i + di]): continue
                nd = dcur + (1.41421356 if dj and di else 1.0) * costfac[l]
                nb = (l, nj, ni)
                if nd < dist.get(nb, 1e18): dist[nb] = nd; prev[nb] = node; heapq.heappush(pq, (nd + h(nj, ni), nd, nb))
        if not via_block[j, i]:
            for ol in sorted(allowed):
                if ol == l or blocked[ol, j, i]: continue
                nb = (ol, j, i); nd = dcur + 25.0
                if nd < dist.get(nb, 1e18): dist[nb] = nd; prev[nb] = node; heapq.heappush(pq, (nd + h(j, i), nd, nb))
    if found is None: return None, None
    path = [found]
    while path[-1] in prev: path.append(prev[path[-1]])
    return path[::-1], dist[found]


def test_kernel_workspace_back_to_back():
    # #259: the kernel workspace is generation-stamped and shared
    # by every call in the process. A sequence of unlike searches
    # — big grid, then a smaller one, a moved goal, a no-path
    # search, then the first search again — must match the Python
    # search at every step; any state leaking between calls (a
    # stale dist acting as a shortcut, a stale goal ending a
    # search early, a stale prev bending a path) shows as a
    # mismatch.
    try:
        import pcbnew  # noqa: F401
        import numpy as np
        import worker as w
        import astar_kernel as ak
    except Exception:
        _skip('workspace back-to-back: no pcbnew'); return
    if not _ensure_kernel(ak):
        _skip('workspace back-to-back: kernel unavailable'); return
    seq = []
    g = _grid(np, w, 60, 55, 3)
    r = np.random.default_rng(11)
    b = r.random((3, 55, 60)) < 0.22; vb = r.random((55, 60)) < 0.08
    b[:, 3, 3] = False; b[:, 50, 55] = False; b[:, 50, 5] = False
    seq.append((g, b, vb, (0.3, 0.3), (5.5, 5.0), (0,), (2,), (), None))
    g2 = _grid(np, w, 14, 12, 2)
    b2 = np.zeros((2, 12, 14), dtype=bool); b2[:, :, 7] = True; b2[:, 4, 7] = False
    seq.append((g2, b2, np.zeros((12, 14), dtype=bool), (0.2, 0.5), (1.2, 0.5), (0,), (0,), (), None))
    seq.append((g, b, vb, (0.3, 0.3), (0.5, 5.0), (0,), (1,), (), None))
    b3 = b2.copy(); b3[:, 4, 7] = True
    seq.append((g2, b3, np.zeros((12, 14), dtype=bool), (0.2, 0.5), (1.2, 0.5), (0,), (0,), (), None))
    seq.append(seq[0])
    first = None
    for idx, (gg, bb, vv, sxy, gxy, sl, gl, extra, mp) in enumerate(seq):
        rk, rp = _both(np, w, ak, gg, bb, vv, sxy, gxy, sl, gl, extra=extra, max_pops=mp)
        assert rk == rp, f'step {idx}: kernel {rk!r} != python {rp!r}'
        if idx == 0: first = rk
        if idx == len(seq) - 1:
            assert rk == first, 'repeat of the first search changed its result'
    print('astar kernel workspace back-to-back OK')


def test_kernel_multi_xy_goals():
    # #259: Grid.astar only ever passes a single goal XY, but
    # try_search accepts a goal LIST; multi-XY sets take the
    # kernel's generation-stamped goal array instead of the layer
    # mask. Compare against the independent miniature reference,
    # including back-to-back calls whose goal sets move — a stale
    # goal stamp would end the second search at the first search's
    # goal.
    try:
        import numpy as np
        import astar_kernel as ak
    except Exception:
        _skip('multi-xy goals: no numpy/astar_kernel'); return
    saved = os.environ.pop('AIR_ASTAR_KERNEL', None)
    try:
        if not _ensure_kernel(ak):
            _skip('multi-xy goals: kernel unavailable'); return
        nl, ny, nx = 3, 24, 24
        r = np.random.default_rng(7)
        b = r.random((nl, ny, nx)) < 0.2; vb = r.random((ny, nx)) < 0.05
        b[:, 2, 2] = False; b[:, 21, 21] = False; b[:, 4, 20] = False; b[:, 21, 3] = False
        cf = [1.0, 2.0, 1.0]; allowed = {0, 1, 2}
        calls = [
            ([(0, 2, 2)], [(0, 21, 21), (2, 4, 20)], 21, 21, None),
            ([(0, 2, 2)], [(1, 21, 3)], 21, 3, None),
            ([(0, 2, 2)], [(0, 21, 21), (0, 21, 20)], 21, 21, None),
            ([(0, 2, 2)], [(0, 21, 21), (2, 4, 20)], 21, 21, 40),
        ]
        for starts, goals, gj, gi, mp in calls:
            got = ak.try_search(b, vb, starts, goals, gj, gi, cf, allowed, mp)
            exp = _ref_search(np, b, vb, starts, goals, gj, gi, cf, allowed, mp)
            assert got is not None, 'kernel unavailable mid-test'
            assert got == exp, (goals, mp, got, exp)
    finally:
        if saved is not None: os.environ['AIR_ASTAR_KERNEL'] = saved
        ak.reset_for_tests()
    print('astar kernel multi-xy goals OK')


def test_kernel_goal_mask_layer_boundary():
    # #259: a single-XY goal set collapses to a uint64 layer mask
    # only when nl <= 64. Layer 63 is the mask's top bit; nl = 65
    # must take the stamped fallback and stay exact. Both compare
    # against the Python search through Grid.astar.
    try:
        import pcbnew  # noqa: F401
        import numpy as np
        import worker as w
        import astar_kernel as ak
    except Exception:
        _skip('goal mask boundary: no pcbnew'); return
    if not _ensure_kernel(ak):
        _skip('goal mask boundary: kernel unavailable'); return
    for nl, gl in ((64, (63,)), (64, (0, 63)), (65, (64,)), (65, (0, 64))):
        g = _grid(np, w, 10, 10, nl)
        b = np.zeros((nl, 10, 10), dtype=bool); vb = np.zeros((10, 10), dtype=bool)
        rk, rp = _both(np, w, ak, g, b, vb, (0.1, 0.1), (0.8, 0.8), (0,), gl)
        assert rk == rp and rk[0], (nl, gl, rk, rp)
    print('astar kernel goal-mask boundary OK')


if __name__ == '__main__':
    test_kernel_identity_synthetic()
    test_kernel_fallback_paths()
    test_kill_switch_takes_effect_without_reset()
    test_candidates_carry_platform_library_names()
    test_max_pops_beyond_32_bits()
    test_kernel_workspace_back_to_back()
    test_kernel_multi_xy_goals()
    test_kernel_goal_mask_layer_boundary()
    print('astar kernel OK')
