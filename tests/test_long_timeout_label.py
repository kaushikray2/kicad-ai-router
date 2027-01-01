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
"""#293 + the #269 identity addendum.

#293: cmd_long_leg's long_attempt child (900 s wall clock) hit its
timeout and the generic except turned it into {'status': 'failed'}
-- no 'timeout_hit', so a deterministic AUTO run whose long_finish
outcome was decided by host timing was never labelled. The fix
catches TimeoutExpired in cmd_long_leg and adds the #269 labelling
block to Pipeline.tool_long_finish.

Addendum (owner, on #269): when a timeout labels the run, the
record must say WHICH child timed out. Worker results now carry
'timeout_children' (e.g. ['long_attempt'], ['finish_attempt'],
['finish_probe']) alongside 'timeout_hit', for the finish_leg,
ilp_repair and long_leg paths alike; the ledger records the
worker result verbatim, so the identity lands in the ledger.

Run: python3 tests/test_long_timeout_label.py  (needs pcbnew for
the worker load + the mapone fixture; skips without it)"""
import importlib.machinery, importlib.util, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
try:
    import pcbnew
except ImportError:
    import pytest
    pcbnew = pytest.importorskip('pcbnew')
ld = importlib.machinery.SourceFileLoader('w', os.path.join(os.path.dirname(__file__), '..', 'ai_router', 'worker.py'))
sp = importlib.util.spec_from_loader('w', ld); w = importlib.util.module_from_spec(sp); sp.loader.exec_module(w)
import pipeline as pl

MAPONE = os.path.join(os.path.dirname(__file__), '..', 'docker', 'selftest', 'mapone.kicad_pcb')
PADS2 = ([('U1.1', 0, 0, (), None), ('U1.2', 10, 0, (), None)], ['c1', 'c2'])

def _timeout_run(cmdline, **kw):
    raise subprocess.TimeoutExpired(cmdline, kw.get('timeout', 0))

class _TimeoutPopen:
    # refs #306 migration: the worker-child paths no longer run
    # under subprocess.run -- _run_group / _worker_child drive
    # subprocess.Popen so a timeout can kill the whole tree. The
    # timeout double therefore sits at the Popen seam: first
    # communicate() raises TimeoutExpired, the post-kill
    # communicate() returns empty output. pid is a nonexistent
    # value so _kill_group's getpgid fails harmlessly.
    def __init__(self, cmdline, **kw):
        self._cmd = cmdline; self.pid = 999999999; self.returncode = None; self._calls = 0
    def communicate(self, timeout=None):
        self._calls += 1
        if self._calls == 1: raise subprocess.TimeoutExpired(self._cmd, timeout or 0)
        return ('', '')
    def kill(self): pass

def test_long_leg_timeout_marks_result():
    orig_clusters, orig_run = w._pad_clusters, subprocess.run
    w._pad_clusters = lambda b, conn, net: PADS2
    subprocess.run = _timeout_run
    try:
        out = os.path.join(tempfile.mkdtemp(), 'out.kicad_pcb')
        res = w.cmd_long_leg(MAPONE, out, 'NET')
    finally:
        w._pad_clusters, subprocess.run = orig_clusters, orig_run
    assert res['status'] == 'no_path', res
    assert res.get('timeout_hit') is True, res
    assert res.get('timeout_children') == ['long_attempt'], res

def test_finish_attempt_timeout_children():
    w._TABU = None  # item-5 merge: isolate from the shared in-process attempt tabu (#262)
    orig_clusters, orig_plan, orig_popen = w._pad_clusters, w._plan_attempts, subprocess.Popen
    w._pad_clusters = lambda b, conn, net: PADS2
    w._plan_attempts = lambda board, net: (('U1.1', 0, 0, ()), ('U1.2', 10, 0, ()), [()])
    subprocess.Popen = _TimeoutPopen
    try:
        out = os.path.join(tempfile.mkdtemp(), 'out.kicad_pcb')
        res = w.cmd_finish_leg(MAPONE, out, 'NET')
    finally:
        w._pad_clusters, w._plan_attempts, subprocess.Popen = orig_clusters, orig_plan, orig_popen
    assert res.get('timeout_hit') is True, res
    assert res.get('timeout_children') == ['finish_attempt'], res

