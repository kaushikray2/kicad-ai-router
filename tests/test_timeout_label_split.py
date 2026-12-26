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
"""#302: the #269 timeout label must not overload deadline_hit.

deadline_hit means the run's own shared deadline expired; the
orchestrator's layer-law policy (#241) refuses Variant A escalation
on it, because past the deadline A could only burn setup before its
first routing tool raises DeadlinePassed. A finisher child hitting
its own wall-clock timeout (300 s / 600 s) is a different event: the
run is labelled non-deterministic, but no deadline has passed and
escalation must proceed. Before the fix the timeout paths set
deadline_hit itself, so one child timeout in Variant B silently
suppressed the Variant A escalation in deadline-free runs.

These tests pin the split at the orchestrator contract: a Variant B
result carrying deadline_hit=True keeps B (no escalation); a result
carrying only nondeterministic=True escalates when B left split
signal nets. The Pipeline half of the split (timeout sets
nondeterministic, never deadline_hit) is pinned in
tests/test_probe_timeout_rank_label.py.

Run: python3 tests/test_timeout_label_split.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
import orchestrator as orc


class FakePipe:
    def __init__(self, cfg, board_path, log):
        self.cfg = dict(cfg); self.board_path = board_path
    def tool_board_summary(self):
        return {'copper_layers': ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'],
                'pour_layers': {'GND': ['In2.Cu']}, 'layer_aliases': {}}


def _drive(b_extra):
    calls = []
    orig_pipeline, orig_once = orc.Pipeline, orc._run_auto_once
    def factory(cfg, board_path, log):
        return FakePipe(cfg, board_path, log)
    def once(cfg, pipe, log):
        calls.append((cfg, pipe))
        if len(calls) == 1:
            gate = {'split_signal_nets': ['SIG'], 'split_pour_nets': [],
                    'unconnected_total': 3}
            res = {'gate': gate, 'final_board': None}
            res.update(b_extra)
            return res
        return {'gate': {'split_signal_nets': [], 'split_pour_nets': [],
                         'unconnected_total': 0}, 'final_board': None}
    orc.Pipeline, orc._run_auto_once = factory, once
    try:
        passed = FakePipe({'no_tracks_on': 'In1.Cu'}, '/x/board.kicad_pcb', lambda m: None)
        cfg = {'no_tracks_on': 'In1.Cu', 'layer_law_policy': 'auto'}
        res = orc.run_auto(cfg, passed, lambda m: None)
        return calls, res
    finally:
        orc.Pipeline, orc._run_auto_once = orig_pipeline, orig_once


def test_deadline_hit_still_suppresses_escalation():
    # #241 behaviour preserved: a genuinely deadline-bound B is kept.
    calls, res = _drive({'deadline_hit': True})
    assert len(calls) == 1, calls
    assert res.get('deadline_hit') is True


def test_timeout_label_alone_does_not_suppress_escalation():
    # #302: B was labelled non-deterministic by a child timeout but
    # no deadline passed -- Variant A escalation must still run, and
    # the kept result carries the nondeterministic label.
    calls, res = _drive({'deadline_hit': False, 'nondeterministic': True})
    assert len(calls) == 2, calls
    assert res.get('nondeterministic') is True
    assert res.get('deadline_hit') is False


if __name__ == '__main__':
    test_deadline_hit_still_suppresses_escalation()
    test_timeout_label_alone_does_not_suppress_escalation()
    print('timeout label split OK')
