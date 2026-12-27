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


CLOCK = {'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['QUIET_X'], 'widths': 3}]}


def test_a_rules_file_with_windows_line_ends_is_not_doubled(tmp_path):
    mine = '(version 1)\r\n(rule "mine" (constraint edge_clearance (min 0.3mm)))\r\n'
    r, _p, dru = _write(tmp_path, CLOCK, mine); assert dru.count('AIR-BEGIN') == 1 and dru.count('\n') == dru.count('\r\n')
    it = I.read(str(tmp_path / 'o' / ('f' + I.SUFFIX))); it.data['spacing'][0]['widths'] = 5
    W.write(r['board'], str(tmp_path / 'p'), it); again = raw(str(tmp_path / 'p' / 'f.kicad_dru'))
    assert again.count('AIR-BEGIN') == again.count('AIR-GAP-c') == 1 and again.endswith('# AIR-END\r\n' + mine[13:])
    w = W.Writer(raw(r['board']), {}, dru, it); w.strip(); assert w.dru == mine


def test_a_users_own_air_objects_stay(tmp_path):
    from test_kicad_writer_native import board, line, u
    zone = '\t(zone\n\t\t(net "GND")\n\t\t(layers "F.Cu")\n\t\t(uuid "%s")\n\t\t(name "AIR-GAP isolation")\n\t\t(polygon (pts (xy 1 1) (xy 5 1) (xy 5 5)))\n\t)' % u()
    group = '\t(group "AIR-mine"\n\t\t(uuid "%s")\n\t\t(members "%s")\n\t)' % (u(), u())
    src = tmp_path / 'b.kicad_pcb'; src.write_bytes(board(line('A', 20) + [zone, group]).encode())
    it = I.Intent(I.validate({'version': 2, 'quiet': [{'net': 'A'}]})); r = W.write(str(src), str(tmp_path / 'o'), it)
    r = W.write(r['board'], str(tmp_path / 'p'), it); s = raw(r['board']); assert zone in s and group in s and s.count('AIR-QUIET-1') == 2


def test_vias_come_back_byte_for_byte():
    from test_kicad_writer_native import board, smd, u
    v = lambda x: '\t(via\n\t\t(at %g 20)\n\t\t(size 0.6)\n\t\t(drill 0.3)\n\t\t(layers "F.Cu" "B.Cu")\n\t\t(net "GND")\n\t\t(uuid "%s")\n\t)' % (x, u())
    src = board([smd('U1', 20, 20, 'GND', size=3), v(20), v(21), v(40)]); it = I.Intent(I.validate({'version': 2, 'via_protection': {'in_pad': 'VII'}}))
    w = W.Writer(src, {}, '', it).run(); assert w.text.count('(capping yes)\n\t)') == 2 and len(w.written['vias']) == 2
    it.data['written'] = w.written; b = W.Writer(w.text, {}, '', it); b.strip(); assert b.text == src


def test_work_in_the_copy_is_never_overwritten(tmp_path):
    src = str(tmp_path / 'f.kicad_pcb'); shutil.copy(BOARDS[0], src); out = str(tmp_path / 'o'); it = I.Intent(I.validate(dict(CLOCK, version=2)))
    r = W.write(src, out, it); assert r['kept'] is None and W.write(src, out, it)['kept'] is None, 'an untouched copy is simply written again'
    routed = raw(r['board']) + '\n'; open(r['board'], 'w', newline='', encoding='utf-8').write(routed)
    with pytest.raises(W.CopyChanged, match='f.kicad_pcb'): W.write(src, out, it)
    assert raw(r['board']) == routed
    k = W.write(src, out, it, keep=True)['kept']; assert raw(os.path.join(k, 'f.kicad_pcb')) == routed and raw(r['board']) != routed and os.path.exists(os.path.join(k, 'f.kicad_dru'))
    s = os.path.join(out, 'f' + I.SUFFIX); d = json.load(open(s, encoding='utf-8')); d['spacing'][0]['widths'] = 4; json.dump(d, open(s, 'w', encoding='utf-8'))
    with pytest.raises(W.CopyChanged, match='intent'): W.write(src, out, it)
    os.remove(s)
    with pytest.raises(W.CopyChanged): W.write(src, out, it)      # a folder we know nothing about


def test_the_word_stackup_in_a_title_is_left_alone(tmp_path):
    from test_kicad_writer_native import board, line
    t = board(line('A', 20)).replace('(paper "A4")', '(paper "A4")\n(title_block (title "see (setup (stackup note"))'); i = t.index('(stackup\n')
    assert K.stackup_span(t) == (i, K.span_end(t, i))
    w = W.Writer(t, {}, '', I.Intent(I.validate({'version': 2, 'stackup_ref': {'source': 'preset', 'id': 'jlc04161h-7628'}}))).run()
    assert '"see (setup (stackup note"' in w.text and K.Board(w.text).copper_model()[0]['diel_below']['thickness_mm'] == .2104


@pytest.mark.parametrize('name', ['${X}', 'a\nb', "it's", 'a"b', 'a\\', '*'])
def test_no_name_can_break_the_rules_file(tmp_path, name):
    r, _p, dru = _write(tmp_path, dict(CLOCK, spacing=[dict(CLOCK['spacing'][0], name=name)], placement={'rooms': [{'name': name, 'refs': ['U1'], 'rect': [0, 0, 5, 5]}], 'keepouts': [{'name': name, 'rect': [0, 0, 1, 1], 'block': ['tracks']}]}))
    names = [l for l in dru.splitlines() if l.startswith('(rule')]; assert len(names) == 2 and all(l.startswith('(rule "AIR-') and l.endswith('"') and '$' not in l and "'" not in l for l in names), names
    assert not r['skipped'] and "'AIR-ROOM-" in dru
    from ai_router.pipeline import dru_preflight_findings
    assert dru_preflight_findings(dru) == []


def test_nets_that_differ_by_case_are_pointed_out():
    from test_kicad_writer_native import board, line
    w = W.Writer(board(line('CLK', 20) + line('clk', 25)), {}, '', I.Intent(I.validate({'version': 2, 'spacing': [{'name': 'c', 'kind': 'clock', 'nets': ['CLK']}]}))).run()
    assert any('CLK' in n and 'clk' in n and 'upper and lower' in n for n in w.notes)


def test_a_value_the_project_does_not_give_is_kicads_own(tmp_path):
    _r, p, dru = _write(tmp_path, {'fab_profile': {'id': 'class2', 'overrides': {'min_hole_clearance': .2, 'min_track_width': .15, 'min_hole_to_hole': .4, 'pad_annular': .05, 'pad_hole_clearance': .2}}}, pro={})
    got = p['board']['design_settings']['rules']; assert 'min_hole_clearance' not in got and 'min_track_width' not in got and got['min_hole_to_hole'] == .4 and 'AIR-FAB-' not in dru


def test_a_delay_target_is_in_ps_whatever_else_is_given(tmp_path):
    from test_kicad_writer_native import board, line
    g = {'name': 'g', 'nets': ['A', 'B'], 'target_mode': 'delay', 'target_value': 500, 'tolerance_ps': 10, 'tolerance_mm': 1}
    w = W.Writer(board(line('A', 20) + line('B', 25)), {}, '', I.Intent(I.validate({'version': 2, 'rf': {'length_groups': [g]}}))).run()
    assert 'length (min 490ps) (opt 500ps) (max 510ps)' in w.dru and w.pro['tuning_profiles']['tuning_profiles_impedance_geometric'][0]['enable_time_domain_tuning'] is True


def test_the_router_gets_the_pad_hole_limit_once(tmp_path):
    b, p, r = (str(tmp_path / ('i.kicad_' + e)) for e in ('pcb', 'pro', 'dru')); shutil.copy(BOARDS[0], b); mine = '(version 1)\n(rule "mine" (constraint clearance (min 0.3mm)))\n'; open(r, 'w', newline='').write(mine)
    it = I.Intent(I.validate({'version': 2, 'fab_profile': {'id': 'class2', 'overrides': {'pad_hole_clearance': .5, 'pad_annular': .4}}}))
    W.prepare_route(b, p, it); s = raw(r); assert s.count('AIR-FAB-pad_hole_clearance') == 1 and 'pad_annular' not in s and s.endswith(mine[12:])
    W.prepare_route(b, p, it); assert raw(r) == s


def test_the_larger_of_two_spacings_comes_last(tmp_path):
    """KiCad takes the last rule that matches."""
    from test_kicad_writer_native import board, line
    sp = [{'name': 'clk', 'kind': 'clock', 'nets': ['CLK'], 'gap_mm': 1.0}, {'name': 'agg', 'kind': 'aggressor', 'nets': ['A'], 'gap_mm': .3}]
    for order in (sp, sp[::-1]):
        w = W.Writer(board(line('CLK', 20) + line('A', 25)), {}, '', I.Intent(I.validate({'version': 2, 'spacing': order}))).run()
        assert w.dru.index('0.3mm') < w.dru.index('1mm')


def test_a_rules_file_in_another_encoding_goes_through(tmp_path):
    raw = '(version 1)\n# Abst\u00e4nde\n(rule "mine" (constraint track_width (min 0.5mm)))\n'.encode('cp1252')
    p = tmp_path / 'b.kicad_dru'; p.write_bytes(raw); W._put(str(p), W._read(str(p)))
    assert p.read_bytes() == raw


def test_a_net_in_two_length_groups_is_pointed_out():
    from test_kicad_writer_native import board, line
    g = [{'name': n, 'nets': ['A', o], 'tolerance_mm': 1} for n, o in (('one', 'B'), ('two', 'C'))]
    w = W.Writer(board(line('A', 20) + line('B', 25) + line('C', 30)), {}, '', I.Intent(I.validate({'version': 2, 'rf': {'length_groups': g}}))).run()
    assert any('A is also in one' in n for n in w.notes)


def test_the_larger_creepage_wins_for_a_net_in_two_domains():
    from test_kicad_writer_native import board, line
    hv = [{'name': 'm', 'nets': ['H'], 'peak_v': 400, 'min_creepage_mm': 8}, {'name': 'n', 'nets': ['H'], 'peak_v': 100, 'min_creepage_mm': 2}]
    for order in (hv, hv[::-1]):
        w = W.Writer(board(line('H', 20) + line('A', 25)), {}, '', I.Intent(I.validate({'version': 2, 'hv': order}))).run()
        rest = [r for r in w.dru.split('(rule ') if '-REST"' in r]; assert '(min 8mm)' in rest[-1] and '(min 2mm)' in rest[0]


def test_a_net_with_two_impedances_is_pointed_out():
    from test_kicad_writer_native import board, line
    w = W.Writer(board(line('A', 20)), {}, '', I.Intent(I.validate({'version': 2, 'rf': {'impedance': [{'net': 'A', 'z0_ohm': 50}, {'net': 'A', 'z0_ohm': 75}]}}))).run()
    assert any('A is also marked as 50 ohm' in n for n in w.notes)
