# SPDX-License-Identifier: GPL-3.0-or-later
"""Automatic placement: what belongs together, the engine's constraint
file, the selection gate and the flow, with a stand-in placer."""
import json, math, os, sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_router import kicad_text
from ai_router.place import cluster, flow, gate, review, solver
from fake_exe import write_fake_exe
from place_samples import FULL, MCU, PLACER, board, fp, two


def ties(spec): return {t['part']: (t['to'], t['to_pad'], t['why']) for t in spec['ties']}


def test_what_belongs_together_is_found_from_the_netlist_alone():
    s = cluster.propose(FULL); t = ties(s)
    assert {t['C1'][:2], t['C2'][:2]} == {('U1', '1'), ('U1', '2')}                 # one per supply pin
    assert t['Y1'][0] == 'U1' and t['C3'][0] == t['C4'][0] == 'Y1'
    assert t['L1'][:2] == ('U2', '2') and t['C5'][:2] == ('U2', '1') and t['C7'][:2] == ('U2', '5')
    assert t['R1'][:2] == t['R2'][:2] == ('U2', '3')
    assert t['C6'][0] == 'L1'
    assert s['separations'] == [{'a': ['R1', 'R2'], 'b': ['L1'], 'mm': 4, 'soft': True, 'why': 'feedback away from the switching node'}]
    assert {c['name'] for c in s['clusters']} == {'U1', 'U2'}
    heap = kicad_text.Board(FULL)                                                    # positions never decide
    text = FULL
    for f in heap.footprints: text = text.replace('(at %g %g) (property "Reference" "%s"' % (f['x'], f['y'], f['ref']), '(at 40 30) (property "Reference" "%s"' % f['ref'])
    assert text != FULL and cluster.propose(text) == s


def test_the_design_intent_wins():
    intent = {'placement': {'decap_assign': [{'cap': 'C2', 'ic': 'U2', 'max_mm': 2}, {'cap': 'C5', 'ic': 'U2', 'pin': '1', 'max_mm': 2}], 'anchors': [{'ref': 'U1'}],
                            'clusters': [{'name': 'mine', 'refs': ['R1', 'C1']}], 'separations': [{'a': ['U1'], 'b': ['L1'], 'mm': 15}], 'rooms': [{'name': 'a', 'refs': ['U2'], 'rect': [40, 5, 75, 55]}]}}
    s = cluster.propose(FULL, intent)
    assert any('C2' in n and 'no supply' in n for n in s['notes'])
    assert [t for t in s['ties'] if t['part'] == 'C5'] == [{'part': 'C5', 'pad': '1', 'to': 'U2', 'to_pad': '1', 'net': '+12V', 'max_mm': 2, 'weight': 20, 'why': 'design intent'}]
    assert s['clusters'][0]['refs'] == ['R1', 'C1'] and all('R1' not in c['refs'] and 'C1' not in c['refs'] for c in s['clusters'][1:])
    assert s['separations'][0]['mm'] == 15 and not s['separations'][0].get('soft')
    assert s['anchors'] == [{'ref': 'U1', 'why': 'design intent'}] and s['rooms'][0]['refs'] == ['U2']


@pytest.mark.parametrize('text,want', [('100nF', 1e-7), ('0.1 uF', 1e-7), ('4u7', 4.7e-6), ('18pF', 1.8e-11), ('0,1\u00b5F 50V', 1e-7), ('DNP', None), ('10k', None), ('', None)])
def test_capacitor_values(text, want):
    got = cluster.farads(text); assert got == want or got == pytest.approx(want)


def test_a_reference_used_twice_is_left_alone():
    s = cluster.propose(board(MCU, two('C1', '100nF', 1, 1, '+3V3', 'GND'), two('C1', '100nF', 5, 5, '+3V3', 'GND')))
    assert not s['ties'] and any('C1' in n for n in s['notes'])


def test_a_logo_with_a_parts_name_counts_as_a_second_use():
    s = cluster.propose(board(MCU, two('C1', '100nF', 1, 1, '+3V3', 'GND'), '(footprint "L:Logo" (layer "F.Cu") (at 5 5) (property "Reference" "U1" (at 0 0)))\n'))
    assert not s['ties'] and any('U1' in n for n in s['notes'])


def test_the_constraint_file_holds_only_what_the_engine_knows():
    P = cluster.Parts(FULL); s = cluster.propose(FULL, {'placement': {'anchors': [{'ref': 'U1'}, {'ref': 'GONE'}], 'separations': [{'a': ['U1'], 'b': ['GONE'], 'mm': 3}], 'rooms': [{'name': 'a', 'refs': ['U2', 'GONE'], 'rect': [0, 0, 9, 9], 'side': 'top'}]}})
    c = solver.constraint_file(s, P)
    assert set(c) == {'version', 'ties', 'distances', 'rooms', 'fixed'} and c['fixed'] == ['U1'] and c['rooms'] == [{'refs': ['U2'], 'rect': [0, 0, 9, 9]}]
    assert all(set(t) == {'part', 'pad', 'to', 'to_pad', 'weight'} for t in c['ties'])
    assert c['distances'] == [{'a': ['R1', 'R2'], 'b': ['L1'], 'mm': 4, 'soft': True}]        # both chips are too small for free space round them


