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

"""The engine's `close` step: kept only when it helps, each net on its own
when one of them spoils the lot, nothing moved on a board whose copper is
the user's, and not run at all by an engine that lacks the command."""
import json, os, sys
import pytest
sys.path.insert(0, os.path.dirname(__file__))
from test_fix_first_and_engine_repair import Stub, gate
from ai_router import engine_run, pipeline


class Close:
    """subprocess.run for `close`: every open net it is asked for is closed; the gate of the result comes from `after(nets)`."""
    def __init__(self, p, nets, after, rc=0): self.p, self.nets, self.after, self.rc, self.cmds = p, nets, after, rc, []
    def __call__(self, cmd, **_k):
        self.cmds.append(cmd); out = cmd[cmd.index('-o') + 1]; ask = [cmd[i + 1] for i, a in enumerate(cmd) if a == '--net'] or self.nets
        open(out, 'w').close(); self.p.gates[out] = self.after(ask)
        json.dump({'steps': [{'net': n, 'closed': True} for n in ask] + [{'net': 'other', 'closed': False}]}, open(cmd[cmd.index('--json') + 1], 'w'))
        return type('P', (), {'returncode': self.rc})()


def _p(tmp_path, monkeypatch, nets, after, rc=0, has=True, **cfg):
    p = Stub(tmp_path, {'before': gate(4, 64)}, cfg=cfg); c = Close(p, nets, after, rc)
    monkeypatch.setattr(pipeline.subprocess, 'run', c); monkeypatch.setattr(engine_run, 'engine_has_command', lambda *_a: has)
    return p, c


def test_it_is_kept_when_it_helps_and_not_repeated_on_the_same_board(tmp_path, monkeypatch):
    p, c = _p(tmp_path, monkeypatch, ['A'], lambda n: gate(3, 64)); r = p.tool_close_gaps()
    assert r['status'] == 'accepted' and r['closed'] == ['A'] and p.current != 'before' and p.last_gate['unconnected_total'] == 3
    assert c.cmds[0][1] == 'close' and c.cmds[0][c.cmds[0].index('--slack-um') + 1] == '100'
    assert p.tool_close_gaps()['status'] == 'same_board' and len(c.cmds) == 1


@pytest.mark.parametrize('after', [gate(4, 64), gate(5, 64), gate(3, 65)])
def test_it_is_undone_when_it_does_not(tmp_path, monkeypatch, after):
    p, _c = _p(tmp_path, monkeypatch, ['A'], lambda n: after); r = p.tool_close_gaps()
    assert r['status'] == 'reverted' and p.current == 'before' and p.last_gate == gate(4, 64)


def test_a_signal_closed_by_cutting_a_pour_is_no_gain(tmp_path, monkeypatch):
    cut = dict(gate(4, 64), split_nets=[], split_pour_nets=['GND'])         # a better key, as many connections open
    assert pipeline._accept_key(cut) < pipeline._accept_key(gate(4, 64))
    p, _c = _p(tmp_path, monkeypatch, ['A'], lambda n: cut); assert p.tool_close_gaps()['status'] == 'reverted' and p.current == 'before'


def test_one_net_that_spoils_the_lot_does_not_cost_the_others(tmp_path, monkeypatch):
    p, c = _p(tmp_path, monkeypatch, ['A', 'B'], lambda n: gate(3, 70) if 'B' in n else gate(3, 64)); r = p.tool_close_gaps()
    assert r['status'] == 'accepted' and r['closed'] == ['A'] and r['refused'] == ['B'] and len(c.cmds) == 3 and p.last_gate['fault_count'] == 64


@pytest.mark.parametrize('cfg', [{'strip_existing': False}, {'route_open_only': True}])
def test_nothing_is_moved_on_a_board_whose_copper_is_kept(tmp_path, monkeypatch, cfg):
    p, c = _p(tmp_path, monkeypatch, ['A'], lambda n: gate(3, 64), **cfg); p.tool_close_gaps()
    assert c.cmds[0][c.cmds[0].index('--slack-um') + 1] == '0'


def test_an_engine_without_it_or_that_fails_changes_nothing(tmp_path, monkeypatch):
    p, c = _p(tmp_path, monkeypatch, ['A'], lambda n: gate(0, 64), has=False); assert p.tool_close_gaps()['status'] == 'not_supported' and not c.cmds and p.current == 'before'
    p, c = _p(tmp_path, monkeypatch, ['A'], lambda n: gate(0, 64), rc=1); assert p.tool_close_gaps()['status'] == 'error' and p.current == 'before'


def test_a_failure_after_a_success_keeps_the_success(tmp_path, monkeypatch):
    p, c = _p(tmp_path, monkeypatch, ['A', 'B'], lambda n: gate(3, 70) if 'B' in n else gate(3, 64)); run = c.__call__
    def f(cmd, **k): c.rc = 1 if cmd[-1] == 'B' else 0; return run(cmd, **k)
    monkeypatch.setattr(pipeline.subprocess, 'run', f); r = p.tool_close_gaps()
    assert r['status'] == 'accepted' and r['closed'] == ['A'] and p.last_gate['unconnected_total'] == 3 and p.current != 'before'


def test_the_command_is_looked_up_in_the_help(tmp_path, monkeypatch):
    e = tmp_path / 'engine'; e.write_bytes(b'x'); n = []
    text = 'Subcommands:\n  route     Route, then close what is open\n'
    def run(cmd, **_k): n.append(cmd); return type('P', (), {'stdout': text, 'stderr': ''})()
    monkeypatch.setattr(engine_run.subprocess, 'run', run); monkeypatch.setattr(engine_run, '_command_cache', {})
    assert not engine_run.engine_has_command(str(e), 'close') and engine_run.engine_has_command(str(e), 'route')
    engine_run.engine_has_command(str(e), 'close'); assert len(n) == 2          # asked once per command
    text += '  close     Close the last open connections\n'; e.write_bytes(b'new one')
    assert engine_run.engine_has_command(str(e), 'close')                        # another binary at the same path
    assert not engine_run.engine_has_command(str(tmp_path / 'none'), 'close') and not engine_run.engine_has_command('', 'close')
