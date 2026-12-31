# SPDX-License-Identifier: GPL-3.0-or-later
"""nudge.py on real boards; needs KiCad's Python (the backend image has it)."""
import math, os, sys

import pytest

pcbnew = pytest.importorskip('pcbnew')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ai_router'))
import nudge

HEAD = '(kicad_pcb (version 20241229) (generator "t") (general (thickness 1.6)) (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user) (31 "F.CrtYd" user)) (net 0 "") (net 1 "A") (net 2 "G") (net 3 "B")\n(gr_rect (start 0 0) (end 40 30) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts"))\n'


def part(ref, x, y, n1, n2, rot=0):
    return ('(footprint "L:R" (layer "F.Cu") (at %g %g %g) (property "Reference" "%s" (at 0 0) (layer "F.SilkS")) (fp_rect (start -1 -0.6) (end 1 0.6) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))'
            '(pad "1" smd rect (at -0.6 0 %g) (size 0.6 0.6) (layers "F.Cu") (net %s)) (pad "2" smd rect (at 0.6 0 %g) (size 0.6 0.6) (layers "F.Cu") (net %s)))\n') % (x, y, rot, ref, rot, n1, rot, n2)


def seg(x1, y1, x2, y2, net, layer='F.Cu', extra=''): return '(segment (start %g %g) (end %g %g) (width 0.2) %s(layer "%s") (net %d))\n' % (x1, y1, x2, y2, extra, layer, net)


def write(tmp_path, *parts): p = str(tmp_path / 'b.kicad_pcb'); open(p, 'w').write(HEAD + ''.join(parts) + ')\n'); return p


KEEP = '(zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (uuid "11111111-1111-1111-1111-111111111111") (hatch edge 0.5) (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed)) (polygon (pts (xy 0 0) (xy 40 0) (xy 40 10) (xy 0 10))))\n'


def test_a_pin_walled_in_by_an_area_is_turned_out_of_it(tmp_path):
    # C1's ground pin lies in the area without tracks; turned round, its other pin would
    p = write(tmp_path, KEEP, part('C1', 20, 10.2, '1 "A"', '2 "G"', 90), part('R1', 26, 16, '1 "A"', '2 "G"'), seg(20, 10.8, 25.4, 16, 1))
    r = nudge.plan(p, {'C1', 'R1'}); assert [(o['net'], o['pads']) for o in r['opens']] == [('G', ['C1.2'])] or [o['net'] for o in r['opens']] == ['G']
    m = r['moves'][0]; assert m['ref'] == 'C1'
    out = str(tmp_path / 'o.kicad_pcb'); q = nudge.move(p, out, m['ref'], m['dx'], m['dy'], m['rot']); assert q['status'] == 'moved' and q['nets'] == ['A', 'G'] and q['removed'] == 1
    b = pcbnew.LoadBoard(out); c = next(f for f in b.GetFootprints() if f.GetReference() == 'C1'); assert not nudge._shut_in(c.Pads(), nudge._shut(b)) and not list(b.GetTracks())
    assert all(o['ref'] == 'C1' for o in nudge.plan(p, {'C1'})['moves']) and not nudge.plan(p, set())['moves']             # only what may move


def test_a_locked_part_or_track_stays(tmp_path):
    p = write(tmp_path, part('C1', 20, 15, '1 "A"', '2 "G"'), part('R1', 26, 15, '1 "A"', '2 "G"'), seg(21.5, 14, 21.5, 18, 3, extra='(locked yes) '))
    out = str(tmp_path / 'o.kicad_pcb'); assert nudge.move(p, out, 'C1', 0.9, 0, 0)['status'] == 'locked' and not os.path.exists(out) and nudge.move(p, out, 'X9', 0, 0, 0)['status'] == 'error'
    assert all(abs(m['dx']) < .9 or m['ref'] != 'C1' or m['dx'] < 0 or m['dy'] for m in nudge.plan(p, {'C1'})['moves'])


