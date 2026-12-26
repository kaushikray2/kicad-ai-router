# SPDX-License-Identifier: GPL-3.0-or-later
"""#326: undeclared regulators, ground names, the treatment key, and
creepage that is exact where nothing is in the way."""
import math, os, random, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from ai_router import hvdomains as H, pipeline as pl, powertree, quietnets, rfcheck
from test_powertree_b11 import _comp, _lp, _net

SQ = [(-5.0, -5.0), (35.0, -5.0), (35.0, 25.0), (-5.0, 25.0)]


# ---- G7
def test_an_undeclared_regulator_on_three_rails_is_reported():
    net = ('(export (version E) (components %s) (libparts %s) (nets %s))' % (
        ' '.join([_comp('J1', 'CONN'), _comp('U1', 'PMIC'), _comp('U2', 'LOAD'), _comp('U3', 'LOAD')]),
        ' '.join([_lp('CONN', [(1, 'power_out'), (2, 'power_in')]), _lp('PMIC', [(1, 'power_in'), (2, 'power_out'), (3, 'power_out'), (4, 'power_in')]),
                  _lp('LOAD', [(1, 'power_in'), (2, 'power_in')])]),
        ' '.join([_net('VIN', 1, [('J1', '1'), ('U1', '1')]), _net('V1', 2, [('U1', '2'), ('U2', '1')]), _net('V2', 3, [('U1', '3'), ('U3', '1')]),
                  _net('GND', 4, [('J1', '2'), ('U1', '4'), ('U2', '2'), ('U3', '2')])])))
    load = lambda r: {r: {'kind': 'constant_current', 'peak_a': 0.5, 'sustained_a': 0.5}}
    v = {'nominal_v': 5.0, 'min_v': 4.75, 'max_v': 5.25}
    t = powertree.build_tree(powertree.parse_netlist(net), [
        {'net': 'VIN', 'root': {'kind': 'external', 'ref': 'J1'}, 'voltage': v},
        {'net': 'V1', 'voltage': v, 'loads': load('U2')}, {'net': 'V2', 'voltage': v, 'loads': load('U3')}])
    assert [f for f in t['flags'] if f['kind'] == 'undeclared_multi_rail_part' and f['ref'] == 'U1'], t['flags']
    assert t['rails']['VIN']['complete'] is False, 'the regulator draws an unknown current from it'


# ---- G8, G14
def test_ground_names():
    for n in ('GND', '/GND', 'AGND', 'GND_RF', 'VSS', '/power/VSSA', '0V', 'EARTH'): assert H.ground_like(n), n
    for n in ('+3V3', '10V', 'SW', 'VBUS', '0V9', '', None): assert not H.ground_like(n), n


def test_a_poured_switch_node_is_an_aggressor():
    pads = [{'ref': 'X1', 'net': n, 'x': x, 'y': 0.0, 'w': 1.0, 'h': 1.0, 'layers': ['F.Cu']} for n, x in (('XT', 0.0), ('GND', 3.0))]
    b = {'layers': ['F.Cu', 'B.Cu'], 'pads': pads, 'vias': [], 'items': {('XT', 'F.Cu'): [('seg', 0, 0, 0, 5, 0.1)], ('SW', 'F.Cu'): [('seg', 0.4, 0, 0.4, 5, 0.1)]},
         'zones': {('SW', 'F.Cu'): [[(0.3, 0), (4, 0), (4, 5), (0.3, 5)]], ('AGND', 'B.Cu'): [SQ]}}
    r = quietnets.evaluate({'net': 'XT', 'isolation_mm': 1.0}, b)
    assert 'SW' in {i['net'] for i in r['intrusions']}, r


def test_gate12_accepts_any_ground_and_a_declared_one():
    def fails(pour, **ctx):
        c = dict(ctx, refs={'F.Cu': {'ref_layer': 'In1.Cu', 'pour_nets': [pour]}})
        f = {'segments': [{'x1': 0, 'y1': 0, 'x2': 5, 'y2': 0, 'w': 0.2, 'layer': 'F.Cu'}]}
        return [x for x in rfcheck.evaluate_net({}, c, f) if x['rule'] == 'GATE-12']
    assert not fails('VSS') and not fails('0V') and not fails('RETURN', gnd_declared='RETURN')
    assert fails('+3V3') and fails('+3V3', gnd_net='+3V3'), 'a guessed ground is not a declared one'


