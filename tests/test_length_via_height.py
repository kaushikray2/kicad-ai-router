# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 4 item 4: a member's length is what KiCad's skew check takes, via
height included, and a meander KiCad finds fault with is not kept."""
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pytest

STACK4 = '''(stackup
      (layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
      (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "prepreg") (thickness 0.2) (material "FR4") (epsilon_r 4.4) (loss_tangent 0.02))
      (layer "In1.Cu" (type "copper") (thickness 0.018))
      (layer "dielectric 2" (type "core") (thickness 1.0) (material "FR4") (epsilon_r 4.4) (loss_tangent 0.02))
      (layer "In2.Cu" (type "copper") (thickness 0.018))
      (layer "dielectric 3" (type "prepreg") (thickness 0.2) (material "FR4") (epsilon_r 4.4) (loss_tangent 0.02))
      (layer "B.Cu" (type "copper") (thickness 0.035))
      (layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
      (copper_finish "None") (dielectric_constraints no))'''


def _board(path, ncu, runs, stackup=None):
    """runs: [(layer, x1, x2)] on y = 10, a via wherever two meet."""
    pcbnew = pytest.importorskip('pcbnew')
    V = lambda x: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(10))
    b = pcbnew.BOARD(); b.SetCopperLayerCount(ncu); n = pcbnew.NETINFO_ITEM(b, 'N'); b.Add(n)
    for k, (layer, x1, x2) in enumerate(runs):
        t = pcbnew.PCB_TRACK(b); t.SetStart(V(x1)); t.SetEnd(V(x2)); t.SetWidth(pcbnew.FromMM(.2)); t.SetLayer(getattr(pcbnew, layer)); t.SetNet(n); b.Add(t)
        if k:
            v = pcbnew.PCB_VIA(b); v.SetPosition(V(x1)); v.SetWidth(pcbnew.FromMM(.6)); v.SetDrill(pcbnew.FromMM(.3)); v.SetNet(n); b.Add(v)
    pcbnew.SaveBoard(str(path), b)
    if stackup:
        s = open(path, encoding='utf-8').read(); i = s.index('(setup') + len('(setup')
        open(path, 'w', encoding='utf-8').write(s[:i] + '\n' + stackup + s[i:])
    return str(path)


def _heights(p):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ai_router'))
    import worker
    return [v['height_mm'] for v in worker.cmd_powergeom(p, 'N')['N']['vias']]


def test_a_via_counts_from_the_outside_of_the_outer_layers(tmp_path):
    p = _board(tmp_path / 'a.kicad_pcb', 2, [('F_Cu', 5, 10), ('B_Cu', 10, 20)])
    # KiCad's own default stackup: the whole board less the two masks
    assert _heights(p) == [pytest.approx(1.58, abs=1e-6)]


def test_an_inner_layer_counts_by_half_and_a_stub_not_at_all(tmp_path):
    p = _board(tmp_path / 'b.kicad_pcb', 4, [('F_Cu', 5, 10), ('In1_Cu', 10, 20), ('In2_Cu', 20, 30), ('In2_Cu', 30, 40)], STACK4)
    assert sorted(_heights(p)) == [0.0, pytest.approx(0.035 + 0.2 + 0.009, abs=1e-6), pytest.approx(0.009 + 1.0 + 0.009, abs=1e-6)]


def test_the_group_is_measured_with_it_and_a_worse_meander_is_refused(tmp_path, monkeypatch):
    from ai_router import pipeline as pl
    p = object.__new__(pl.Pipeline); p.board_path = 'x'; p.current = 'x'; p.log = lambda m: None; p._record = lambda k, v: None
    track = lambda L: {'layer': 'F.Cu', 'x1': 0, 'y1': 0, 'x2': L, 'y2': 0, 'w': .2}
    facts = {'A': {'tracks': [track(50)], 'vias': []}, 'B': {'tracks': [track(46.84)], 'vias': [{'height_mm': 1.58}] * 2}, 'C': {'tracks': [track(40)], 'vias': []}}
    p._worker = lambda cmd, *a: {n: facts[n] for n in a[-1].split(',')}
    p._eng_layer_delay_info = lambda: {}

    class M:
        differential = []
        length_groups = [{'name': 'g', 'nets': ['A', 'B', 'C'], 'target_mode': 'longest', 'tolerance_mm': 2.0}]
    monkeypatch.setattr(pl._markings, 'load_markings', lambda b: M)
    tried = []
    def gate_try(cmd, args, label, extra_ok=None):
        tried.append(args[1]); ok = extra_ok
        assert ok({'violations_total': 5}, {'violations_total': 5}) and not ok({'violations_total': 5}, {'violations_total': 6})
        return {'adopted': False}
    p._eng_gate_try = gate_try
    p.tool_length_match()
    m = p._eng_length_plan['groups'][0]['members']
    assert m['B']['length_mm'] == 50.0 and m['B']['within_tolerance'] and tried == ['C']
