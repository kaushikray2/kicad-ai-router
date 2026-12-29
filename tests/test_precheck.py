# SPDX-License-Identifier: GPL-3.0-or-later
"""The parts check before placement: what stops a part, what is repaired,
and that a part which fails is never placed."""
import json, os, sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_router import kicad_text
from ai_router.place import flow, gate, precheck, review
from fake_exe import write_fake_exe
from place_samples import FULL, MCU, PLACER, board, fp, two

NONE = {'violations': [], 'unconnected_items': []}


@pytest.fixture
def said(monkeypatch):
    """What KiCad reports; tests put their violations in."""
    r = {'violations': [], 'schematic_parity': [], 'asked': []}
    monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: r['asked'].append(k) or {k: r[k] for k in ('violations', 'schematic_parity')}); return r


def rows(tmp_path, text, **k):
    p = tmp_path / 'b.kicad_pcb'; p.write_text(text, encoding='utf-8'); return precheck.check(str(p), **k)


def stop(rs): return [(r['kind'], r['refs'], r['fix']) for r in rs if r['level'] != 'note']


def drawn(*what, pads=((-3, 0), (3, 0)), hole=False, rot=0, at=(20, 20), side='F'):
    """A part without courtyard; what: 'Fab' or 'SilkS' with a box."""
    return '(footprint "L:M" (layer "%s.Cu") (at %g %g %g) (property "Reference" "U9" (at 0 0)) %s %s)\n' % (side, *at, rot, ' '.join('(fp_rect (start %g %g) (end %g %g) (stroke (width 0.1) (type solid)) (layer "%s.%s"))' % (*b, side, l) for l, b in what),
        ' '.join('(pad "%d" %s rect (at %g %g %g) (size 1 1) %s(layers "%s") (net "N%d"))' % (i, 'thru_hole' if hole else 'smd', x, y, rot, '(drill 0.6) ' if hole else '', '*.Cu' if hole else side + '.Cu', i % 2) for i, (x, y) in enumerate(pads))) + two('R1', '1k', 60, 40, 'N0', 'N1')


def test_a_board_whose_parts_are_complete_passes(tmp_path, said):
    r = rows(tmp_path, FULL); assert stop(r) == [] and [x['kind'] for x in r] == ['no_schematic', 'no_datasheet'] and said['asked'] == [{'refill': False}]


def test_a_missing_courtyard_is_drawn_round_body_and_pads(tmp_path, said):
    t = board(drawn(('Fab', (-2, -4, 2, 4)))); r = rows(tmp_path, t); assert stop(r) == [('no_courtyard', ['U9'], True)]
    new, done = precheck.repair(t, r); assert done == ['U9'] and stop(rows(tmp_path, new)) == []
    f = kicad_text.Board(new).by_ref()['U9']; b = kicad_text.Board(new); assert precheck.shape(b, f)['courtyard'] == (-3.75, -4.25, 3.75, 4.25)
    q = precheck.courtyard(kicad_text.Board(t), kicad_text.Board(t).by_ref()['U9']); assert len(q) == 12 and (-3.75, -.75) in q and (-2.25, -4.25) in q       # the pads stick out; the corners stay free
    assert new.replace(new[new.index('(fp_poly'):new.index('\n', new.index('(fp_poly')) + 1], '') == t                                                             # nothing else changed


@pytest.mark.parametrize('rot,side', [(0, 'B'), (90, 'F'), (37, 'F'), (37, 'B')])
def test_the_courtyard_turns_with_the_part_and_is_on_its_side(tmp_path, said, rot, side):
    t = board(drawn(('SilkS', (-2, -4, 2, 4)), rot=rot, side=side)); new, _d = precheck.repair(t, rows(tmp_path, t)); b = kicad_text.Board(new); assert '(layer "%s.CrtYd")' % side in new
    assert precheck.shape(b, b.by_ref()['U9'])['courtyard'] == pytest.approx((-3.75, -4.25, 3.75, 4.25), abs=.002)


