# SPDX-License-Identifier: GPL-3.0-or-later
"""The wizard without its window."""
import json, os, shutil, sys, zipfile
import pytest
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]
from ai_router import intent as I, intent_model as W
from test_kicad_writer_native import board, line, part, smd

FIX = os.path.join(ROOT, 'tests', 'eng_gui_fixture', 'fixture.kicad_pcb')


@pytest.fixture
def m(tmp_path):
    for e in ('.kicad_pcb', '.kicad_pro', '.ai-router-markings.json'): shutil.copy(FIX.replace('.kicad_pcb', e), str(tmp_path / ('fixture' + e)))
    return W.IntentModel(str(tmp_path / 'fixture.kicad_pcb'))


def small(tmp_path, items, **data):
    p = tmp_path / 'b.kicad_pcb'; p.write_text(board(items)); return W.IntentModel(str(p), dict(data, version=2) if data else None)


def test_start_from_old_markings_and_save(m):
    assert len(m.entries('impedance')) == 2 and not m.dirty
    m.set_fab('jlcpcb'); assert m.dirty
    p = m.save(); assert p.endswith('fixture.ai-router-intent.json') and not m.dirty
    assert W.IntentModel(m.path).data == m.data


def test_fab_page(m):
    m.set_fab('oshpark', {'min_copper_edge_clearance': '0.4', 'min_clearance': ''})
    rows = {r[0]: r for r in m.fab_rows()}
    assert rows['min_track_width'][2] == .1524 and rows['min_copper_edge_clearance'][3] == max(.4, rows['min_copper_edge_clearance'][1] or 0)
    assert 'docs.oshpark.com' in m.fab_note()
    with pytest.raises(ValueError, match='Clearance'): m.set_fab('oshpark', {'min_clearance': 'wide'})
    with pytest.raises(ValueError): m.set_fab('nobody')
    m.set_fab(''); assert 'fab_profile' not in m.data


def test_stackup_page(m, tmp_path):
    assert m.stackup_state()[0] == 'ok' and [s for s, _n in m.stackup_choices()] == ['', 'oshpark-2']
    before = m.width_rows()[0][3]; m.set_stackup('oshpark-2'); assert m.width_rows()[0][3] != before
    with pytest.raises(ValueError, match='2 copper layers'): m.set_stackup('oshpark-4')
    m.set_stackup(''); assert m.width_rows()[0][3] == before
    (tmp_path / 'x').mkdir(); p = tmp_path / 'x' / 'n.kicad_pcb'; s = board([]); i = s.index('(stackup'); from ai_router import kicad_text as K
    p.write_text(s[:i] + s[K.span_end(s, i):]); n = W.IntentModel(str(p)); assert n.stackup_state()[0] == 'missing'
    n.data['rf'] = {'impedance': [{'net': 'A', 'z0_ohm': 50}]}
    assert [c['status'] for c in n.checks(erc=False) if c['check'] == 'Stackup'] == ['FAIL']
    n.set_stackup('jlc04161h-7628'); assert [c['status'] for c in n.checks(erc=False) if c['check'] == 'Stackup'] == ['PASS']


def test_roles_are_only_proposed_until_confirmed(m):
    p = m.proposals(); got = {(x['role'], tuple(x['nets'])) for x in p}
    assert ('differential', ('CLK_P', 'CLK_N')) in got and ('ground', ('GND',)) in got
    assert not m.role_rows() and m.intent().nets_with_role('ground') == []
    m.confirm(next(x for x in p if x['role'] == 'ground')); assert m.intent().nets_with_role('ground') == ['GND']
    assert ('ground', ('GND',)) not in {(x['role'], tuple(x['nets'])) for x in m.proposals()}
    m.confirm({'nets': ['GND'], 'source': 'user'}, 'power')          # ground stands alone
    assert m.intent().nets_with_role('ground') == [] and m.intent().nets_with_role('power') == ['GND']


def test_a_clock_pair_stays_a_pair(m):
    for x in m.proposals(): m.confirm(x)
    assert m.intent().nets_with_role('differential') == m.intent().nets_with_role('clock') == ['CLK_N', 'CLK_P']
    assert not [x for x in m.proposals() if x['role'] in ('clock', 'differential')]
    e = next(e for s, e, _w in m.starters() if s == 'spacing'); assert e['nets'] == e['allow_nets'] == ['CLK_P', 'CLK_N']


