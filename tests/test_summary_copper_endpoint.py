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

"""cmd_summary must not die on a pad-less fragment that touches a
pour (#301).

_split_details resolves a split net's pad-less copper fragments
through _copper_endpoint, feeding it the connectivity engine's
GetConnectedItems output verbatim. That output includes the
fragment's ZONE (PCB_ZONE_T) whenever the fragment touches a
zone's fill -- and a zone has no GetStart/GetEnd. The old
_copper_endpoint called GetStart() on every non-via item, so the
summary worker died with AttributeError and the pipeline aborted
with "worker summary produced no result line" (the Phase 1 final
exam lost 6 of 49 held-out boards to exactly this, five of them
before routing started).

These boards are synthetic: a split SIG net (two unconnected
pads, so the split report runs) plus a pad-less fragment inside a
filled SIG pour. The fragment's endpoint must come from its
track/arc ends exactly as on a zone-free board (the control case),
and the summary must be complete.

Run: python3 tests/test_summary_copper_endpoint.py"""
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

    def pad(ref, x, y):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p); return p
    pad('U1', 10, 10)
    pad('U2', 80, 10)  # second cluster: SIG is a split net
    if mode.startswith('zone'):
        z = pcbnew.ZONE(b)
        z.SetLayer(pcbnew.F_Cu); z.SetNetCode(code)
        z.SetLocalClearance(NM(0.2))
        poly = z.Outline(); poly.NewOutline()
        for (x, y) in [(20, 20), (45, 20), (45, 45), (20, 45)]:
            poly.Append(pcbnew.VECTOR2I(NM(x), NM(y)))
        b.Add(z)
    if mode.endswith('track'):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(NM(25), NM(30))); t.SetEnd(pcbnew.VECTOR2I(NM(40), NM(30)))
        t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)
    elif mode.endswith('arc'):
        t = pcbnew.PCB_ARC(b)
        t.SetStart(pcbnew.VECTOR2I(NM(25), NM(30))); t.SetMid(pcbnew.VECTOR2I(NM(32.5), NM(34))); t.SetEnd(pcbnew.VECTOR2I(NM(40), NM(30)))
        t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)
    if mode.startswith('zone'):
        filler = pcbnew.ZONE_FILLER(b); filler.Fill(b.Zones())
    pcbnew.SaveBoard(path, b)


def _sig(path):
    res = w.cmd_summary(path, fast=True)
    return res, [n for n in res['nets'] if n['net'] == 'SIG'][0]


def _check_fragment_endpoint(mode):
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _board(path, mode)
    res, sig = _sig(path)
    assert sig['pads'] == 2 and sig['components'] == 2, sig
    assert sig['split_endpoints_total'] == 3, sig
    copper = [e for e in sig['split_endpoints'] if e['kind'] == 'copper']
    assert len(copper) == 1, sig['split_endpoints']
    # the fragment's lowest free end, exactly as a zone-free
    # fragment reports it -- the zone contributes no ends
    assert (copper[0]['x'], copper[0]['y'], copper[0]['layer']) == (25.0, 30.0, 'F.Cu'), copper
    assert res['tracks'] == 1 and res['vias'] == 0, res  # summary is complete, not partial


def test_zone_touching_track_fragment_summarises():
    _check_fragment_endpoint('zone_track')


def test_zone_touching_arc_fragment_summarises():
    _check_fragment_endpoint('zone_arc')


def test_plain_fragment_endpoint_unchanged():
    _check_fragment_endpoint('plain_track')


if __name__ == '__main__':
    test_zone_touching_track_fragment_summarises()
    test_zone_touching_arc_fragment_summarises()
    test_plain_fragment_endpoint_unchanged()
    print('summary copper endpoint OK')