def test_big_chips_get_room_for_their_tracks_and_their_own_parts_keep_a_smaller_distance():
    pads = [(str(i + 1), 'N%d' % i if i else '+3V3', '', -5 if i < 24 else 5, (i % 24) * .5 - 6) for i in range(48)]
    text = board(fp('U1', 'BIG', 30, 30, pads), two('C1', '100nF', 1, 1, '+3V3', 'GND'), two('R1', '10k', 9, 9, 'N1', 'GND')); P = cluster.Parts(text); s = cluster.propose(text); c = solver.constraint_file(s, P, .2, .2, moat=1, own_gap=1.2)
    assert any('R1' in g['refs'] for g in s['clusters'])           # of the chip's group, but not tied to a supply pin: it keeps the full distance
    d, near = c['distances']; assert near == {'a': ['U1'], 'b': ['C1'], 'mm': 1.2, 'soft': True}; assert d['a'] == ['U1'] and d['b'] == '*' and d['except'] == ['C1'] and d['soft'] and d['mm'] == pytest.approx(24 * .4 / 2 * .6, abs=.01)
    assert solver.constraint_file(cluster.propose(text), P, .2, .2, moat=0)['distances'] == []


def v(kind, *items, sev='error'): return {'type': kind, 'severity': sev, 'description': kind, 'items': [{'description': i, 'pos': {'x': 1, 'y': 2}} for i in items]}


def test_only_faults_the_placer_could_cause_count():
    rep = {'violations': [v('courtyards_overlap', 'Footprint C1', 'Footprint U1'), v('courtyards_overlap', 'Footprint J1', 'Footprint U1'), v('clearance', 'Pad 1 [A] of U1 on F.Cu', 'Pad 2 [B] of U1 on F.Cu'),
                          v('copper_edge_clearance', 'Segment on Edge.Cuts', 'Pad 1 [A] of C1 on F.Cu'), v('silk_overlap', 'Footprint C1', 'Footprint U1'), v('courtyards_overlap', 'Footprint C1', 'Footprint U1', sev='warning')]}
    got = gate.faults(rep, {'C1'}); assert [(f['kind'], f['refs']) for f in got] == [('courtyards_overlap', ['C1', 'U1']), ('copper_edge_clearance', ['C1'])]
    assert len(gate.faults(rep)) == 3 and got[0]['x'] == 1


def test_a_part_put_down_beside_the_board_is_a_fault():
    b = kicad_text.Board(board(MCU, two('C1', '100nF', 95, 20, '+3V3', 'GND'), two('C2', '100nF', 90, 20, '+3V3', 'GND'))); f = gate.off_board(b, {'C1', 'U1'})
    assert [x['refs'] for x in f] == [['C1']] and len(gate.off_board(b)) == 2
    assert review.rows({'faults': f, 'findings': []})[0]['text'] == 'C1: not on the board'


def test_between_two_boards_in_one_file_is_not_on_a_board():
    extra = '(gr_rect (start 40.7 52.5) (end 41.3 53.5) (layer "Edge.Cuts"))\n(gr_rect (start 100 0) (end 180 60) (layer "Edge.Cuts"))\n(gr_circle (center 40 40) (end 45 40) (layer "Edge.Cuts"))\n'
    b = kicad_text.Board(board(*(two(r, '1k', x, y, 'A', 'B') for r, x, y in (('R1', 20, 20), ('R2', 90, 20), ('R3', 140, 20), ('R4', 40, 40), ('R5', 140, 70), ('R6', 41, 53))), extra=extra))
    assert [f['refs'][0] for f in gate.off_board(b)] == ['R2', 'R4', 'R5']


def test_findings_name_what_is_missed():
    s = cluster.propose(FULL, {'placement': {'rooms': [{'name': 'left', 'refs': ['L1'], 'rect': [0, 0, 30, 60]}], 'separations': [{'a': ['U1'], 'b': ['Y1'], 'mm': 10}]}})
    f = gate.findings(FULL, s); k = {(x['kind'], tuple(x['refs'])) for x in f}
    assert ('tie', ('C2', 'U1')) in k                                                # 30 mm from its supply pin
    assert ('room', ('L1',)) in k and ('separation', ('U1', 'Y1')) in k
    assert all(x['hard'] for x in f if x['kind'] in ('room',) or x['refs'] == ['U1', 'Y1']) and not any(x['hard'] for x in f if x['kind'] == 'tie')
    assert not any('L1' in x['refs'] for x in gate.findings(FULL, s, movable={'C2'}))


def cand(faults=0, hard=0, open_=0, soft=0, length=1., vias=1):
    r = {'faults': [{}] * faults, 'findings': [{'hard': True}] * hard + [{'hard': False}] * soft, 'open': open_, 'length_mm': length, 'vias': vias}; r['key'] = gate.key(r); return r