def test_a_part_whose_size_nobody_knows_is_not_guessed(tmp_path, said):
    r = rows(tmp_path, board(drawn(hole=True))); assert stop(r) == [('no_size', ['U9'], False)] and 'footprint editor' in r[0]['text'] and precheck.unfit(r) == ['U9']
    assert stop(rows(tmp_path, board(drawn(('SilkS', (0, 0, .2, .2)), hole=True)))) == [('no_size', ['U9'], False)]                    # a pin 1 mark is no body
    assert stop(rows(tmp_path, board(drawn()))) == [('no_courtyard', ['U9'], True)]                                                    # a chip resistor lies between its pads
    assert stop(rows(tmp_path, board(drawn(hole=True, pads=((0, 0),))))) == [('no_courtyard', ['U9'], True)]                          # one pad: a test point or a hole


def test_what_stays_in_place_is_not_judged(tmp_path, said):
    t = board(drawn(hole=True)); assert stop(rows(tmp_path, t, keep=['U9'])) == [] and stop(rows(tmp_path, t.replace('"L:M" (layer', '"L:M" (locked yes) (layer'))) == []


def test_a_board_that_cannot_be_placed_at_all(tmp_path, said):
    assert stop(rows(tmp_path, FULL.replace('(gr_rect', '(gr_text'))) == [('no_outline', [], False)]
    assert stop(rows(tmp_path, board(two('R1', '1k', 5, 5, '', '')))) == [('no_nets', [], False)] and stop(rows(tmp_path, board())) == [('nothing', [], False)]
    r = rows(tmp_path, board()); assert precheck.settle(r, True, ['R1']) == r[:1], 'no answer of the user gets round it'


def test_one_name_for_two_parts_and_a_part_larger_than_the_board(tmp_path, said):
    r = rows(tmp_path, board(MCU, two('C1', '1u', 9, 9, 'A', 'B'), two('C1', '1u', 30, 9, 'A', 'B'))); assert stop(r) == [('duplicate_footprints', ['C1'], False)]
    assert stop(rows(tmp_path, board(fp('J9', 'x', 40, 30, [('1', 'A', '', -60, 0), ('2', 'B', '', 60, 0)])))) == [('too_big', ['J9'], False)]


def test_what_kicad_finds_in_the_symbols_and_footprints(tmp_path, said, monkeypatch):
    v = lambda k, *items, text='x': {'type': k, 'severity': 'warning', 'description': text, 'items': [{'description': i} for i in items]}
    said['violations'] = [v('malformed_courtyard', 'Footprint C1'), v('shorting_items', 'Pad 1 [A] of U1 on F.Cu', 'Pad 2 [B] of U1 on F.Cu'), v('shorting_items', 'Pad 1 [A] of U1 on F.Cu', 'Pad 2 [B] of C2 on F.Cu'), v('silk_overlap', 'Footprint C2')]
    said['schematic_parity'] = [v('net_conflict', 'Footprint R2', text='No pad found for pin 2 (GND) in schematic'), v('missing_footprint', text='Missing footprint C77 (100nF)'), v('footprint_symbol_mismatch', 'Footprint R1'), v('extra_footprint', 'Footprint L1'), v('extra_footprint', 'Footprint H1')]
    (tmp_path / 'b.kicad_sch').write_text('(kicad_sch)'); monkeypatch.setattr(precheck, '_erc', lambda *a: [{'description': 'Pin not connected'}])
    r = rows(tmp_path, FULL); assert said['asked'] == [{'refill': False, 'parity': True}]
    assert sorted(stop(r)) == [('extra_footprint', ['L1'], False), ('malformed_courtyard', ['C1'], True), ('missing_footprint', ['C77'], False), ('net_conflict', ['R2'], False), ('shorting_items', ['U1'], False)]
    assert precheck.unfit(r) == ['L1', 'R2', 'U1'] and precheck.settle(r, True, ['L1', 'R2', 'U1']) == [] and {x['kind'] for x in r if x['level'] == 'note'} == {'symbol_differs', 'erc', 'no_datasheet'}
    new, done = precheck.repair(FULL, r); assert done == ['C1'] and new.count('CrtYd') == FULL.count('CrtYd') and new.count('fp_poly') == 1       # the broken one is gone


