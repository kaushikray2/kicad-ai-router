# SPDX-License-Identifier: GPL-3.0-or-later
"""xvfb smoke for the placement window: place, look, keep a part, place
the rest again, go back, save a new board.  A stand-in engine places.

    xvfb-run -a python3 tests/test_dialog_place_smoke.py

Screenshots land in $ENG_SMOKE_OUT/place-*.png."""
import os, sys, tempfile, time
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'), os.path.dirname(os.path.abspath(__file__))]
try: import wx
except ImportError:  # no desktop here; run as a script it needs wx
    import pytest
    wx = pytest.importorskip('wx')
from ai_router import dialog as dlgmod, place_dialog as D
from ai_router.place import gate
from test_dialog_eng_smoke import shoot
from place_samples import FULL, MCU, board, two


class Engine:
    """Moves C2 to a spot that depends on the seed; seed 13 fails."""
    def run(self, src, cons, out, seed=1, scratch=True, extra=()):
        t = open(src, encoding='utf-8').read()
        if 'C2' not in cons['fixed']:
            i = t.index('(property "Reference" "C2"'); a = t.rindex('(at ', 0, i); t = t[:a] + '(at %d 26) ' % (20 + seed % 100) + t[i:]
        open(out, 'w', encoding='utf-8').write(t); return {'legal': True, 'placement': [{'ref': 'C2', 'movable': True}]}


def wait(dlg):
    end = time.time() + 60
    while dlg.running and time.time() < end: wx.Yield(); time.sleep(.02)
    wx.Yield(); assert not dlg.running