def ruled(part, **rules): return part.replace('(property "Value"', ''.join('(property "%s" "%s" (at 0 0)) ' % kv for kv in rules.items()) + '(property "Value"', 1)


def facts(text, **extra):
    """What the worker's auditgeom says of a board, near enough."""
    b = kicad_text.Board(text); box = gate.pad_boxes(b)
    return {'outline_segments': [list(s) for s in gate.outline(b)], 'footprints': [dict({'ref': f['ref'], 'fpid': f['lib'], 'value': f['value'], 'x': f['x'], 'y': f['y'], 'rot': f['rot'], 'flipped': f['side'] == 'bottom', 'properties': f['rules'], 'zones': [], 'courtyard': list(box[f['ref']]), 'pads': [{k: p[k] for k in ('num', 'net', 'x', 'y')} for p in f['pads']]}, **extra.get(f['ref'], {})) for f in b.footprints]}


def test_library_rules_are_judged_and_count_as_broken_rules():
    t = board(ruled(MCU, AIRuleDecapMm='1.5', AIRuleEdgeClearanceMm='30'), two('C1', '100nF', 22, 24, '+3V3', 'GND'), two('R9', '1k', 60, 40, 'SIG', 'X')); b = kicad_text.Board(t)
    zone = {'zones': [{'layers': ['F.Cu'], 'keepout': {'tracks': True}, 'outline': [[55, 35], [65, 35], [65, 45], [55, 45]]}]}
    f = gate.rule_findings(b, facts(t, U1=zone), {}); assert {x['kind']: x['refs'] for x in f} == {'keepout': ['R9', 'U1'], 'decap': ['C1', 'U1'], 'edge': ['U1']} and all(x['hard'] for x in f)
    assert [r['level'] for r in review.rows({'faults': [], 'findings': f})] == ['broken'] * 3
    assert [x['kind'] for x in gate.rule_findings(b, facts(t, U1=zone), {}, {'R9'})] == ['keepout'], 'only what the placer moved'
    back = t.replace('(footprint "L:P" (layer "F.Cu") (at 60 40)', '(footprint "L:P" (layer "B.Cu") (at 60 40)'); assert 'keepout' not in {x['kind'] for x in gate.rule_findings(kicad_text.Board(back), facts(back, U1=zone), {})}, 'the other side is free'


def test_library_rules_steer_the_placer(tmp_path):
    t = board(ruled(MCU, AIRuleDecapMm='1.5', AIRuleEdgeClearanceMm='4'), two('C1', '100nF', 22, 24, '+3V3', 'GND')); b = kicad_text.Board(t); p = tmp_path / 'b.kicad_pcb'; p.write_text(t, encoding='utf-8')
    _lib, rules = gate.library(str(p), b); assert rules['U1'] == {'AIRuleDecapMm': '1.5', 'AIRuleEdgeClearanceMm': '4'}
    tie = next(x for x in cluster.propose(t, None, rules)['ties'] if x['part'] == 'C1'); assert tie['max_mm'] == 1.5 and 'library rule' in tie['why']
    assert flow.edge_rooms(b, rules, set())[0]['rect'] == [4, 4, 76, 56] and flow.edge_rooms(b, rules, {'U1'}) == [] and flow.edge_rooms(b, {'U1': {'AIRuleEdgeClearanceMm': '28'}}, set()) == []


def test_the_audit_runs_only_where_there_are_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, 'drc', lambda *a, **k: {}); ran = []; monkeypatch.setattr(gate, 'audit_facts', lambda p, w: ran.append(p) or {'footprints': []}); spec = cluster.propose(board(MCU))
    for part, n in ((MCU, 0), (ruled(MCU, AIRuleDecapMm='2'), 1)):
        p = tmp_path / 'b.kicad_pcb'; p.write_text(board(part), encoding='utf-8'); gate.judge(str(p), spec, str(tmp_path), {}, route=False); assert len(ran) == n


def test_a_big_board_gets_the_same_number_of_moves_not_more():
    assert flow.search(10) == flow.search(80) == 10 and flow.search(160) == 5 and flow.search(0) == 10


def test_the_ranking_puts_faults_before_routing_before_wishes():
    assert gate.best([cand(faults=1), cand(hard=1), cand(open_=3), cand(open_=1, soft=9), cand(open_=1, soft=2)]) == 4
    assert gate.best([cand(soft=1, length=192), cand(soft=3, length=108), cand(soft=2, length=122), cand(soft=9, length=100)]) == 1
    fit = [cand(faults=157, open_=25), cand(faults=178), cand(faults=183), cand(faults=230)]
    assert gate.order(fit) == [1, 2, 0, 3], 'where nothing fits, a few more overlaps do not outweigh a connection; many do'
    assert gate.best([cand(faults=0, open_=9), cand(faults=1)]) == 0 and gate.best([cand(faults=4, open_=9), cand(faults=5), cand(faults=6)]) == 1, 'a placement without faults still comes first'
    assert gate.best([cand(open_=None), cand(open_=50)]) == 1 and gate.best([cand(length=5), cand(length=4), cand(length=4)]) == 1 and gate.best([]) is None


