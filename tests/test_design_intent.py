# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 2 step 2: the design-intent file replaces the markings file
without losing anything, and feeds the same code."""
import copy, json, os, sys
import pytest
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [ROOT]
from ai_router import backend_client, intent as I, markings as M

V1 = {'version': 1, 'tool': 'x', 'board': 'b.kicad_pcb', 'my_note': {'kept': [1, 2]},
      'impedance': [{'net': 'RF_A', 'z0_ohm': 50.0, 'mine': 'kept too'}],
      'differential': [{'name': 'usb', 'nets': ['DP', 'DN'], 'zdiff_ohm': 90.0}],
      'power': [],
      'power_corners': {'ambient_c': 40.0}, 'quiet': [{'net': 'XIN', 'profile': 'crystal'}],
      'hv_domains': [{'name': 'mains', 'nets': ['L'], 'peak_v': 325.0, 'ac': True}],
      'length_groups': [{'name': 'g', 'nets': ['A', 'B'], 'tolerance_mm': 1.0}]}


def _board(tmp_path, v1=None, intent=None):
    b = tmp_path / 'b.kicad_pcb'; b.write_text('(kicad_pcb)')
    if v1 is not None: (tmp_path / 'b.ai-router-markings.json').write_text(json.dumps(v1))
    if intent is not None: (tmp_path / 'b.ai-router-intent.json').write_text(json.dumps(intent))
    return str(b)


def test_migration_loses_nothing(tmp_path):
    b = _board(tmp_path, V1); want = M.load_markings(b).data
    it = I.load(b)
    assert it.data['version'] == 2 and it.data['migrated_from']['file'] == 'b.ai-router-markings.json'
    assert it.data['rf']['impedance'][0]['mine'] == 'kept too' and it.data['hv'][0]['name'] == 'mains'
    got = M.validate(it.markings_dict())
    assert {k: v for k, v in got.items() if k != 'tool'} == {k: v for k, v in want.items() if k != 'tool'}
    before = (tmp_path / 'b.ai-router-markings.json').read_bytes()
    I.save(it.path, it.data)
    assert (tmp_path / 'b.ai-router-markings.json').read_bytes() == before      # left as it was
    assert I.load(b).data == it.data and I.stale_markings(b) is None            # and stable
    mk = M.load_markings(b)
    assert mk.path.endswith(I.SUFFIX) and mk.intent and mk.impedance == want['impedance']
    (tmp_path / 'b.ai-router-markings.json').write_text('{}')
    assert I.stale_markings(b) == 'b.ai-router-markings.json'


def test_the_editor_saves_into_the_intent_file(tmp_path):
    new = dict(version=2, roles=[{'nets': ['CLK'], 'role': 'clock', 'confirmed': True}], custom='kept',
               spacing=[{'name': 'clk', 'kind': 'clock', 'nets': ['CLK'], 'widths': 3}])
    b = _board(tmp_path, intent=new)
    data = M.load_markings(b).data
    data['impedance'] = [{'net': 'RF', 'z0_ohm': 50.0}]
    M.save_markings(M.markings_path_for(b), data)
    d = json.load(open(str(tmp_path / 'b.ai-router-intent.json')))
    assert d['rf']['impedance'][0]['net'] == 'RF' and d['roles'] == new['roles'] and d['custom'] == 'kept' and d['spacing'] == new['spacing']
    assert not (tmp_path / 'b.ai-router-markings.json').exists()
    data['impedance'] = []
    M.save_markings(M.markings_path_for(b), data)
    assert 'rf' not in json.load(open(str(tmp_path / 'b.ai-router-intent.json')))


def test_a_target_holds_along_an_extended_net():
    d = I.validate({'version': 2, 'rf': {'impedance': [{'net': 'CLK', 'z0_ohm': 50}]},
                    'xnets': [{'name': 'clk', 'nets': ['CLK', 'CLK_R'], 'through': ['R1']}]})
    v1 = I.markings_view(d)
    assert [(e['net'], e['z0_ohm']) for e in v1['impedance']] == [('CLK', 50.0), ('CLK_R', 50.0)]
    assert I.with_markings(d, v1) == d, 'the copied target must not be written back'


@pytest.mark.parametrize('part, says', [
    ({'version': 3}, 'version'),
    ({'xnets': [{'name': 'x', 'nets': ['A', 'B', 'C'], 'through': ['R1']}]}, 'one series part'),
    ({'xnets': [{'name': 'x', 'nets': ['A', 'B'], 'through': ['R1']}, {'name': 'y', 'nets': ['B', 'C'], 'through': ['R2']}]}, 'two extended nets'),
    ({'spacing': [{'name': 's', 'kind': 'clock', 'nets': ['A'], 'widths': 1}]}, 'more than 1'),
    ({'spacing': [{'name': 's', 'kind': 'loud', 'nets': ['A']}]}, 'kind'),
    ({'kelvin': [{'name': 'k', 'force_net': 'V', 'sense_nets': ['V'], 'ref': 'R1'}]}, 'net tie'),
    ({'hot_loops': [{'name': 'h', 'switch_net': 'SW', 'nets': ['SW'], 'parts': ['Q1']}]}, 'parts'),
    ({'thermal_pads': [{'ref': 'U1', 'min_vias': 0}]}, 'min_vias'),
    ({'thermal_pads': [{'ref': 'U1', 'min_vias': 4, 'protection': 'VIII'}]}, 'protection'),
    ({'testpoints': [{'net': 'A', 'side': 'left'}]}, 'side'),
    ({'via_protection': {'in_pad': 'x'}}, 'IPC-4761'),
    ({'placement': {'rooms': [{'name': 'r', 'refs': ['U1'], 'rect': [1, 1, 0, 2]}]}}, 'rect'),
    ({'placement': {'keepouts': [{'name': 'k', 'rect': [0, 0, 1, 1], 'block': ['light']}]}}, 'block'),
    ({'rf': {'impedance': [{'net': 'A', 'z0_ohm': -1}]}}, 'z0_ohm'),
    ({'spacing': [{'name': 's', 'kind': 'clock', 'nets': ['A'], 'gap_mm': float('nan')}]}, 'finite'),
    ({'stackup_ref': {'source': 'preset'}}, 'id'),
    ({'markings_extra': [1]}, 'markings_extra'),
    ({'via_protection': {'in_pad': ['VII']}}, 'IPC-4761'),
    ({'fab_profile': {'id': 'jlcpcb', 'overrides': [1]}}, 'overrides'),
    ({'fab_profile': {'id': 'jlcpcb', 'overrides': {'min_clearance': 'x'}}}, 'overrides'),
    ({'written': 'x'}, 'written'), ({'written': {'vias': [5]}}, 'vias'), ({'written': {'rules': {'a': 1}}}, 'rules'),
])
def test_bad_intent_is_named(part, says):
    with pytest.raises(I.IntentError, match=says):
        I.validate(dict({'version': 2}, **part))


def test_only_confirmed_roles_count():
    it = I.Intent(I.validate({'version': 2, 'roles': [{'nets': ['A'], 'role': 'ground', 'confirmed': True}, {'nets': ['B'], 'role': 'ground', 'source': 'llm'}]}))
    assert it.nets_with_role('ground') == ['A']


def test_a_broken_intent_file_is_reported_not_skipped(tmp_path):
    b = _board(tmp_path, V1, None); (tmp_path / 'b.ai-router-intent.json').write_text('{"version": 2, "roles": 5}')
    with pytest.raises(M.MarkingsError, match='roles'): M.load_markings(b)


def test_the_backend_gets_both_forms(tmp_path):
    import base64
    b = _board(tmp_path, intent=I.from_markings(V1)); p = backend_client.build_payload(b, {})
    assert json.loads(base64.b64decode(p['intent_b64']))['version'] == 2
    old = M.validate(json.loads(base64.b64decode(p['markings_b64'])))   # an older backend reads this
    assert old['differential'][0]['name'] == 'usb' and old['version'] == 1
    assert 'intent_b64' not in backend_client.build_payload(b, {'engineered_nets': False})


def test_a_file_nested_too_deeply_is_an_answer_not_a_crash(tmp_path):
    p = tmp_path / 'x.json'; p.write_text('{"version": 2, "x": ' + '[' * 100000 + ']' * 100000 + '}')
    with pytest.raises(I.IntentError): I.read(str(p))
    d = {'version': 2}; n = d
    for _ in range(5000): n['x'] = {}; n = n['x']
    with pytest.raises(I.IntentError, match='deeply'): I.validate(d)


def test_markings_made_for_a_backend_are_not_called_stale(tmp_path):
    b = _board(tmp_path, V1, I.from_markings(V1, 'b.ai-router-markings.json', b'other')); assert I.stale_markings(b)
    (tmp_path / 'b.ai-router-markings.json').write_text(json.dumps(I.markings_view(I.validate(I.from_markings(V1))))); assert I.stale_markings(b) is None
