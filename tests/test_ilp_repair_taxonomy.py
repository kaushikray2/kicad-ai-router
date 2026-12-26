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
"""#262: cmd_ilp_repair records a structured failure taxonomy in
result['diag'] -- per round, each net's candidate-generation
outcome (plan ok / none with reason / exception), attempts offered
vs priced with per-reason drops, the ILP selection with a
classification for every unselected net (all_conflicted vs
compatible_available), and every executed leg's outcome; totals
aggregate by reason. Before #262 the result carried only a final
per-net status string, and the stage that ate the attempts in the
33-run item-4 campaign (0 routes landed) was unobservable.

These tests pin the taxonomy on synthetic cases: a no-candidate
net (both no-plan reasons), the #263 duplicate-pad-name net
(plans and routes since the #267 identity keying; the defensive
no_cross_pair branch is pinned separately via a degenerate
_comp_of), a conflicted candidate set, a priced-out net, a leg
that comes back with an error status, and the totals aggregator
rolled-back 'failed' leg and the no_result/timeout classes).

Run: python3 tests/test_ilp_repair_taxonomy.py  (needs pcbnew;
skips cleanly without it)"""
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


def _pad(b, ref, num, x, y, code):
    fp = None
    for f in b.GetFootprints():
        if f.GetReference() == ref: fp = f; break
    if fp is None:
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
    p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
    p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
    p.SetNetCode(code); p.SetName(num); fp.Add(p)


def _track(b, x1, y1, x2, y2, code):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
    t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)


def _mixed_board(path):
    # SIG_JOINED: one cluster. SIG_ONE: a single pad. SIG_SPLIT: two
    # pad pairs on an open field (its plain leg routes).
    b = pcbnew.BOARD()
    nets = {}
    for name in ('SIG_JOINED', 'SIG_ONE', 'SIG_SPLIT'):
        n = pcbnew.NETINFO_ITEM(b, name); b.Add(n); nets[name] = n.GetNetCode()
    _pad(b, 'J1', '1', 20, 60, nets['SIG_JOINED']); _pad(b, 'J2', '1', 90, 60, nets['SIG_JOINED'])
    _track(b, 20, 60, 90, 60, nets['SIG_JOINED'])
    _pad(b, 'X1', '1', 20, 90, nets['SIG_ONE'])
    _pad(b, 'U1', '1', 20, 20, nets['SIG_SPLIT']); _pad(b, 'U2', '1', 30, 20, nets['SIG_SPLIT'])
    _pad(b, 'U3', '1', 80, 20, nets['SIG_SPLIT']); _pad(b, 'U4', '1', 90, 20, nets['SIG_SPLIT'])
    _track(b, 20, 20, 30, 20, nets['SIG_SPLIT']); _track(b, 80, 20, 90, 20, nets['SIG_SPLIT'])
    pcbnew.SaveBoard(path, b)


def _split_board(path, net='SIGA'):
    b = pcbnew.BOARD()
    n = pcbnew.NETINFO_ITEM(b, net); b.Add(n); code = n.GetNetCode()
    _pad(b, 'U1', '1', 20, 20, code); _pad(b, 'U2', '1', 30, 20, code)
    _pad(b, 'U3', '1', 80, 20, code); _pad(b, 'U4', '1', 90, 20, code)
    _track(b, 20, 20, 30, 20, code); _track(b, 80, 20, 90, 20, code)
    pcbnew.SaveBoard(path, b)


def _cand(net, cost, segs, victims=()):
    return {'net': net, 'victims': tuple(victims), 'segs': list(segs), 'vias': [],
            'cost': float(cost), 'tw': 0.25, 'vr': 0.3}


class _FakeGen:
    # First call per net returns the fabricated candidates; later
    # calls (round 2) return none, so round-1 outcomes stand.
    def __init__(self, table): self.table = table; self.seen = set()
    def __call__(self, board_path, net, diag=None):
        if diag is not None:
            diag.update({'plan': 'ok', 'plan_reason': 'ok', 'exception': None,
                         'attempts': 1, 'priced': 1, 'dropped': {},
                         'candidates': len(self.table.get(net, []))})
        if net in self.seen: return []
        self.seen.add(net)
        return list(self.table.get(net, []))


def _with_fake_gen(table, fn):
    orig = w._ilp_candidates
    w._ilp_candidates = _FakeGen(table)
    try: return fn()
    finally: w._ilp_candidates = orig


