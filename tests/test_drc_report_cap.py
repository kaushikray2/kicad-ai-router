# Copyright (C) 2026 SiliconBrane Inc.
#
# This file is part of KiCad AI Router.
#
# KiCad AI Router is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# KiCad AI Router is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with KiCad AI Router. If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""#334: KiCad's DRC lists at most 199 items of a type (499 for
clearance and unconnected_items). A count at that limit is only a
minimum, so a step that adds faults behind it used to read as "no
worse" and was kept. Owner's ruling (2026-12-26): a change whose
verdict rests on a count at the limit is rejected and the current
board stays. Pure python; the gate and the workers are stubbed.
Run: python3 tests/test_drc_report_cap.py"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
AI = os.path.join(ROOT, 'ai_router')
sys.path.insert(0, AI)
import orchestrator as orc
import pipeline as pl

def G(unc=0, splits=(), **classes):
    if unc: classes['unconnected_items'] = unc
    return {'unconnected_total': unc, 'split_nets': list(splits), 'classes': classes}

def _pipe(before, after, cfg=None):
    d = tempfile.mkdtemp(prefix='air-cap-')
    p = object.__new__(pl.Pipeline)
    p.cfg = dict(cfg or {}); p.workdir = d; p._oseq = p._gseq = p._wseq = 0
    p.current = p.base = os.path.join(d, 'cur.kicad_pcb'); open(p.current, 'w').write('cur')
    p.last_gate = before; p.lines = []; p.records = []
    p.log = p.lines.append
    p._record = lambda name, rec, **k: p.records.append((name, rec))
    p._check_deadline = lambda *a: None
    p._deadline_remaining = lambda: None
    for n in ('_leg_ban_args', '_leg_layer_args', '_leg_skeleton_args'): setattr(p, n, lambda: [])
    def worker(cmd, *a, **k):
        out = a[a.index('--out') + 1]; open(out, 'w').write('new')
        return {'status': 'routed', 'routed': ['N'], 'bridges': 1, 'healed': ['N'], 'pruned': 2, 'fixed': [{'type': 'clearance'}], 'failed': []}
    p._worker = worker
    p.tool_gate = lambda *a, **k: after
    return p

STEPS = {'finish_leg': lambda p: p.tool_finish_leg('N'), 'long_finish': lambda p: p.tool_long_finish('N'),
         'ilp_repair': lambda p: p.tool_ilp_repair(['N']), 'heal': lambda p: p.tool_heal(),
         'stitch': lambda p: p.tool_stitch(), 'prune': lambda p: p.tool_prune()}

def _kept(step, before, after):
    p = _pipe(before, after); cur = p.current
    STEPS[step](p)
    if p.current == cur: assert p.last_gate is before, step
    return p.current != cur

def test_01_step_behind_the_cap_is_rejected():
    # Same shown counts, one unconnected item fewer: the added
    # via_diameter faults cannot be seen, so the step must not stand.
    for step in STEPS:
        assert not _kept(step, G(5, ['N'], via_diameter=199), G(4, via_diameter=199)), step

def test_02_step_that_reaches_the_cap_is_rejected():
    # 210 faults before, 199-or-more after: reads as fewer, may be more.
    for step in STEPS:
        assert not _kept(step, G(5, via_diameter=150, clearance=60), G(4, via_diameter=199)), step

def test_03_step_that_drops_below_the_cap_stands():
    for step in STEPS:
        assert _kept(step, G(5, via_diameter=199), G(5, via_diameter=120)), step

def test_04_types_the_router_does_not_count_do_not_block():
    for step in STEPS:
        assert _kept(step, G(5, lib_footprint_issues=199, silk_over_copper=199), G(4, lib_footprint_issues=199, silk_over_copper=199)), step

def test_05_clearance_and_unconnected_have_the_higher_cap():
    for step in STEPS:
        assert _kept(step, G(5, clearance=300), G(4, clearance=300)), step
        assert not _kept(step, G(5, clearance=499), G(4, clearance=499)), step
        assert not _kept(step, G(499), G(499)), step
        assert _kept(step, G(499), G(498)), step