def test_the_datasheet_of_a_part_is_found_on_the_board_or_in_the_schematic(tmp_path, said, monkeypatch):
    p = lambda k, v: '(property "%s" "%s" (at 0 0))' % (k, v); part = lambda *more: board(MCU, drawn(hole=True).replace('(property "Reference"', ' '.join(more) + ' (property "Reference"', 1))
    size = lambda rs: next(r for r in rs if r['kind'] == 'no_size'); none = lambda rs: next((r['refs'] for r in rs if r['kind'] == 'no_datasheet'), [])
    r = rows(tmp_path, part(p('Datasheet', '~'))); assert 'It has no datasheet link' in size(r)['text'] and size(r)['link'] == '' and none(r) == ['U1', 'U9']
    r = rows(tmp_path, part(p('Datasheet', 'https://x.test/a.pdf'))); assert size(r)['text'].endswith('from its datasheet: https://x.test/a.pdf') and size(r)['link'] == 'https://x.test/a.pdf' and none(r) == ['U1']
    for k, v, want in (('MPN', 'ABC-1', 'ABC-1'), ('Manufacturer_Part_Number', 'ABC-2', 'ABC-2'), ('LCSC', 'C123', 'LCSC C123')): assert size(rows(tmp_path, part(p(k, v))))['text'].endswith('the datasheet of ' + want)
    assert 'It has no datasheet' in size(rows(tmp_path, part(p('Mouser Price/Stock', '12'), p('PARTREV', '3'))))['text']
    monkeypatch.setattr(precheck, '_erc', lambda *a: []); sym = lambda ref, more, u: '(symbol (lib_id "x") %s %s (instances (project "b" (path "/1" (reference "%s") (unit 1)))))' % (p('Reference', ref), more, u)
    (tmp_path / 'b.kicad_sch').write_text('(kicad_sch %s (sheet %s))' % (sym('U1', p('Datasheet', 'https://x.test/mcu.pdf'), 'U1'), p('Sheetfile', 'sub.kicad_sch'))); (tmp_path / 'sub.kicad_sch').write_text('(kicad_sch (lib_symbols) %s)' % sym('U5', p('MPN', 'DEEP'), 'U9'))
    r = rows(tmp_path, part()); assert size(r)['text'].endswith('the datasheet of DEEP') and none(r) == []


def test_pads_that_differ_from_the_users_datasheet_library(tmp_path, said, monkeypatch):
    j = {'footprints': [{'ref': 'U1', 'status': 'mismatch', 'issues': [{'message': 'pad 3 is 0.2 mm off'}]}, {'ref': 'U2', 'status': 'ok', 'issues': []}]}; seen = []
    def fake(cmd, **k): seen.append(cmd); open(cmd[cmd.index('--json') + 1], 'w').write(json.dumps(j)); return type('P', (), {'stderr': '', 'stdout': '', 'returncode': 4})()
    monkeypatch.setattr(precheck.subprocess, 'run', fake); r = rows(tmp_path, FULL, engine='tm', references='lib'); assert stop(r) == [('land_pattern', ['U1'], False)] and 'pad 3 is 0.2 mm off' in r[0]['text'] and seen[0][1] == 'footprint-check'
    monkeypatch.setattr(precheck.subprocess, 'run', lambda *a, **k: type('P', (), {'stderr': 'no such library', 'stdout': '', 'returncode': 1})()); r = rows(tmp_path, FULL, engine='tm', references='lib'); assert stop(r) == [] and any('no such library' in x['text'] for x in r)


