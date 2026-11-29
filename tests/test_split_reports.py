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

"""Section B (#247): pin-named & copper-anchored split reports.

For every split net the summary resolves the open ratsnest
endpoints (capped): a pad endpoint as REF.PAD (PIN_NAME), a
pad-less copper fragment as "copper of REF.PAD at (x, y)"
(nearest pad of the net), and flags same-XY cross-layer endpoint
overlaps with no via -- the plan-view near-miss that looks
connected but is not. The gate record carries the reports as
`split_reports`, which is what the LLM gate tool returns.
Report-only.

Run: python3 tests/test_split_reports.py"""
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


def _mk_board(path, with_via=False):
    b = pcbnew.BOARD()
    codes = {}
    for name in ('SIG', 'SIG2', 'SIG3'):
        ni = pcbnew.NETINFO_ITEM(b, name); b.Add(ni); codes[name] = ni.GetNetCode()

    def pad(ref, net, x, y, pinfunc=''):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(codes[net]); p.SetName('1')
        if pinfunc: p.SetPinFunction(pinfunc)
        fp.Add(p); return p

    def track(net, x1, y1, x2, y2, layer):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
        t.SetWidth(NM(0.25)); t.SetLayer(layer); t.SetNetCode(codes[net]); b.Add(t); return t
    # SIG: two unconnected pads, one with a pin function
    pad('U1', 'SIG', 20, 20)
    pad('U2', 'SIG', 60, 20, pinfunc='CLK')
    # SIG2: two pads + a dangling copper fragment between them
    pad('U3', 'SIG2', 20, 60)
    pad('U4', 'SIG2', 90, 60)
    track('SIG2', 50, 60, 56, 60, pcbnew.F_Cu)
    # SIG3: F.Cu pad with a B.Cu track starting at the same XY
    pad('U5', 'SIG3', 30, 90)
    pad('U6', 'SIG3', 80, 90)
    track('SIG3', 30, 90, 44, 90, pcbnew.B_Cu)
    if with_via:
        v = pcbnew.PCB_VIA(b)
        v.SetPosition(pcbnew.VECTOR2I(NM(30), NM(90))); v.SetDrill(NM(0.3)); v.SetWidth(pcbnew.F_Cu, NM(0.6))  # #253: per-layer form -- the no-arg via SetWidth hits the same assert family
        v.SetNetCode(codes['SIG3']); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); b.Add(v)
    pcbnew.SaveBoard(path, b)


def _net(res, name):
    return [n for n in res['nets'] if n['net'] == name][0]


def test_pad_endpoints_are_pin_named():
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _mk_board(path)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    assert sig['components'] == 2, sig
    texts = [e['text'] for e in sig['split_endpoints']]
    assert 'U1.1' in texts, texts
    assert 'U2.1 (CLK)' in texts, texts


def test_copper_fragment_endpoint_is_anchored():
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _mk_board(path)
    res = w.cmd_summary(path, fast=True)
    sig2 = _net(res, 'SIG2')
    assert sig2['components'] == 2, sig2
    copper = [e for e in sig2['split_endpoints'] if e['kind'] == 'copper']
    assert len(copper) == 1, sig2['split_endpoints']
    assert copper[0]['text'] == 'copper of U3.1 at (50.00, 60.00)', copper[0]


def test_cross_layer_same_xy_overlap_flagged():
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _mk_board(path)
    res = w.cmd_summary(path, fast=True)
    sig3 = _net(res, 'SIG3')
    assert sig3['components'] == 2, sig3
    ovs = sig3['split_overlaps']
    assert len(ovs) == 1, ovs
    assert ovs[0]['x'] == 30.0 and ovs[0]['y'] == 90.0, ovs
    assert ovs[0]['layers'] == ['B.Cu', 'F.Cu'], ovs


