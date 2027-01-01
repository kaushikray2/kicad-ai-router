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
"""Phase 4 item 3: an attempt that moves two nets really runs.

board.Remove(item) hands the item to Python. After some of those are freed
(on most boards the first) KiCad 10's binding breaks and later board calls
return bare SwigPyObjects. _finish_attempt and cmd_finish_probe freed the
first victim's tracks when they turned to the second, so attempts with two
or more victims died, and finish_leg reported them as rolled back.
RemoveNative does not hand the item over. The walls here are in short
pieces: a board with little on it has room for a few freed tracks.

Run: python3 tests/test_remove_native.py  (the board tests need pcbnew)"""
import json, os, re, subprocess, sys
import pytest
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ai_router', 'worker.py')


def test_no_step_hands_a_board_item_to_python():
    found = {}
    d = os.path.dirname(WORKER)
    for base, _dirs, files in os.walk(d):
        for f in files:
            if not f.endswith('.py'): continue
            with open(os.path.join(base, f), encoding='utf-8') as fh: src = fh.read()
            if 'pcbnew' not in src: continue
            hits = [i for i, l in enumerate(src.split('\n'), 1) if re.search(r'\b(b|board|brd)\.Remove\(', l.split('#')[0])]
            if hits: found[f] = hits
    assert not found, found


def NM(v): return int(round(v * 1e6))


def _pad(b, ref, num, x, y, code):
    fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
    p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
    p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
    p.SetNetCode(code); p.SetName(num); fp.Add(p)


def _track(b, x1, y1, x2, y2, code, layer=None):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
    t.SetWidth(NM(0.25)); t.SetLayer(layer if layer is not None else pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)


def _walled_board(path):
    # SIG has to cross two walls of different nets on both layers
    b = pcbnew.BOARD()
    codes = {}
    for name in ('SIG', 'WX', 'WY'):
        n = pcbnew.NETINFO_ITEM(b, name); b.Add(n); codes[name] = n.GetNetCode()
    _pad(b, 'U1', '1', 20, 20, codes['SIG']); _pad(b, 'U2', '1', 30, 20, codes['SIG'])
    _pad(b, 'U3', '1', 80, 20, codes['SIG']); _pad(b, 'U4', '1', 90, 20, codes['SIG'])
    _track(b, 20, 20, 30, 20, codes['SIG']); _track(b, 80, 20, 90, 20, codes['SIG'])
    for x, net in ((45, 'WX'), (55, 'WY')):
        for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
            for k in range(1200): _track(b, x, 8 + k * 0.02, x, 8.02 + k * 0.02, codes[net], layer)
    pcbnew.SaveBoard(path, b)


def _run(cmd, path, *extra):
    # a process of its own, as in production: a broken binding stays broken
    out = path + '.%s.json' % cmd
    p = subprocess.run([sys.executable, WORKER, cmd, '--board', path, '--net', 'SIG', '--victims', 'WX,WY', '--result', out] + list(extra), capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    assert os.path.exists(out), p.stderr[-800:]
    with open(out, encoding='utf-8') as fh: return json.load(fh)


def test_an_attempt_that_moves_two_nets_runs(tmp_path):
    global pcbnew
    pcbnew = pytest.importorskip('pcbnew')
    path = str(tmp_path / 'w.kicad_pcb'); _walled_board(path)
    done = str(tmp_path / 'out.kicad_pcb')
    res = _run('finish_attempt_once', path, '--out', done)
    assert res.get('ladder') == 'routed', res
    assert sorted(res['result']['displaced_nets']) == ['WX', 'WY'] and os.path.exists(done)


def test_the_probe_can_judge_two_nets(tmp_path):
    global pcbnew
    pcbnew = pytest.importorskip('pcbnew')
    path = str(tmp_path / 'w.kicad_pcb'); _walled_board(path)
    res = _run('finish_probe', path)
    assert res == {'bridgeable': True, 'victims': {'WX': 'ok', 'WY': 'ok'}}, res


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q']))
