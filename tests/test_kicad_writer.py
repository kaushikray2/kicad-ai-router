# SPDX-License-Identifier: GPL-3.0-or-later
"""The writer's text side: nothing else changes, a second run writes the
same files, and taking it all out gives the original back."""
import glob, json, os, shutil, sys
import pytest
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [ROOT]
from ai_router import fabs, intent as I, kicad_text as K, kicad_writer as W

BOARDS = [os.path.join(ROOT, 'tests', 'eng_gui_fixture', 'fixture.kicad_pcb')] + sorted(glob.glob(os.path.join(ROOT, 'docker', 'selftest', '*.kicad_pcb')))
raw = lambda p: open(p, encoding='utf-8', newline='').read()


def everything(path):
    """An intent that uses every section, on nets and parts the board has."""
    b = K.Board(raw(path)); nets = sorted(n for n in b.nets() if W._safe(n)); fps = [f for f in b.footprints if f['ref'] and '*' not in f['ref']]
    refs = list(dict.fromkeys(f['ref'] for f in fps)); n = lambda i: nets[i % len(nets)]
    smd = next(f for f in fps if any(p['type'] == 'smd' and p['net'] for p in f['pads'])) if any(p['type'] == 'smd' and p['net'] for f in fps for p in f['pads']) else None
    preset = next((s['id'] for s in fabs.stackups(len(b.copper))), None)
    return I.validate({'version': 2, 'fab_profile': {'id': 'class3'}, 'stackup_ref': {'source': 'preset', 'id': preset} if preset else {'source': 'board'},
        'rf': {'impedance': [{'net': n(0), 'z0_ohm': 50}], 'differential': [{'name': 'd', 'nets': [n(1), n(2)], 'zdiff_ohm': 90}],
               'length_groups': [{'name': 'g', 'nets': [n(1), n(2)], 'tolerance_ps': 5}, {'name': 'h', 'nets': [n(3), n(4)], 'tolerance_mm': 1}]},
        'hv': [{'name': 'm', 'nets': [n(5)], 'peak_v': 400}], 'quiet': [{'net': n(6), 'isolation_mm': 1}],
        'spacing': [{'name': 'c', 'kind': 'clock', 'nets': [n(3)], 'widths': 3}], 'kelvin': [{'name': 'k', 'force_net': n(0), 'sense_nets': [n(4)], 'ref': refs[0], 'max_vias': 1}],
        'hot_loops': [{'name': 'l', 'switch_net': n(2), 'nets': [n(2)], 'parts': refs[:2], 'allow_switch_vias': False}],
        'thermal_pads': [{'ref': smd['ref'], 'min_vias': 1, 'protection': 'VII'}] if smd else [], 'via_protection': {'in_pad': 'VII'},
        'placement': {'anchors': [{'ref': refs[0]}], 'clusters': [{'name': 'c', 'refs': refs[1:3]}], 'rooms': [{'name': 'r', 'refs': [refs[0]], 'rect': [0, 0, 9, 9]}],
                      'separations': [{'a': [refs[0]], 'b': [refs[1]], 'mm': 2}], 'keepouts': [{'name': 'k', 'rect': [0, 0, 1, 1], 'block': ['tracks']}]}})


@pytest.mark.parametrize('src', BOARDS, ids=[os.path.basename(b) for b in BOARDS])
def test_write_again_and_take_out(tmp_path, src):
    a, b = str(tmp_path / 'a'), str(tmp_path / 'b')
    r = W.write(src, a, I.Intent(everything(src)), 'x'); assert len(r['done']) >= 12, r
    W.write(r['board'], b, I.read(os.path.join(a, 'x' + I.SUFFIX)), 'x')
    for f in os.listdir(a): assert raw(os.path.join(a, f)) == raw(os.path.join(b, f)), f
    text = raw(r['board']); assert 'AIR-ROOM-r' in text
    if raw(src).count('\r\n'): assert text.count('\n') == text.count('\r\n')
    pro = json.load(open(os.path.join(a, 'x.kicad_pro'), encoding='utf-8'))
    w = W.Writer(text, pro, raw(os.path.join(a, 'x.kicad_dru')), I.read(os.path.join(a, 'x' + I.SUFFIX))); w.strip()
    assert w.text == raw(src), 'the board must come back byte for byte'
    assert 'AIR-' not in json.dumps(w.pro) and 'AI-IMP-' not in json.dumps(w.pro) and 'AIR-' not in w.dru
    old = os.path.splitext(src)[0] + '.kicad_pro'
    if os.path.exists(old):
        was = json.load(open(old, encoding='utf-8'))['board']['design_settings'].get('rules') or {}
        assert w.pro['board']['design_settings']['rules'] == was