def test_a_check_that_did_not_run_says_so(tmp_path, monkeypatch):
    def no(*a, **k): raise RuntimeError('no kicad-cli')
    monkeypatch.setattr(gate, 'drc', no); assert ('not_run', 'note') in [(r['kind'], r['level']) for r in rows(tmp_path, FULL)]


@pytest.fixture
def run(tmp_path, monkeypatch):
    exe = write_fake_exe(str(tmp_path / 'tracemaker-place'), PLACER); monkeypatch.setattr(gate, 'drc', lambda *a, **k: NONE); monkeypatch.setattr(gate, 'probe', lambda *a: {'vias': 0, 'length_mm': 1.0})
    def go(text, **k):
        b = tmp_path / 'b.kicad_pcb'; b.write_text(text, encoding='utf-8'); (tmp_path / 'b.kicad_pro').write_text('{}'); return flow.place(str(b), None, {'placer_path': exe}, str(tmp_path / 'work'), seeds=(1,), log=lambda s: None, **k)
    return go


def test_a_part_that_fails_is_never_placed(run, tmp_path):
    t = FULL.replace(FULL[FULL.index('(footprint'):FULL.index('(footprint', 5 + FULL.index('(footprint'))], drawn(hole=True).split('\n')[0] + '\n' + MCU)        # U9: size unknown
    with pytest.raises(precheck.NotReady, match='U9'): run(t)
    with pytest.raises(precheck.NotReady, match='U9'): run(t, fix_parts=True)
    assert not (tmp_path / 'work' / 'seed1').exists(), 'the placer has not been called'
    r = run(t, leave_out=['U9']); src = kicad_text.Board((tmp_path / 'work' / 'input.kicad_pcb').read_text(encoding='utf-8')).by_ref(); out = kicad_text.Board(open(r['placed'], encoding='utf-8').read()).by_ref()
    assert src['U9']['locked'] and not src['C1']['locked'] and not out['U9']['locked'] and (out['U9']['x'], out['U9']['y']) == (20, 20) and r['left_out'] == ['U9']
    assert any(x['level'] == 'part' and 'U9' in x['text'] for x in review.rows(r)); json.dumps(r)


def test_repaired_parts_are_placed_and_named(run, tmp_path):
    t = board(MCU, two('C2', '100nF', 40, 50, '+3V3', 'GND', yard=False))
    with pytest.raises(precheck.NotReady, match='C2'): run(t)
    r = run(t, fix_parts=True); assert r['repaired'] == ['C2'] and r['left_out'] == [] and kicad_text.Board(open(r['placed'], encoding='utf-8').read()).by_ref()['C2']['courtyard']
    assert (tmp_path / 'b.kicad_pcb').read_text(encoding='utf-8') == t and any('library' in x['text'] for x in review.rows(r))


def test_the_window_asks_once_and_remembers(tmp_path, said):
    p = tmp_path / 'b.kicad_pcb'; p.write_text(board(MCU, drawn(hole=True), two('C2', '1u', 40, 50, '+3V3', 'GND', yard=False)), encoding='utf-8'); r = review.Review(str(p), None, str(tmp_path / 'w'))
    bad = r.check({}); assert [(x['kind'], x['refs']) for x in bad] == [('no_size', ['U9']), ('no_courtyard', ['C2'])] and r.settle() and r.fix and r.leave == ['U9'] and r.check({}) == []


