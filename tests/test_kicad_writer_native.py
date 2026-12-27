# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 2 exit: kicad-cli itself enforces every kind of limit the design
intent writes.  One planted violation per kind must be reported under the
rule's own name; the same board without it must not be."""
import json, os, shutil, subprocess, sys, uuid
import pytest
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [ROOT]
from ai_router import fabs, intent as I, kicad_text as K, kicad_writer as W

CLI = shutil.which('kicad-cli')
needs_cli = pytest.mark.skipif(not CLI, reason="needs kicad-cli")
STACK = {'layers': [{'type': 'copper', 'thickness': .035}, {'type': 'prepreg', 'thickness': .2, 'material': 'FR4', 'er': 4.4},
                    {'type': 'copper', 'thickness': .035}, {'type': 'core', 'thickness': 1.0, 'material': 'FR4', 'er': 4.4},
                    {'type': 'copper', 'thickness': .035}, {'type': 'prepreg', 'thickness': .2, 'material': 'FR4', 'er': 4.4},
                    {'type': 'copper', 'thickness': .035}]}
u = lambda: str(uuid.uuid4())


def part(ref, x, y, pads, court=1.0):
    s = ['(footprint "t:%s" (layer "F.Cu") (uuid "%s") (at %g %g)' % (ref, u(), x, y),
         '(property "Reference" "%s" (at 0 0 0) (layer "F.Fab") (uuid "%s") (effects (font (size 1 1) (thickness 0.15))))' % (ref, u()),
         '(fp_rect (start %g %g) (end %g %g) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd") (uuid "%s"))' % (-court, -court, court, court, u())]
    for num, kind, px, py, size, drill, net in pads:
        s.append('(pad "%s" %s circle (at %g %g) (size %g %g)%s (layers %s) (net "%s") (uuid "%s"))' % (
            num, 'thru_hole' if drill else 'smd', px, py, size, size, ' (drill %g)' % drill if drill else '',
            '"*.Cu" "*.Mask"' if drill else '"F.Cu" "F.Mask"', net, u()))
    return '\n'.join(s) + ')'


def seg(net, x1, y1, x2, y2, w=0.2, layer='F.Cu'):
    return '(segment (start %g %g) (end %g %g) (width %g) (layer "%s") (net "%s") (uuid "%s"))' % (x1, y1, x2, y2, w, layer, net, u())


def via(net, x, y): return '(via (at %g %g) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "%s") (uuid "%s"))' % (x, y, net, u())


def smd(ref, x, y, *nets, size=0.6, court=1.0):
    return part(ref, x, y, [(str(i + 1), 'smd', i * 1.0, 0, size, None, n) for i, n in enumerate(nets)], court)


def board(items):
    lay = '(0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal) (13 "F.Paste" user) (15 "B.Paste" user) (5 "F.SilkS" user) (7 "B.SilkS" user) (1 "F.Mask" user) (3 "B.Mask" user) (25 "Edge.Cuts" user) (31 "F.CrtYd" user) (29 "B.CrtYd" user) (35 "F.Fab" user)'
    return ('(kicad_pcb (version 20260206) (generator "test") (generator_version "10.0")\n(general (thickness 1.6))\n(paper "A4")\n(layers %s)\n(setup\n%s\n(pad_to_mask_clearance 0))\n%s\n'
            '(gr_rect (start 0 0) (end 60 60) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "%s"))\n)\n' % (lay, K.stackup_text(STACK), '\n'.join(items), u()))


def line(net, y, x2=30, w=0.2, x1=10):
    """A net routed straight between two one-pad parts."""
    return [smd('R%s1' % net, x1, y, net, court=.4), smd('R%s2' % net, x2, y, net, court=.4), seg(net, x1, y, x2, y, w)]


def width(ohm=50):
    from ai_router import linesize
    return linesize.layer_width({'z0_ohm': ohm}, K.copper_model(K.stackup_entries(K.stackup_text(STACK)), 4)[0], 4)['width_mm']


