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
"""Pivot Phase 1 item 5 (#262): ilp_repair is retired from AUTO.

The kill criterion fired on the re-run 12-call census (extra
closures 0; record agent-runs/phase1-item5/RESULTS-ITEM5.md), so
the deterministic playbook (_run_auto_once) must never invoke
tool_ilp_repair -- even with ilp_repair_cap set and split signal
nets surviving the passes -- while the LLM tool path (_dispatch ->
Pipeline.tool_ilp_repair -> worker cmd_ilp_repair) stays fully
working.

Run: python3 tests/test_ilp_auto_retired.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
import orchestrator as orc


GATE = {'split_nets': ['SIGX'], 'split_signal_nets': ['SIGX'],
        'split_pour_nets': [], 'pour_nets': [], 'pour_items': 0,
        'unconnected_total': 1, 'violations_total': 0, 'classes': {},
        'board': 'cur'}


class _FakePipe:
    def __init__(self):
        self.calls = []
        self.base = 'base.kicad_pcb'; self.current = 'cur.kicad_pcb'
        self.last_gate = None; self.last_stuck = None; self.last_route = None
        self.deadline_hit = False; self.cfg = {}
    def __getattr__(self, name):
        if name.startswith('tool_') or name in ('finalize',):
            def f(*a, **kw):
                self.calls.append(name)
                if name == 'tool_gate': return dict(GATE)
                if name == 'finalize': return 'final.kicad_pcb'
                return {}
            return f
        raise AttributeError(name)
    def _record(self, *a): self.calls.append('_record')
    def _deadline_epoch(self): return 0


def test_auto_never_invokes_ilp_repair():
    pipe = _FakePipe()
    cfg = {'first_nets_policy': 'none', 'max_passes': 1, 'engine_portfolio': '',
           'ilp_repair_cap': 6, 'finish_signal_cap': 0, 'long_finish_cap': 0,
           'finish_pour_cap': 0, 'fix_violations': False, 'reroute_window_cap': 0}
    res = orc._run_auto_once(cfg, pipe, lambda m: None)
    assert res['final_board'] == 'final.kicad_pcb', res
    assert 'tool_ilp_repair' not in pipe.calls, pipe.calls


def test_llm_tool_path_still_dispatches():
    pipe = _FakePipe()
    orc._dispatch(pipe, 'ilp_repair', {'nets': ['SIGX']})
    assert pipe.calls == ['tool_ilp_repair'], pipe.calls
    names = [t['function']['name'] for t in orc.TOOLS]
    assert 'ilp_repair' in names, names


if __name__ == '__main__':
    test_auto_never_invokes_ilp_repair()
    test_llm_tool_path_still_dispatches()
    print('ilp auto retired OK')