def test_a_size_from_the_datasheet_makes_a_part_fit_to_place(run, tmp_path):
    t = board(MCU, drawn(hole=True)); r = run(t, sizes={'U9': (10, 6)}); b = kicad_text.Board(open(r['placed'], encoding='utf-8').read()); assert r['repaired'] == ['U9'] and r['left_out'] == []
    assert precheck.shape(b, b.by_ref()['U9'])['courtyard'] == (-5.25, -3.25, 5.25, 3.25) and not kicad_text.Board(t).by_ref()['U9']['courtyard'] and (tmp_path / 'b.kicad_pcb').read_text(encoding='utf-8') == t
    r = run(t, sizes={'U9': (10, 6, 1, -2)}); b = kicad_text.Board(open(r['placed'], encoding='utf-8').read()); assert precheck.shape(b, b.by_ref()['U9'])['courtyard'] == (-4.25, -5.25, 6.25, 1.25)
    with pytest.raises(precheck.NotReady, match='U9'): run(t, sizes={'U1': (10, 6)})


def test_a_part_that_stays_needs_its_size_too(run, tmp_path, said):
    t = board(MCU, drawn(hole=True).replace('"L:M" (layer', '"L:M" (locked yes) (layer')); r = rows(tmp_path, t); note = next(x for x in r if x['kind'] == 'fixed_no_size'); assert note['level'] == 'note' and note['refs'] == ['U9'] and stop(r) == []
    assert [x['kind'] for x in rows(tmp_path, board(MCU, drawn(hole=True)), keep=['U9'])].count('fixed_no_size') == 1 and not any(x['kind'] == 'fixed_no_size' for x in rows(tmp_path, FULL.replace('"L:P" (layer', '"L:P" (locked yes) (layer')))
    out = run(t, sizes={'U9': (10, 6)}); b = kicad_text.Board(open(out['placed'], encoding='utf-8').read()); u = b.by_ref()['U9']; assert precheck.shape(b, u)['courtyard'] == (-5.25, -3.25, 5.25, 3.25) and u['locked'] and (u['x'], u['y']) == (20, 20) and out['repaired'] == ['U9']


def test_a_size_covers_only_an_unknown_size(run):
    t = board(MCU, drawn(hole=True), two('U9', '1u', 60, 50, 'A', 'B'))                        # its name is used twice: no size repairs that
    with pytest.raises(precheck.NotReady, match='U9'): run(t, sizes={'U9': (10, 6)}, fix_parts=True)


def test_the_middle_of_the_body_is_proposed_from_the_pads():
    at = lambda **k: (lambda b: precheck.centre(b, b.by_ref()['U9']))(kicad_text.Board(board(drawn(hole=True, **k))))
    assert at() == (0, 0) and at(pads=((0, 0), (5, 0))) == (2.5, 0) and at(pads=((0, 0), (5, 0)), rot=90) == (2.5, 0) and at(pads=((4, 4), (8, 4))) == (6, 4)


def test_the_user_is_asked_for_each_footprint_once(tmp_path, said):
    two_u = drawn(hole=True) + drawn(hole=True, at=(50, 20), rot=90).replace('"U9"', '"U8"').replace('"R1"', '"R2"') + drawn(hole=True, at=(50, 50), pads=((0, 0), (5, 0))).replace('"U9"', '"J1"').replace('"R1"', '"R3"').replace('"L:M"', '"L:Plug"')
    p = tmp_path / 'b.kicad_pcb'; p.write_text(board(MCU, two_u), encoding='utf-8'); r = review.Review(str(p), None, str(tmp_path / 'w')); r.check({}); g = r.unsized()
    assert [(q['lib'], sorted(q['refs']), q['centre'], len(q['pads'])) for q in g] == [('L:Plug', ['J1'], (2.5, 0), 2), ('L:M', ['U8', 'U9'], (0, 0), 2)]
    r.sizes = {'U8': [9, 9, 0, 0], 'U9': [9, 9, 0, 0]}; bad = r.bad(); assert [(x['kind'], x['refs']) for x in bad] == [('no_size', ['J1'])] and bad[0]['text'].startswith('J1: no courtyard')
    assert r.settle() and r.leave == ['J1'] and r.check({}) == [] and r.unsized() and r.sizes, 'the answers hold for the next round'
    r.asked = {'J1'}; assert r.unsized() == []