@pytest.fixture
def placed(tmp_path, monkeypatch):
    b = tmp_path / 'b.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); (tmp_path / 'b.kicad_pro').write_text('{}')
    exe = write_fake_exe(str(tmp_path / 'tracemaker-place'), PLACER)
    monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [], 'unconnected_items': []})
    monkeypatch.setattr(gate, 'probe', lambda board, out, cfg, *a: {'vias': 1, 'length_mm': float(kicad_text.Board(open(board, encoding='utf-8').read()).by_ref()['C2']['x'])})
    return b, lambda **k: flow.place(str(b), None, {'placer_path': exe}, str(tmp_path / 'work'), log=lambda s: None, **k)


def test_the_flow_picks_the_best_try_and_leaves_the_board_alone(placed):
    b, run = placed; r = run(seeds=(2, 1, 9))
    assert r['seed'] == 1 and len(r['candidates']) == 2 and len(r['errors']) == 1 and 'no room' in r['errors'][0]
    assert [m['ref'] for m in r['moved']] == ['C2'] and r['moved'][0]['x'] == 21 and r['moved'][0]['x0'] == 40
    assert b.read_text(encoding='utf-8') == FULL and r['removed_copper'] == 2                     # the locked via stays
    out = kicad_text.Board(open(r['placed'], encoding='utf-8').read()); assert not out.tracks() and len(out.vias) == 1
    json.dumps(r)


def test_many_tries_get_a_short_route_and_the_best_few_a_long_one(placed, monkeypatch):
    _b, run = placed; asked = []; left = {(21, 45): 4, (22, 45): 3, (23, 45): 2, (24, 45): 9, (21, 300): 0, (22, 300): 1, (23, 300): 2, (24, 300): 0}
    def probe(board, out, cfg, t, *a): x = kicad_text.Board(open(board, encoding='utf-8').read()).by_ref()['C2']['x']; asked.append((int(x), t)); return {'vias': 1, 'length_mm': 1.0}
    monkeypatch.setattr(gate, 'probe', probe)
    monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [], 'unconnected_items': [{}] * (left[asked[-1]] if 'probe' in out else 0)})
    r = run(seeds=(1, 2, 3, 4), finals=2, quick_s=45); assert asked == [(21, 45), (22, 45), (23, 45), (24, 45), (23, 300), (22, 300)]
    assert (r['seed'], r['open']) == (2, 1) and [c.get('short_open') for c in r['candidates']] == [None, 3, 2, None]
    left[(24, 45)] = 0; asked.clear(); assert run(seeds=(1, 2, 3, 4), finals=2, quick_s=45)['seed'] == 4 and len(asked) == 4      # complete: no longer route needed
    asked.clear(); run(seeds=(1, 2), finals=2); assert {t for _x, t in asked} == {300}                                           # few tries: the long route at once


def test_the_best_few_are_routed_fully_until_one_is_complete(placed, monkeypatch):
    _b, run = placed; asked = []; open_ = {21: 3, 22: 2, 23: 4, 24: 9}; done = {22: 2, 21: 1, 23: 0, 24: 0}; x = lambda p: int(kicad_text.Board(open(p, encoding='utf-8').read()).by_ref()['C2']['x']); at = []
    def probe(board, *a): at.append(x(board)); return {'vias': 1, 'length_mm': 1.0}
    monkeypatch.setattr(gate, 'probe', probe); monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [], 'unconnected_items': [{}] * (open_[at[-1]] if 'probe' in out else 0)})
    def full(board, cfg, until, log):
        asked.append(x(board))
        if done[asked[-1]] is None: raise RuntimeError('no engine')
        t = open(board, encoding='utf-8').read(); o = board + '.routed'; open(o, 'w', encoding='utf-8').write(t.rstrip()[:-1] + '(segment (start 1 1) (end 2 1) (width 0.2) (layer "F.Cu") (net 1)))'); return {'full_open': done[asked[-1]], 'full_copper': 0, 'routed': o}
    monkeypatch.setattr(flow, 'nudge', lambda r, *a: nudged.append((r['seed'], r['full_open'])) or {}); nudged = []
    monkeypatch.setattr(flow, 'route_fully', full); tries = (1, 2, 3, 4)
    r = run(seeds=tries); assert not asked and r['seed'] == 2 and r['full_open'] is None and 'test route' in review.headline(r) and not kicad_text.Board(open(r['placed'], encoding='utf-8').read()).tracks()                                        # only when asked for
    r = run(seeds=tries, full=4); assert asked == [22, 21, 23] and (r['seed'], r['full_open']) == (3, 0) and kicad_text.Board(open(r['placed'], encoding='utf-8').read()).tracks() and 'fully routed' in review.headline(r)         # the best first, and no more after the first complete one
    assert [c.get('full_open') for c in r['candidates']] == [1, 2, 0, None] and not nudged
    asked.clear(); r = run(seeds=tries, full=2); assert asked == [22, 21] and (r['seed'], r['full_open']) == (1, 1) and nudged == [(1, 1), (2, 2)]               # none complete: the one with the fewest open; parts are moved on that first, then on the next
    until = []; now = [1000.]
    def late(board, cfg, stop, log): now[0] = stop + 5; return full(board, cfg, stop, log)
    with monkeypatch.context() as m:                                                                                              # a full route that ran past its limit: moving parts has its own time
        m.setattr(flow, 'nudge', lambda r, cfg, stop, log: until.append(stop) or {'full_open': 0, 'nudged': [{'ref': 'C2'}], 'board': r['board'], 'routed': r['routed']})
        m.setattr(flow, 'route_fully', late); m.setattr(flow.time, 'time', lambda: now[0]); r = run(seeds=tries, full=2, full_s=60)
    assert until == [1065. + flow.pipeline.NUDGE_S] and (r['seed'], r['full_open'], r['nudged']) == (2, 0, [{'ref': 'C2'}])
    done[22] = None; asked.clear(); r = run(seeds=tries, full=2); assert r['seed'] == 1 and 'no engine' in ' '.join(r['errors'])  # one that fails costs nothing
    open_[22] = 0; asked.clear(); r = run(seeds=tries, full=4); assert not asked and r['seed'] == 2                              # the test route was complete: nothing to find out