def test_no_candidate_reasons_are_recorded():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'mix.kicad_pcb'); out = os.path.join(td, 'out.kicad_pcb')
    _mixed_board(path)
    res = w.cmd_ilp_repair(path, out, ['SIG_JOINED', 'SIG_ONE', 'SIG_SPLIT'])
    assert res['nets'] == {'SIG_JOINED': 'no_candidate', 'SIG_ONE': 'no_candidate', 'SIG_SPLIT': 'routed'}, res['nets']
    t = res['diag']['totals']
    assert t['plan_none'] == {'single_cluster': 2, 'lt2_pads': 2}, t['plan_none']
    assert t['plan_ok'] == 1 and t['plan_exception'] == 0, t
    assert t['attempts_priced'] == 1 and t['candidates'] == 1, t
    assert t['legs_by_outcome'] == {'routed': 1}, t
    r1 = res['diag']['rounds'][0]['generation']
    assert r1['SIG_JOINED']['plan_reason'] == 'single_cluster', r1
    assert r1['SIG_ONE']['plan_reason'] == 'lt2_pads', r1
    assert r1['SIG_SPLIT']['plan'] == 'ok' and r1['SIG_SPLIT']['candidates'] == 1, r1


def test_duplicate_pad_name_net_now_plans_and_routes():
    # #267: this board's two pads share footprint AND number, so
    # the pre-#267 _comp_of (keyed by pad name) collapsed them
    # into one component and ilp_repair reported the net
    # no_candidate with plan_reason 'no_cross_pair'. Keyed by pad
    # UUID the pads are two components: generation must record
    # plan 'ok' and the net must route end-to-end.
    td = tempfile.mkdtemp(); path = os.path.join(td, 'dup.kicad_pcb'); out = os.path.join(td, 'out.kicad_pcb')
    b = pcbnew.BOARD()
    n = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(n); code = n.GetNetCode()
    fp = pcbnew.FOOTPRINT(b); fp.SetReference('U1'); b.Add(fp)
    _pad(b, 'U1', '1', 20, 20, code)
    # second pad of the SAME footprint+number: _pad reuses the fp
    p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2))); p.SetPosition(pcbnew.VECTOR2I(NM(80), NM(20)))
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
    p.SetNetCode(code); p.SetName('1'); fp.Add(p)
    pcbnew.SaveBoard(path, b)
    res = w.cmd_ilp_repair(path, out, ['SIG'])
    assert res['nets'] == {'SIG': 'routed'}, res['nets']
    g = res['diag']['rounds'][0]['generation']['SIG']
    assert g['plan'] == 'ok' and g['plan_reason'] == 'ok', g


def test_no_cross_pair_reason_via_degenerate_comp_map():
    # Defensive #263 guard coverage: with #267's UUID keying the
    # name-collapse that emptied the cross-component pair set no
    # longer occurs naturally, so substitute a degenerate _comp_of
    # (every pad mapped to component 0) and prove the guard branch
    # still records plan_reason 'no_cross_pair' and degrades the
    # net to no_candidate instead of crashing on the unpack.
    td = tempfile.mkdtemp(); path = os.path.join(td, 'split.kicad_pcb'); out = os.path.join(td, 'out.kicad_pcb')
    _split_board(path)
    orig = w._comp_of
    w._comp_of = lambda pads, clusters: {p[4].m_Uuid.AsString(): 0 for p in pads}
    try:
        res = w.cmd_ilp_repair(path, out, ['SIGA'])
    finally:
        w._comp_of = orig
    assert res['nets'] == {'SIGA': 'no_candidate'}, res['nets']
    g = res['diag']['rounds'][0]['generation']['SIGA']
    assert g['plan'] == 'none' and g['plan_reason'] == 'no_cross_pair', g


def test_conflicted_set_classification():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'out.kicad_pcb')
    _split_board(path, 'SIGA')
    segs = [(0, 30.0, 20.0, 70.0, 20.0)]
    table = {'SIGA': [_cand('SIGA', 1.0, segs)], 'SIGB': [_cand('SIGB', 2.0, segs)]}
    res = _with_fake_gen(table, lambda: w.cmd_ilp_repair(path, out, ['SIGA', 'SIGB']))
    r1 = res['diag']['rounds'][0]
    assert r1['solver'] in ('highs', 'greedy'), r1['solver']
    assert r1['selected_nets'] == ['SIGA'], r1
    assert r1['not_selected'] == {'SIGB': 'all_conflicted'}, r1['not_selected']
    assert res['diag']['totals']['not_selected'] == {'all_conflicted': 1}
    assert r1['legs'][0]['net'] == 'SIGA' and r1['legs'][0]['outcome'] == 'routed', r1['legs']
    assert res['nets']['SIGB'] == 'not_selected', res['nets']