def test_loose_ends_go_and_what_carries_a_connection_stays(tmp_path):
    # a live track from C1 to R1; the old route crosses it and ends nowhere on both sides
    live = seg(20.6, 15, 25.4, 15, 1); p = write(tmp_path, part('C1', 20, 15, '2 "G"', '1 "A"'), part('R1', 26, 15, '1 "A"', '2 "G"'), live, seg(22, 15, 23, 17, 1), seg(23, 17, 23, 20, 1), seg(30, 20, 31, 20, 3))
    out = str(tmp_path / 'o.kicad_pcb'); r = nudge.trim(p, out, ['A']); b = pcbnew.LoadBoard(out); left = [(t.GetNetname(), round(t.GetLength() / 1e6, 1)) for t in b.GetTracks()]
    assert r['trimmed'] == 2 and sorted(left) == [('A', 4.8), ('B', 1.0)] and [o[0] for o in nudge.open_ends(b)] == ['G']                          # another net's end is not ours to take
    assert nudge.trim(out, str(tmp_path / 'n.kicad_pcb'), ['A'])['trimmed'] == 0 and not os.path.exists(str(tmp_path / 'n.kicad_pcb'))
    # C1 to R1 only over a crossing: the tail goes, the crossing stays
    p = write(tmp_path, part('C1', 20, 15, '2 "G"', '1 "A"'), part('R1', 26, 15, '1 "A"', '2 "G"'), seg(20.6, 15, 24.6, 19, 1), seg(25.4, 15, 21.4, 19, 1))
    nudge.trim(p, out, ['A']); b = pcbnew.LoadBoard(out); assert [o[0] for o in nudge.open_ends(b)] == ['G'] and all(abs(t.GetLength() / 1e6 - 2.4 * math.sqrt(2)) < .01 for t in b.GetTracks())


def test_loose_ends_of_every_net_go_when_no_net_is_named_and_locked_ones_stay(tmp_path):
    p = write(tmp_path, part('C1', 20, 15, '2 "G"', '1 "A"'), part('R1', 26, 15, '1 "A"', '2 "G"'), seg(20.6, 15, 25.4, 15, 1), seg(22, 15, 22, 18, 1), seg(30, 20, 31, 20, 3), seg(30, 25, 31, 25, 3, extra='(locked yes) '))
    out = str(tmp_path / 'o.kicad_pcb'); assert nudge.trim(p, out)['trimmed'] == 2 and sorted((t.GetNetname(), t.IsLocked()) for t in pcbnew.LoadBoard(out).GetTracks()) == [('A', False), ('B', True)]


def test_the_pads_of_a_piece_come_in_the_boards_order(tmp_path):
    # C1.2 to C6.2 are one piece of G, R1.1 the other: the same board always gives the same plan
    xs = [4 + 4 * i for i in range(6)]; p = write(tmp_path, *[part('C%d' % i, x, 15, '1 "A"', '2 "G"') for i, x in enumerate(xs)], *[seg(x + .6, 15, x + .6, 18, 2) for x in xs], seg(xs[0] + .6, 18, xs[-1] + .6, 18, 2), part('R1', 36, 25, '2 "G"', '3 "B"'))
    b = pcbnew.LoadBoard(p); order = [q.m_Uuid.AsString() for q in b.GetPads()]; ends = [e for e in nudge.open_ends(b) if e[0] == 'G']; assert len(ends) == 1 and len(ends[0][2]) == 6
    got = [order.index(q.m_Uuid.AsString()) for q in ends[0][2]]; assert got == sorted(got)


def _boxed(extra=''):
    # U1.1 has a wall on three sides; C1 and C2 stand one behind the other in the open one
    wall = '(zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (hatch edge 0.5) (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed)) (polygon (pts %s)))\n'
    pts = lambda *q: ' '.join('(xy %g %g)' % p for p in q)
    u = '(footprint "L:U" (layer "F.Cu") (at 20 15) (property "Reference" "U1" (at 0 0) (layer "F.SilkS")) (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu") (net 1 "A")))\n'
    far = '(footprint "L:U" (layer "F.Cu") (at 35 25) (property "Reference" "U2" (at 0 0) (layer "F.SilkS")) (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu") (net 1 "A")))\n'
    return [wall % pts((16, 11), (30, 11), (30, 14.4), (16, 14.4)), wall % pts((16, 15.6), (30, 15.6), (30, 19), (16, 19)), wall % pts((16, 14.4), (19.4, 14.4), (19.4, 15.6), (16, 15.6)), u, far, extra]