def test_a_pin_left_open_is_not_a_clock(tmp_path):
    U = 'unconnected-(U1-CLK_EN-Pad1)'
    m = small(tmp_path, [smd('U1', 10, 10, U, 'CLK'), smd('U2', 20, 10, 'CLK')])
    assert U in m.nets and [x['nets'] for x in m.proposals() if x['role'] == 'clock'] == [['CLK']]


def test_a_confirmed_role_asks_for_its_limits(tmp_path):
    m = small(tmp_path, line('CLK', 10) + line('D+', 20) + line('D-', 21))
    for r, n in (('clock', ['CLK']), ('differential', ['D+', 'D-'])): m.confirm({'role': r, 'nets': n})
    s = m.starters(); assert [x[0] for x in s] == ['spacing', 'differential']
    m.set_entry('spacing', s[0][1]); assert [x[0] for x in m.starters()] == ['differential']
    with pytest.raises(ValueError, match='zdiff_ohm'): m.set_entry('differential', s[1][1])   # its impedance is the user's to give
    m.set_entry('differential', dict(s[1][1], zdiff_ohm=90)); assert m.starters() == []


def test_the_ai_model_can_name_roles_and_nothing_else(m):
    class Client:
        def chat(self, msgs, tools=None):
            self.sent = msgs[1]['content']
            return {'content': 'Sure: ' + json.dumps({'roles': [
                {'role': 'clock', 'nets': ['QUIET_X', 'NOT_A_NET'], 'why': 'x', 'widths': 9, 'x': 3}, {'role': 'boss', 'nets': ['GND']},
                {'role': 'differential', 'nets': ['CLK_P']}, {'role': 'ground', 'nets': 'GND'}, 7]})}
    c = Client(); got = m.ask_model(c)
    assert got == [{'role': 'clock', 'nets': ['QUIET_X'], 'source': 'llm', 'why': 'x'}] and not m.role_rows()
    assert 'fixture' not in c.sent and 'kicad' not in c.sent.lower()      # names of nets and parts only
    with pytest.raises(ValueError): m.read_model_answer('no idea')


@pytest.mark.parametrize('s', [s for s in W.SECTIONS if s not in W.V1])
def test_forms_round_trip(s):
    full = {'spacing': {'name': 'c', 'kind': 'clock', 'nets': ['A', 'B'], 'widths': 3, 'allow_nets': ['G'], 'escape_mm': 1.5}, 'xnets': {'name': 'x', 'nets': ['A', 'B'], 'through': ['R1']},
            'kelvin': {'name': 'k', 'force_net': 'V', 'sense_nets': ['S'], 'ref': 'R1', 'max_vias': 0, 'max_tap_mm': 1}, 'hot_loops': {'name': 'l', 'switch_net': 'SW', 'nets': ['V'], 'parts': ['Q1', 'C1'], 'max_area_mm2': 20, 'allow_switch_vias': False},
            'thermal_pads': {'ref': 'U1', 'pad': '9', 'min_vias': 9, 'drill_mm': .3, 'pitch_mm': 1.2, 'protection': 'VII'}, 'testpoints': {'net': 'A', 'count': 2, 'side': 'top', 'min_pad_mm': 1, 'spacing_mm': 2.5},
            'anchors': {'ref': 'U1'}, 'clusters': {'name': 'c', 'refs': ['U1', 'C1']}, 'rooms': {'name': 'r', 'refs': ['U1'], 'rect': [0, 0, 10, 10.5], 'side': 'top'}, 'separations': {'a': ['U1'], 'b': ['U2'], 'mm': 3},
            'decap_assign': {'cap': 'C1', 'ic': 'U1', 'pin': '8', 'max_mm': 2}, 'keepouts': {'name': 'k', 'rect': [0, 0, 1, 1], 'block': ['tracks', 'vias'], 'layers': ['F.Cu']}}[s]
    old = dict(full, my_note='kept'); assert W.from_form(s, W.to_form(s, old), old) == old
    with pytest.raises(ValueError): W.from_form(s, W.blank(s))


