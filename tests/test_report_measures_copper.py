# SPDX-License-Identifier: GPL-3.0-or-later
"""The engineered-nets report is about the copper on the board, not the
plan.  Routing four marked boards showed a 90 ohm USB pair passing with
two separate 0.2 mm tracks, because 2.84 mm was in its netclass."""
import json, math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pytest
from ai_router import markings_model as mm, rfcheck, tlcalc

FN = {'F.Cu': lambda w, g: tlcalc.diff_microstrip(w, g, 0.2, 0.035, 4.4).zdiff}


def _pair(gap, w=0.25, x0=0.0, x1=20.0):
    return ([['F.Cu', x0, 0.0, x1, 0.0, w]], [['F.Cu', x0, gap + w, x1, gap + w, w]])


def _row(section, **rep):
    r, = [x for x in mm.summarize_report(rep)['rows'] if x['section'] == section]
    return r['verdict'], r['detail']


def test_the_gap_between_the_legs_is_what_counts():
    z = FN['F.Cu'](0.25, 0.2)
    r = rfcheck.measure_pair(*_pair(0.2), FN, z, 10)
    assert r['in_band_mm'] == r['length_mm'] == 40.0 and abs(r['zdiff_min'] - z) < 0.1, r
    r = rfcheck.measure_pair(*_pair(5.0), FN, z, 10)
    assert r['in_band_mm'] == 0.0 and r['zdiff_min'] > 1.1 * z and r['worst_at'], r
    # the other leg on another layer does not couple; a layer without a model is unknown
    a, b = _pair(0.2)
    r = rfcheck.measure_pair(a, [['B.Cu'] + b[0][1:]], FN, z, 10)
    assert r['in_band_mm'] == 0.0 and r['unknown_mm'] == 20.0, r
    # half together, half apart
    a = [['F.Cu', 0, 0, 20, 0, 0.25]]; b = [['F.Cu', 0, .45, 10, .45, 0.25], ['F.Cu', 10, .45, 10, 9, 0.25], ['F.Cu', 10, 9, 20, 9, 0.25]]
    r = rfcheck.measure_pair(a, b, FN, z, 10)
    assert 19 < r['in_band_mm'] < 22 and 48 < r['length_mm'] < 49, r


@pytest.mark.parametrize('inside,want', [(40.0, 'PASS'), (37.0, 'PASS'), (30.0, 'WARN'), (12.0, 'FAIL'), (0.0, 'FAIL')])
def test_a_pair_is_judged_by_its_copper(inside, want):
    r = {'length_mm': 40.0, 'in_band_mm': inside, 'widths_mm': [0.2], 'band_ohm': [81.0, 99.0], 'zdiff_min': 88.0, 'zdiff_max': 240.0}
    d = {'name': 'USB', 'verified': True, 'applied_width_mm': 2.84, 'applied_gap_mm': 2.84, 'primary_layer': 'F.Cu', 'routed': r}
    v, t = _row('differential', differential=[d])
    assert v == want and '%d%% of its length' % round(100 * inside / 40) in t, (v, t)


def test_in_band_by_a_model_out_of_its_range_is_not_a_pass():
    fn = {'F.Cu': lambda w, g: tlcalc.diff_microstrip(w, g, 0.2, 0.035, 4.4)}
    for w, want in ((0.25, 'PASS'), (0.45, 'WARN')):   # w/h past 2 is outside the model
        res = fn['F.Cu'](w, 0.2)
        assert res.in_range is (want == 'PASS')
        r = rfcheck.measure_pair(*_pair(0.2, w), fn, res.zdiff, 10)
        assert r['in_band_mm'] == 40.0 and r['unproven_mm'] == (0.0 if want == 'PASS' else 40.0), r
        d = {'name': 'USB', 'verified': True, 'in_range': True, 'routed': r}
        v, t = _row('differential', differential=[d])
        assert v == want and ('out of range' in t) == (want == 'WARN'), (v, t)


def test_a_pair_nobody_measured_is_not_a_pass():
    d = {'name': 'USB', 'verified': True, 'applied_width_mm': 0.2, 'applied_gap_mm': 0.2, 'primary_layer': 'F.Cu'}
    assert _row('differential', differential=[d])[0] == 'WARN'
    assert _row('differential', differential=[dict(d, routed={'length_mm': 0.0})])[0] == 'WARN'


def test_the_routed_width_is_the_routed_width():
    n = {'computed_width_mm': 0.1806, 'applied_width_mm': 0.1806, 'width_verified': True, 'primary_layer': 'F.Cu',
         'routed_widths_mm': {'F.Cu': {'0.2': 8.4}}, 'routed_z0_ohm': [47.3, 47.3], 'check_summary': {'fail': 0, 'warn': 0}}
    v, t = _row('impedance', nets={'RED': n})
    assert v == 'PASS' and 'solved 0.181 mm' in t and 'routed 0.200 mm (47.3 ohm)' in t, (v, t)
    assert _row('impedance', nets={'RED': dict(n, routed_widths_mm={})})[0] == 'WARN'
    assert _row('impedance', nets={'RED': dict(n, not_checked='x')})[0] == 'WARN'