def test_two_parts_move_together_only_where_one_is_not_enough(tmp_path):
    two = _boxed(part('C1', 21.6, 15, '2 "G"', '3 "B"') + part('C2', 23.7, 15, '2 "G"', '3 "B"')); p = write(tmp_path, *two)
    ms = nudge.plan(p, {'C1', 'C2'})['moves']; pair = [m for m in ms if m.get('also')]; assert pair
    m = pair[0]; assert {m['ref'], m['also'][0]['ref']} == {'C1', 'C2'} and m['net'] == 'A'
    out = str(tmp_path / 'o.kicad_pcb'); assert nudge.move(p, out, m['ref'], m['dx'], m['dy'], m['rot'], m['also'])['status'] == 'moved'
    was, now = [{f.GetReference(): f.GetPosition() for f in pcbnew.LoadBoard(x).GetFootprints()} for x in (p, out)]; assert {r for r in was if was[r] != now[r]} == {'C1', 'C2'}
    b = pcbnew.LoadBoard(out); [f.BuildCourtyardCaches() for f in b.GetFootprints()]; assert not any(nudge._pads_hit(b, f, list(f.Pads()), None, .2) for f in b.GetFootprints() if f.GetReference() in ('C1', 'C2'))
    assert not [m for m in nudge.plan(p, {'C1'})['moves'] if m.get('also')]                                                # the other one may not move
    p = write(tmp_path, *_boxed(part('C1', 21.6, 15, '2 "G"', '3 "B"') + part('C2', 30, 25, '2 "G"', '3 "B"'))); assert not [m for m in nudge.plan(p, {'C1', 'C2'})['moves'] if m.get('also')]
    p = write(tmp_path, part('C1', 20, 15, '1 "A"', '2 "G"'), part('R1', 22.2, 15, '1 "A"', '2 "G"')); assert not [m for m in nudge.plan(p, {'C1', 'R1'})['moves'] if m.get('also')]      # a free pin needs no pair


def test_a_part_without_a_reference_still_stands_in_the_way(tmp_path):
    p = write(tmp_path, part('C1', 20, 15, '1 "A"', '2 "G"'), part('', 22.2, 15, '1 "A"', '2 "G"')); b = pcbnew.LoadBoard(p); fs = {f.GetReference(): f for f in b.GetFootprints()}; [f.BuildCourtyardCaches() for f in fs.values()]
    nudge._shift(fs['C1'], 1.0, 0, 0); assert nudge._pads_hit(b, fs['C1'], list(fs['C1'].Pads()), None, .2, {'C1': 1}) is True
    fs[''].SetReference('C2'); assert nudge._pads_hit(b, fs['C1'], list(fs['C1'].Pads()), None, .2, {'C2': 1}) == 'C2' and nudge._pads_hit(b, fs['C1'], list(fs['C1'].Pads()), None, .2) is True


def test_the_tracks_of_both_parts_go(tmp_path):
    p = write(tmp_path, part('C1', 20, 15, '1 "A"', '2 "G"'), part('C2', 26, 15, '2 "G"', '3 "B"'), seg(20.6, 15, 25.4, 15, 2), seg(26.6, 15, 32, 15, 3), seg(10, 25, 14, 25, 3))
    out = str(tmp_path / 'o.kicad_pcb'); r = nudge.move(p, out, 'C1', 0, .8, 0, [{'ref': 'C2', 'dx': 0, 'dy': -.8, 'rot': 0}]); assert r['status'] == 'moved' and r['removed'] == 2 and r['nets'] == ['A', 'B', 'G'] and len(list(pcbnew.LoadBoard(out).GetTracks())) == 1
    assert nudge.move(p, out, 'C1', 0, .8, 0, [{'ref': 'X1', 'dx': 0, 'dy': 0, 'rot': 0}])['status'] == 'error'


def test_where_two_lines_cross():
    assert nudge.crossing((0, 0, 10, 10), (0, 10, 10, 0)) == (5, 5) and nudge.crossing((0, 0, 4, 4), (0, 10, 10, 0)) is None and nudge.crossing((0, 0, 1, 0), (0, 1, 1, 1)) is None