def pair_geometry():
    from ai_router import linesize
    r = linesize.diff_layer({'zdiff_ohm': 90}, K.copper_model(K.stackup_entries(K.stackup_text(STACK)), 4)[0], 4)
    return r['width_mm'], r['gap_mm']


def _pair(gap):
    w, _g = pair_geometry(); return line('D+', 20, w=w) + line('D-', 20 + w + gap, w=w)


def _thermal(filled):
    v = via('GND', 20, 20)
    if filled: v = v[:-1] + ' (filling yes) (capping yes))'
    # the vias go in after the write, so the rule and not the mark is on trial
    return [smd('U1', 20, 20, 'GND', size=3, court=2)], [v]


SK = [{'name': 'g', 'nets': ['A', 'B'], 'target_mode': 'longest'}]
# name: (intent, good items, bad items, DRC type, rule)
CASES = {
    'width': (lambda: {'rf': {'impedance': [{'net': 'A', 'z0_ohm': 50}]}}, lambda: line('A', 20, w=round(width(), 4)), lambda: line('A', 20, w=.22), 'track_width', 'AIR-Z-50R-F.Cu'),
    'pair gap': (lambda: {'rf': {'differential': [{'name': 'd', 'nets': ['D+', 'D-'], 'zdiff_ohm': 90}]}}, lambda: _pair(pair_geometry()[1]), lambda: _pair(pair_geometry()[1] * 1.6), 'diff_pair_gap_out_of_range', 'AIR-DIFF-90R-gap-F.Cu'),
    'skew mm': (lambda: {'rf': {'length_groups': [dict(SK[0], tolerance_mm=1)]}}, lambda: line('A', 20) + line('B', 25), lambda: line('A', 20) + line('B', 25, 34), 'skew_out_of_range', 'AIR-LEN-g'),
    # 4 mm of outer track is about 23 ps, 1 mm about 6 ps
    'skew ps': (lambda: {'rf': {'length_groups': [dict(SK[0], tolerance_ps=12)]}}, lambda: line('A', 20) + line('B', 25, 31), lambda: line('A', 20) + line('B', 25, 34), 'skew_out_of_range', 'AIR-LEN-g'),
    'length': (lambda: {'rf': {'length_groups': [dict(SK[0], target_mode='length', target_value=20, tolerance_mm=1)]}}, lambda: line('A', 20) + line('B', 25), lambda: line('A', 20) + line('B', 25, 34), 'length_out_of_range', 'AIR-LEN-g'),
    'hv clearance': (lambda: {'hv': [{'name': 'm', 'nets': ['HV'], 'peak_v': 400}]}, lambda: line('HV', 20) + line('A', 30), lambda: line('HV', 20) + line('A', 21.2), 'clearance', 'AI-HV-m'),
    'hv creepage': (lambda: {'hv': [{'name': 'm', 'nets': ['HV'], 'peak_v': 400, 'min_creepage_mm': 6}]}, lambda: line('HV', 20) + line('A', 30), lambda: line('HV', 20) + line('A', 24), 'creepage', 'AIR-HV-m-REST'),
    'quiet': (lambda: {'quiet': [{'net': 'X', 'profile': 'crystal', 'materialise': True}]}, lambda: line('X', 20) + line('A', 25), lambda: line('X', 20) + line('A', 21), 'items_not_allowed', 'AIR-QUIET-1'),
    '3W': (lambda: {'spacing': [{'name': 'clk', 'kind': 'clock', 'nets': ['CLK'], 'widths': 3}]}, lambda: line('CLK', 20) + line('A', 20.7), lambda: line('CLK', 20) + [seg('A', 14, 20.45, 26, 20.45), smd('RA1', 14, 21.4, 'A', court=.4), smd('RA2', 26, 21.4, 'A', court=.4), seg('A', 14, 20.45, 14, 21.4), seg('A', 26, 20.45, 26, 21.4)], 'clearance', 'AIR-GAP-clk'),
    'kelvin vias': (lambda: {'kelvin': [{'name': 'k', 'force_net': 'V', 'sense_nets': ['S'], 'ref': 'RS1', 'max_vias': 0}]}, lambda: line('S', 20) + line('V', 25), lambda: line('S', 20) + line('V', 25) + [via('S', 20, 20)], 'too_many_vias', 'AIR-KELVIN-k-S'),
    'loop vias': (lambda: {'hot_loops': [{'name': 'l', 'switch_net': 'SW', 'nets': ['SW'], 'parts': ['RSW1', 'RSW2'], 'allow_switch_vias': False}]}, lambda: line('SW', 20), lambda: line('SW', 20) + [via('SW', 20, 20)], 'too_many_vias', 'AIR-LOOP-l'),
    'thermal fill': (lambda: {'thermal_pads': [{'ref': 'U1', 'min_vias': 1, 'protection': 'VII'}]}, lambda: _thermal(True), lambda: _thermal(False), 'assertion_failure', 'AIR-THERMAL-U1-1'),
    'keepout': (lambda: {'placement': {'keepouts': [{'name': 'ant', 'rect': [15, 25, 25, 35], 'block': ['tracks', 'vias', 'copper']}]}}, lambda: line('A', 20), lambda: line('A', 30), 'items_not_allowed', ''),   # KiCad does not name the area
    'room': (lambda: {'placement': {'rooms': [{'name': 'rf', 'refs': ['U1'], 'rect': [10, 10, 20, 20]}]}}, lambda: [smd('U1', 15, 15, 'A')], lambda: [smd('U1', 30, 15, 'A')], 'assertion_failure', 'AIR-ROOM-rf'),
    'separation': (lambda: {'placement': {'separations': [{'a': ['U1'], 'b': ['U2'], 'mm': 5}]}}, lambda: [smd('U1', 15, 15, 'A'), smd('U2', 30, 15, 'A')], lambda: [smd('U1', 15, 15, 'A'), smd('U2', 20, 15, 'A')], 'courtyards_overlap', 'AIR-SEP-1'),
    'fab track': (lambda: {'fab_profile': {'id': 'class2'}}, lambda: line('A', 20), lambda: line('A', 20, w=.12), 'track_width', 'board'),
    'fab pad ring': (lambda: {'fab_profile': {'id': 'jlcpcb'}}, lambda: [part('J1', 20, 20, [('1', '', 0, 0, 1.6, .8, 'A')])], lambda: [part('J1', 20, 20, [('1', '', 0, 0, 1.0, .8, 'A')])], 'annular_width', 'AIR-FAB-pad_annular'),
    'fab pad holes': (lambda: {'fab_profile': {'id': 'jlcpcb'}}, lambda: [part('J1', 20, 20, [('1', '', 0, 0, 1.2, .8, 'A'), ('2', '', 1.5, 0, 1.2, .8, 'A')])], lambda: [part('J1', 20, 20, [('1', '', 0, 0, 1.2, .8, 'A'), ('2', '', 1.1, 0, 1.2, .8, 'A')])], 'hole_to_hole', 'AIR-FAB-pad_hole_to_hole'),
}


