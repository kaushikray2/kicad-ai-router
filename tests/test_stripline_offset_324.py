# SPDX-License-Identifier: GPL-3.0-or-later
"""#324: a strip or pair far off centre between its planes must be
marked out of range. The reference solves the exact 2-D problem: strips
of finite thickness between two grounded planes, by point matching with
the closed-form Green's function of the gap between the planes."""
import os, sys
import pytest
np = pytest.importorskip('numpy')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from ai_router import markings_model as mm, rfcheck, tlcalc as T
from ai_router.pipeline import Pipeline

C0, E0, ER, TH = 299792458.0, 8.8541878128e-12, 4.4, 0.035


def _capacitance(strips, b, n=60):
    X, Y, L, O = [], [], [], []
    m = n // 4
    c, d = ((1 - np.cos(np.linspace(0, np.pi, k + 1))) / 2 for k in (n, m))
    for k, (x, y, w) in enumerate(strips):
        for yy in (y, y + TH): X += list(x + w * (c[1:] + c[:-1]) / 2); Y += [yy] * n; L += list(w * np.diff(c)); O += [k] * n
        for xx in (x, x + w): X += [xx] * m; Y += list(y + TH * (d[1:] + d[:-1]) / 2); L += list(TH * np.diff(d)); O += [k] * m
    X, Y, L, O = map(np.array, (X, Y, L, O))
    q, dx, i = np.pi / b, X[:, None] - X, np.arange(len(X))
    num = np.cosh(q * dx) - np.cos(q * (Y[:, None] + Y)); den = np.cosh(q * dx) - np.cos(q * (Y[:, None] - Y)); den[i, i] = 1.0
    G = np.log(num / den) / 2
    G[i, i] = 0.5 * np.log(num[i, i] * 2) - np.log(q * L / 2) + 1   # mean of ln r over the panel
    K = range(len(strips))
    Q = np.linalg.solve(G / (2 * np.pi * E0 * ER), np.stack([(O == k) * 1.0 for k in K], 1))
    return [[Q[O == r, k].sum() for k in K] for r in K]


def _single(w, h1, h2): return ER ** 0.5 / (C0 * _capacitance([(0, h1, w)], h1 + h2 + TH)[0][0])
def _pair(w, s, h1, h2):
    c = _capacitance([(0, h1, w), (w + s, h1, w)], h1 + h2 + TH)
    return 2 * ER ** 0.5 / (C0 * (c[0][0] - c[0][1]))


GEOMETRY = [(w, s, 0.2, h2) for w in (0.15, 0.3, 0.5) for s in (0.15, 0.3) for h2 in (0.2, 0.22, 0.3, 0.4, 0.6, 1.2)]


def test_the_reference_matches_a_known_centred_strip():
    # Cohn's exact zero-thickness line, approached by both
    assert abs(_single(0.15, 0.2, 0.2) / T.stripline(0.15, 0.435, TH, ER).z0 - 1) < 0.01


def test_no_pair_marked_in_range_is_far_off():
    wrong = []
    for w, s, h1, h2 in GEOMETRY:
        r = T.diff_stripline(w, s, h1 + h2 + TH, TH, ER, a=h1); err = r.zdiff / _pair(w, s, h1, h2) - 1
        if r.in_range and abs(err) > 0.05: wrong.append((w, s, h2, round(err, 3)))
    assert not wrong, wrong
    r = T.diff_stripline(0.5, 0.3, 0.835, TH, ER, a=0.2)    # In1 of a common 4-layer stack
    assert not r.in_range and 'offset_pair_not_modelled' in r.flags
    assert r.zdiff / _pair(0.5, 0.3, 0.2, 0.6) > 1.15
    assert T.diff_stripline(0.3, 0.15, 0.435, TH, ER, a=0.2).in_range


def test_no_single_line_marked_in_range_is_far_off():
    for w, _s, h1, h2 in GEOMETRY:
        r = T.stripline(w, h1 + h2 + TH, TH, ER, a=h1); err = r.z0 / _single(w, h1, h2) - 1
        assert not r.in_range or abs(err) < 0.03, (w, h2, err)
    assert not T.stripline(0.15, 1.435, TH, ER, a=0.2).in_range and T.stripline(0.15, 0.635, TH, ER, a=0.2).in_range


def test_the_pipeline_and_the_report_say_so():
    p = Pipeline.__new__(Pipeline)
    cu = {'class': 'inner', 'thickness_mm': TH, 'diel_above': {'thickness_mm': 0.2, 'er': ER}, 'diel_below': {'thickness_mm': 1.2, 'er': ER}}
    r = p._eng_diff_layer({'zdiff_ohm': 90, 'gap_mm': 0.3}, cu, 4)
    assert r['in_range'] is False and 'offset_pair_not_modelled' in r['flags'], r
    d = {'name': 'USB', 'verified': True, 'primary_layer': 'In1.Cu', 'in_range': False,
         'routed': {'length_mm': 20.0, 'in_band_mm': 20.0, 'band_ohm': [81.0, 99.0]}}   # copper measured in band
    row = lambda **k: mm.summarize_report({'nets': {}, 'differential': [dict(d, **k)]})['rows'][0]
    assert row()['verdict'] == 'WARN' and 'out of range' in row()['detail']
    assert row(in_range=True)['verdict'] == 'PASS'
    z = lambda w: T.stripline(w, 1.435, TH, ER, a=0.2)
    out = rfcheck.evaluate_net({}, {'z0_ohm': z(0.15).z0, 'tol_pct': 10, 'layer_z0': {'In1.Cu': z}},
                               {'segments': [{'x1': 0, 'y1': 0, 'x2': 5, 'y2': 0, 'w': 0.15, 'layer': 'In1.Cu'}]})
    assert [f['severity'] for f in out if f['rule'] == 'GATE-13'] == ['warn'], out
