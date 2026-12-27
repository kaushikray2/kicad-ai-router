# SPDX-License-Identifier: GPL-3.0-or-later
"""Marked pairs and quiet areas reach the main routing pass (refs #326),
and nothing of how they do is left in the board that comes back."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pytest
from ai_router import engineview as V, pipeline as pl

A, B = 'Net-(J5-D+)', 'Net-(J5-D-)'
BOARD = """(kicad_pcb
	(version 20260206)
	(layers
		(0 "F.Cu" signal)
		(2 "B.Cu" signal "Bottom (copper)")
		(5 "F.SilkS" user)
	)
	(footprint "x"
		(property "Value" "Net-(J5-D+)")
		(pad "1" smd rect (net "Net-(J5-D+)") (pinfunction "D+"))
		(pad "2" smd rect (net "Net-(J5-D-)"))
		(pad "3" smd rect (net "odd \\"q\\" ) net"))
	)
	(zone
		(net "GND")
		(name "mine")
		(layers "F.Cu")
	)
)
"""


def _files(tmp_path, dru=None):
    p = tmp_path / 'in.kicad_pcb'
    p.write_bytes(BOARD.encode())
    if dru: (tmp_path / 'in.kicad_dru').write_text(dru)
    return str(p), str(tmp_path / 'view.kicad_pcb')


@pytest.mark.parametrize('a,b,want', [('D+', 'D-', True), ('/USB_P', '/USB_N', True), ('DP1', 'DN1', True), ('D-', 'D+', True),
                                      (A, B, False), ('DP', 'DM', False), ('DP1', 'DN2', False), ('D+', 'D+', False), ('XP', 'YN', False)])
def test_kicads_rule_for_pair_names(a, b, want):
    assert V.is_named_pair(a, b) is want


def test_the_engine_sees_a_pair_and_the_board_comes_back_unchanged(tmp_path):
    p, out = _files(tmp_path, "(version 1)\n(rule u (constraint clearance (min 1mm)) (condition \"A.NetName == 'Net-(J5-D+)'\"))\n")
    v = V.prepare(p, out, [(A, B)], [{'rect': [1, 2, 3, 4], 'allowed': ['GND', A]}])
    s = open(out).read()
    assert '(net "AIRPAIR1+")' in s and '(net "AIRPAIR1-")' in s and V.is_named_pair('AIRPAIR1+', 'AIRPAIR1-')
    assert '(property "Value" "Net-(J5-D+)")' in s, 'only nets are renamed'
    assert '(layers "F.Cu" "B.Cu")' in s and '(name "AIRQUIET1")' in s
    d = open(out[:-3] + 'dru').read()
    assert "A.NetName == 'AIRPAIR1+'" in d and "A.intersectsArea('AIRQUIET1') && A.NetName != 'AIRPAIR1+' && A.NetName != 'GND'" in d, d
    rep = tmp_path / 'r.json'; rep.write_text(json.dumps({'net': 'AIRPAIR1-'}))
    v.restore(out, [str(rep)])
    assert open(out, 'rb').read() == BOARD.encode()
    assert json.loads(rep.read_text()) == {'net': B} and not os.path.exists(out[:-3] + 'dru')


def test_areas_with_the_same_exceptions_share_a_rule(tmp_path):
    p, out = _files(tmp_path)
    v = V.prepare(p, out, [], [{'rect': [k, 2, k + 1, 4], 'allowed': a} for k, a in ((1, ['GND', 'X']), (5, ['X', 'GND']), (9, ['GND']))])
    s, d = open(out).read(), open(out[:-3] + 'dru').read()
    assert v.areas == 3 and s.count('(name "AIRQUIET1")') == 2 and s.count('(name "AIRQUIET2")') == 1 and d.count('(rule ') == 2, d
    v.restore(out)
    assert open(out, 'rb').read() == BOARD.encode()


def test_nothing_to_do_and_names_that_cannot_be_written(tmp_path):
    p, out = _files(tmp_path)
    assert V.prepare(p, out, [('D+', 'D-')], []) is None and not os.path.exists(out)
    v = V.prepare(p, out, [], [{'rect': [1, 2, 3, 4], 'allowed': ["it's"]}, {'rect': [1, 2, 3, 4], 'allowed': ['GND']}])
    assert (v.areas, v.skipped) == (1, 1)
    # a net can be in one pair only; a board that uses the names is refused
    v = V.prepare(p, out, [(A, B), (A, 'x')], [])
    assert set(v.names) == {A, B}
    with pytest.raises(ValueError): V.prepare(out, p, [(A, B)], [])


def test_a_leftover_is_never_let_through(tmp_path):
    p, out = _files(tmp_path)
    v = V.prepare(p, out, [(A, B)], [])
    open(out, 'a').write('(net_tie "AIRPAIR1+")')
    with pytest.raises(ValueError): v.restore(out)


def test_the_stand_in_has_the_nets_own_classes():
    ns = {'netclass_patterns': [{'netclass': 'AI-DIFF-USB', 'pattern': A}, {'netclass': 'W', 'pattern': 'Net-*'}, {'netclass': 'Z', 'pattern': '*'}],
          'netclass_assignments': {A: ['U'], 'GND': ['P']}}
    V.alias_netclasses(ns, {A: 'AIRPAIR1+'}, pl._nc_match)
    assert [(q['netclass'], q['pattern']) for q in ns['netclass_patterns']] == [
        ('AI-DIFF-USB', A), ('AI-DIFF-USB', 'AIRPAIR1+'), ('W', 'Net-*'), ('W', 'AIRPAIR1+'), ('Z', '*')]
    assert ns['netclass_assignments']['AIRPAIR1+'] == ['U']


ENGINE = """#!/usr/bin/env python3
import sys, shutil, json, re, os
a = sys.argv
inp, out = a[2], a[a.index('-o') + 1]
s = open(inp).read()
stem = os.path.splitext(inp)[0]
seen = {'pair': 'AIRPAIR1+' in s, 'dru': open(stem + '.kicad_dru').read() if os.path.exists(stem + '.kicad_dru') else '',
        'advice': json.load(open(a[a.index('--advice') + 1])) if '--advice' in a else None, 'pro': open(stem + '.kicad_pro').read()}