def test_probe_and_attempt_timeout_children():
    w._TABU = None  # item-5 merge: the previous test's failed attempt is tabu in-process (#262); this scenario starts clean
    orig_clusters, orig_plan, orig_run, orig_popen = w._pad_clusters, w._plan_attempts, subprocess.run, subprocess.Popen
    w._pad_clusters = lambda b, conn, net: PADS2
    w._plan_attempts = lambda board, net: (('U1.1', 0, 0, ()), ('U1.2', 10, 0, ()), [(), ('X',)])
    subprocess.run = _timeout_run
    subprocess.Popen = _TimeoutPopen
    try:
        out = os.path.join(tempfile.mkdtemp(), 'out.kicad_pcb')
        res = w.cmd_finish_leg(MAPONE, out, 'NET', attempt_select=True)
    finally:
        w._pad_clusters, w._plan_attempts, subprocess.run, subprocess.Popen = orig_clusters, orig_plan, orig_run, orig_popen
    assert res.get('timeout_hit') is True, res
    assert res.get('timeout_children') == ['finish_attempt', 'finish_probe'], res

def test_ilp_timeout_children():
    w._TABU = None  # item-5 merge: isolate from the shared in-process attempt tabu (#262)
    cand = {'net': 'NET', 'victims': (), 'cost': 1.0,
            'segs': [(0, 0.0, 0.0, 5.0, 0.0)], 'vias': [], 'tw': 0.25, 'vr': 0.3}
    orig_cands, orig_popen = w._ilp_candidates, subprocess.Popen
    w._ilp_candidates = lambda cur, net, diag=None: [dict(cand)]
    subprocess.Popen = _TimeoutPopen
    try:
        out = os.path.join(tempfile.mkdtemp(), 'out.kicad_pcb')
        res = w.cmd_ilp_repair(MAPONE, out, ['NET'])
    finally:
        w._ilp_candidates, subprocess.Popen = orig_cands, orig_popen
    assert res.get('timeout_hit') is True, res
    assert res.get('timeout_children') == ['finish_attempt'], res

def _shell(cfg):
    pipe = object.__new__(pl.Pipeline)
    pipe.cfg = dict(cfg or {})
    wd = tempfile.mkdtemp()
    pipe.board_path = os.path.join(wd, 'input.kicad_pcb')
    pipe.workdir = wd
    pipe.current = pipe.board_path
    pipe.pass_no = 0
    pipe._oseq = 0; pipe._wseq = 0; pipe._gseq = 0
    pipe.ledger = []
    pipe.last_gate = {'unconnected_total': 1, 'copper_violations': 0,
                      'banned_layer_tracks': 0, 'split_nets': [], 'classes': {}}
    pipe.last_route = None
    pipe.deadline_hit = False
    pipe.nondeterministic = False
    pipe.log = lambda m: None
    pipe._leg_ban_args = lambda: []
    pipe._leg_layer_args = lambda: []
    pipe._leg_skeleton_args = lambda: []
    return pipe

def test_pipeline_labels_long_finish_on_timeout_hit():
    pipe = _shell({'deterministic': True})
    pipe._worker = lambda *a, **k: {'status': 'failed', 'timeout_hit': True, 'timeout_children': ['long_attempt']}
    pipe.tool_long_finish('NET')
    assert pipe.nondeterministic is True  # the #61 channel flag
    assert pipe.deadline_hit is False  # #302: a child timeout is not a run deadline

def test_pipeline_long_finish_no_label_controls():
    pipe = _shell({})  # every run is labelled, not only a Reproducible one
    pipe._worker = lambda *a, **k: {'status': 'failed', 'timeout_hit': True, 'timeout_children': ['long_attempt']}
    pipe.tool_long_finish('NET')
    assert pipe.deadline_hit is False
    assert pipe.nondeterministic is True
    pipe2 = _shell({'deterministic': True})  # no timeout: no label
    pipe2._worker = lambda *a, **k: {'status': 'failed'}
    pipe2.tool_long_finish('NET')
    assert pipe2.deadline_hit is False
    assert pipe2.nondeterministic is False

if __name__ == '__main__':
    test_long_leg_timeout_marks_result()
    test_finish_attempt_timeout_children()
    test_probe_and_attempt_timeout_children()
    test_ilp_timeout_children()
    test_pipeline_labels_long_finish_on_timeout_hit()
    test_pipeline_long_finish_no_label_controls()
    print('long timeout label OK')