def test_pad_connected_dangling_ends_flag_overlap():
    # #250: two pad-connected traces terminating at the same XY
    # on different layers with no via. The pad-connected groups
    # used to be skipped entirely, so neither dangling end ever
    # became an endpoint and the near-miss was never flagged.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()

    def pad(ref, x, y, layer):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(layer); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p)

    def track(x1, y1, x2, y2, layer):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
        t.SetWidth(NM(0.25)); t.SetLayer(layer); t.SetNetCode(code); b.Add(t)
    pad('U1', 10, 10, pcbnew.F_Cu)
    pad('U2', 30, 10, pcbnew.B_Cu)
    track(10, 10, 20, 10, pcbnew.F_Cu)
    track(30, 10, 20, 10, pcbnew.B_Cu)
    pcbnew.SaveBoard(path, b)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    assert sig['components'] == 2, sig
    copper = [e for e in sig['split_endpoints'] if e['kind'] == 'copper']
    assert {(e['x'], e['y'], e['layer']) for e in copper} == {(20.0, 10.0, 'F.Cu'), (20.0, 10.0, 'B.Cu')}, copper
    ovs = sig['split_overlaps']
    assert len(ovs) == 1, ovs
    assert ovs[0]['x'] == 20.0 and ovs[0]['y'] == 10.0, ovs
    assert ovs[0]['layers'] == ['B.Cu', 'F.Cu'], ovs


def test_cross_layer_fragments_sharing_start_are_not_merged():
    # #251: two pad-less fragments starting at the same XY on
    # different layers used to collide on the (type, x, y) item
    # key, merge into one fragment, and erase the overlap at
    # their shared start point.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'FRAG'); b.Add(ni); code = ni.GetNetCode()

    def pad(ref, x, y):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p)

    def track(x1, y1, x2, y2, layer):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
        t.SetWidth(NM(0.25)); t.SetLayer(layer); t.SetNetCode(code); b.Add(t)
    pad('U1', 50, 50); pad('U2', 70, 50)
    track(10, 10, 10, 15, pcbnew.F_Cu)
    track(10, 10, 15, 10, pcbnew.B_Cu)
    pcbnew.SaveBoard(path, b)
    res = w.cmd_summary(path, fast=True)
    frag = _net(res, 'FRAG')
    assert frag['components'] == 2, frag
    ovs = frag['split_overlaps']
    assert len(ovs) == 1, ovs
    assert ovs[0]['x'] == 10.0 and ovs[0]['y'] == 10.0, ovs
    assert ovs[0]['layers'] == ['B.Cu', 'F.Cu'], ovs


def test_overlap_beyond_endpoint_cap_still_flagged():
    # #254(a): the endpoint cap trims the reported list only.
    # An overlapping pair sorted past the cap (here positions
    # 12-13 of 13) must still be flagged.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()

    def pad(ref, x, y):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p)
    for k in range(10):
        pad('F%d' % k, 10 + 3 * k, 10)
    pad('U1', 100, 10)
    pad('U2', 150, 10)
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(100), NM(10))); t.SetEnd(pcbnew.VECTOR2I(NM(108), NM(10)))
    t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.B_Cu); t.SetNetCode(code); b.Add(t)
    pcbnew.SaveBoard(path, b)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    assert sig['split_endpoints_total'] == 13, sig.get('split_endpoints_total')
    assert len(sig['split_endpoints']) == 10, len(sig['split_endpoints'])
    ovs = sig['split_overlaps']
    assert len(ovs) == 1, ovs
    assert ovs[0]['x'] == 100.0 and ovs[0]['y'] == 10.0, ovs
    assert ovs[0]['layers'] == ['B.Cu', 'F.Cu'], ovs


def test_via_at_overlap_removes_flag():
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _mk_board(path, with_via=True)
    res = w.cmd_summary(path, fast=True)
    sig3 = _net(res, 'SIG3')
    assert sig3.get('split_overlaps') in (None, []), sig3



