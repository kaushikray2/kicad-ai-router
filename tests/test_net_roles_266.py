# SPDX-License-Identifier: GPL-3.0-or-later
"""#266: a ground or rail the user confirmed is protected in the repair
legs whatever it is called; without roles the old names still decide."""
import importlib.util, os, sys
import pytest
pytest.importorskip('pcbnew')
AI = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ai_router')
sys.path.insert(0, AI)
sp = importlib.util.spec_from_file_location('w266', os.path.join(AI, 'worker.py')); w = importlib.util.module_from_spec(sp); sp.loader.exec_module(w)


def test_names_decide_without_roles():
    assert w.ROLES == {} and w._is_ground('GND') and not w._is_ground('AGND') and w._is_power('+5V') and w._is_power('3V3') and not w._is_power('VCC')
    assert w._phi_of('VCC', {'VCC': .3}, {'VCC': 6}) == 160.0 and w._phi_of('3V3', {'3V3': .3}, {'3V3': 6}) == 1160.0


def test_confirmed_roles_protect(monkeypatch):
    monkeypatch.setattr(w, 'ROLES', {'ground': {'AGND'}, 'power': {'VCC'}})
    assert w._phi_of('VCC', {'VCC': .3}, {'VCC': 6}) == 1160.0 and w._is_ground('AGND') and w._is_ground('GND')


def test_a_named_ground_is_a_wall_and_not_a_victim(monkeypatch, tmp_path):
    import pcbnew
    b = pcbnew.BOARD(); p = str(tmp_path / 'b.kicad_pcb'); mm = pcbnew.FromMM; codes = {}
    for n in ('SIG', 'AGND'):
        ni = pcbnew.NETINFO_ITEM(b, n); b.Add(ni); codes[n] = ni.GetNetCode()
    def pad(ref, x, y, net):
        f = pcbnew.FOOTPRINT(b); f.SetReference(ref); q = pcbnew.PAD(f); q.SetSize(pcbnew.VECTOR2I(mm(1), mm(1))); q.SetAttribute(pcbnew.PAD_ATTRIB_SMD); q.SetLayerSet(q.SMDMask()); q.SetNumber('1')
        f.Add(q); f.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y))); q.SetNetCode(codes[net]); b.Add(f)
    pad('A', 5, 10, 'SIG'); pad('B', 15, 10, 'SIG')
    for lay in (pcbnew.F_Cu, pcbnew.B_Cu):          # a wall across both layers
        t = pcbnew.PCB_TRACK(b); t.SetStart(pcbnew.VECTOR2I(mm(10), mm(0))); t.SetEnd(pcbnew.VECTOR2I(mm(10), mm(20))); t.SetWidth(mm(.25)); t.SetLayer(lay); t.SetNetCode(codes['AGND']); b.Add(t)
    e = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECT); e.SetStart(pcbnew.VECTOR2I(0, 0)); e.SetEnd(pcbnew.VECTOR2I(mm(20), mm(20))); e.SetLayer(pcbnew.Edge_Cuts); b.Add(e)
    pcbnew.SaveBoard(p, b)
    victims = lambda: {v for a in w._plan_attempts(p, 'SIG')[2] for v in a}
    assert 'AGND' in victims()
    monkeypatch.setattr(w, 'ROLES', {'ground': {'AGND'}}); assert 'AGND' not in victims()