json.dump(seen, open(os.environ['SEEN'], 'w'))
shutil.copy(inp, out); shutil.copy(stem + '.kicad_pro', os.path.splitext(out)[0] + '.kicad_pro')
if seen['dru']: shutil.copy(stem + '.kicad_dru', os.path.splitext(out)[0] + '.kicad_dru')
json.dump({'routed': 1, 'connections': 1, 'exit_code': 0, 'failures': [{'net': 'AIRPAIR1+'}]}, open(a[a.index('--json') + 1], 'w'))
print('routed 1/1 connections AIRPAIR1+')
"""


def test_through_the_pipeline(tmp_path, monkeypatch):
    pytest.importorskip('pcbnew')
    import test_engineered_step3 as S
    p = str(tmp_path / 'b.kicad_pcb'); S._build_board(p)
    s = open(p).read()
    for a, b in (('DP', A), ('DN', B)): s = s.replace('"%s"' % a, '"%s"' % b)
    open(p, 'w').write(s)
    json.dump({'version': 1, 'differential': [{'name': 'USB', 'nets': [A, B], 'zdiff_ohm': 90}],
               'quiet': [{'net': A, 'profile': 'crystal', 'isolation_mm': 1.0, 'materialise': True}]}, open(str(tmp_path / 'b.ai-router-markings.json'), 'w'))
    eng = tmp_path / 'eng'; eng.write_text(ENGINE); eng.chmod(0o755)
    monkeypatch.setenv('SEEN', str(tmp_path / 'seen.json'))
    said = []
    pipe = pl.Pipeline({'strip_existing': False, 'tracemaker_path': str(eng)}, p, said.append)
    pipe.tool_route()
    seen = json.load(open(str(tmp_path / 'seen.json')))
    assert seen['pair'] and seen['advice']['first_nets'][:2] == ['AIRPAIR1+', 'AIRPAIR1-'], seen
    # B's pad is inside A's area: it has to get out, so it is let through
    assert "intersectsArea('AIRQUIET1')" in seen['dru'] and "!= 'AIRPAIR1-'" in seen['dru'], seen['dru']
    assert {'netclass': 'AI-DIFF-USB', 'pattern': 'AIRPAIR1+'} in json.loads(seen['pro'])['net_settings']['netclass_patterns']
    assert any('1 marked pair(s)' in x for x in said), said
    for f in os.listdir(pipe.workdir):
        if '.engine.' in f or f.startswith('advice'): continue
        t = open(os.path.join(pipe.workdir, f), errors='replace').read()
        assert 'AIRPAIR' not in t and 'AIRQUIET' not in t, f
    # a second leg, from the routed board
    out = pipe._out('pf'); pipe._route_variant('tm_relax', out)
    assert 'AIRPAIR' not in open(out).read() and A in open(out).read()


def test_who_may_enter_a_quiet_area():
    p = pl.Pipeline.__new__(pl.Pipeline)
    pad = lambda x, y, rot: {'x': x, 'y': y, 'w': 2.0, 'h': 0.4, 'skind': 'box', 'sx': 1.0, 'sy': 0.2, 'rot': rot}
    up = 1.5707963267948966
    pads = {'TURNED': [pad(5, 10.8, up)], 'BESIDE': [pad(5, 10.8, 0.0)], 'FLAT': [pad(10.8, 5, 0.0)], 'FAR': [pad(10.8, 5, up)],
            'INSIDE': [pad(5, 5, 0.3)], 'AGND': [pad(90, 90, 0.0)], 'MY0': [pad(90, 90, 0.0)], '': [pad(5, 5, 0.0)]}
    # a turned pad reaches in although its width and height as drawn do not
    assert p._quiet_near([0, 0, 10, 10], pads, {'ground_nets': ['MY0']}) == ['AGND', 'FLAT', 'INSIDE', 'MY0', 'TURNED']


def test_an_unmarked_board_goes_in_as_it_is(tmp_path):
    pytest.importorskip('pcbnew')
    import test_engineered_step3 as S
    p = str(tmp_path / 'b.kicad_pcb'); S._build_board(p)
    pipe = pl.Pipeline({'strip_existing': False, 'tracemaker_path': '/bin/true'}, p, lambda m: None)
    assert pipe._engine_view(pipe.base, str(tmp_path / 'o.kicad_pcb')) == (pipe.base, None)


# ---- the design intent's rules, put so that the engine keeps its fast search

GAPS = """(version 1)
(rule "AIR-FAB-pad_annular"
  (constraint annular_width (min 0.18mm))
  (condition "A.Type == 'Pad' && A.isPlated()"))