def _write(tmp_path, intent, dru=None, pro=None):
    src = tmp_path / 's'; src.mkdir(); shutil.copy(BOARDS[0], str(src / 'f.kicad_pcb'))
    (src / 'f.kicad_pro').write_text(json.dumps(pro if pro is not None else json.load(open(BOARDS[0].replace('_pcb', '_pro')))))
    if dru is not None: (src / 'f.kicad_dru').write_bytes(dru.encode())
    r = W.write(str(src / 'f.kicad_pcb'), str(tmp_path / 'o'), I.Intent(I.validate(dict(intent, version=2))))
    p = str(tmp_path / 'o' / 'f'); return r, json.load(open(p + '.kicad_pro')), raw(p + '.kicad_dru') if os.path.exists(p + '.kicad_dru') else ''


def test_the_users_rules_come_last_and_stay(tmp_path):
    mine = '(version 1)\n# mine\n(rule "mine" (constraint clearance (min 0.3mm)))\n'
    r, _p, dru = _write(tmp_path, {'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['QUIET_X'], 'widths': 3}]}, mine)
    assert dru.startswith('(version 1)\n# AIR-BEGIN') and dru.endswith('# AIR-END\n# mine\n(rule "mine" (constraint clearance (min 0.3mm)))\n')
    assert any('win' in n for n in r['notes'])
    from ai_router.pipeline import dru_preflight_findings
    assert dru_preflight_findings(dru) == []


def test_fab_values_only_tighten(tmp_path):
    pro = json.load(open(BOARDS[0].replace('_pcb', '_pro'))); rules = pro.setdefault('board', {}).setdefault('design_settings', {}).setdefault('rules', {})
    rules.update(min_track_width=.3, min_clearance=.01)
    _r, p, _d = _write(tmp_path, {'fab_profile': {'id': 'class2', 'overrides': {'min_hole_to_hole': .4}}}, pro=pro)
    got = p['board']['design_settings']['rules']
    assert (got['min_track_width'], got['min_clearance'], got['min_hole_to_hole']) == (.3, .15, .4)


def test_names_kicad_cannot_say_are_reported(tmp_path):
    r, _p, dru = _write(tmp_path, {'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['NOPE']}], 'placement': {'anchors': [{'ref': 'X99'}]}, 'stackup_ref': {'source': 'preset', 'id': 'oshpark-4'}})
    why = ' '.join(s['why'] for s in r['skipped'])
    assert 'NOPE is not on the board' in why and 'X99 is not on the board' in why and '4 copper layers, the board 2' in why and not dru


def test_the_board_is_never_its_own_copy(tmp_path):
    src = tmp_path / 'f.kicad_pcb'; shutil.copy(BOARDS[0], str(src))
    with pytest.raises(ValueError): W.write(str(src), str(tmp_path), I.Intent(I.validate({'version': 2})))


@pytest.mark.parametrize('p', fabs.profiles(), ids=lambda p: p['id'])
def test_shipped_fabs_are_usable(p):
    assert p['source'] and p['read']
    for n in (1, 2, 4, 6, 8):
        lim = fabs.limits(p, n); assert lim, n
        assert set(lim) <= set(fabs.RULES + fabs.PAD_RULES)
        assert lim['min_via_diameter'] >= lim['min_through_hole_diameter'] + 2 * lim['min_via_annular_width'] - 1e-9


@pytest.mark.parametrize('s', fabs.stackups(), ids=lambda s: s['id'])
def test_shipped_stackups_reach_common_impedances(s):
    from ai_router import linesize
    m = K.copper_model(K.stackup_entries(K.stackup_text(s)), fabs.n_copper(s))
    assert 1.4 < K.stackup_thickness(s) < 1.7
    assert linesize.layer_width({'z0_ohm': 50}, m[0], len(m)).get('width_mm') and linesize.diff_layer({'zdiff_ohm': 90}, m[0], len(m)).get('width_mm')


def test_the_router_gets_only_what_it_needs(tmp_path):
    b, p = str(tmp_path / 'i.kicad_pcb'), str(tmp_path / 'i.kicad_pro'); shutil.copy(BOARDS[0], b); shutil.copy(BOARDS[0].replace('_pcb', '_pro'), p)
    one = I.Intent(I.validate({'version': 2, 'rf': {'impedance': [{'net': 'RF_IN', 'z0_ohm': 50}]}, 'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['QUIET_X']}]}))
    before = raw(b), raw(p)
    assert W.prepare_route(b, p, one) is None and (raw(b), raw(p)) == before
    two = I.Intent(I.validate(dict(one.data, fab_profile={'id': 'class2'}, stackup_ref={'source': 'preset', 'id': 'oshpark-2'}, placement={'keepouts': [{'name': 'a', 'rect': [1, 1, 2, 2], 'block': ['tracks']}]})))
    assert len(W.prepare_route(b, p, two)['done']) == 3
    first = raw(b), raw(p); W.prepare_route(b, p, two)
    assert (raw(b), raw(p)) == first and first[0].count('AIR-') == 1 and 'AI-IMP-' not in first[1]
    assert K.Board(first[0]).copper_model()[0]['diel_below']['thickness_mm'] == 1.524
    assert W.finish_route(b, two) == 0
