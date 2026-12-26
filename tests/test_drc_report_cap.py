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
    assert "'drc_caps.py'" in open(os.path.join(ROOT, 'build_package.py'), encoding='utf-8').read()

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_drc_report_cap (%d tests)' % len(_fns))