def drc(tmp, intent, items):
    late = []
    if isinstance(items, tuple): items, late = items
    src = os.path.join(tmp, 'src'); os.makedirs(src); b = os.path.join(src, 'b.kicad_pcb')
    open(b, 'w').write(board(items))
    r = W.write(b, os.path.join(tmp, 'out'), I.Intent(I.validate(dict(intent, version=2))))
    assert not r['skipped'], r['skipped']
    if late:
        s = open(r['board']).read(); i = s.index('\n(gr_rect'); open(r['board'], 'w').write(s[:i] + '\n' + '\n'.join(late) + s[i:])
    out = os.path.join(tmp, 'drc.json')
    p = subprocess.run([CLI, 'pcb', 'drc', '--severity-all', '--format', 'json', '-o', out, r['board']], capture_output=True, text=True, timeout=120)
    assert os.path.exists(out), p.stdout + p.stderr
    return json.load(open(out))['violations']


@needs_cli
@pytest.mark.parametrize('name', CASES)
def test_kicad_catches_it(tmp_path, name):
    intent, good, bad, kind, rule = CASES[name]
    hit = lambda vs: [v['description'] for v in vs if v['type'] == kind and rule in v['description']]
    (tmp_path / 'good').mkdir(); (tmp_path / 'bad').mkdir()
    vs = drc(str(tmp_path / 'bad'), intent(), bad())
    assert hit(vs), 'not caught; KiCad said: %s' % [(v['type'], v['description']) for v in vs]
    vs = drc(str(tmp_path / 'good'), intent(), good())
    assert not hit(vs), hit(vs)