def test_a_pin_the_parts_round_it_shut_in_counts_as_a_broken_rule(tmp_path, monkeypatch):
    p = tmp_path / 'b.kicad_pcb'; p.write_text(FULL, encoding='utf-8'); b = kicad_text.Board(FULL); pad = b.by_ref()['U1']['pads'][0]; pin = 'U1.' + pad['num']
    rep = lambda *e: {'why_open': {'proved': [{'pin': q, 'walls': w} for q, w in e]}}
    f = gate.walled(b, rep((pin, ['U1.2', 'C2.2', 'a hole', 'R1.1', 'C2.1']), (pin, ['C2.2'])), {'C2'}); assert [(x['kind'], x['refs'], x['hard'], x['x'], x['y']) for x in f] == [('walled', ['U1', 'C2', 'R1'], True, pad['x'], pad['y'])]
    assert not gate.walled(b, rep((pin, ['U1.2', 'GND track'])), None) and not gate.walled(b, rep((pin, ['C2.2'])), {'C3'}) and not gate.walled(b, {}, None) and not gate.walled(b, None)          # its own part, nothing of ours to move, no report
    text = [r['text'] for r in review.rows({'faults': [], 'findings': f})]; assert text == ['pin %s of U1 has no way out: C2 and R1 shut it in, so it cannot be connected before a part moves' % pad['num']]
    def probe(board, out, *a): open(out + '.json', 'w', encoding='utf-8').write(json.dumps(rep((pin, ['C2.2'])))); return {'vias': 1, 'length_mm': 1.0}
    left = [2]; monkeypatch.setattr(gate, 'probe', probe); monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [], 'unconnected_items': [{}] * (left[0] if 'probe' in out else 0)})
    spec = {'ties': [], 'rooms': [], 'clusters': [], 'anchors': [], 'separations': []}
    r = gate.judge(str(p), spec, str(tmp_path), {}); assert r['key'][1:3] == (1, 2); left[0] = 0; assert gate.judge(str(p), spec, str(tmp_path), {})['key'][1:3] == (0, 0)


def test_a_full_route_is_auto_itself_on_a_copy(tmp_path, monkeypatch):
    from ai_router import orchestrator, pipeline
    b = tmp_path / 'placed.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); (tmp_path / 'placed.kicad_pro').write_text('{}'); got = {}
    monkeypatch.setattr(pipeline, 'Pipeline', lambda cfg, board, log: got.update(cfg=cfg, board=board) or 'pipe')
    monkeypatch.setattr(orchestrator, 'run_auto', lambda cfg, pipe, log: {'final_board': 'f', 'no_tracks_on': 'In1.Cu', 'gate': {'unconnected_total': 1, 'copper_violations': 7}})
    assert flow.route_fully(str(b), {'mode': 'llm', 'route_open_only': True}, 99.) == {'full_open': 1, 'full_copper': 7, 'routed': 'f', 'law': 'In1.Cu', 'ledgers': ['ledger.json']}
    assert got['cfg'] == {'mode': 'auto', 'strip_existing': True, 'route_open_only': False, 'deadline_epoch': 99.} and got['board'] != str(b) and os.path.isfile(got['board'][:-3] + 'pro') and b.read_text(encoding='utf-8') == FULL
    monkeypatch.setattr(orchestrator, 'run_auto', lambda *a: {'final_board': 'f', 'gate': {}})
    with pytest.raises(RuntimeError): flow.route_fully(str(b), {})