(rule "AIR-GAP-c"
  (severity warning)
  (constraint physical_clearance (min 0.4mm))
  (condition "A.Type == 'Track' && B.Type == 'Track' && A.NetName != B.NetName && (A.NetName == 'CK1' || A.NetName == 'CK2') && B.NetName != 'G'"))
(rule "AIR-GAP-d"
  (constraint physical_clearance (min 0.5mm))
  (condition "A.Type == 'Track' && B.Type == 'Track' && A.NetName != B.NetName && (A.NetName == 'CK2')"))
(rule "AIR-FAB-pad_hole_clearance"
  (constraint hole_clearance (min 0.3mm))
  (condition "A.Type == 'Pad' && A.isPlated()"))
(rule "AIR-FLOOR-Z-50R"
  (constraint track_width (min 0.2mm))
  (condition "(A.NetName == 'CK1') && A.Width < 0.2mm"))
(rule "mine" (constraint track_width (min 0.2mm)))
"""


def _ns():
    return {'classes': [{'name': 'Default', 'clearance': .2, 'track_width': .2}, {'name': 'Fast', 'clearance': .15, 'track_width': .15, 'priority': 0}],
            'netclass_patterns': [{'netclass': 'Fast', 'pattern': 'CK2'}], 'netclass_assignments': None}


def test_spacing_by_class_means_the_same():
    from ai_router import netclasses as nc
    ns = _ns(); dru, n = V.simplify(GAPS, ns, nc); assert n == 2 and 'NetName' not in dru and 'annular' not in dru and 'FLOOR' not in dru and '(rule "mine"' in dru
    assert 'AIR-FAB-pad_hole_clearance' in dru, 'it limits tracks'
    assert '(constraint clearance (min 0.4mm))' in dru and 'physical' not in dru
    def classes(net):          # every class of a net, first the one that gives its values (the engine's rule)
        return [q['netclass'] for q in ns['netclass_patterns'] if q['pattern'] == net] or ['Default']
    assert "!B.hasNetclass('AIRGAP1B') && A.hasNetclass('AIRGAP1A')" in dru and "A.hasNetclass('AIRGAP2A')" in dru
    assert {t for t in classes('CK1') if t[-1] in 'AB'} == {'AIRGAP1A'} and {t for t in classes('CK2') if t[-1] in 'AB'} == {'AIRGAP1A', 'AIRGAP2A'} and 'Fast' in classes('CK2')
    assert {t for t in classes('G') if t[-1] in 'AB'} == {'AIRGAP1B'} and classes('X') == ['Default']
    first = {net: next(c for c in ns['classes'] if c['name'] == classes(net)[0]) for net in ('CK1', 'CK2', 'G')}
    assert len({c['name'] for c in first.values()}) == 3, 'nets with other limits must not share a class'
    assert [first[k]['clearance'] for k in ('CK1', 'CK2', 'G')] == [.2, .15, .2] and first['CK2']['track_width'] == .15


@pytest.mark.parametrize('more', ['(rule "x" (constraint clearance (min 1mm)) (condition "A.NetClass == \'Fast\'"))', '(rule "x" (constraint clearance (min 1mm)) (condition "A.hasNetclass(\'Default\')"))'])
def test_a_rule_about_class_names_keeps_the_net_names(more):
    from ai_router import netclasses as nc
    ns = _ns(); dru, n = V.simplify(GAPS + more, ns, nc); assert n == 0 and "A.NetName == 'CK1'" in dru and ns == _ns()


def test_the_intents_rules_alone_make_a_view(tmp_path):
    board, view = _files(tmp_path, GAPS); assert V.prepare(board, view, [], []) is not None
    (tmp_path / 'in.kicad_dru').write_text('(version 1)\n(rule "mine" (constraint clearance (min 1mm)))\n'); assert V.prepare(board, view, [], []) is None


def test_the_engines_spacing_never_lowers_what_a_net_needs():
    """Its rule replaces the clearance, so nets that need more stay out and
    the board's minimum holds."""
    from ai_router import netclasses as nc
    ns = _ns(); ns['classes'].append({'name': 'HV', 'clearance': 2.0, 'priority': 1}); ns['netclass_patterns'].append({'netclass': 'HV', 'pattern': 'M*'})
    dru, _n = V.simplify(GAPS, ns, nc, ['CK1', 'CK2', 'G', 'MAINS', 'X'], .45); in_b = {q['pattern'] for q in ns['netclass_patterns'] if q['netclass'] == 'AIRGAP1B'}
    assert in_b == {'G', 'MAINS'} and '(constraint clearance (min 0.45mm))' in dru and "!B.hasNetclass('AIRGAP2B')" in dru
    ns = _ns(); ns['classes'][0]['clearance'] = .6    # Default needs more than the gap: only Fast nets get the rule
    V.simplify(GAPS, ns, nc, ['CK1', 'CK2', 'G', 'X']); assert {q['pattern'] for q in ns['netclass_patterns'] if q['netclass'] == 'AIRGAP2B'} >= {'G', 'X', 'CK1'}