@needs_cli
def test_spacing_never_lowers_a_wider_clearance(tmp_path):
    """A custom rule beats a netclass in KiCad, so the 0.4 mm clock gap must
    stay away from a 2.5 mm high-voltage net."""
    it = {'spacing': [{'name': 'clk', 'kind': 'clock', 'nets': ['CLK'], 'widths': 3}], 'hv': [{'name': 'm', 'nets': ['HV'], 'peak_v': 400}]}
    vs = drc(str(tmp_path), it, line('CLK', 20) + line('HV', 21.4))
    assert [v for v in vs if v['type'] == 'clearance' and 'AI-HV-m' in v['description']], vs


SP = {'spacing': [{'name': 'clk', 'kind': 'clock', 'nets': ['CLK'], 'widths': 3}]}
PAR = lambda gap, w=.2: line('CLK', 20) + [seg('A', 18, 20 + .1 + w / 2 + gap, 24, 20 + .1 + w / 2 + gap, w)]
Z = {'rf': {'impedance': [{'net': 'A', 'z0_ohm': 50}]}}
PAD = lambda size=1.6, dy=0.0: [part('J1', 20, 20, [('1', '', 0, 0, size, .8, 'A')])] + ([seg('B', 18, 20 + dy, 24, 20 + dy)] if dy else [])
# name: (intent, items, the project's rules, its netclasses, the error KiCad gives without the intent)
KEEPS = {
    'netclass clearance': (SP, PAR(.1), {}, {}, 'clearance'),
    'Default clearance over the clock class': (SP, PAR(.45), {}, {'Default': .5, 'FAST': .2}, 'clearance'),
    'board minimum clearance': (SP, PAR(.45), {'min_clearance': .5}, {}, 'clearance'),
    'board minimum width': (Z, line('A', 20, w=.1), {'min_track_width': .15}, {}, 'track_width'),
    "KiCad's own minimum width": (Z, line('A', 20, w=.1), {}, {}, 'track_width'),
    'pad ring': ({'fab_profile': {'id': 'jlcpcb'}}, PAD(1.2), {'min_via_annular_width': .25}, {}, 'annular_width'),
    'pad hole': ({'fab_profile': {'id': 'jlcpcb'}}, PAD(1.0, .9), {'min_hole_clearance': .6}, {}, 'hole_clearance'),
}


@needs_cli
@pytest.mark.parametrize('name', KEEPS)
def test_an_error_kicad_gave_before_stays_an_error(tmp_path, name):
    from ai_router.netclasses import _ENG_DEFAULT_CLASS as D
    intent, items, rules, classes, kind = KEEPS[name]; src = tmp_path / 'src'; src.mkdir(); b = str(src / 'b.kicad_pcb'); open(b, 'w').write(board(items))
    cs = [dict(D, clearance=classes.get('Default', .2))] + [dict(D, name=n, clearance=c, priority=i) for i, (n, c) in enumerate(classes.items()) if n != 'Default']
    json.dump({'board': {'design_settings': {'rules': rules}}, 'meta': {'filename': 'b.kicad_pro', 'version': 3}, 'net_settings': {'classes': cs, 'meta': {'version': 4}, 'netclass_patterns': [{'netclass': 'FAST', 'pattern': 'CLK'}] if 'FAST' in classes else []}}, open(str(src / 'b.kicad_pro'), 'w'))
    r = W.write(b, str(tmp_path / 'o'), I.Intent(I.validate(dict(intent, version=2))))
    def errors(p):
        out = str(tmp_path / 'r.json'); subprocess.run([CLI, 'pcb', 'drc', '--severity-all', '--format', 'json', '-o', out, p], capture_output=True, timeout=120)
        return sum(v['type'] == kind and v['severity'] == 'error' for v in json.load(open(out))['violations'])
    was = errors(b); assert was and errors(r['board']) >= was


