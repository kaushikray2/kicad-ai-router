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

"""cmd_summary component counting (#252).

Pads are clustered by KiCad connectivity: the count is how many
disconnected components a net's pads form. The cluster key used
to be the pad's (x, y) alone, so two UNCONNECTED opposite-side
SMD pads at identical XY -- back to back with no via -- collapsed
into one component and the split vanished from the summary (and
from the #247 split reports, which key off the same clusters).
Clustering is by pad identity now; genuinely connected pads
still count once, because the connectivity engine returns the
whole component for each of them.

Run: python3 tests/test_summary_components.py"""
import importlib.machinery, importlib.util, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
try:
    import pcbnew
except ImportError:
    import pytest
    pcbnew = pytest.importorskip('pcbnew')
ld = importlib.machinery.SourceFileLoader('w', os.path.join(os.path.dirname(__file__), '..', 'ai_router', 'worker.py'))
sp = importlib.util.spec_from_loader('w', ld); w = importlib.util.module_from_spec(sp); sp.loader.exec_module(w)


def NM(v): return int(round(v * 1e6))


def _board(path, mode):
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()

    def pad(ref, x, y, layer):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(layer); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p); return p
    if mode == 'back_to_back':
        pad('U1', 10, 10, pcbnew.F_Cu)
        pad('U2', 10, 10, pcbnew.B_Cu)
    elif mode == 'track_joined':
        pad('U1', 10, 10, pcbnew.F_Cu)
        pad('U2', 30, 10, pcbnew.F_Cu)
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(NM(10), NM(10))); t.SetEnd(pcbnew.VECTOR2I(NM(30), NM(10)))
        t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)
    elif mode == 'via_joined':
        pad('U1', 10, 10, pcbnew.F_Cu)
        pad('U2', 10, 10, pcbnew.B_Cu)
        v = pcbnew.PCB_VIA(b)
        v.SetPosition(pcbnew.VECTOR2I(NM(10), NM(10))); v.SetDrill(NM(0.3))
        v.SetWidth(pcbnew.F_Cu, NM(0.6)); v.SetWidth(pcbnew.B_Cu, NM(0.6))
        v.SetNetCode(code); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); b.Add(v)
    pcbnew.SaveBoard(path, b)


def _sig(path):
    res = w.cmd_summary(path, fast=True)
    return [n for n in res['nets'] if n['net'] == 'SIG'][0]


def test_opposite_side_pads_same_xy_are_two_components():
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _board(path, 'back_to_back')
    sig = _sig(path)
    assert sig['pads'] == 2, sig
    assert sig['components'] == 2, sig
    texts = [e['text'] for e in sig['split_endpoints']]
    assert 'U1.1' in texts and 'U2.1' in texts, texts


def test_track_connected_pads_are_one_component():
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _board(path, 'track_joined')
    assert _sig(path)['components'] == 1


def test_via_connected_opposite_pads_are_one_component():
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _board(path, 'via_joined')
    assert _sig(path)['components'] == 1


if __name__ == '__main__':
    test_opposite_side_pads_same_xy_are_two_components()
    test_track_connected_pads_are_one_component()
    test_via_connected_opposite_pads_are_one_component()
    print('summary components OK')