def test_each_further_try_starts_from_another_arrangement_of_the_big_parts(placed, tmp_path):
    A = flow.arrangement
    assert [A(s, []) for s in (1, 2, 3, 101, 102)] == [0, 1, 2, 0, 24] and [A(s, ['U1']) for s in (1, 2, 101, 102)] == [0, 1, 0, 1]
    class E:
        path = write_fake_exe(str(tmp_path / 'new-place'), '#!/usr/bin/env python3\nprint("--constraints --arrange --flip")')
        def __init__(self): self.got = []
        def run(self, src, cons, out, seed=1, scratch=True, extra=()): self.got.append(list(extra)); open(out, 'w', encoding='utf-8').write(open(src, encoding='utf-8').read()); return dict({'legal': True, 'placement': []}, **({'arrange': {'index': int(extra[-1])}} if '--arrange' in extra else {}))
    _b, run = placed; e = E(); r = run(seeds=(1, 2, 3), engine=e); assert e.got == [[], ['--arrange', '1'], ['--arrange', '2']] and [c['arrangement'] for c in r['candidates']] == [0, 1, 2]
    e.got.clear(); run(seeds=(1, 2), engine=e, scratch=False); assert e.got == [[], []]                                          # improving a placement keeps its big parts
    e.got.clear(); run(seeds=(2,), engine=e, both_sides=True); assert e.got[0][0] == '--flip' and e.got[0][-2:] == ['--arrange', '1']
    E.path = write_fake_exe(str(tmp_path / 'older-place'), '#!/usr/bin/env python3\nprint("--constraints")'); e.got.clear(); run(seeds=(2,), engine=e); assert e.got == [[]]


def test_the_ways_out_of_the_pins_are_kept_open_where_the_placer_can(tmp_path):
    body = '#!/usr/bin/env python3\nimport json, sys\nif "--help" in sys.argv: print("--constraints%s")\nelse:\n    a = sys.argv; open(a[a.index("-o") + 1], "w").close(); json.dump({"argv": a}, open(a[a.index("--json") + 1], "w"))\n'
    for name, flag, want in (('new', ' --exits', True), ('old', '', False)):
        got = solver.EnginePlacer(write_fake_exe(str(tmp_path / name), body % flag), effort=3.5).run('b', {}, str(tmp_path / (name + '.kicad_pcb')))['argv']
        assert ('--exits' in got) == want and got[got.index('--effort') + 1] == '3.5' and (not want or got[got.index('--exits') + 1] == str(solver.EXITS))


def test_both_sides_only_when_asked_and_never_for_what_faces_the_user(placed, tmp_path):
    P = cluster.Parts(board(MCU, two('LED1', 'red', 10, 10, 'A', 'B'), two('C1', '100nF', 22, 24, '+3V3', 'GND'), two('J1', 'plug', 50, 10, 'A', 'B'), two('SW1', 'key', 50, 30, 'A', 'B'), two('R1', '1k', 60, 40, 'A', 'B')))
    assert flow.stay_on_side({'rooms': [{'refs': ['R1'], 'side': 'top'}, {'refs': ['C1']}]}, P) == ['J1', 'LED1', 'R1', 'SW1']
    class E:
        def __init__(self): self.got = []
        def run(self, src, cons, out, seed=1, scratch=True, extra=()): self.got.append(list(extra)); open(out, 'w', encoding='utf-8').write(open(src, encoding='utf-8').read()); return {'legal': True, 'placement': []}
    _b, run = placed; e = E(); run(seeds=(1,), engine=e); run(seeds=(1,), engine=e, both_sides=True); assert e.got[0] == [] and e.got[1][0] == '--flip'
    old = write_fake_exe(str(tmp_path / 'old-place'), '#!/usr/bin/env python3\nprint("--constraints")')
    with pytest.raises(solver.SolverError, match='both sides'): solver.side_flags(solver.EnginePlacer(old), [])


PANEL = '(gr_line (start 0 0) (end 38 0) (layer "Edge.Cuts"))(gr_line (start 38 0) (end 38 {n}) (layer "Edge.Cuts"))(gr_line (start 38 {n}) (end 42 {n}) (layer "Edge.Cuts"))(gr_line (start 42 {n}) (end 42 0) (layer "Edge.Cuts"))(gr_line (start 42 0) (end 80 0) (layer "Edge.Cuts"))' \
        '(gr_line (start 80 0) (end 80 60) (layer "Edge.Cuts"))(gr_line (start 80 60) (end 0 60) (layer "Edge.Cuts"))(gr_line (start 0 60) (end 0 0) (layer "Edge.Cuts"))'