def _offcentre_board(path, stub_end_x):
    # #258: U1.1 is a 4x2 mm pad centred at (10, 10) -- it spans
    # x 8..12, y 9..11. A stub runs from its centre out to
    # stub_end_x; U2.1 sits unconnected so the net stays split.
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()

    def pad(ref, x, y, sx, sy):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(sx), NM(sy)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p)
    pad('U1', 10, 10, 4, 2)
    pad('U2', 60, 10, 2, 2)
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(10), NM(10))); t.SetEnd(pcbnew.VECTOR2I(NM(stub_end_x), NM(10)))
    t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)
    pcbnew.SaveBoard(path, b)


def _edge_board(path, pad_cx, stub_end_x):
    # #261: U1.1 is a 4x2 mm pad centred at (pad_cx, 10) -- its
    # right edge sits at pad_cx + 2, deliberately NOT on a 2dp
    # rounding boundary. A stub runs from the pad centre out to
    # stub_end_x; U2.1 sits unconnected so the net stays split.
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()

    def pad(ref, x, y, sx, sy):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(sx), NM(sy)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p)
    pad('U1', pad_cx, 10, 4, 2)
    pad('U2', 60, 10, 2, 2)
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(pad_cx), NM(10))); t.SetEnd(pcbnew.VECTOR2I(NM(stub_end_x), NM(10)))
    t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)
    pcbnew.SaveBoard(path, b)


def test_track_ending_inside_pad_is_not_dangling():
    # #258: the stub ends at (11.5, 10) -- off-centre but INSIDE
    # U1's pad. _dangling_ends excused only exact pad-centre
    # landings, so the pad entry was reported as dangling copper.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _offcentre_board(path, 11.5)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    assert sig['components'] == 2, sig
    copper = [e for e in sig['split_endpoints'] if e['kind'] == 'copper']
    assert copper == [], sig['split_endpoints']


def test_track_ending_outside_pad_is_still_dangling():
    # #258 control: the same stub ending at (16, 10), clear of
    # the pad, is a genuine dangling end and must still be
    # reported -- the geometry exclusion must not over-reach.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _offcentre_board(path, 16.0)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    copper = [e for e in sig['split_endpoints'] if e['kind'] == 'copper']
    assert len(copper) == 1, sig['split_endpoints']
    assert copper[0]['text'] == 'copper of U1.1 at (16.00, 10.00)', copper[0]


def test_track_ending_just_outside_pad_edge_is_dangling():
    # #261: pad edge at x=12.002; the stub truly ends at
    # (12.004, 10) -- 0.002 mm OUTSIDE the pad. The rounded end
    # key (12.00, 10.00) falls INSIDE the pad, so HitTesting the
    # key excused a genuine dangling stub tip.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _edge_board(path, 10.002, 12.004)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    assert sig['components'] == 2, sig
    copper = [e for e in sig['split_endpoints'] if e['kind'] == 'copper']
    assert len(copper) == 1, sig['split_endpoints']
    assert (copper[0]['x'], copper[0]['y']) == (12.0, 10.0), copper[0]


def test_track_ending_just_inside_pad_edge_is_not_dangling():
    # #261 mirror: pad edge at x=11.998; the stub truly ends at
    # (11.996, 10) -- 0.002 mm INSIDE the pad. The rounded end
    # key (12.00, 10.00) falls OUTSIDE the pad, so the landing
    # was falsely reported as dangling copper (the #258 class,
    # surviving in the rounding band).
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _edge_board(path, 9.998, 11.996)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    assert sig['components'] == 2, sig
    copper = [e for e in sig['split_endpoints'] if e['kind'] == 'copper']
    assert copper == [], sig['split_endpoints']


def _via_landing_board(path, end_x):
    # #268(a): a via (r = 0.3) sits at (20, 10); a track runs
    # from U1's pad to end_x on F.Cu. U2 sits unconnected so
    # the net stays split.
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()

    def pad(ref, x, y):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p)
    pad('U1', 10, 10)
    pad('U2', 60, 10)
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(pcbnew.VECTOR2I(NM(20), NM(10))); v.SetDrill(NM(0.3))
    v.SetWidth(pcbnew.F_Cu, NM(0.6)); v.SetWidth(pcbnew.B_Cu, NM(0.6))
    v.SetNetCode(code); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); b.Add(v)
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(10), NM(10))); t.SetEnd(pcbnew.VECTOR2I(NM(end_x), NM(10)))
    t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)
    pcbnew.SaveBoard(path, b)