def test_06_below_the_cap_nothing_changes():
    for step in STEPS:
        assert _kept(step, G(5, via_diameter=198), G(4, via_diameter=198)), step
        assert not _kept(step, G(5, via_diameter=1), G(4, via_diameter=2)), step

def test_07_the_rejection_is_explained():
    p = _pipe(G(5, via_diameter=199), G(4, via_diameter=199)); p.tool_finish_leg('N')
    assert any('via_diameter' in l and 'report limit' in l for l in p.lines), p.lines
    assert p.records[-1][1]['capped'] == ['via_diameter'], p.records[-1]

def test_08_pass_choice_uses_connections_before_faults():
    # Fewer unconnected items decides on its own; a tie there leaves
    # it to the capped faults, so the earlier board stays.
    b = pl._beats
    assert b(G(3, via_diameter=199), G(5, via_diameter=199))
    assert not b(G(5, via_diameter=199, clearance=1), G(5, via_diameter=199, clearance=9))
    assert b(G(5, via_diameter=20), G(5, via_diameter=199))
    assert not b(G(499), G(499, clearance=3))

def test_09_race_keeps_the_earlier_candidate():
    fin = lambda g: {'engine': 'e', 'status': 'finished', 'gate': g, 'key': list(pl._accept_key(g))}
    assert pl._race_winner([fin(G(5, via_diameter=199, clearance=5)), fin(G(2, via_diameter=199))]) == 0
    assert pl._race_winner([fin(G(5, via_diameter=199)), fin(G(9, via_diameter=20))]) == 1

def test_10_checkpoint_keeps_the_earlier_board():
    p = _pipe(None, None); p.best_so_far_path = os.path.join(p.workdir, 'best.kicad_pcb')
    q = os.path.join(p.workdir, 'q.kicad_pcb'); open(q, 'w').write('q')
    p._checkpoint(p.current, G(5, via_diameter=199, clearance=5))
    p._checkpoint(q, G(5, via_diameter=199)); assert open(p.best_so_far_path).read() == 'cur'
    p._checkpoint(q, G(4, via_diameter=199)); assert open(p.best_so_far_path).read() == 'q'

def test_11_fix_violations():
    # A type at the limit on the base board has unlisted base faults,
    # so its current faults cannot be called router-added.
    f = lambda t, i: {'type': t, 'x': float(i), 'y': 0.0, 'nets': ['A']}
    def run(base, cur, after, before):
        p = _pipe(before, after); p.base = p.current + '.base'
        p._drc_fault_items = lambda b: base if b == p.base else cur
        return p.tool_fix_violations()['status']
    capped = [f('via_diameter', i) for i in range(199)]
    assert run(capped, [f('via_diameter', i + 500) for i in range(5)], G(), G(via_diameter=5)) == 'no_router_faults'
    one = [f('clearance', 900)]
    assert run(capped, one, G(via_diameter=199), G(via_diameter=199, clearance=1)) == 'reverted'
    assert run([], one, G(), G(clearance=1)) == 'fixed'

def test_12_gate_record_names_the_capped_types():
    import drc_caps
    assert drc_caps.capped_types({'via_diameter': 199, 'clearance': 498, 'unconnected_items': 499, 'silk_overlap': 200, 'track_width': 3}) == ['silk_overlap', 'unconnected_items', 'via_diameter']
    assert drc_caps.capped_types({}) == [] and drc_caps.capped_types(None) == []
    src = open(os.path.join(AI, 'pipeline.py'), encoding='utf-8').read()
    assert "self.last_gate['capped'] = _capped" in src

def test_13_variant_choice_and_skip_guard():
    src = open(os.path.join(AI, 'orchestrator.py'), encoding='utf-8').read()
    assert "_beats(res_a['gate'], res_b['gate'])" in src
    assert orc._no_dirtier(G(clearance=3), G(clearance=3))
    assert not orc._no_dirtier(G(via_diameter=199), G(via_diameter=199))
    assert orc._no_dirtier(G(via_diameter=5), G(via_diameter=199))