def test_compatible_available_classification():
    # A candidate priced above the solver's per-net slack penalty
    # (M = 100000) is passed over even though nothing conflicts
    # with it. Only the milp solver prices the slack; greedy would
    # take it, so this case is pinned to the milp path.
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'out.kicad_pcb')
    _split_board(path, 'SIGA')
    table = {'SIGA': [_cand('SIGA', 1.0, [(0, 30.0, 20.0, 70.0, 20.0)])],
             'SIGC': [_cand('SIGC', 200000.0, [(0, 30.0, 80.0, 70.0, 80.0)])]}
    res = _with_fake_gen(table, lambda: w.cmd_ilp_repair(path, out, ['SIGA', 'SIGC']))
    r1 = res['diag']['rounds'][0]
    if r1['solver'] != 'highs':
        import pytest
        pytest.skip('solver is %s, slack pricing needs milp' % r1['solver'])
    assert r1['not_selected'] == {'SIGC': 'compatible_available'}, r1['not_selected']
    assert res['nets']['SIGC'] == 'not_selected', res['nets']


def test_leg_error_outcome_is_recorded():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'out.kicad_pcb')
    _split_board(path, 'SIGA')
    table = {'GHOST': [_cand('GHOST', 1.0, [(0, 30.0, 20.0, 70.0, 20.0)])]}
    res = _with_fake_gen(table, lambda: w.cmd_ilp_repair(path, out, ['GHOST']))
    # GHOST has no pads on the board: the finish_attempt child
    # returns its 'error' status, recorded verbatim as the outcome.
    assert res['nets'] == {'GHOST': 'error'}, res['nets']
    assert res['diag']['totals']['legs_by_outcome'] == {'error': 1}
    leg = res['diag']['rounds'][0]['legs'][0]
    assert leg['net'] == 'GHOST' and leg['outcome'] == 'error' and leg['reason'] is None, leg


def test_totals_aggregation():
    rounds = [
        {'round': 1, 'candidates': 3,
         'generation': {
             'A': {'plan': 'ok', 'attempts': 3, 'priced': 2, 'dropped': {'no_plan': 1}},
             'B': {'plan': 'none', 'plan_reason': 'single_cluster', 'attempts': 0, 'priced': 0, 'dropped': {}},
             'C': {'plan': 'exception', 'exception': 'ValueError', 'attempts': 0, 'priced': 0, 'dropped': {}}},
         'not_selected': {'D': 'all_conflicted'},
         'legs': [{'net': 'A', 'outcome': 'failed', 'reason': None},
                  {'net': 'E', 'outcome': 'no_result', 'reason': 'timeout'}]},
        {'round': 2, 'candidates': 1,
         'generation': {'A': {'plan': 'ok', 'attempts': 1, 'priced': 1, 'dropped': {}}},
         'not_selected': {},
         'legs': [{'net': 'A', 'outcome': 'routed', 'reason': None}]},
    ]
    t = w._ilp_diag_totals(rounds)
    assert t['generation_events'] == 4, t
    assert t['plan_ok'] == 2 and t['plan_exception'] == 1, t
    assert t['plan_none'] == {'single_cluster': 1}, t
    assert t['attempts_offered'] == 4 and t['attempts_priced'] == 3, t
    assert t['attempts_dropped'] == {'no_plan': 1}, t
    assert t['candidates'] == 4, t
    assert t['legs_executed'] == 3, t
    assert t['legs_by_outcome'] == {'failed': 1, 'no_result': 1, 'routed': 1}, t
    assert t['legs_no_result'] == {'timeout': 1}, t
    assert t['not_selected'] == {'all_conflicted': 1}, t


if __name__ == '__main__':
    test_no_candidate_reasons_are_recorded()
    test_duplicate_pad_name_net_now_plans_and_routes()
    test_no_cross_pair_reason_via_degenerate_comp_map()
    test_conflicted_set_classification()
    test_compatible_available_classification()
    test_leg_error_outcome_is_recorded()
    test_totals_aggregation()
    print('ilp repair taxonomy OK')