@needs_cli
def test_a_clock_pair_keeps_its_own_gap(tmp_path):
    it = {'spacing': [{'name': 'clk', 'kind': 'clock', 'nets': ['D+', 'D-'], 'widths': 3}], 'rf': {'differential': [{'name': 'd', 'nets': ['D+', 'D-'], 'zdiff_ohm': 90}]}}
    w, g = pair_geometry(); hit = lambda vs: [v for v in vs if 'AIR-GAP' in v['description']]
    (tmp_path / 'a').mkdir(); (tmp_path / 'b').mkdir(); far = 20 + 1.5 * w + g + .1 + .25
    assert not hit(drc(str(tmp_path / 'a'), it, _pair(g))) and hit(drc(str(tmp_path / 'b'), it, _pair(g) + [seg('A', 18, far, 24, far)]))


@needs_cli
@pytest.mark.parametrize('name', ['${X}', 'a\nb', "U'1"])
def test_kicad_still_reads_the_rules(tmp_path, name):
    """One bad name used to switch every rule of the file off."""
    it = {'kelvin': [{'name': 'k', 'force_net': 'A', 'sense_nets': ['S'], 'ref': 'RS1', 'max_vias': 0}], 'spacing': [{'name': name, 'kind': 'clock', 'nets': ['A']}],
          'thermal_pads': [{'ref': "U'1", 'min_vias': 1, 'protection': 'VII'}], 'placement': {'rooms': [{'name': name, 'refs': ['RA1'], 'rect': [0, 0, 50, 50]}]}}
    vs = drc(str(tmp_path), it, line('S', 20) + line('A', 25) + [via('S', 20, 20), smd("U'1", 45, 45, 'GND', size=3)])
    assert [v for v in vs if v['type'] == 'too_many_vias' and 'AIR-KELVIN-k-S' in v['description']], vs


def test_kicad_reads_the_rest(tmp_path):
    """Locks, groups, classes, profiles and via marks, through pcbnew."""
    pcbnew = pytest.importorskip('pcbnew')
    src = tmp_path / 'b.kicad_pcb'
    src.write_text(board(line('A', 20) + [smd('U1', 20, 30, 'GND', size=3, court=2), via('GND', 20, 30), via('GND', 40, 40)]))
    r = W.write(str(src), str(tmp_path / 'o'), I.Intent(I.validate({'version': 2, 'rf': {'impedance': [{'net': 'A', 'z0_ohm': 50}]}, 'via_protection': {'in_pad': 'VII'},
        'stackup_ref': {'source': 'preset', 'id': 'jlc04161h-7628'},
        'placement': {'anchors': [{'ref': 'U1'}], 'clusters': [{'name': 'c', 'refs': ['RA1', 'RA2']}]}})))
    b = pcbnew.LoadBoard(r['board'])
    assert b.FindFootprintByReference('U1').IsLocked() and not b.FindFootprintByReference('RA1').IsLocked()
    g = [g for g in b.Groups() if g.GetName() == 'AIR-c']
    assert len(g) == 1 and len(g[0].GetItems()) == 2
    nc = b.GetDesignSettings().m_NetSettings.GetEffectiveNetClass('A')
    from ai_router import linesize
    want = linesize.layer_width({'z0_ohm': 50}, K.Board(open(r['board']).read()).copper_model()[0], 4)['width_mm']
    assert abs(pcbnew.ToMM(nc.GetTrackWidth()) - want) < 1e-3
    pcbnew.SaveBoard(str(tmp_path / 'again.kicad_pcb'), b)
    v = K.Board((tmp_path / 'again.kicad_pcb').read_text()).vias
    assert [(x['x'], x['filling'] and x['capping']) for x in sorted(v, key=lambda x: x['x'])] == [(20, True), (40, False)]
    assert abs(K.stackup_entries((tmp_path / 'again.kicad_pcb').read_text())[4]['thickness_mm'] - .2104) < 1e-6
