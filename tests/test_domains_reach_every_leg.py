# SPDX-License-Identifier: GPL-3.0-or-later
"""#322: HV and quiet keepouts must survive the native grid stamper and
reach every worker process that plans copper. After the merge with main
neither held, and nothing reported it."""
import importlib.machinery, importlib.util, os, re, sys
import pytest

AI = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ai_router')
sys.path.insert(0, AI); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _worker():
    ld = importlib.machinery.SourceFileLoader('w322', os.path.join(AI, 'worker.py'))
    w = importlib.util.module_from_spec(importlib.util.spec_from_loader('w322', ld)); ld.exec_module(w)
    return w


def test_native_stamper_keeps_the_keepouts():
    pcbnew = pytest.importorskip('pcbnew')
    import numpy as np
    w = _worker(); ak = w.astar_kernel
    from test_stamp_grid import _ensure_stamper
    if not _ensure_stamper(ak): pytest.skip('stamper unavailable')
    b = pcbnew.BOARD(); b.SetCopperLayerCount(2)
    g = w.Grid(b, (0, 20, 0, 20))
    w.DOMAINS = [{'kind': 'hv', 'name': 'HV', 'nets': ['HV1'], 'rects': [{'rect': [8, 8, 12, 12], 'layers': ['F.Cu']}]}]
    c = int(10 / w.PITCH); f = g.lidx[pcbnew.F_Cu]
    calls, real = [], ak.try_stamp
    def spy(*a):
        r = real(*a); calls.append(r is not None); return r
    try:
        ak.try_stamp = spy; native = {t: g.build(set(), target=t) for t in ('LV1', 'HV1', None)}
        ak.try_stamp = lambda *a: None; python = {t: g.build(set(), target=t) for t in native}
    finally: ak.try_stamp = real; w.DOMAINS = []
    assert calls == [True] * 3, 'the native stamper did not run'
    for t in native:
        assert np.array_equal(native[t][0], python[t][0]) and np.array_equal(native[t][1], python[t][1]), t
        assert bool(native[t][0][f, c, c]) is (t == 'LV1') and bool(native[t][1][c, c]) is (t == 'LV1'), t


def test_every_planning_step_gets_the_keepouts():
    with open(os.path.join(AI, 'worker.py'), encoding='utf-8') as fh: src = fh.read()
    laws = len(re.findall(r"if NO_TRACKS_ON_RAW is not None: \w+ \+= \['--no-tracks-on'", src))
    doms = len(re.findall(r"if DOMAINS_RAW: \w+ \+= \['--domains'", src))
    assert laws == doms >= 6, (laws, doms)  # a step that gets the layer law must get the keepouts
    with open(os.path.join(AI, 'pipeline.py'), encoding='utf-8') as fh: src = fh.read()
    for step in ('finish_leg', 'long_leg', 'ilp_repair', 'stitch', 'fix_violations'):
        call = src[src.index("self._worker('%s'" % step):]
        depth = 0
        for i, ch in enumerate(call):
            depth += (ch == '(') - (ch == ')')
            if ch == ')' and depth == 0: break
        assert '_leg_domain_args()' in call[:i], step


def test_repair_plans_around_the_keepouts():
    pcbnew = pytest.importorskip('pcbnew')
    w = _worker(); NM = lambda v: int(v * 1e6); V = lambda x, y: pcbnew.VECTOR2I(NM(x), NM(y))
    def board():
        b = pcbnew.BOARD(); code = {}
        for n in 'AB':
            ni = pcbnew.NETINFO_ITEM(b, n); b.Add(ni); code[n] = ni.GetNetCode()
        for i, (n, x, y) in enumerate((('A', 20, 20), ('A', 60, 20), ('B', 40, 10), ('B', 40, 30))):
            fp = pcbnew.FOOTPRINT(b); fp.SetReference('U%d' % i); p = pcbnew.PAD(fp)
            p.SetPosition(V(x, y)); p.SetSize(V(1, 1)); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
            ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls); p.SetNumber('1'); p.SetNetCode(code[n]); fp.Add(p); b.Add(fp)
        for n, a, z in (('A', (20, 20), (60, 20)), ('B', (40, 10), (40, 30))):
            t = pcbnew.PCB_TRACK(b); t.SetStart(V(*a)); t.SetEnd(V(*z)); t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code[n]); b.Add(t)
        return b
    wall = [{'kind': 'hv', 'name': 'HV', 'nets': ['HV1'], 'rects': [{'rect': [0, 14, 80, 26], 'layers': ['F.Cu', 'B.Cu']}]}]
    assert w._fix_one_violation(board(), 'B', 40, 20) is True   # re-closes around A
    w.DOMAINS = wall
    try: assert w._fix_one_violation(board(), 'B', 40, 20) is False  # the only ways round cross the keepout
    finally: w.DOMAINS = []