def test_net_names_of_old_and_new_files():
    assert V.net_names('(net 0 "") (net 3 "A") (pad (net 3 "A")) (segment (net 3)) (via (net "B\\"c"))') == ['A', 'B"c']


def test_the_engine_gets_the_width_by_rule_not_by_our_profile():
    from ai_router import netclasses as nc
    ns = _ns(); ns['classes'][0]['tuning_profile'] = 'mine'; ns['classes'].append({'name': 'P', 'clearance': .2, 'priority': 1, 'tuning_profile': 'AIR-DIFF-90R'})
    V.simplify('(version 1)\n(rule "AIR-FLOOR-DIFF-90R" (constraint track_width (min 0.2mm)))\n', ns, nc)
    assert [c.get('tuning_profile') for c in ns['classes'] if c['name'] in ('Default', 'P')] == ['mine', '']


def test_a_net_that_needs_more_itself_gets_no_smaller_spacing():
    from ai_router import netclasses as nc
    ns = _ns(); ns['classes'][0]['clearance'] = 5.0
    for c in ns['classes']: c['clearance'] = 5.0
    dru, n = V.simplify(GAPS, ns, nc, ['CK1', 'CK2', 'G', 'X']); assert n == 0 and 'AIR-GAP' not in dru


@pytest.mark.parametrize('least', [0.0, .2])
def test_our_profile_never_reaches_the_engine(tmp_path, least):
    """Also on a board without a minimum track width, where no other rule of
    ours needs a change."""
    import json, shutil
    from ai_router import intent as I, kicad_writer as KW, pipeline as PL
    from test_kicad_writer_native import board, line
    b = tmp_path / 'x.kicad_pcb'; b.write_text(board(line('A', 20))); (tmp_path / 'x.kicad_pro').write_text(json.dumps({'board': {'design_settings': {'rules': {'min_track_width': least}}}}))
    it = I.Intent(I.validate({'version': 2, 'rf': {'impedance': [{'net': 'A', 'z0_ohm': 50}]}})); KW.write(str(b), str(tmp_path / 'o'), it)
    for e in ('pcb', 'pro', 'dru'): shutil.copy(tmp_path / 'o' / ('x.kicad_' + e), tmp_path / ('input.kicad_' + e))
    q = PL.Pipeline.__new__(PL.Pipeline); q.log = q._record = lambda *a: None; q.workdir = str(tmp_path); q._intent = it; q._eng = q._domains_path = None
    got = lambda p: {c.get('tuning_profile') or '' for c in json.load(open(os.path.splitext(p)[0] + '.kicad_pro'))['net_settings']['classes']}
    inp, view = q._engine_view(str(tmp_path / 'input.kicad_pcb'), str(tmp_path / 'pass1.kicad_pcb'))
    assert view is not None and got(inp) == {''} and 'AIR-Z-50R' in got(str(tmp_path / 'input.kicad_pcb'))
