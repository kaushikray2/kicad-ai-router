# SPDX-License-Identifier: GPL-3.0-or-later
"""The windows' board readers work without pcbnew (KiCad 11 has none) and
give what pcbnew gives."""
import os, pytest
from ai_router import board_facts, board_index, kicad_text as K, suggest
HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = [os.path.join(HERE, 'eng_gui_fixture', 'fixture.kicad_pcb')] + [os.path.join(HERE, '..', 'docker', 'selftest', n) for n in sorted(os.listdir(os.path.join(HERE, '..', 'docker', 'selftest'))) if n.endswith('.kicad_pcb')]

PAD = '(pad "%s" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net %s)%s)'
def part(ref, *pads): return '(footprint "lib:R_0402" (layer "F.Cu") (at 1 1) (property "Reference" "%s" (at 0 0)) (property "Value" "10k (1%%)" (at 0 0)) (property "AIRuleDecapMm" "3.0" (at 0 0)) %s)' % (ref, ' '.join(pads))


def write(tmp_path, body, layers='(0 "F.Cu" signal) (4 "In1.Cu" power "Ground plane") (6 "In2.Cu" signal) (2 "B.Cu" signal) (1 "F.Mask" user)'):
    p = tmp_path / 'b.kicad_pcb'; p.write_text('(kicad_pcb (version 20260206) (layers %s)\n%s\n)\n' % (layers, body), encoding='utf-8'); return str(p)


def test_facts_index_and_net_names(tmp_path):
    p = write(tmp_path, part('R1', PAD % ('1', '"A"', ''), PAD % ('2', '"GND"', '')) + '''
        (segment (start 0 0) (end 1 0) (width 0.2) (layer "F.Cu") (net "only on a track"))
        (via (at 0 0) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "V\\"IA"))
        (zone (net "GND") (layers "F.Cu" "In1.Cu") (name "x") (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))
        (zone (net "PWR") (layers "*.Cu") (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))
        (zone (net "") (layers "F&B.Cu") (keepout (tracks not_allowed)) (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))
        (zone (net "") (layer "F.Mask") (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))''')
    f = board_facts.load_facts(p)
    assert f['copper_count'] == 4 and f['zone_count'] == 3
    assert f['layers'][1] == {'canonical': 'In1.Cu', 'name': 'Ground plane'}
    assert f['zones_by_layer'] == {'F.Cu': ['GND', 'PWR'], 'In1.Cu': ['GND', 'PWR'], 'In2.Cu': ['PWR'], 'B.Cu': ['PWR']}
    i = board_index.load_index(p)
    assert i['nets'] == ['A', 'GND', 'PWR', 'V"IA', 'only on a track'] and i['layers'] == ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']
    assert i['footprints'] == [{'ref': 'R1', 'value': '10k (1%)', 'pads': {'1': 'A', '2': 'GND'}, 'properties': {'AIRuleDecapMm': '3.0'}}]
    assert suggest.load_board_data(p) == {'nets': {'A': [['R1', '1']], 'GND': [['R1', '2']]}, 'footprints': {'R1': {'value': '10k (1%)', 'name': 'R_0402'}}}


def test_old_files_number_the_nets_and_may_rename_layers(tmp_path):
    p = write(tmp_path, '''(net 0 "") (net 1 GND) (net 2 "Net-(R1-Pad1)")
        (module lib:R_0402 (layer Top) (at 1 1) (fp_text reference R1 (at 0 0)) (fp_text value 10k (at 0 0)) (pad 1 smd rect (at 0 0) (size 1 1) (layers Top) (net 2 "Net-(R1-Pad1)")))
        (segment (start 0 0) (end 1 0) (width 0.2) (layer Top) (net 1))
        (zone (net 1) (net_name GND) (layer Power) (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))''', '(0 Top signal) (1 Power power) (2 Mid signal) (31 Bottom signal) (39 F.Mask user)')
    f = board_facts.load_facts(p)
    assert [l['name'] for l in f['layers']] == ['Top', 'Power', 'Mid', 'Bottom'] and f['zones_by_layer']['In1.Cu'] == ['GND']
    assert board_index.load_index(p)['nets'] == ['GND', 'Net-(R1-Pad1)']


def test_kicad9_teardrops_without_their_bracket(tmp_path):
    """KiCad 9 left out the bracket before filter_ratio; the reader lost
    every part after it and said nothing."""
    tear = ' (teardrops (max_width 2) (curved_edges no)filter_ratio 0.9) (enabled yes))'
    p = write(tmp_path, part('R1', PAD % ('1', '"A"', tear), PAD % ('2', '"B"', '')) + part('R2', PAD % ('1', '"C"', tear.replace(')filter', ') (filter'))))
    b = K.load(p)
    assert [f['ref'] for f in b.footprints] == ['R1', 'R2'] and b.nets() == {'A', 'B', 'C'}
    assert b.text[slice(*b.footprints[0]['span'])].endswith('))') and K.span_end(b.text, b.footprints[0]['span'][0]) == b.footprints[0]['span'][1]


def test_kicad11_part_positions(tmp_path):
    """KiCad 11 writes (transform ...) where a part had (at ...)."""
    old = '(footprint "l:F" (layer "B.Cu") (at 10 20 90) (property "Reference" "U1" (at 1 2)) (pad "1" smd rect (at 3 0 90) (size 1 2) (layers "B.Cu") (net "A")))'
    new = old.replace('(at 10 20 90)', '(transform (translate 10 20) (rotate 90) (scale 1 1))')
    a, b = K.load(write(tmp_path, old)).footprints[0], K.load(write(tmp_path, new)).footprints[0]
    assert (a['x'], a['y'], a['rot']) == (10, 20, 90) and a['pads'][0]['y'] == pytest.approx(17)
    for f in (a, b): f.pop('span')
    assert a == b
    for unknown in (old.replace('(at 10 20 90)', ''), new.replace('scale 1 1', 'scale 2 1'), new.replace('(translate 10 20)', '')):
        with pytest.raises(ValueError): K.load(write(tmp_path, unknown)).footprints


@pytest.mark.parametrize('cut', ['(gr_text "x" (at 0 0)))', '(gr_text "x" (at 0 0)'])
def test_a_file_that_does_not_add_up_is_refused(tmp_path, cut):
    p = write(tmp_path, cut + part('R1', PAD % ('1', '"A"', '')))
    assert K.load(p) is None and board_facts.load_facts(p) is None and board_index.load_index(p) is None and suggest.load_board_data(p) is None


def test_no_board():
    for p in ('', None, '/nonexistent/x.kicad_pcb'): assert board_facts.load_facts(p) is None and board_index.load_index(p) is None and suggest.load_board_data(p) is None


@pytest.mark.parametrize('path', FIXTURES, ids=os.path.basename)
def test_the_same_as_pcbnew(path):
    pcbnew = pytest.importorskip('pcbnew')
    b = pcbnew.LoadBoard(path); f = board_facts.load_facts(path); i = board_index.load_index(path); fps = list(b.GetFootprints())
    assert f['copper_count'] == b.GetCopperLayerCount() and f['zone_count'] == sum(not z.GetIsRuleArea() for z in b.Zones())
    assert sorted(p['ref'] for p in i['footprints']) == sorted(p.GetReference() for p in fps)
    assert set(i['nets']) == {x.GetNetname() for x in [*b.GetTracks(), *b.Zones(), *(q for p in fps for q in p.Pads())]} - {''}
    assert suggest.load_board_data(path)['footprints'] == {p.GetReference(): {'value': p.GetValue(), 'name': str(p.GetFPID().GetLibItemName())} for p in fps}
