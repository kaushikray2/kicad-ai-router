# SPDX-License-Identifier: GPL-3.0-or-later
"""#325: engineered netclasses must win over the user's own, in KiCad
(lowest priority number first, classes merged) and in the engine (first
match only), without lowering or replacing any other value."""
import json, os, shutil, subprocess, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from ai_router import pipeline as pl

DEF = {'name': 'Default', 'clearance': 0.1, 'track_width': 0.2, 'via_diameter': 0.6, 'via_drill': 0.3,
       'diff_pair_width': 0.2, 'diff_pair_gap': 0.25, 'priority': 2147483647}
POWER = {'name': 'Power', 'clearance': 0.15, 'track_width': 2.0, 'via_diameter': 1.0, 'via_drill': 0.5, 'priority': 0}
WIDE = {'name': 'Wide', 'clearance': 4.0, 'priority': 1}


class Mk: hv_domains = [{'name': 'M', 'nets': ['A', 'C', 'W'], 'peak_v': 400.0, 'voltage_v': 400.0}]


def _setup(tmp_path, ns=None):
    p = pl.Pipeline.__new__(pl.Pipeline); p.workdir = str(tmp_path); p.log = lambda *a: None
    ns = ns or {'classes': [dict(DEF), dict(POWER), dict(WIDE)], 'meta': {'version': 4},
                'netclass_patterns': [{'netclass': 'Default', 'pattern': 'A'}, {'netclass': 'Power', 'pattern': 'A*'}, {'netclass': 'Wide', 'pattern': 'W'}],
                'netclass_assignments': {'C': ['Power']}}
    (tmp_path / 'input.kicad_pro').write_text(json.dumps({'net_settings': ns}))
    return p, lambda: json.loads((tmp_path / 'input.kicad_pro').read_text(encoding='utf-8'))['net_settings']


def _engine_class(ns, net):
    """DesignRules::class_for of the pinned engine: the first match."""
    names = (ns.get('netclass_assignments') or {}).get(net) or [q['netclass'] for q in ns['netclass_patterns'] if pl._nc_match(q['pattern'], net)]
    return next(c for c in ns['classes'] if c['name'] == names[0])


def test_engineered_values_win_for_both_readers(tmp_path):
    p, ns = _setup(tmp_path)
    assert p._eng_patch_pro({'A': {'width_mm': 0.37}}, {}) == {'A': 'AI-IMP-A'}
    hv = p._eng_patch_pro_hv(Mk())
    for read in (_engine_class, pl._nc_effective):
        a, c, w = (read(ns(), n) for n in 'ACW')
        assert (a['clearance'], a['track_width'], a['via_diameter']) == (2.5, 0.37, 1.0), (read, a)  # impedance AND HV hold
        assert (c['clearance'], c['track_width']) == (2.5, 2.0), c                                   # the user's width stays
        assert w['clearance'] == 4.0, w                                                              # a larger clearance stays
    assert hv['M']['clearance_mm'] == 2.5 and len(hv['M']['classes']) == 3
    prio = {c['name']: c['priority'] for c in ns()['classes']}
    assert all(v < 0 for n, v in prio.items() if n.startswith('AI-')) and prio['Default'] == 2147483647
    before = ns(); p._eng_patch_pro_hv(Mk())
    assert ns() == before, 'a second run changes nothing'


def test_a_made_up_default_does_not_outrank_anything(tmp_path):
    p, ns = _setup(tmp_path, {'classes': None, 'netclass_patterns': None, 'netclass_assignments': None})
    p._eng_patch_pro_diff({'USB': {'width_mm': 0.3, 'gap_mm': 0.2, 'nets': ['P', 'N']}}, {})
    d = [c for c in ns()['classes'] if c['name'] == 'Default'][0]
    assert d['priority'] == 2147483647
    for n in 'PN': assert _engine_class(ns(), n)['diff_pair_gap'] == 0.2


def test_readback_reports_a_class_that_does_not_hold():
    p = pl.Pipeline.__new__(pl.Pipeline); p.base = 'b'; said = []; p.log = said.append
    p._worker = lambda *a: {'nets': {'A': {'netclass_clearance_mm': 2.5}, 'C': {'netclass_clearance_mm': 0.2}}}
    ap = {'M': {'class': 'AI-HV-M', 'clearance_mm': 2.5, 'nets': ['A', 'C']}}
    p._eng_verify_hv(ap)
    assert ap['M']['verified'] is False and ap['M']['not_applied'] == ['C'] and 'NOT in force' in said[0]


def test_kicad_applies_the_engineered_class(tmp_path):
    pcbnew = pytest.importorskip('pcbnew')
    cli = shutil.which('kicad-cli')
    if not cli: pytest.skip('kicad-cli not found')
    V = lambda x, y: pcbnew.VECTOR2I(int(x * 1e6), int(y * 1e6))
    b = pcbnew.BOARD()
    for net, y in (('A', 10), ('B', 10.5)):
        ni = pcbnew.NETINFO_ITEM(b, net); b.Add(ni); t = pcbnew.PCB_TRACK(b); t.SetStart(V(10, y)); t.SetEnd(V(20, y))
        t.SetWidth(200000); t.SetLayer(pcbnew.F_Cu); t.SetNet(ni); b.Add(t)
    board = str(tmp_path / 'input.kicad_pcb'); pcbnew.SaveBoard(board, b)
    p, ns = _setup(tmp_path)

    def clearance_faults():
        out = str(tmp_path / 'o.json')
        subprocess.run([cli, 'pcb', 'drc', '--format', 'json', '-o', out, board], check=True, capture_output=True, timeout=120)
        with open(out) as f: return [v['description'] for v in json.load(f)['violations'] if v['type'] == 'clearance']
    assert clearance_faults() == []          # 0.30 mm apart, the user's class asks 0.15
    p._eng_patch_pro_hv(Mk())
    got = clearance_faults()
    assert len(got) == 1 and '2.5000' in got[0], got
    p.base = p.current = board
    ap = {'M': {'class': 'AI-HV-M', 'clearance_mm': 2.5, 'nets': ['A']}}
    p.cfg = {}; p.board_path = board
    p._eng_verify_hv(ap)
    assert ap['M']['verified'] is True, ap


def test_a_tuning_profile_survives_the_routers_own_classes(tmp_path):
    """The constrained copy's classes carry the profile a match in ps needs;
    the router makes those classes anew (audit J2)."""
    p, ns = _setup(tmp_path, {'classes': [dict(DEF), dict(DEF, name='AI-IMP-50R', priority=-1, tuning_profile='AIR-Z-50R'), dict(DEF, name='AI-DIFF-90R', priority=-2, tuning_profile='AIR-DIFF-90R')],
                              'netclass_patterns': [{'netclass': 'AI-IMP-50R', 'pattern': 'A'}, {'netclass': 'AI-DIFF-90R', 'pattern': 'P'}, {'netclass': 'AI-DIFF-90R', 'pattern': 'N'}]})
    p._eng_patch_pro({'A': {'width_mm': .3}, 'B': {'width_mm': .3}}, {}); p._eng_patch_pro_diff({'d': {'nets': ['P', 'N'], 'width_mm': .2, 'gap_mm': .2}}, {})
    got = {n: pl._nc_effective(ns(), n).get('tuning_profile') for n in 'ABPN'}
    assert got['A'] == 'AIR-Z-50R' and got['P'] == got['N'] == 'AIR-DIFF-90R' and not got['B']