def test_form_errors_use_the_label():
    with pytest.raises(ValueError, match='Fewest vias in it'): W.from_form('thermal_pads', {'ref': 'U1', 'min_vias': 'many'})
    with pytest.raises(ValueError, match='whole number'): W.from_form('thermal_pads', {'ref': 'U1', 'min_vias': '2.5'})
    with pytest.raises(ValueError, match='net tie'): W.from_form('kelvin', {'name': 'k', 'force_net': 'V', 'sense_nets': 'V', 'ref': 'R1'})


def test_the_sheet_lists_every_limit(m):
    n = len(m.sheet()); assert n == 8 and not any(r['problem'] for r in m.sheet())
    m.set_entry('spacing', {'name': 'c', 'kind': 'clock', 'nets': ['QUIET_X', 'GONE'], 'widths': 3})
    r = next(r for r in m.sheet() if r['section'] == 'spacing'); assert r['limit'] == '3 widths' and 'GONE' in r['problem']
    assert [c['status'] for c in m.checks(erc=False) if c['check'] == 'Nets and parts'] == ['FAIL']
    m.drop_entry('spacing', 0); assert len(m.sheet()) == n


def test_checks_say_what_they_did_not_do(m):
    rows = {c['check']: c for c in m.checks()}
    assert rows['Electrical rules (ERC)']['status'] == rows['Footprint check']['status'] == rows['Impedance cross-check']['status'] == 'NOT RUN'
    assert rows['Courtyards']['status'] in ('PASS', 'WARN') and rows['Custom rules file']['status'] == 'PASS'


def test_checks_find_what_the_fab_cannot_make(m):
    m.set_fab('class3'); assert next(c for c in m.checks(erc=False) if c['check'] == 'Fab limits')['status'] in ('PASS', 'WARN')
    pro = m.path.replace('_pcb', '_pro'); d = json.load(open(pro)); d['net_settings'] = {'classes': [{'name': 'Fine', 'track_width': .1, 'clearance': .1, 'via_drill': .2, 'via_diameter': .4}]}; json.dump(d, open(pro, 'w'))
    m.set_fab('jlcpcb'); c = {x['check']: x for x in m.checks(erc=False)}; assert c['Fab limits']['status'] == 'WARN' or 'can be made' in c['Fab limits']['detail']
    assert 'Fine' in c['Via cost']['detail']
    m.set_fab('class2'); assert 'netclass Fine: track width 0.1 mm, the fab needs 0.15' in {x['check']: x for x in m.checks(erc=False)}['Fab limits']['detail']


def test_engine_lines_agree_with_our_formulas(tmp_path):
    """tracemaker rules on SK21 (engine a013f365): the same lines, worked out by tlcalc."""
    from ai_router import kicad_text as K
    s = board([]).replace('(4 "In1.Cu" signal) (6 "In2.Cu" signal) ', ''); i = s.index('(stackup')
    st = {'layers': [{'type': 'copper', 'thickness': .035}, {'type': 'core', 'thickness': 1.51, 'material': 'FR4', 'er': 4.5}, {'type': 'copper', 'thickness': .035}]}
    p = tmp_path / 'b.kicad_pcb'; p.write_text(s[:i] + K.stackup_text(st) + s[K.span_end(s, i):]); m = W.IntentModel(str(p))
    m.engine = json.load(open(os.path.join(ROOT, 'tests', 'data_engine_rules_sk21.json'), encoding='utf-8'))
    rows = m.cross_check(); assert len(rows) >= 6, rows
    assert all(r[4] == 'PASS' for r in rows), rows


def test_write_makes_the_copy_beside_the_board(m):
    r = m.write(); assert os.path.dirname(r['board']) == m.copy_dir() and os.path.basename(r['board']) == 'fixture.kicad_pcb'
    assert sorted(os.listdir(m.copy_dir())) == ['fixture.ai-router-intent.json', 'fixture.kicad_dru', 'fixture.kicad_pcb', 'fixture.kicad_pro']
    assert open(m.path, 'rb').read() == open(FIX, 'rb').read(), 'the user\'s board is only read'
    again = W.IntentModel(r['board']); assert again.entries('impedance') == m.entries('impedance')