def test_track_ending_on_via_annulus_is_not_dangling():
    # #268(a): the track ends at (20.2, 10) -- 0.2 mm off the
    # via's centre, inside its 0.3 mm radius: ON the via,
    # joined. The old excuse needed an exact hit on the via's
    # rounded centre and reported the landing as dangling.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _via_landing_board(path, 20.2)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    assert sig['components'] == 2, sig
    copper = [e for e in sig['split_endpoints'] if e['kind'] == 'copper']
    assert copper == [], sig['split_endpoints']


def test_track_ending_clear_of_via_is_still_dangling():
    # #268(a) control: the same track ending at (20.45, 10),
    # 0.45 mm from the via centre -- clear of the 0.3 mm
    # radius -- is a genuine dangling end, still reported.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _via_landing_board(path, 20.45)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    copper = [e for e in sig['split_endpoints'] if e['kind'] == 'copper']
    assert len(copper) == 1, sig['split_endpoints']
    assert (copper[0]['x'], copper[0]['y']) == (20.45, 10.0), copper[0]


def _arc_tjoint_board(path):
    # #268(b): an arc runs (10,10) -> mid (30,20) -> (50,10);
    # a straight track T-joins it at its mid point (30,20)
    # and runs up to (30,30). U2 sits unconnected.
    b = pcbnew.BOARD()
    ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()

    def pad(ref, x, y):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p)
    pad('U1', 10, 10)
    pad('U2', 80, 10)
    a = pcbnew.PCB_ARC(b)
    a.SetStart(pcbnew.VECTOR2I(NM(10), NM(10))); a.SetMid(pcbnew.VECTOR2I(NM(30), NM(20))); a.SetEnd(pcbnew.VECTOR2I(NM(50), NM(10)))
    a.SetWidth(NM(0.25)); a.SetLayer(pcbnew.F_Cu); a.SetNetCode(code); b.Add(a)
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(30), NM(20))); t.SetEnd(pcbnew.VECTOR2I(NM(30), NM(30)))
    t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)
    pcbnew.SaveBoard(path, b)


def test_t_joint_onto_mid_arc_is_not_dangling():
    # #268(b): the T-joint at (30, 20) lies ON the arc but
    # 10 mm from its chord; the chord test reported it as
    # dangling. The arc's far end (50, 10) and the T track's
    # top end (30, 30) are genuine dangling ends and stay.
    td = tempfile.mkdtemp(); path = os.path.join(td, 's.kicad_pcb')
    _arc_tjoint_board(path)
    res = w.cmd_summary(path, fast=True)
    sig = _net(res, 'SIG')
    assert sig['components'] == 2, sig
    copper = sorted((e['x'], e['y']) for e in sig['split_endpoints'] if e['kind'] == 'copper')
    assert copper == [(30.0, 30.0), (50.0, 10.0)], sig['split_endpoints']


if __name__ == '__main__':
    test_pad_endpoints_are_pin_named()
    test_copper_fragment_endpoint_is_anchored()
    test_cross_layer_same_xy_overlap_flagged()
    test_pad_connected_dangling_ends_flag_overlap()
    test_cross_layer_fragments_sharing_start_are_not_merged()
    test_overlap_beyond_endpoint_cap_still_flagged()
    test_via_at_overlap_removes_flag()
    test_track_ending_inside_pad_is_not_dangling()
    test_track_ending_outside_pad_is_still_dangling()
    test_track_ending_just_outside_pad_edge_is_dangling()
    test_track_ending_just_inside_pad_edge_is_not_dangling()
    test_track_ending_on_via_annulus_is_not_dangling()
    test_track_ending_clear_of_via_is_still_dangling()
    test_t_joint_onto_mid_arc_is_not_dangling()
    print('split reports OK')
