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
"""#269: wall-clock subprocess timeouts in the finisher must not
silently steer a deterministic AUTO run.

(a) Ranking: a finish_probe that times out produces no verdict.
Before the fix it sorted as "unknown" (rank 1), AHEAD of a
completed not-bridgeable verdict (rank 2), so host load alone
reordered cmd_finish_leg's attempt list. _probe_rank now puts a
timed-out probe BEHIND every completed verdict.

(b) Labelling: when a finisher child hits its wall-clock timeout
(finish_attempt 300 s, finish_probe / ilp legs 600 s) or a probe
dies verdict-less, the worker result carries 'timeout_hit'; the
Pipeline then labels the run non-deterministic through the #61
channel (Pipeline.nondeterministic -> run_auto result -> run_job
'nondeterministic') when cfg['deterministic'] is set, and does
not label non-deterministic-mode runs.

Run: python3 tests/test_probe_timeout_rank_label.py  (needs
pcbnew for the worker load + the ilp board; skips without it)"""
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


def test_probe_rank_timeout_behind_completed_verdict():
    probed = [
        {'victims': ['T'], 'bridgeable': None, 'timed_out': True},
        {'victims': ['F'], 'bridgeable': False},
        {'victims': ['U'], 'bridgeable': None},
        {'victims': ['B'], 'bridgeable': True},
    ]
    order = [p['victims'][0] for p in sorted(probed, key=w._probe_rank)]
    assert order == ['B', 'U', 'F', 'T'], order
    # the completed not-bridgeable verdict (F) must precede the
    # timed-out probe (T) -- the exact inversion the issue filed.
    assert order.index('F') < order.index('T')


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


def test_ilp_leg_timeout_marks_result():
    board = os.path.join(os.path.dirname(__file__), '..', 'docker', 'selftest', 'mapone.kicad_pcb')
    cand = {'net': 'NET', 'victims': (), 'cost': 1.0,
            'segs': [(0, 0.0, 0.0, 5.0, 0.0)], 'vias': [], 'tw': 0.25, 'vr': 0.3}
    orig_cands = w._ilp_candidates
    orig_popen = subprocess.Popen
    w._ilp_candidates = lambda cur, net, diag=None: [dict(cand)]
    subprocess.Popen = _TimeoutPopen
    try:
        out = os.path.join(tempfile.mkdtemp(), 'out.kicad_pcb')
        res = w.cmd_ilp_repair(board, out, ['NET'])
    finally:
        w._ilp_candidates = orig_cands
        subprocess.Popen = orig_popen
    assert res['nets'].get('NET') == 'error', res  # #262 P-D: a dead leg is error-with-reason now, not a bare failed
    assert res.get('timeout_hit') is True, res
    legs = res['diag']['rounds'][0]['legs']
    assert legs and legs[0]['reason'] == 'timeout', legs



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


def test_pipeline_labels_deterministic_run_on_timeout_hit():
    pipe = _shell({'deterministic': True})
    pipe._worker = lambda *a, **k: {'status': 'failed', 'timeout_hit': True}
    pipe.tool_finish_leg('NET')
    assert pipe.nondeterministic is True  # the #61 channel flag
    assert pipe.deadline_hit is False  # #302: a child timeout is not a run deadline
    pipe2 = _shell({'deterministic': True})
    pipe2._worker = lambda *a, **k: {'status': 'done', 'routed': [], 'timeout_hit': True}
    pipe2.tool_ilp_repair(['NET'])
    assert pipe2.nondeterministic is True
    assert pipe2.deadline_hit is False  # #302


def test_pipeline_no_label_without_deterministic_or_timeout():
    pipe = _shell({})  # deterministic not set: no label
    pipe._worker = lambda *a, **k: {'status': 'failed', 'timeout_hit': True}
    pipe.tool_finish_leg('NET')
    assert pipe.deadline_hit is False
    assert pipe.nondeterministic is False
    pipe2 = _shell({'deterministic': True})  # no timeout: no label
    pipe2._worker = lambda *a, **k: {'status': 'failed'}
    pipe2.tool_finish_leg('NET')
    assert pipe2.deadline_hit is False
    assert pipe2.nondeterministic is False


if __name__ == '__main__':
    test_probe_rank_timeout_behind_completed_verdict()
    test_ilp_leg_timeout_marks_result()
    test_pipeline_labels_deterministic_run_on_timeout_hit()
    test_pipeline_no_label_without_deterministic_or_timeout()
    print('probe timeout rank/label OK')
