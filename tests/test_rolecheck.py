# SPDX-License-Identifier: GPL-3.0-or-later
"""Each net role check says FAIL for a layout that breaks it and PASS for
one that does not, and OPEN when nothing is routed yet."""
import math, os, sys
import pytest
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]
from ai_router import intent as I, kicad_text as K, markings as M, markings_model as mm, rolecheck as R
from test_kicad_writer_native import board, line, part, seg, smd, via


def run(intent, items):
    return R.check(board(items), I.Intent(I.validate(dict(intent, version=2))))['rows']


def status(intent, items):
    rows = run(intent, items); assert len(rows) == 1, rows
    return rows[0]['status'], rows[0]['detail']


_long = lambda s: s.replace('smd circle', 'smd rect').replace('(size 0.6 0.6)', '(size 1 6.4)')
_with = lambda more: via('GND', 20, 20)[:-1] + ' %s)' % more
_custom = lambda s: s.replace('smd circle', 'smd custom').replace('(net "GND")', '(net "GND") (options (clearance outline) (anchor circle)) (primitives (gr_poly (pts (xy -2 -2) (xy 2 -2) (xy 2 2) (xy -2 2)) (width 0) (fill yes)))')
tie = lambda x, y, a, b: part('NT1', x, y, [('1', 'smd', 0, 0, .3, None, a), ('2', 'smd', .4, 0, .3, None, b)])[:-1] + '(net_tie_pad_groups "1,2"))'
tp = lambda ref, x, y, net, size=1.0: smd(ref, x, y, net, size=size)
CLK = {'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['CLK'], 'widths': 3}]}
KEL = {'kelvin': [{'name': 'k', 'force_net': 'V', 'sense_nets': ['S'], 'ref': 'RS', 'max_vias': 0}]}
LOOP = {'hot_loops': [{'name': 'l', 'switch_net': 'SW', 'nets': ['VIN'], 'parts': ['Q1', 'C1'], 'max_area_mm2': 10}]}
TH = {'thermal_pads': [{'ref': 'U1', 'min_vias': 2, 'drill_mm': .3, 'pitch_mm': 1.5, 'protection': 'VII'}]}
TP = {'testpoints': [{'net': 'A', 'side': 'top', 'min_pad_mm': .9, 'spacing_mm': 2}]}
done = lambda x, y: via('GND', x, y)[:-1] + ' (filling yes) (capping yes))'
X = {'xnets': [{'name': 'x', 'nets': ['A', 'B'], 'through': ['R1']}]}
XL = {'xnets': X['xnets'], 'rf': {'length_groups': [{'name': 'g', 'nets': ['x', 'C'], 'tolerance_mm': 1}]}}
series = [smd('R1', 20, 20, 'A', 'B'), seg('A', 10, 20, 20, 20), seg('B', 21, 20, 30, 20)]
DEC = {'placement': {'decap_assign': [{'cap': 'C1', 'ic': 'U1', 'max_mm': 2}]}}

CASES = [
    ('3W kept', CLK, line('CLK', 20) + line('A', 20.7), 'PASS', ''),
    ('3W broken', CLK, line('CLK', 20) + [seg('A', 14, 20.45, 26, 20.45)], 'FAIL', '0.250 mm from A where 0.400'),
    ('3W only at the pads', CLK, line('CLK', 20) + [seg('A', 10.5, 20.45, 11, 20.45)], 'PASS', ''),
    ('3W allowed net', {'spacing': [dict(CLK['spacing'][0], allow_nets=['A'])]}, line('CLK', 20) + [seg('A', 14, 20.45, 26, 20.45)], 'PASS', ''),
    ('3W other layer', CLK, line('CLK', 20) + [seg('A', 14, 20.45, 26, 20.45, layer='B.Cu')], 'PASS', ''),
    ('3W wide neighbour', CLK, line('CLK', 20) + [seg('A', 14, 23.3, 26, 23.3, 6)], 'FAIL', '0.200 mm from A'),
    ('3W nothing measured', CLK, line('CLK', 20, 12.5), 'WARN', 'nothing was measured'),
    ('3W half routed', CLK, line('CLK', 20) + [smd('U1', 50, 50, 'CLK')], 'OPEN', 'CLK is not routed'),
    ('3W pair by name', {'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['C+', 'C-'], 'widths': 3}]}, line('C+', 20) + line('C-', 20.4), 'PASS', ''),
    ('3W unrouted', CLK, [smd('U1', 10, 10, 'CLK')], 'OPEN', 'not routed'),
    ('kelvin own pad', KEL, [smd('RS', 20, 20, 'V', 'S'), seg('S', 21, 20, 30, 20)], 'PASS', 'at the pad'),
    ('kelvin tie at pad', KEL, [smd('RS', 20, 20, 'V'), tie(20.5, 20, 'V', 'S'), seg('S', 21, 20, 30, 20)], 'PASS', ''),
    ('kelvin tie far', KEL, [smd('RS', 20, 20, 'V'), tie(25, 20, 'V', 'S'), seg('S', 25.4, 20, 30, 20)], 'FAIL', 'NT1 is 4.55 mm'),
    ('kelvin long pad', KEL, [_long(smd('RS', 20, 20, 'V')), tie(16, 20, 'V', 'S'), seg('S', 16.4, 20, 30, 28)], 'FAIL', 'NT1 is 3.35 mm'),
    ('kelvin no tie', KEL, [smd('RS', 20, 20, 'V'), smd('U1', 30, 20, 'S'), seg('S', 25, 20, 30, 20)], 'FAIL', 'no net tie'),
    ('kelvin via', KEL, [smd('RS', 20, 20, 'V', 'S'), seg('S', 21, 20, 30, 20), via('S', 25, 20)], 'FAIL', '1 vias'),
    ('loop tight', LOOP, [smd('Q1', 20, 20, 'VIN', 'SW'), smd('C1', 20, 23, 'VIN', 'GND')], 'PASS', '4.3 mm2'),
    ('loop wide', LOOP, [smd('Q1', 20, 20, 'VIN', 'SW'), smd('C1', 20, 43, 'VIN', 'GND')], 'FAIL', '26.3 mm2'),
    ('loop in a line', LOOP, [smd('Q1', 20, 20, 'VIN', 'SW'), smd('C1', 60, 20, 'VIN', 'GND')], 'FAIL', '24.4 mm2'),
    ('loop wrong part', LOOP, [smd('Q1', 20, 20, 'VIN', 'SW'), smd('C1', 20, 23, 'A', 'GND')], 'FAIL', 'C1 has no pad'),
    ('thermal ok', TH, [smd('U1', 20, 20, 'GND', size=3), done(20, 20), done(21, 20)], 'PASS', '2 vias'),
    ('thermal few', TH, [smd('U1', 20, 20, 'GND', size=3), done(20, 20), done(30, 20)], 'FAIL', '1 vias in the pad, 2 wanted'),
    ('thermal bare', TH, [smd('U1', 20, 20, 'GND', size=3), done(20, 20), via('GND', 21, 20)], 'FAIL', 'without IPC-4761 type VII'),
    ('thermal spread', TH, [smd('U1', 20, 20, 'GND', size=5), done(18, 20), done(22, 20)], 'FAIL', '4.00 mm apart'),
    ('testpoint ok', TP, [tp('TP1', 20, 20, 'A'), tp('TP2', 30, 20, 'B')], 'PASS', 'TP1'),
    ('testpoint small', TP, [tp('TP1', 20, 20, 'A', .5)], 'FAIL', '0.50 mm wide'),
    ('testpoint crowded', TP, [tp('TP1', 20, 20, 'A'), tp('TP2', 21, 20, 'B')], 'FAIL', '1.00 mm from the next'),
    ('testpoint none', TP, [smd('U1', 20, 20, 'A')], 'FAIL', '0 of 1'),
    ('via in pad ok', {'via_protection': {'in_pad': 'VII'}}, [smd('U1', 20, 20, 'GND', size=3), done(20, 20), via('GND', 30, 30)], 'PASS', '1 vias'),
    ('via in pad bare', {'via_protection': {'in_pad': 'VII'}}, [smd('U1', 20, 20, 'GND', size=3), via('GND', 20, 20)], 'FAIL', '1 of 1'),
    ('via tenting no', {'via_protection': {'in_pad': 'I'}}, [smd('U1', 20, 20, 'GND', size=3), _with('(tenting (front no) (back no))')], 'FAIL', '1 of 1'),
    ('via tenting yes', {'via_protection': {'in_pad': 'I'}}, [smd('U1', 20, 20, 'GND', size=3), _with('(tenting (front yes) (back yes))')], 'PASS', ''),
    ('via covering no', {'via_protection': {'in_pad': 'VI'}}, [smd('U1', 20, 20, 'GND', size=3), _with('(filling yes) (covering (front no) (back no))')], 'FAIL', '1 of 1'),
    ('via in custom pad', {'via_protection': {'in_pad': 'VII'}}, [_custom(smd('U1', 20, 20, 'GND')), via('GND', 21.5, 21.5), via('GND', 23, 20)], 'FAIL', '1 of 1'),
    ('via far from the centre', {'via_protection': {'in_pad': 'VII'}}, [smd('U1', 30, 30, 'GND', size=30), via('GND', 42, 30)], 'FAIL', '1 of 1'),
    ('xnet half routed', X, series[:2] + [smd('U1', 30, 20, 'B')], 'OPEN', 'B is not routed'),
    ('xnet joined', X, series, 'PASS', '19.00 mm'),
    ('xnet not joined', X, [smd('R1', 20, 20, 'A', 'C')], 'FAIL', 'does not join A and B'),
    ('decap near', DEC, [smd('U1', 20, 20, 'V', 'GND'), smd('C1', 20, 21.5, 'V', 'GND')], 'PASS', '1.50 mm'),
    ('decap far', DEC, [smd('U1', 20, 20, 'V', 'GND'), smd('C1', 20, 25, 'V', 'GND')], 'FAIL', '5.00 mm'),
    ('decap no supply', DEC, [smd('U1', 20, 20, 'V', 'GND'), smd('C1', 20, 21, 'W', 'GND')], 'FAIL', 'share no supply'),
]


@pytest.mark.parametrize('name, intent, items, want, says', CASES, ids=[c[0] for c in CASES])
def test_role(name, intent, items, want, says):
    got, detail = status(intent, items)
    assert got == want and says in detail, (got, detail)


def test_length_over_a_series_part():
    rows = run(XL, series + line('C', 25, 29)); assert rows[1]['status'] == 'PASS' and '19.00, 19.00' in rows[1]['detail']
    assert run(XL, series + line('C', 25, 40))[1]['status'] == 'FAIL'
    assert run(XL, series)[1]['status'] == 'OPEN'
    d = I.validate(dict(XL, version=2)); v1 = I.markings_view(d)
    assert not v1.get('length_groups'), 'the single-net check cannot read this group'
    assert I.with_markings(d, v1) == d, 'saving from the markings editor keeps it'


def test_old_markings_get_no_role_rows():
    assert R.check(board([]), I.Intent(I.from_markings({'version': 1, 'impedance': [{'net': 'A', 'z0_ohm': 50}]}))) is None


def test_arc_points_follow_the_arc():
    p = K.arc_points([1, 0], [math.sqrt(.5), math.sqrt(.5)], [0, 1])
    assert all(abs(math.hypot(*q) - 1) < 1e-9 for q in p) and len(p) > 8
    assert abs(sum(math.dist(a, b) for a, b in zip(p, p[1:])) - math.pi / 2) < 2e-3
    p = K.arc_points([1, 0], [-1, 0], [0, 1])   # the long way round
    assert abs(sum(math.dist(a, b) for a, b in zip(p, p[1:])) - 1.5 * math.pi) < 1e-2


def test_rows_reach_the_report():
    rep = {'roles': R.check(board(line('CLK', 20) + [seg('A', 14, 20.45, 26, 20.45)]), I.Intent(I.validate(dict(CLK, version=2))))}
    s = mm.summarize_report(rep)
    assert s['counts']['FAIL'] == 1 and s['rows'][0]['marking'] == 'Clock spacing \u2014 c' and s['rows'][0]['at']


def test_every_part_of_an_extended_net_must_be_routed():
    """Two groups with their first halves alike and the rest not there."""
    d = {'xnets': [{'name': 'x', 'nets': ['A', 'B'], 'through': ['R1']}, {'name': 'y', 'nets': ['C', 'D'], 'through': ['R2']}], 'rf': {'length_groups': [{'name': 'g', 'nets': ['x', 'y'], 'tolerance_mm': 1}]}}
    items = [smd('R1', 20, 20, 'A', 'B'), smd('R2', 20, 25, 'C', 'D'), smd('U1', 10, 20, 'A'), smd('U2', 10, 25, 'C'), smd('U3', 30, 20, 'B'), smd('U4', 40, 25, 'D'), seg('A', 10, 20, 20, 20), seg('C', 10, 25, 20, 25)]
    row = run(d, items)[-1]; assert row['status'] == 'OPEN' and 'B, D' in row['detail'], row
    d['rf']['length_groups'][0].update(target_mode='delay', target_value=100, tolerance_ps=5)
    row = run(d, items + [seg('B', 21, 20, 30, 20), seg('D', 21, 25, 40, 25)])[-1]; assert row['status'] == 'WARN' and 'ps' in row['detail'], row


def test_an_older_file_with_numbered_nets_reads_the_same():
    import re
    items = line('SW', 20) + [via('SW', 20, 20), smd('U9', 30, 30, 'GND', size=3), via('GND', 30, 30)] + line('CLK', 40) + line('A', 40.35)
    it = I.Intent(I.validate({'version': 2, 'spacing': [dict(CLK['spacing'][0])], 'thermal_pads': [{'ref': 'U9', 'min_vias': 1}], 'hot_loops': [{'name': 'l', 'switch_net': 'SW', 'nets': ['SW'], 'parts': ['RSW1', 'RSW2'], 'allow_switch_vias': False}]}))
    new = board(items); ids = {'SW': 1, 'GND': 2, 'CLK': 3, 'A': 4}
    old = re.sub(r'(\((?:segment|via) .*?)\(net "(\w+)"\)', lambda m: m.group(1) + '(net %d)' % ids[m.group(2)], new)
    old = re.sub(r'\(net "(\w+)"\)', lambda m: '(net %d "%s")' % (ids[m.group(1)], m.group(1)), old)
    want = R.check(new, it); assert R.check(old, it) == want and [r['status'] for r in want['rows']] == ['FAIL', 'FAIL', 'PASS']


def test_a_huge_gap_does_not_hang():
    import time
    t = time.time(); assert status({'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['CLK'], 'gap_mm': 20}]}, line('CLK', 20) + line('A', 25))[0] == 'FAIL'
    assert time.time() - t < 5
    with pytest.raises(I.IntentError, match='at most 20'): I.validate({'version': 2, 'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['CLK'], 'gap_mm': 20.1}]})


def _area(net, x, y, attr=''):
    return '(zone (net "%s") (net_name "%s") (layer "F.Cu") (uuid "00000000-0000-4000-8000-000000000001") %s (polygon (pts (xy %g %g) (xy %g %g) (xy %g %g))))' % (net, net, attr, x, y - 1, x + 1, y, x, y + 1)


HALF = series[:2] + [seg('B', 21, 20, 22, 20), smd('U9', 30, 20, 'B')]


@pytest.mark.parametrize('more,want', [([], 'OPEN'), ([_area('B', 21, 20, '(attr (teardrop (type padvia)))')], 'OPEN'), ([_area('B', 21, 20)], 'WARN'), ([seg('B', 22, 20, 30, 20)], 'PASS'), ([seg('B', 22, 20, 30, 20), _area('B', 21, 20)], 'PASS')])
def test_only_a_joined_net_counts_as_routed(more, want):
    assert status(X, HALF + more)[0] == want


@pytest.mark.parametrize('first,want', [('"F.Cu" "In1.Cu"', 'OPEN'), ('"F.Cu" "B.Cu"', 'PASS')])
def test_a_blind_via_joins_only_its_own_layers(first, want):
    via_at = lambda x, l: via('B', x, 20).replace('"F.Cu" "B.Cu"', l)
    assert first in via_at(23, first)
    assert status(X, HALF + [seg('B', 22, 20, 23, 20), via_at(23, first), seg('B', 23, 20, 27, 20, layer='B.Cu'), via('B', 27, 20), seg('B', 27, 20, 30, 20)])[0] == want


def test_vias_that_touch_are_joined():
    stack = [via('B', 23, 20).replace('"F.Cu" "B.Cu"', '"F.Cu" "In1.Cu"'), via('B', 23.3, 20).replace('"F.Cu" "B.Cu"', '"In1.Cu" "B.Cu"')]
    assert status(X, HALF + [seg('B', 22, 20, 23, 20)] + stack + [seg('B', 23.3, 20, 27, 20, layer='B.Cu'), via('B', 27, 20), seg('B', 27, 20, 30, 20)])[0] == 'PASS'


def test_a_pad_beside_its_hole():
    """KiCad's pad offset moves the copper, not the hole."""
    b = K.Board(board([smd('U1', 20, 20, 'A').replace('(net "A")', '(drill (offset 0.4 0)) (net "A")', 1)])); p = b.pads_of('A')[0]
    assert (p['x'] - p['hx'], p['y'] - p['hy']) == pytest.approx((.4, 0))


def test_many_pieces_are_quick():
    import time
    t = time.time(); status(X, HALF + [seg('B', 1 + (i % 100) * .55, 30 + (i // 100) * .5, 1.2 + (i % 100) * .55, 30 + (i // 100) * .5) for i in range(3000)])
    assert time.time() - t < 5


def test_copper_drawn_by_hand_counts_as_an_area():
    rect = '(gr_rect (start 21 19) (end 31 21) (stroke (width 0.2) (type solid)) (fill yes) (layer "F.Cu") (net "%s") (uuid "00000000-0000-4000-8000-000000000002"))'
    assert status(X, HALF + [rect % 'B'])[0] == 'WARN' and status(X, HALF + [rect % 'GND'])[0] == 'OPEN'