def test_a_rail_with_unknown_loads_was_not_sized():
    rail = {'marked': True, 'complete': False, 'unknown_loads': ['U1', 'U5'], 'design': {'peak_a': {'design_a': 1.0}}}
    other = {'marked': False, 'complete': True, 'design': {'peak_a': {'design_a': 0.0}}}
    v, t = _row('power', power={'status': 'ok', 'netlist': 'b.net', 'rails': {'+3V3': rail, 'unconnected-(U1-Pad1)': other}})
    assert v == 'WARN' and 'NOT sized: no current given for U1, U5' in t and 'unconnected' not in t and '1.00 A' not in t, (v, t)
    assert _row('power', power={'status': 'ok', 'rails': {'+3V3': dict(rail, complete=True)}})[0] == 'CONDITIONAL'


def _routed(tmp_path, gap, w, marking, min_track=None):
    pcbnew = pytest.importorskip('pcbnew')
    from ai_router.pipeline import Pipeline
    import test_engineered_step3 as S
    p = str(tmp_path / 'pair.kicad_pcb')
    S._build_board(p)
    b = pcbnew.LoadBoard(p); nm = lambda x: int(round(x * 1e6))
    for net, y in (('DP', 20.0), ('DN', 20.0 + gap + w)):
        t = pcbnew.PCB_TRACK(b); t.SetStart(pcbnew.VECTOR2I(nm(5), nm(y))); t.SetEnd(pcbnew.VECTOR2I(nm(40), nm(y)))
        t.SetWidth(nm(w)); t.SetLayer(pcbnew.F_Cu); t.SetNet(b.FindNet(net)); b.Add(t)
    done = str(tmp_path / 'done.kicad_pcb')
    pcbnew.SaveBoard(done, b)
    if min_track:
        with open(p[:-3] + 'pro', 'w') as fh: json.dump({'board': {'design_settings': {'rules': {'min_track_width': min_track}}}}, fh)
    json.dump(dict(marking, version=1), open(str(tmp_path / 'pair.ai-router-markings.json'), 'w'))
    said = []
    pipe = Pipeline({'strip_existing': False, 'tracemaker_path': '/bin/true'}, p, said.append)
    return pipe, pipe.engineered_report(done), said


def test_a_real_pair_end_to_end(tmp_path):
    mark = {'differential': [{'name': 'USB', 'nets': ['DP', 'DN'], 'zdiff_ohm': 90}]}
    (tmp_path / 'a').mkdir(); (tmp_path / 'b').mkdir()
    pipe, rep, _ = _routed(tmp_path / 'a', 1.3, 0.2, mark)
    assert _row('differential', **rep)[0] == 'FAIL', rep['differential']
    rec = pipe._eng['diff']['USB']
    _p, rep, _ = _routed(tmp_path / 'b', rec['gap_mm'], rec['width_mm'], mark)
    r = rep['differential'][0]['routed']
    assert _row('differential', **rep)[0] == 'PASS' and r['in_band_mm'] == r['length_mm'] == 70.0, r


def test_a_width_below_the_board_minimum_is_said(tmp_path):
    _p, rep, said = _routed(tmp_path, 1.3, 0.5, {'impedance': [{'net': 'DP', 'z0_ohm': 50}]}, min_track=0.5)
    e = rep['nets']['DP']
    assert e['computed_width_mm'] < 0.5 and list(e['routed_widths_mm']['F.Cu']) == [0.5], e
    assert any('below the board minimum' in x for x in e['warnings']) and any('below the board minimum' in x for x in said), (e, said)
    v, t = _row('impedance', **{'nets': rep['nets']})
    assert v == 'FAIL' and 'routed 0.500 mm' in t, (v, t)


def test_no_frequency_still_checks_the_impedance(tmp_path):
    # it used to skip every check and pass
    _p, rep, _ = _routed(tmp_path, 1.3, 0.9, {'impedance': [{'net': 'DP', 'z0_ohm': 50}]})
    rules = {(c['rule'], c['severity']) for c in rep['nets']['DP']['checks']}
    assert ('GATE-13', 'fail') in rules and not {r for r, _s in rules} & {'GATE-4', 'GATE-5', 'GATE-3', 'GATE-8'}, rules
    v, t = _row('impedance', nets=rep['nets'])
    assert v == 'FAIL' and 'no frequency given' in t, (v, t)


def test_above_six_ghz_is_not_checked_and_says_so(tmp_path):
    _p, rep, _ = _routed(tmp_path, 1.3, 0.35, {'impedance': [{'net': 'DP', 'z0_ohm': 50, 'freq_hz': 1e10}]})
    v, t = _row('impedance', nets=rep['nets'])
    assert v == 'WARN' and 'not checked' in t and '6 GHz' in t, (v, t)