def halves(cut=55, bridge='', j2=70):
    """Two circuits of five parts, all parts of both in a heap, each with a locked connector on its half; the board is 60 mm high and `cut` mm of that are cut in the middle."""
    P = [two('J%d' % k, 'plug', x, 10, 'A%d' % k, 'G%d' % k, locked=True) for k, x in ((1, 5), (2, j2))]
    P += [two('R%d%d' % (k, i), '1k', 100, 30, 'A%d' % k, 'G%d' % k) for k in (1, 2) for i in range(4)] + ([two('R9', '0', 100, 30, 'G1', 'G2')] if bridge else [])
    return cluster.Parts(board(*P).replace('(gr_rect (start 0 0) (end 80 60) (layer "Edge.Cuts"))', PANEL.format(n=cut)))


def test_separate_circuits_on_a_panel_stay_on_their_own_piece():
    r = flow.panel_rooms(halves(), {'J1', 'J2'}); assert [m['refs'] for m in r] == [['R%d%d' % (k, i) for i in range(4)] for k in (1, 2)]
    (a, _y, b, _z), (c, _u, d, _v) = r[0]['rect'], r[1]['rect']; assert a == 0 and 38 <= b == c <= 42 and d == 80
    assert flow.panel_rooms(halves(bridge='yes'), {'J1', 'J2'}) == []            # one part joins them: one circuit
    assert flow.panel_rooms(halves(cut=5), {'J1', 'J2'}) == []                   # one solid board
    assert flow.panel_rooms(halves(), {'J1'}) == []                              # nothing says where the second one belongs
    assert flow.panel_rooms(halves(j2=8), {'J1', 'J2'}) == []                    # both on the same piece


def test_a_part_in_two_rooms_gets_what_they_share():
    got = flow.join_rooms([{'name': 'a', 'refs': ['U1', 'U2'], 'rect': [0, 0, 50, 50]}], [{'name': 'half', 'refs': ['U1', 'R1'], 'rect': [40, 0, 80, 60]}])
    assert got == [{'name': 'a', 'refs': ['U1'], 'rect': [40, 0, 50, 50]}, {'name': 'a', 'refs': ['U2'], 'rect': [0, 0, 50, 50]}, {'name': 'half', 'refs': ['R1'], 'rect': [40, 0, 80, 60]}]


def test_modules_without_a_courtyard_must_not_lie_on_each_other():
    module = lambda ref, x, y, rot=0, **k: fp(ref, 'module', x, y, [(str(i), 'N%d' % i, '', -7 if i < 6 else 7, (i % 6) * 2.5 - 6) for i in range(12)], rot=rot, yard=False, **k)
    on = lambda *p: [f['refs'] for f in gate.bodies(kicad_text.Board(board(*p)))]
    assert on(module('U1', 20, 20), module('U2', 24, 23)) == [['U1', 'U2']] and on(module('U1', 20, 20), two('R1', '1k', 20, 20, 'A', 'B')) == [['R1', 'U1']]
    assert on(module('U1', 20, 20), module('U2', 50, 20)) == [] and on(module('U1', 20, 20), module('U2', 34.6, 20)) == []      # apart; side by side
    a = math.radians(35); u, v = 15 * math.cos(a), -15 * math.sin(a)                                                              # turned by 35 degrees, side by side along the turned axis
    assert on(module('U1', 30, 30, 35), module('U2', 30 + u, 30 + v, 35)) == [] and on(module('U1', 30, 30, 35), module('U2', 30 + u / 2, 30 + v / 2, 35)) == [['U1', 'U2']]
    assert gate.bodies(kicad_text.Board(board(module('U1', 20, 20), module('U2', 24, 23))), {'R1'}) == []                         # neither was moved


def test_the_review_says_when_parts_did_not_fit_or_changed_side():
    f = {'kind': 'off_board', 'refs': ['R9'], 'text': '', 'x': 0, 'y': 0}; t = [x['text'] for x in review.rows({'faults': [f], 'findings': []})]; assert 'both sides' in t[-1]
    full = {'faults': [], 'findings': [], 'packed': True, 'open': 3}; assert 'only just fit' in review.rows(full)[-1]['text']
    assert not review.rows(dict(full, open=0)) and not review.rows(dict(full, both_sides=True)) and not review.rows(dict(full, packed=False))
    r = {'faults': [f], 'findings': [], 'both_sides': True, 'moved': [{'ref': 'C1', 'side0': 'top', 'side': 'bottom'}, {'ref': 'C2', 'side0': 'top', 'side': 'top'}]}; t = [x['text'] for x in review.rows(r)]; assert t[-1] == '1 part went to the other side of the board (C1)'


def test_parts_the_user_keeps_do_not_move(placed):
    _b, run = placed; assert run(seeds=(1,), keep=['C2'])['moved'] == []
    with pytest.raises(ValueError, match='C99'): run(seeds=(1,), keep=['C99'])


def test_no_placement_is_an_error_and_an_old_placer_is_named(placed, tmp_path):
    _b, run = placed
    with pytest.raises(RuntimeError, match='no placement came out.*no room'): run(seeds=(9,))
    old = write_fake_exe(str(tmp_path / 'old-place'), '#!/usr/bin/env python3\nprint("--mode")')
    with pytest.raises(solver.SolverError, match='too old'): solver.EnginePlacer(old)
    with pytest.raises(solver.SolverError, match='needs the program'): solver.EnginePlacer('')


