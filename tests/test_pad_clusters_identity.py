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

"""Finisher pad clustering by pad identity (#267).

_pad_clusters / _comp_of / cmd_skeleton._components used to key
clusters by (round(x,2), round(y,2)) -- the #252 class, which was
fixed in cmd_summary but not in the finisher. Two UNCONNECTED
opposite-side SMD pads at identical XY (back-to-back, no via)
collapsed into one cluster, so _ncomp said 1 and finish_leg
reported already_connected on a net the gate counts as split.
Clustering is by pad identity (m_Uuid) now; genuinely connected
pads still count once. Also covers the cmd_long_attempt
candidate-pair dedup, the last name-keyed site of #267: pairs
are deduped by pad UUID, so duplicate pad names cannot collapse
the candidate set to the single closest pair.

Run: python3 tests/test_pad_clusters_identity.py"""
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


def _ncomp(path):
    b = pcbnew.LoadBoard(path); w.refill(b)
    conn = b.GetConnectivity(); conn.Build(b)
    return w._ncomp(b, conn, 'SIG')


def test_back_to_back_pads_are_two_components(tmp_path=None):
    d = str(tmp_path) if tmp_path else tempfile.mkdtemp()
    path = os.path.join(d, 'b2b.kicad_pcb')
    _board(path, 'back_to_back')
    assert _ncomp(path) == 2, 'coincident opposite-side pads collapsed into one component'
    res = w.cmd_finish_leg(path, os.path.join(d, 'out.kicad_pcb'), 'SIG')
    assert res.get('status') != 'already_connected', res


def test_genuinely_joined_pads_stay_one_component(tmp_path=None):
    d = str(tmp_path) if tmp_path else tempfile.mkdtemp()
    for mode in ('track_joined', 'via_joined'):
        path = os.path.join(d, mode + '.kicad_pcb')
        _board(path, mode)
        assert _ncomp(path) == 1, mode


def _board_long_dedup(path):
    # SIG: three pads ALL named U1.1 (three footprints referenced
    # U1), each its own component. The closest pair (20,20)-(26,20)
    # is walled off by a foreign through-hole barrier at x=23; the
    # (26,20)-(80,20) pair stays east of the wall and can route.
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()
    blk = pcbnew.NETINFO_ITEM(b, 'BLK'); b.Add(blk); bcode = blk.GetNetCode()
    for (x, y) in ((20, 20), (26, 20), (80, 20)):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference('U1'); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p)
    fp = pcbnew.FOOTPRINT(b); fp.SetReference('W1'); b.Add(fp)
    for y in range(4, 38, 3):
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_CIRCLE); p.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        p.SetSize(pcbnew.VECTOR2I(NM(3), NM(3))); p.SetDrillSize(pcbnew.VECTOR2I(NM(1), NM(1)))
        p.SetPosition(pcbnew.VECTOR2I(NM(23), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); ls.AddLayer(pcbnew.B_Cu); p.SetLayerSet(ls)
        p.SetNetCode(bcode); p.SetName('1'); fp.Add(p)
    pcbnew.SaveBoard(path, b)


def test_long_attempt_dedup_keys_pairs_by_pad_uuid(tmp_path=None):
    # #267 residual: cmd_long_attempt's dedup keyed `seen` by pad
    # NAME, so on this board every cross pair keys ('U1.1', 'U1.1')
    # and only the walled-off closest pair is ever tried ->
    # no_path. Keyed by pad UUID all three pairs are candidates
    # and the routable (26,20)-(80,20) pair lands the leg.
    d = str(tmp_path) if tmp_path else tempfile.mkdtemp()
    path = os.path.join(d, 'dedup.kicad_pcb')
    _board_long_dedup(path)
    res = w.cmd_long_attempt(path, os.path.join(d, 'out.kicad_pcb'), 'SIG')
    assert res.get('status') == 'routed', res
    assert res.get('stage') == 'long_finish', res


if __name__ == '__main__':
    test_back_to_back_pads_are_two_components()
    test_genuinely_joined_pads_stay_one_component()
    test_long_attempt_dedup_keys_pairs_by_pad_uuid()
    print('PASS test_pad_clusters_identity')
