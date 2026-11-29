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

"""Section B (#246): pour-reachability diagnostics.

Extends #116's starved_thermal count: every pad inside a pour
zone's outline is checked against the filled island it lands in;
a pad whose island holds < 2 pads of its net (or that no island
reaches) is reported in the summary's `pour_stranded` list with
REF.PAD, the effective thermal_gap_mm and zone_clearance_mm.
Report-only -- no verdict, key or routing decision reads it.

Run: python3 tests/test_pour_reachability.py"""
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


def _board(path, two_zones=True):
    b = pcbnew.BOARD()
    gnd = pcbnew.NETINFO_ITEM(b, 'GND'); b.Add(gnd); gc = gnd.GetNetCode()
    fp = pcbnew.FOOTPRINT(b); fp.SetReference('U1'); b.Add(fp)

    def pad(name, x, y):
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(gc); p.SetName(name); fp.Add(p)
    pad('1', 20, 20); pad('2', 26, 20); pad('3', 70, 20); pad('4', 120, 20)

    def zone(x0, y0, x1, y1):
        z = pcbnew.ZONE(b); z.SetLayer(pcbnew.F_Cu); z.SetNetCode(gc)
        z.SetMinThickness(NM(0.25))
        o = z.Outline(); o.NewOutline(); ch = o.Outline(0)
        for (x, y) in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]:
            ch.Append(pcbnew.VECTOR2I(NM(x), NM(y)))
        ch.SetClosed(True); b.Add(z); return z
    if two_zones:
        zone(10, 10, 35, 30)
        zb = zone(60, 10, 80, 30)
        zb.SetLocalClearance(NM(0.8)); zb.SetThermalReliefGap(NM(0.7))
    else:
        zone(10, 10, 85, 30)
    pcbnew.SaveBoard(path, b)


def test_pad_alone_on_island_is_reported_with_values():
    td = tempfile.mkdtemp()
    path = os.path.join(td, 'two-zones.kicad_pcb')
    _board(path, two_zones=True)
    res = w.cmd_summary(path, fast=True)
    stranded = res['pour_stranded']
    assert res['pour_stranded_total'] == 1, res.get('pour_stranded_total')
    assert len(stranded) == 1, stranded
    e = stranded[0]
    assert e['ref'] == 'U1' and e['pad'] == '3' and e['net'] == 'GND', e
    assert e['island_pads'] == 1, e
    assert e['thermal_gap_mm'] == 0.7, e
    assert e['zone_clearance_mm'] == 0.8, e


def test_shared_island_reports_nothing():
    td = tempfile.mkdtemp()
    path = os.path.join(td, 'one-zone.kicad_pcb')
    _board(path, two_zones=False)
    res = w.cmd_summary(path, fast=True)
    assert res['pour_stranded'] == [], res['pour_stranded']
    assert res['pour_stranded_total'] == 0, res.get('pour_stranded_total')


def _full_board(path):
    b = pcbnew.BOARD()
    gnd = pcbnew.NETINFO_ITEM(b, 'GND'); b.Add(gnd); gc = gnd.GetNetCode()

    def pad(ref, x, y):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(gc); p.SetName('1'); fp.Add(p)
    pad('U1', 15, 20); pad('U2', 25, 20)
    z = pcbnew.ZONE(b); z.SetLayer(pcbnew.F_Cu); z.SetNetCode(gc)
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetMinThickness(NM(0.25))
    o = z.Outline(); o.NewOutline(); ch = o.Outline(0)
    for (x, y) in [(0, 0), (40, 0), (40, 40), (0, 40)]:
        ch.Append(pcbnew.VECTOR2I(NM(x), NM(y)))
    ch.SetClosed(True); b.Add(z)
    pcbnew.SaveBoard(path, b)


def test_solid_connected_pads_are_not_stranded():
    # #249: a ZONE_CONNECTION_FULL pad sits in the island's
    # interior -- no relief slit brings the island outline within
    # reach of the pad centre, so distance-only membership
    # reported it stranded with island_pads=0 although the fill
    # contains it outright (Contains(pt) is True for both pads).
    td = tempfile.mkdtemp()
    path = os.path.join(td, 'full.kicad_pcb')
    _full_board(path)
    res = w.cmd_summary(path, fast=True)
    assert res['pour_stranded'] == [], res['pour_stranded']
    assert res['pour_stranded_total'] == 0, res.get('pour_stranded_total')


def test_zoneless_board_reports_empty():
    fixture = os.path.join(os.path.dirname(__file__), '..', 'docker', 'selftest', 'hbridge-driver.kicad_pcb')
    res = w.cmd_summary(fixture, fast=True)
    assert res['pour_stranded'] == [], res.get('pour_stranded')


if __name__ == '__main__':
    test_pad_alone_on_island_is_reported_with_values()
    test_shared_island_reports_nothing()
    test_solid_connected_pads_are_not_stranded()
    test_zoneless_board_reports_empty()
    print('pour reachability OK')