def main():
    app = wx.App(False); d = tempfile.mkdtemp(); path = os.path.join(d, 'b.kicad_pcb')
    with open(path, 'w', encoding='utf-8') as f: f.write(FULL)
    open(os.path.join(d, 'b.kicad_pro'), 'w').write('{}')
    gate.drc = lambda board, out, cli=None, **k: {'violations': [{'type': 'courtyards_overlap', 'severity': 'error', 'description': 'x', 'items': [{'description': 'Footprint C2', 'pos': {'x': 21, 'y': 26}}, {'description': 'Footprint U1'}]}] if 'seed1' in board and 'probe' not in board and 'round1' in board else [], 'unconnected_items': []}
    gate.probe = lambda *a: {'vias': 1, 'length_mm': 2.0}
    dlg = D.PlaceDialog(None, path, {}, engine=Engine()); dlg.tries.SetValue(1); assert not dlg.save_b.IsEnabled() and dlg.go.GetLabel() == 'Place parts'; shoot(dlg, 'place-1-start.png')
    dlg.start(); assert not dlg.go.IsEnabled() and dlg.halt.IsEnabled(), 'the window stays usable while it places'; wait(dlg)
    assert dlg.list.GetItemText(0) == 'Fault' and 'overlap' in dlg.list.GetItemText(0, 1) and '1 placement fault' in dlg.head.GetLabel(), dlg.head.GetLabel()
    dlg.locate(0); shoot(dlg, 'place-2-result.png')
    dlg.keep_good(); assert 'C2' not in dlg.rev.keep and 'U1' not in dlg.rev.keep and 'C1' in dlg.rev.keep and dlg.go.GetLabel() == 'Place the rest again'
    dlg.start(); wait(dlg); assert len(dlg.rev.results) == 2 and 'no placement faults' in dlg.head.GetLabel(); shoot(dlg, 'place-3-again.png')
    dlg.back(); assert len(dlg.rev.results) == 1; dlg.keep_none(); k, ox, oy = dlg.pic._view(); x, y = 20, 20
    e = wx.MouseEvent(wx.wxEVT_LEFT_DOWN); e.SetPosition(wx.Point(int(x * k + ox), int(y * k + oy))); dlg.pic.GetEventHandler().ProcessEvent(e); assert dlg.rev.keep == {'U1'}, dlg.rev.keep
    opened = []; D.kicad_tools.open_board = opened.append; dlg.look(); assert os.path.isfile(opened[0]) and os.path.dirname(opened[0]) != d
    dlg.ask_save = lambda: False; assert dlg.save() is None and os.listdir(d).count('b-placed.kicad_pcb') == 0
    left = []; dlg.ask_leave = lambda: left.append(1) and False; dlg.Show(); dlg.close(); assert left and dlg.IsShown(), 'an unsaved result is not lost without a yes'
    dlg.ask_save = lambda: True; p = dlg.save(); assert os.path.basename(p) == 'b-placed.kicad_pcb' and open(path, encoding='utf-8').read() == FULL
    dlg.engine.run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('no room on the board')); dlg.start(); wait(dlg); assert 'no room on the board' in dlg.head.GetLabel() and dlg.go.IsEnabled()
    dlg.Destroy()
    # parts that are not ready: the window shows them, asks, and places only after a yes
    q = os.path.join(d, 'q.kicad_pcb'); open(q, 'w', encoding='utf-8').write(board(MCU, two('C2', '1u', 40, 50, '+3V3', 'GND', yard=False), two('R7', '1k', 60, 50, 'SIG', 'GND', yard=False).replace(' smd ', ' thru_hole ').replace('(size 0.6 0.6)', '(size 0.6 0.6) (drill 0.3)')))
    dlg = D.PlaceDialog(None, q, {}, engine=Engine()); dlg.tries.SetValue(1); asked = []; answer = [False]; sized = []; dlg.ask_sizes = lambda g: {}
    dlg.ask_parts = lambda bad: asked.append([r['kind'] for r in bad]) or answer[0]
    dlg.start(); wait(dlg); assert asked == [['no_size', 'no_courtyard']] and not dlg.rev.results and dlg.list.GetItemText(0) == 'Part' and 'R7' in dlg.list.GetItemText(0, 1), (asked, dlg.head.GetLabel()); shoot(dlg, 'place-4-parts.png')
    asked.clear(); dlg.ask_sizes = lambda g: None; dlg.start(); wait(dlg); assert not asked and not dlg.rev.results, 'stopped in the size window'
    dlg.ask_sizes = lambda g: sized.append(g) or {}; asked.append(0); answer[0] = True; dlg.start(); wait(dlg); assert len(dlg.rev.results) == 1 and dlg.rev.last['left_out'] == ['R7'] and dlg.rev.last['repaired'] == ['C2'], dlg.head.GetLabel(); shoot(dlg, 'place-5-without.png')
    dlg.start(); wait(dlg); assert len(asked) == 2 and len(dlg.rev.results) == 2, 'the answer holds for the next round'; dlg.Destroy()
    # the size window: one row for the footprint, checked while typing; with the size R7 is placed too
    w = D.SizeDialog(None, sized[0]); g, f, pic = w.rows[0]; assert g['refs'] == ['R7'] and w.ok.IsEnabled() and w.sizes() == {}
    f['w'].SetValue('abc'); assert not w.ok.IsEnabled() and w.wrong.GetLabel(); f['w'].SetValue('4,5'); assert not w.ok.IsEnabled(); f['h'].SetValue('3'); assert w.ok.IsEnabled() and w.sizes() == {'R7': [4.5, 3.0, g['centre'][0], g['centre'][1]]} and pic.body; shoot(w, 'place-6-size.png'); own = w.sizes(); w.Destroy()
    dlg = D.PlaceDialog(None, q, {}, engine=Engine()); dlg.tries.SetValue(1); dlg.ask_sizes = lambda g: own; dlg.ask_parts = lambda bad: [r['kind'] for r in bad] == ['no_courtyard']
    dlg.start(); wait(dlg); assert dlg.rev.last['left_out'] == [] and dlg.rev.last['repaired'] == ['C2', 'R7'], dlg.head.GetLabel(); dlg.Destroy()
    r = dlgmod.RouterDialog(None, path); assert r.eng_place_btn.IsEnabled() and 'experimental' in r.eng_place_btn.GetLabel()
    # off until the user turns it on; the yes is kept
    seen = []; r.cfg['placement'] = False; dlgmod.cfgmod.CONFIG_PATH = os.path.join(d, 'settings', 'config.json'); asked = []; r._ask_placement = lambda: asked.append(1) or len(asked) > 1
    class Stub:
        saved = None
        def __init__(self, *a): seen.append(a)
        def ShowModal(self): pass
        def Destroy(self): pass
    real, dlgmod.place_dialog.PlaceDialog = D.PlaceDialog, Stub; r._open_place_dialog(); assert not seen and not r.cfg['placement']; r._open_place_dialog(); r._open_place_dialog(); assert len(seen) == 2 and len(asked) == 2 and dlgmod.cfgmod.load()['placement'] is True; dlgmod.place_dialog.PlaceDialog = real
    shoot(r, 'place-main.png', scroll_to=r.eng_place_btn); r.Destroy(); print('OK')


def test_window_smoke():
    import gui_smoke
    gui_smoke.run(__file__)


if __name__ == '__main__': main()
