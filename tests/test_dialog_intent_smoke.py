# SPDX-License-Identifier: GPL-3.0-or-later
"""xvfb smoke for the design-intent wizard: every page, every form, a
confirmed role, a limit made from it, the checks and the written copy.

    xvfb-run -a python3 tests/test_dialog_intent_smoke.py

Screenshots land in $ENG_SMOKE_OUT/intent-*.png."""
import json, os, shutil, sys, tempfile
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'), os.path.dirname(os.path.abspath(__file__))]
try: import wx
except ImportError:  # no desktop here; run as a script it needs wx
    import pytest
    wx = pytest.importorskip('wx')
from ai_router import board_index, dialog as dlgmod, intent as I, intent_dialog as D, intent_model as W
from test_dialog_eng_smoke import FIX, shoot

STARTS = {'impedance': {'net': 'QUIET_X', 'z0_ohm': 50.0}, 'differential': {'name': 'len', 'nets': ['LEN_A', 'LEN_B'], 'zdiff_ohm': 90.0}, 'power': {'net': 'VCC5'}, 'length_groups': {'name': 'g2', 'nets': ['HV_A', 'HV_B'], 'target_mode': 'longest', 'tolerance_mm': 1.0},
          'hv_domains': {'name': 'x', 'nets': ['LEN_A'], 'peak_v': 60.0}, 'quiet': {'net': 'LEN_B', 'profile': 'crystal', 'isolation_mm': 1.0},
          'spacing': {'name': 'c', 'kind': 'clock', 'nets': ['QUIET_X'], 'widths': 3}, 'xnets': {'name': 'x', 'nets': ['LEN_A', 'LEN_B'], 'through': ['U1']}, 'kelvin': {'name': 'k', 'force_net': 'VCC5', 'sense_nets': ['QUIET_X'], 'ref': 'U1', 'max_vias': 0},
          'hot_loops': {'name': 'l', 'switch_net': 'HV_A', 'nets': ['GND'], 'parts': ['U1', 'U2'], 'max_area_mm2': 10}, 'thermal_pads': {'ref': 'U2', 'min_vias': 4, 'protection': 'VII'}, 'testpoints': {'net': 'GND', 'count': 1, 'side': 'any'},
          'anchors': {'ref': 'U1'}, 'clusters': {'name': 'c', 'refs': ['U1', 'U2']}, 'rooms': {'name': 'r', 'refs': ['U1'], 'rect': [0, 0, 9, 9]}, 'separations': {'a': ['U1'], 'b': ['U2'], 'mm': 1},
          'decap_assign': {'cap': 'U1', 'ic': 'U2', 'max_mm': 5}, 'keepouts': {'name': 'k', 'rect': [0, 0, 1, 1], 'block': ['tracks']}}


def main():
    app = wx.App(False); d = tempfile.mkdtemp()
    for e in ('.kicad_pcb', '.kicad_pro', '.net', '.ai-router-markings.json'): shutil.copy(os.path.join(FIX, 'fixture' + e), d)
    path = os.path.join(d, 'fixture.kicad_pcb'); wiz = D.IntentWizard(None, path, index=board_index.load_index(path))
    wiz.pick_fab('oshpark'); assert 'not stated' in [wiz.fab_l.GetItemText(i, 2) for i in range(wiz.fab_l.GetItemCount())]; shoot(wiz, 'intent-1-fab.png')
    wiz.next_b.GetEventHandler().ProcessEvent(wx.CommandEvent(wx.EVT_BUTTON.typeId, wiz.next_b.GetId())); assert wiz.book.GetSelection() == 1
    was = wiz.st_l.GetItemText(0, 3); wiz.pick_stackup('oshpark-2'); assert wiz.st_l.GetItemText(0, 3) != was; shoot(wiz, 'intent-2-stackup.png')
    wiz.go(2); n = wiz.ro_p.GetItemCount(); assert n and wiz.ro_c.GetItemCount() == 0
    shoot(wiz, 'intent-3-roles.png'); wiz.ro_p.CheckItem(0); wiz.confirm_ticked(); assert wiz.ro_c.GetItemCount() == 1 and wiz.ro_p.GetItemCount() == n - 1
    wiz.go(3); assert wiz.li_l.GetItemCount() == 8; shoot(wiz, 'intent-4-limits.png')
    assert set(STARTS) == set(W.SECTIONS)
    for s, e in STARTS.items():
        k = len(wiz.model.entries(s)); f = D.EntryDialog(wiz, s, start=e)
        if s in ('spacing', 'impedance', 'keepouts', 'hot_loops'): shoot(f, 'intent-form-%s.png' % s)
        if s == 'impedance': assert '2.83' in f.form.preview.GetLabel(), f.form.preview.GetLabel()   # the preset picked above, not the board's own
        assert f.accept(), (s, f.note.GetLabel()); f.Destroy(); assert len(wiz.model.entries(s)) == k + 1, s
    # opening and accepting an entry must not change it
    for r in wiz.model.sheet():
        old = json.dumps(wiz.model.entries(r['section'])[r['index']], sort_keys=True); f = D.EntryDialog(wiz, r['section'], wiz.model.entries(r['section'])[r['index']], r['index'])
        assert f.accept(), (r, f.note.GetLabel()); f.Destroy(); new = wiz.model.entries(r['section'])[r['index']]
        if r['section'] not in W.V1: assert json.dumps(new, sort_keys=True) == old, r
    f = D.EntryDialog(wiz, 'thermal_pads', start=None); f.form.ctrl['min_vias'][0].SetValue('many'); assert not f.accept() and 'Fewest vias' in f.note.GetLabel(); f.Destroy()
    wiz.refresh(); shoot(wiz, 'intent-4-limits-full.png')
    wiz.go(4); rows = wiz.run_checks(); assert len(rows) >= 8 and wiz.ch_l.GetItemCount() == len(rows); shoot(wiz, 'intent-5-checks.png')
    wiz.go(5); r = wiz.write(); assert r and r['done'] and os.path.exists(r['board']) and wiz.saved and not wiz.model.dirty; shoot(wiz, 'intent-6-write.png')
    assert open(path, 'rb').read() == open(os.path.join(FIX, 'fixture.kicad_pcb'), 'rb').read()
    wiz.Destroy()
    dlg = dlgmod.RouterDialog(None, path); assert dlg.eng_intent_btn.IsEnabled() and '.ai-router-intent.json' in dlg.eng_file_label.GetLabel() and 'and 12 other limits' in dlg.eng_file_label.GetLabel(), dlg.eng_file_label.GetLabel()
    shoot(dlg, 'intent-main.png', scroll_to=dlg.eng_file_label); dlg.Destroy(); print('OK')


def test_window_smoke():
    import gui_smoke
    gui_smoke.run(__file__)


if __name__ == '__main__': main()
