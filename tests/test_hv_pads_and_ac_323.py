# SPDX-License-Identifier: GPL-3.0-or-later
"""#323: every pad is judged by the pad columns (A6/A7), not only a
pad that happens to be the pair's nearest point, and AC peaks add."""
import json, os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from ai_router import hvdomains as H, markings, markings_model as mm
from ai_router.pipeline import Pipeline, _hv_worst_pair_req_mm

POLY = {'coating': 'polymer'}
SQ = [(0, 0), (40, 0), (40, 40), (0, 40)]


def _pad(x, y): return {'x': x, 'y': y, 'w': 1.0, 'h': 1.0, 'skind': 'rect', 'sx': 0.5, 'sy': 0.5, 'rot': 0.0, 'layers': ['F.Cu']}
def _trk(x1, y1, x2, y2): return {'layer': 'F.Cu', 'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2, 'w': 0.2}


def _check(tmp_path, hv, gnd, volts=120):
    """hv, gnd: worker 'hvgeom' facts of the two nets."""
    board = str(tmp_path / 'b.kicad_pcb'); open(board, 'w').write('(kicad_pcb)')
    with open(str(tmp_path / 'b.ai-router-markings.json'), 'w') as f:
        json.dump({'version': 1, 'hv_domains': [dict(POLY, name='HV', nets=['HV'], peak_v=volts),
                                                dict(POLY, name='GND', nets=['GND'], peak_v=0)]}, f)
    p = Pipeline.__new__(Pipeline); p.board_path = p.current = board; p.log = lambda *a: None
    p._worker = lambda cmd, *a, **k: {'layers': ['F.Cu', 'B.Cu'], 'outline': SQ, 'cutouts': [], 'nets': {'HV': hv, 'GND': gnd}}
    rep = p.tool_hv_domains(); pair = rep['pairs'][0]
    return pair, [e for e in pair['layers'] if e['layer'] == 'F.Cu'][0]


def test_pad_is_checked_when_a_track_pair_is_closer(tmp_path):
    # tracks 0.5 mm apart (B4 needs 0.40); a pad 0.6 mm from GND (A6 needs 0.80)
    hv = {'tracks': [_trk(5, 5, 15, 5)], 'pads': [_pad(10, 30)]}
    gnd = {'tracks': [_trk(5, 5.7, 15, 5.7), _trk(5, 31.2, 15, 31.2)], 'pads': []}
    pair, e = _check(tmp_path, hv, gnd)
    clr = [v for v in pair['violations'] if v['kind'] == 'clearance']
    assert [(v['required_mm'], v['actual_mm'], v['termination']) for v in clr] == [(0.8, 0.6, True)], clr
    assert clr[0]['at'][1] > 25, 'the fault is placed at the pad'
    assert e['termination'] and e['column'] == 'A6' and e['closest_copper_mm'] == 0.5, e
    assert [v for v in pair['violations'] if v['kind'] == 'creepage' and v['termination']], pair['violations']


def test_close_tracks_are_not_judged_by_the_pad_column(tmp_path):
    # the pad joins a track 1.15 mm from GND but is itself 6 mm away
    hv = {'tracks': [_trk(5, 10, 15, 10), _trk(10, 10, 10, 4)], 'pads': [_pad(10, 4)]}
    gnd = {'tracks': [_trk(5, 11.35, 15, 11.35)], 'pads': []}
    pair, e = _check(tmp_path, hv, gnd)
    assert pair['violations'] == [], pair['violations']
    assert e['column'] == 'B4' and e['clearance_mm'] == 1.15, e
    # pads need 0.80 plus the grid margin, more than this path has: only
    # the pad's own path may be held to that
    assert e['creepage_mm'] < 1.05, e


def test_both_faults_are_reported(tmp_path):
    hv = {'tracks': [_trk(5, 5, 15, 5)], 'pads': [_pad(10, 30)]}
    gnd = {'tracks': [_trk(5, 5.5, 15, 5.5), _trk(5, 31.2, 15, 31.2)], 'pads': []}
    clr = [v for v in _check(tmp_path, hv, gnd)[0]['violations'] if v['kind'] == 'clearance']
    assert {(v['required_mm'], v['actual_mm']) for v in clr} == {(0.4, 0.3), (0.8, 0.6)}, clr


def _d(v, **k): return dict(k, name='D%s' % v, nets=['N%s' % v], peak_v=float(v))


def test_ac_peaks_add():
    assert H.pair_delta_v(_d(325, ac=True), _d(400)) == 725
    assert H.pair_delta_v(_d(-400), _d(325, ac=True)) == 725
    assert H.pair_delta_v(_d(325, ac=True), _d(325, ac=True)) == 650   # two phases
    assert H.pair_delta_v(_d(325, ac=True), _d(0)) == 325
    assert H.pair_delta_v(_d(15), _d(-15)) == 30                       # DC unchanged
    assert H.pair_delta_v(_d(400), _d(325)) == 75


def test_the_same_declared_phase_uses_the_difference():
    a, b = _d(325, ac=True, phase='L1'), _d(300, ac=True, phase='L1')
    assert H.pair_delta_v(a, b) == 25
    assert H.pair_delta_v(a, dict(b, phase='L2')) == 625
    assert H.pair_delta_v(a, dict(b, phase='')) == 625
    assert H.pair_delta_v(a, _d(300)) == 625   # DC has no phase


def test_check_and_keepouts_and_preview_agree(tmp_path):
    a, b = _d(325, ac=True), _d(400)
    want = H.pair_required_symmetric_mm(725, True, a, b, True)[0]
    assert want > 3 and _hv_worst_pair_req_mm(a, [a, b]) == want
    m = mm.MarkingsEditorModel({}, {'nets': [], 'footprints': []})
    for d in (a, b): m.add_entry('hv_domains', mm.hv_entry(d))
    row = [r for r in mm.hv_pairwise_rows(m) if (r['a'], r['b']) == (a['name'], b['name'])][0]
    assert row['delta_v'] == 725 and row['required_mm'] == want
    live = mm.hv_pairwise_rows(m, extra=dict(b, name='D400', ac=True, peak_v=100.0))
    assert [r for r in live if (r['a'], r['b']) == ('D325', 'D400')][0]['delta_v'] == 425
    pads = mm.hv_pairwise_rows(mm.MarkingsEditorModel({}, {'nets': [], 'footprints': []}), extra=dict(_d(120), **POLY))
    assert pads[0]['required_mm'] == 0.8       # pads need A6, whatever the coating


def test_phase_is_validated_and_survives_the_editor():
    ok = {'name': 'L', 'nets': ['L'], 'peak_v': 325, 'ac': True, 'phase': 'L1'}
    assert markings.validate({'version': 1, 'hv_domains': [ok]})['hv_domains'][0]['phase'] == 'L1'
    for bad in (dict(ok, phase=''), dict(ok, phase=3), dict(ok, ac=False)):
        with pytest.raises(markings.MarkingsError): markings.validate({'version': 1, 'hv_domains': [bad]})
    assert mm.hv_entry(mm.hv_form(ok))['phase'] == 'L1'
    assert 'phase' not in mm.hv_entry(dict(mm.hv_form(ok), ac=False))