# ---- G10
def test_a_treatment_may_cost_copper_but_not_thermals():
    base = {'classes': {}, 'unconnected_total': 0, 'split_nets': []}
    k = lambda **x: pl._treatment_key(dict(base, **x))
    assert k(starved_thermal_delta=6) > k() and k(skeleton_intrusions=1) > k()
    assert k(wirelength_cost=99.0, wirelength_mm=99.0) == k()
    assert k() == pl._accept_key(base)[:-1]
    # vias and pours extend the skeleton, which then crosses old copper
    g = dict(base, skeleton_intrusions=11)
    assert pl._treatment_key(g, False) == pl._treatment_key(base, False)
    assert pl._treatment_key(dict(g, starved_thermal_delta=1), False) > pl._treatment_key(base, False)
    assert 'meander' not in pl._GROWS_POUR and 'power_widen' not in pl._GROWS_POUR


# ---- G12, G13
def _one(net, x, y, r): return (net, [('disc', x, y, r)], None)


def test_creepage_is_exact_where_nothing_is_in_the_way():
    a, b = [('disc', 0.0, 0.0, 0.5)], [('disc', 3.0, 4.0, 0.5)]   # a slanted 4.0 mm gap
    r = H.creepage(a, b, [], SQ, [], 4.0)
    assert r['status'] == 'ok' and abs(r['mm'] - 4.0) < 1e-9 and r['at_least'] == r['mm'], r
    assert H.creepage(a, b, [], SQ, [], 4.01)['status'] == 'violation'
    # copper in between bridges: 1.5 + 1.5, not 4.0
    r = H.creepage(a, b, [_one('M', 1.5, 2.0, 0.5)], SQ, [], 3.2)
    assert r['status'] == 'violation' and abs(r['mm'] - 3.0) < 1e-9, r
    # two separate pieces in a row
    r = H.creepage([('disc', 0, 0, .5)], [('disc', 9, 0, .5)], [_one('M', 3, 0, .5), _one('N', 6, 0, .5)], SQ, [], 7.0)
    assert abs(r['mm'] - 6.0) < 1e-9, r


def test_creepage_around_a_slot_uses_the_grid():
    a, b, slot = [('disc', 0, 10, .5)], [('disc', 8, 10, .5)], [(3.5, 5), (4.5, 5), (4.5, 15), (3.5, 15)]
    true = 2 * (math.hypot(3.5, 5) - .5) + 1.0     # round either end of the slot
    r = H.creepage(a, b, [], SQ, [slot], 7.5)
    assert r['pitch'] and r['at_least'] <= true + 1e-9 and r['mm'] >= true - 0.3 and r['mm'] < true * 1.0824 + 0.6, (r, true)
    assert r['status'] == 'ok', 'the slot makes a 7.0 mm gap good for 7.5'
    assert H.creepage(a, b, [], SQ, [slot], true + 0.01)['status'] == 'violation', 'never passed above its true length'


def test_exact_and_grid_agree_on_random_copper():
    rnd = random.Random(326)
    for _ in range(12):
        c = []
        while len(c) < 7:
            x, y, r = rnd.uniform(0, 10), rnd.uniform(0, 6), rnd.uniform(.3, .8)
            if all(math.hypot(x - u, y - v) > r + s + .3 for u, v, s in c): c.append((x, y, r))
        a, b, f = [('disc',) + c[0]], [('disc',) + c[1]], [_one('N%d' % i, *q) for i, q in enumerate(c[2:])]
        v, exact = H.creepage_bound(a, b, f, None, [], 99.0)
        g, p = H.creepage_path(a, b, [i for _n, its, _p in f for i in its], None, [], pitch=0.05)
        # a bridged grid path leaves out up to one cell at each piece of copper
        assert exact and g / H.GRID_STRETCH - 2 * p <= v <= g + 2 * p * 6, (v, g, c)


def test_the_time_budget_covers_the_grid_set_up():
    a, b = [('disc', 0, 0, .5)], [('disc', 55, 35, .5)]
    noise = [('seg', x, y, x + .3, y, .05) for x in range(40) for y in range(30)]
    t = time.monotonic(); v, _p = H.creepage_path(a, b, noise, [(-2, -2), (60, -2), (60, 40), (-2, 40)], [], budget_s=.05)
    assert v is None and time.monotonic() - t < 1.5