_CHILD = r'''
import json, subprocess, sys, types
from unittest import mock
sys.modules.setdefault('pcbnew', mock.MagicMock()); sys.path.insert(0, sys.argv[1]); import worker
def census(n, unc=0):
    doc = {'violations': [{'type': 'via_diameter', 'items': [{}]}] * n, 'unconnected_items': [{'items': []}] * unc}
    def run(cmd, **k):
        json.dump(doc, open(cmd[cmd.index('--output') + 1], 'w')); return types.SimpleNamespace(returncode=0, stderr='')
    with mock.patch.object(subprocess, 'run', run): return worker._drc_fault_census(sys.argv[2], 'kicad-cli')
ok = worker._census_no_worse
print(json.dumps([ok(census(199), census(199)), ok(census(198), census(199)), ok(census(150), census(150)), ok(census(151), census(150)), ok(census(3, 499), census(3, 499)), 'capped' in census(5)]))
'''

def test_14_worker_census_rejects_at_the_cap():
    d = tempfile.mkdtemp(prefix='air-cap-w-')
    p = subprocess.run([sys.executable, '-c', _CHILD, AI, os.path.join(d, 'b.kicad_pcb')], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[-600:]
    assert json.loads(p.stdout.strip().splitlines()[-1]) == [False, True, True, False, False, False], p.stdout

def test_15_module_ships_in_the_plugin_zip():
    # the package takes every ai_router/*.py
    assert os.path.exists(os.path.join(AI, 'drc_caps.py'))
    src = open(os.path.join(ROOT, 'build_package.py'), encoding='utf-8').read()
    assert "for ext in ('*.py', '*.json') for f in _glob.glob(os.path.join(pkg_src, ext))" in src

def _X(g, **exact):
    g['classes'].update(exact); g['exact_counts'] = exact
    return g

def test_16_exact_counts_decide_above_the_limit():
    # Singularity: 212 undersized vias in the input board.
    for step in STEPS:
        assert _kept(step, _X(G(110), via_diameter=206), _X(G(98), via_diameter=206)), step
        assert _kept(step, _X(G(110), via_diameter=206), _X(G(110), via_diameter=200)), step
        assert not _kept(step, _X(G(110), via_diameter=206), _X(G(98), via_diameter=207)), step
        # another type at the limit still rejects
        assert not _kept(step, _X(G(110, hole_clearance=199), via_diameter=206), _X(G(98, hole_clearance=199), via_diameter=206)), step

def test_17_use_exact():
    import drc_caps
    c = {'via_diameter': 199, 'drill_out_of_range': 50, 'clearance': 499}
    assert drc_caps.use_exact(c, {'via_diameter': 212, 'drill_out_of_range': 60}) == (dict(c, via_diameter=212), {'via_diameter': 212})
    for bad in ({}, None, {'status': 'custom_rules'}, {'via_diameter': 150}):
        assert drc_caps.use_exact(c, bad) == (c, {}), bad
    assert c['via_diameter'] == 199

def _gate_run(classes, sizes):
    d = tempfile.mkdtemp(prefix='air-cap-g-'); p = _pipe(None, None); del p.tool_gate
    calls = []
    p._drc_measure = lambda b: (400, 0, dict(classes), 0, [])
    def worker(cmd, *a, **k):
        calls.append(cmd)
        if cmd == 'size_census':
            if isinstance(sizes, Exception): raise sizes
            return sizes
        return {'nets': [], 'tracks_by_layer': {}, 'locked_items': 0, 'free_vias': 0, 'vias': 0}
    p._worker = worker; p.board_path = p.current; p._input_census = {'locked_items': 0, 'free_vias': 0}
    p.best_so_far_path = None
    return p.tool_gate(), calls

def test_18_gate_counts_only_at_the_limit():
    g, calls = _gate_run({'via_diameter': 198}, {'status': 'ok', 'via_diameter': 198, 'drill_out_of_range': 0})
    assert 'size_census' not in calls and 'capped' not in g and 'exact_counts' not in g, g
    g, calls = _gate_run({'via_diameter': 199, 'clearance': 3}, {'status': 'ok', 'via_diameter': 212, 'drill_out_of_range': 0})
    assert g['exact_counts'] == {'via_diameter': 212} and 'capped' not in g and g['copper_violations'] == 215, g
    for bad in ({'status': 'custom_rules'}, RuntimeError('worker died')):
        g, calls = _gate_run({'via_diameter': 199}, bad)
        assert g['capped'] == ['via_diameter'] and g['classes']['via_diameter'] == 199, g

_REAL = r'''
import json, os, subprocess, sys
import pcbnew
sys.path.insert(0, sys.argv[1]); import worker
d = sys.argv[2]; mm = pcbnew.FromMM
def board(n, name):
    # n through vias below both minimums, 7 that pass, 5 at exactly
    # the minimum, 3 small pad holes, 2 microvias below their own
    # diameter minimum.
    b = pcbnew.NewBoard(os.path.join(d, name)); ds = b.GetDesignSettings()
    ds.m_ViasMinSize = mm(0.5); ds.m_MinThroughDrill = mm(0.3); ds.m_MicroViasMinSize = mm(0.2); ds.m_MicroViasMinDrill = mm(0.1)
    def via(i, size, drill, micro=False):
        v = pcbnew.PCB_VIA(b); v.SetPosition(pcbnew.VECTOR2I(mm(20 + 2 * (i % 25)), mm(20 + 2 * (i // 25))))
        if micro: v.SetViaType(pcbnew.VIATYPE_MICROVIA)
        v.SetWidth(mm(size)); v.SetDrill(mm(drill)); b.Add(v)
    k = 0
    for count, spec in ((n, (0.4, 0.2)), (7, (0.6, 0.3)), (5, (0.5, 0.3)), (2, (0.15, 0.1, True))):
        for _ in range(count): via(k, *spec); k += 1
    for i in range(3):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference('H%d' % i); fp.SetPosition(pcbnew.VECTOR2I(mm(20 + 5 * i), mm(80)))
        p = pcbnew.PAD(fp); p.SetNumber('1'); p.SetAttribute(pcbnew.PAD_ATTRIB_PTH); p.SetSize(pcbnew.VECTOR2I(mm(1), mm(1))); p.SetDrillSize(pcbnew.VECTOR2I(mm(0.25), mm(0.25)))
        p.SetPosition(fp.GetPosition()); fp.Add(p); b.Add(fp)
    path = os.path.join(d, name); pcbnew.SaveBoard(path, b); return path
def drc(path):
    j = path + '.json'; subprocess.run(['kicad-cli', 'pcb', 'drc', '--format', 'json', '--output', j, path], check=True, capture_output=True)
    t = [v['type'] for v in json.load(open(j))['violations']]; return [t.count('via_diameter'), t.count('drill_out_of_range')]
def mine(path):
    r = path + '.r'; subprocess.run([sys.executable, worker.__file__, 'size_census', '--board', path, '--result', r], check=True, capture_output=True); return json.load(open(r))
small, big = board(20, 'small.kicad_pcb'), board(230, 'big.kicad_pcb')
c = worker._drc_fault_census(big, 'kicad-cli')
open(big[:-10] + '.kicad_dru', 'w').write('(version 1)\n(rule x (constraint hole_size (min 0.1mm)))\n')
print(json.dumps({'small': [drc(small), mine(small)], 'big': mine(small.replace('small', 'big')), 'capped': c.get('capped'), 'faults': c['faults']}), flush=True)
os._exit(0)
'''

def test_19_counts_match_kicad():
    import shutil
    if not shutil.which('kicad-cli') or subprocess.run([sys.executable, '-c', 'import pcbnew'], capture_output=True).returncode:
        if 'pytest' in sys.modules: sys.modules['pytest'].skip('needs pcbnew and kicad-cli')
        print('skipped: needs pcbnew and kicad-cli'); return
    d = tempfile.mkdtemp(prefix='air-cap-k-')
    p = subprocess.run([sys.executable, '-c', _REAL, AI, d], capture_output=True, text=True)
    assert p.stdout.strip(), p.stderr[-900:]
    r = json.loads(p.stdout.strip().splitlines()[-1])
    kicad, ours = r['small']
    assert kicad == [ours['via_diameter'], ours['drill_out_of_range']] == [22, 23], r
    assert r['big'] == {'status': 'custom_rules'}, r         # no guess under custom size rules
    assert not {'via_diameter', 'drill_out_of_range'} & set(r['capped'] or []) and r['faults'] >= 232 + 233, r

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_drc_report_cap (%d tests)' % len(_fns))