def test_a_check_that_did_not_run_is_not_a_clean_one(tmp_path):
    cli = write_fake_exe(str(tmp_path / 'kicad-cli'), '#!/usr/bin/env python3\nimport sys; sys.exit("broken")')
    with pytest.raises(RuntimeError, match='could not check'): gate.drc(str(tmp_path / 'b.kicad_pcb'), str(tmp_path / 'o.json'), cli)


# ------------------------------------------------------------ the review

@pytest.fixture
def rev(placed, tmp_path):
    b, _run = placed; r = review.Review(str(b), None, str(tmp_path / 'review')); exe = str(tmp_path / 'tracemaker-place') + ('.cmd' if os.name == 'nt' else '')
    return b, r, lambda tries=1: r.add(r.run_here({'placer_path': exe}, tries, True, log=lambda s: None))


def test_the_review_loop_keeps_what_the_user_likes(rev):
    b, r, go = rev; go(); assert [m['ref'] for m in r.last['moved']] == ['C2'] and r.source()[0] == r.last['unrouted'] != str(b)
    assert review.headline(r.last).startswith('1 part placed \u00b7 no placement faults \u00b7 the test route completed')
    assert r.nearest(21, 26) == 'C2' and r.nearest(79, 59) is None
    assert r.toggle('C2') and r.source()[1] == ['C2']
    x = go(); assert x['seed'] == 101 and [m['x'] for m in x['moved']] == [21] and not r.toggle('C2')       # still counted against the user's board
    assert r.back()['seed'] == 1 and r.back()['seed'] == 1


def test_saving_makes_a_new_board_and_never_overwrites(rev):
    b, r, go = rev
    with pytest.raises(ValueError): r.save()
    (b.parent / 'b.ai-router-intent.json').write_text('{"version": 2}'); go(); d = r.save(); assert os.path.basename(d) == 'b-placed.kicad_pcb' and b.read_text(encoding='utf-8') == FULL
    assert sorted(f for f in os.listdir(b.parent) if f.startswith('b-placed')) == ['b-placed.ai-router-intent.json', 'b-placed.kicad_pcb', 'b-placed.kicad_pro']
    assert os.path.basename(r.save()) == 'b-placed-2.kicad_pcb'


def test_rows_are_in_plain_words_worst_first():
    res = {'faults': [{'kind': 'courtyards_overlap', 'refs': ['C1', 'U1'], 'x': 1, 'y': 2, 'text': 'x'}], 'findings': gate.findings(FULL, cluster.propose(FULL, {'placement': {'rooms': [{'name': 'left', 'refs': ['L1'], 'rect': [0, 0, 30, 60]}]}}))}
    r = review.rows(res); assert [x['level'] for x in r[:2]] == ['fault', 'broken'] and r[0]['text'] == 'C1 and U1: overlap' and r[1]['text'] == 'L1 is outside its area (left)' and r[-1]['level'] == 'wish'
    assert any(x['text'].startswith('C2 is ') and 'mm from U1; up to 3 mm is good (decoupling)' in x['text'] for x in r)


def test_connectors_the_placer_moved_are_pointed_out():
    r = {'faults': [], 'findings': [], 'connectors': ['J1', 'J2']}; n = review.rows(r)[-1]; assert n['level'] == 'note' and n['refs'] == ['J1', 'J2'] and '2 connectors were free' in n['text']
    assert review.rows(dict(r, connectors=[])) == [] and review.rows(dict(r, connectors=['J1']))[0]['text'].startswith('A connector was')


def test_the_picture_and_the_crowding_map():
    p = review.picture(FULL); assert len(p['outline']) == 4 and p['box'] == (0, 0, 80, 60) and p['parts']['U1']['side'] == 'top'
    c = review.crowding(FULL, .4, 2.0); assert (c['nx'], c['ny']) == (40, 30) and len(c['use']) == 1200 and max(c['use']) > 0 and c['use'][-1] == 0


def test_marks_go_on_an_unused_drawing_layer_only():
    t = FULL.replace('(25 "Edge.Cuts" user)', '(25 "Edge.Cuts" user) (39 "User.1" user) (41 "User.2" user)').replace('(segment ', '(gr_line (start 0 0) (end 1 1) (layer "User.1"))\n(segment ', 1)
    out, lay = review.marked_copy(t, [{'x': 5, 'y': 5, 'level': 'fault', 'text': 'x', 'refs': []}], {'x': 0, 'y': 0, 'cell': 2, 'nx': 2, 'ny': 1, 'use': [.1, .9]})
    assert lay == 'User.2' and out.count('(layer "User.2")') == 3 and kicad_text.children(out) and [f['ref'] for f in kicad_text.Board(out).footprints] == [f['ref'] for f in kicad_text.Board(t).footprints]
    assert review.marked_copy(FULL, [], None) == (FULL, None)
