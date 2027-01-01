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
"""#294: heal_attempt children (300 s wall clock) that hit the
timeout were caught by cmd_heal's generic except and recorded as
an ordinary failed bridge -- no 'timeout_hit' reached the
pipeline, so a deterministic AUTO run whose heal outcome was
decided by host timing was never labelled. The fix catches
TimeoutExpired in cmd_heal (the net's failure reason becomes
'timeout' and the result carries 'timeout_hit' +
'timeout_children': ['heal_attempt'], per the #269 identity
addendum) and adds the #269 labelling block to
Pipeline.tool_heal.

Run: python3 tests/test_heal_timeout_label.py  (needs pcbnew;
skips without it)"""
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

def _nm(x): return int(round(x * 1e6))

def _zone_board(path):
    b = pcbnew.BOARD(); b.SetCopperLayerCount(2)
    net = pcbnew.NETINFO_ITEM(b, 'GND'); b.Add(net); code = net.GetNetCode()
    z = pcbnew.ZONE(b); z.SetLayer(pcbnew.F_Cu); z.SetNetCode(code)
    ch = pcbnew.SHAPE_LINE_CHAIN()
    for (x, y) in ((2, 2), (38, 2), (38, 38), (2, 38)): ch.Append(_nm(x), _nm(y))
    ch.SetClosed(True); z.Outline().AddOutline(ch)
    b.Add(z)
    pcbnew.SaveBoard(path, b)

def _timeout_run(cmdline, **kw):
    raise subprocess.TimeoutExpired(cmdline, kw.get('timeout', 0))

def test_heal_attempt_timeout_marks_result():
    wd = tempfile.mkdtemp()
    board = os.path.join(wd, 'zone.kicad_pcb')
    _zone_board(board)
    orig_pts, orig_refill, orig_run = w._comp_points, w.refill, subprocess.run
    # two components 5 mm apart: one heal pair inside HEAL_MAX_MM
    w._comp_points = lambda b, conn, net: ([], {'p1': 0, 'p2': 1},
                                            {0: [(0.0, 0.0, (0,))], 1: [(5.0, 0.0, (0,))]})
    w.refill = lambda b: None
    subprocess.run = _timeout_run
    try:
        res = w.cmd_heal(board, os.path.join(wd, 'out.kicad_pcb'))
    finally:
        w._comp_points, w.refill, subprocess.run = orig_pts, orig_refill, orig_run
    assert res.get('timeout_hit') is True, res
    assert res.get('timeout_children') == ['heal_attempt'], res
    assert res['failed'] and res['failed'][0]['net'] == 'GND', res
    assert res['failed'][0]['reason'] == 'timeout', res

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
                      'banned_layer_tracks': 0, 'split_nets': ['GND'], 'classes': {},
                      'pour_nets': ['GND'], 'split_pour_nets': ['GND']}
    pipe.last_route = None
    pipe.deadline_hit = False
    pipe.nondeterministic = False
    pipe.log = lambda m: None
    pipe._leg_ban_args = lambda: []
    pipe._leg_layer_args = lambda: []
    pipe._leg_skeleton_args = lambda: []
    return pipe

_HEAL_TIMEOUT_RES = {'status': 'no_path', 'bridges': 0, 'healed': [],
                     'failed': [{'net': 'GND', 'reason': 'timeout'}],
                     'timeout_hit': True, 'timeout_children': ['heal_attempt']}

def test_pipeline_labels_heal_on_timeout_hit():
    pipe = _shell({'deterministic': True})
    pipe._worker = lambda *a, **k: dict(_HEAL_TIMEOUT_RES)
    agg = pipe.tool_heal()
    assert pipe.nondeterministic is True  # the #61 channel flag
    assert pipe.deadline_hit is False  # #302: a child timeout is not a run deadline
    assert agg.get('timeout_hit') is True, agg

def test_pipeline_heal_no_label_controls():
    pipe = _shell({})  # every run is labelled, not only a Reproducible one
    pipe._worker = lambda *a, **k: dict(_HEAL_TIMEOUT_RES)
    pipe.tool_heal()
    assert pipe.deadline_hit is False
    assert pipe.nondeterministic is True
    pipe2 = _shell({'deterministic': True})  # no timeout: no label
    pipe2._worker = lambda *a, **k: {'status': 'no_path', 'bridges': 0, 'healed': [], 'failed': []}
    pipe2.tool_heal()
    assert pipe2.deadline_hit is False
    assert pipe2.nondeterministic is False

if __name__ == '__main__':
    test_heal_attempt_timeout_marks_result()
    test_pipeline_labels_heal_on_timeout_hit()
    test_pipeline_heal_no_label_controls()
    print('heal timeout label OK')
