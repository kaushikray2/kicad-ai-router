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

"""A repair that closes connections but adds copper faults gets those
faults fixed before it is judged, and is still undone when that does not
work; the engine's own repair runs on what is open at the end, and never
on a board whose existing copper is kept."""
import json, os, sys, tempfile
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ai_router import pipeline
from ai_router.pipeline import Pipeline, _accept_key


def gate(open_, faults, board='x'):
    return {'unconnected_total': open_, 'fault_count': faults, 'split_nets': ['GND'] if open_ else [], 'classes': {'clearance': faults}, 'violations_total': faults, 'board': board,
            'split_pour_nets': ['GND'] if open_ else [], 'pour_nets': ['GND'], 'starved_thermal': 0}


class Stub(Pipeline):
    """The real steps over scripted gates: BOARD -> gate."""
    def __init__(self, tmp, gates, fixed=None, cfg=None):
        self.cfg = dict({'tracemaker_path': 'engine', 'work': 1000}, **(cfg or {})); self.workdir = tempfile.mkdtemp(dir=str(tmp)); self.lines = []; self.log = self.lines.append; self._oseq = 0; self.records = []; self.fix_calls = []
        self.gates = gates; self.fixed = fixed; self.current = 'before'; self.last_gate = gates['before']; self.base = 'base'
    def _check_deadline(self, *_a): pass
    def _deadline_remaining(self): return None
    def _record(self, tool, r): self.records.append((tool, r))
    def _leg_ban_args(self): return []
    _leg_layer_args = _leg_skeleton_args = _leg_domain_args = _leg_ban_args
    def _banned_for(self, _b): return []
    def _layer_cost_spec(self, _b): return ''
    def _engine_view(self, b, _o): return b, None
    def _engine_restore(self, *_a): pass
    def _note_engine_flags_ignored(self, _i): pass
    def _note_memory(self, _s): return None
    def _mark_nondeterministic(self, *_a): self.nondeterministic = True
    def _sidecars(self, _b): pass
    def _note_cap(self, *_a): pass
    def _worker(self, cmd, *a):
        if cmd == 'refill': return {}
        out = a[a.index('--out') + 1]; open(out, 'w').close(); self.gates.setdefault(out, self.gates['repair'])
        return {'status': 'routed', 'stitched': [1], 'failed': [], 'bridges': 1, 'healed': ['GND']}
    def tool_gate(self, board=None): self.last_gate = self.gates[board or self.current]; return self.last_gate
    def tool_fix_violations(self, base=None, budget_s=None):
        self.fix_calls.append((base, budget_s))
        if isinstance(self.fixed, Exception): raise self.fixed
        if self.fixed: self.current = 'fixed'; self.gates['fixed'] = self.fixed; self.last_gate = self.fixed
        return {}


STEPS = [lambda p: p.tool_finish_leg('GND'), lambda p: p.tool_long_finish('GND'), lambda p: p.tool_stitch(), lambda p: p.tool_heal()]


@pytest.mark.parametrize('step', STEPS)
def test_a_repair_stands_once_its_faults_are_fixed(tmp_path, step):
    p = Stub(tmp_path, {'before': gate(7, 23), 'repair': gate(4, 24)}, fixed=gate(4, 23)); step(p)
    assert p.current == 'fixed' and p.last_gate['unconnected_total'] == 4
    assert p.fix_calls == [('before', pipeline.FIX_FIRST_S)]          # only the repair's own faults


@pytest.mark.parametrize('step', STEPS)
@pytest.mark.parametrize('fixed', [None, gate(5, 24), gate(8, 23), RuntimeError('no DRC')])
def test_it_is_undone_when_they_are_not(tmp_path, step, fixed):
    p = Stub(tmp_path, {'before': gate(7, 23), 'repair': gate(4, 24)}, fixed=fixed); step(p)
    assert p.current == 'before' and _accept_key(p.last_gate) == _accept_key(gate(7, 23)) and len(p.fix_calls) == 1


@pytest.mark.parametrize('after', [gate(7, 24), gate(8, 30), gate(4, 23 + pipeline.FIX_FIRST_MAX + 1)])
def test_no_attempt_without_a_gain_or_with_too_many_faults(tmp_path, after):
    p = Stub(tmp_path, {'before': gate(7, 23), 'repair': after}, fixed=gate(4, 23)); p.tool_stitch()
    assert p.current == 'before' and not p.fix_calls


def test_a_clean_repair_is_kept_as_before_and_the_switch_works(tmp_path):
    p = Stub(tmp_path, {'before': gate(7, 23), 'repair': gate(4, 23)}); p.tool_stitch(); assert p.current != 'before' and not p.fix_calls
    p = Stub(tmp_path, {'before': gate(7, 23), 'repair': gate(4, 24)}, fixed=gate(4, 23), cfg={'fix_undone_repairs': False}); p.tool_stitch(); assert p.current == 'before' and not p.fix_calls


class _Engine:
    """subprocess.run for the engine: writes the board and the report."""
    def __init__(self, rc=0, write=True): self.rc = rc; self.write = write; self.cmd = None
    def __call__(self, cmd, **_k):
        self.cmd = cmd
        if self.write: open(cmd[cmd.index('-o') + 1], 'w').close()
        json.dump({'exit_code': self.rc, 'exit_reason': 'open_connections'}, open(cmd[cmd.index('--json') + 1], 'w'))
        return type('P', (), {'returncode': self.rc})()


def _engine(monkeypatch, p, after, **k):
    e = _Engine(**k); monkeypatch.setattr(pipeline.subprocess, 'run', e); tool_gate = p.tool_gate
    p.gates_after = after
    def g(board=None):
        b = board or p.current
        if b not in p.gates: p.gates[b] = after
        return tool_gate(board)
    p.tool_gate = g
    return e


def test_the_engine_repair_is_kept_only_when_it_helps(tmp_path, monkeypatch):
    p = Stub(tmp_path, {'before': gate(4, 64)}); e = _engine(monkeypatch, p, gate(1, 64)); r = p.tool_engine_repair()
    assert r['status'] == 'accepted' and p.current != 'before' and p.last_gate['unconnected_total'] == 1
    assert '--reroute' not in e.cmd and '--soft-zones' in e.cmd          # the board's copper stays, the engine lifts what it must
    for after in (gate(4, 64), gate(5, 64), gate(1, 65)):
        p = Stub(tmp_path, {'before': gate(4, 64)}); _engine(monkeypatch, p, after); r = p.tool_engine_repair()
        assert r['status'] == 'reverted' and p.current == 'before' and p.last_gate['unconnected_total'] == 4


def _tidied(tmp_path, monkeypatch, before, repaired, steps, cfg=None):
    # steps: what trimming, stitching and `close` make of the board, in that order; None = nothing
    p = Stub(tmp_path, {'before': before}, cfg=cfg); _engine(monkeypatch, p, repaired); p.asked = []; worker = p._worker
    def step(name, after):
        p.asked.append(name)
        if after: b = os.path.join(p.workdir, name); open(b, 'w').close(); p.gates[b] = after; p.current = b; p.last_gate = after
    def w(cmd, *a):
        if cmd != 'nudge_trim': return worker(cmd, *a)
        p.asked.append('trim'); a = dict(zip(a[::2], a[1::2])); assert json.load(open(a['--spec'])) == {'nets': None}
        if steps[0]: open(a['--out'], 'w').close(); p.gates[a['--out']] = steps[0]
        return {'trimmed': 1 if steps[0] else 0}
    p._worker = w; p.tool_stitch = lambda: step('stitch', steps[1]); p.tool_close_gaps = lambda: step('close', steps[2]); return p, p.tool_engine_repair(focused=True)


def _g(open_, faults, signals=0, pour=0): return dict(gate(open_, faults), split_signal_nets=['S%d' % i for i in range(signals)], pour_items=pour)


def test_a_repair_is_tidied_up_before_it_is_judged(tmp_path, monkeypatch):
    # a loose end of the old track is all that speaks against it
    p, r = _tidied(tmp_path, monkeypatch, _g(2, 3, 2), _g(1, 4, 1), (_g(1, 3, 1), None, None)); assert r['status'] == 'accepted' and p.asked == ['trim'] and not p.fix_calls and p.last_gate['unconnected_total'] == 1
    # the pin is joined, the ground cut into pieces: they are joined again first
    p, r = _tidied(tmp_path, monkeypatch, _g(4, 16, 2, 2), _g(6, 19, 1, 5), (_g(6, 16, 1, 5), _g(5, 16, 1, 4), _g(3, 16, 1, 2))); assert r['status'] == 'accepted' and p.asked == ['trim', 'stitch', 'close']
    p, r = _tidied(tmp_path, monkeypatch, _g(4, 16, 2, 2), _g(6, 19, 1, 5), (_g(6, 16, 1, 5), _g(3, 16, 1, 2), None)); assert r['status'] == 'accepted' and p.asked == ['trim', 'stitch']


def test_a_tidied_repair_that_is_still_worse_is_undone(tmp_path, monkeypatch):
    p, r = _tidied(tmp_path, monkeypatch, _g(4, 16, 2, 2), _g(6, 19, 1, 5), (_g(6, 16, 1, 5), None, None)); assert r['status'] == 'reverted' and p.current == 'before' and p.last_gate['unconnected_total'] == 4
    p, r = _tidied(tmp_path, monkeypatch, _g(2, 3, 2), _g(1, 4, 1), (_g(1, 5, 1), None, None)); assert r['status'] == 'reverted' and p.current == 'before' and len(p.fix_calls) == 1      # a trim that adds faults is undone, and the faults get their one go
    p, r = _tidied(tmp_path, monkeypatch, _g(4, 16, 2, 2), _g(6, 19, 2, 4), (_g(1, 16),) * 3); assert r['status'] == 'reverted' and not p.asked             # nothing joined: not worth the time
    p, r = _tidied(tmp_path, monkeypatch, _g(2, 3, 2), _g(1, 4, 1), (_g(1, 3, 1), None, None), {'fix_undone_repairs': False}); assert r['status'] == 'reverted' and not p.asked


def test_running_out_of_time_while_tidying_up_keeps_what_is_there(tmp_path, monkeypatch):
    real = Pipeline._trim_loose; late = lambda self, g, nets=None: (real(self, g, nets), (_ for _ in ()).throw(pipeline.DeadlinePassed('late')))[0]; monkeypatch.setattr(Pipeline, '_trim_loose', late)
    p, r = _tidied(tmp_path, monkeypatch, _g(2, 3, 2), _g(1, 4, 1), (_g(1, 3, 1), None, None)); assert r['status'] == 'accepted' and p.last_gate['unconnected_total'] == 1
    p, r = _tidied(tmp_path, monkeypatch, _g(2, 3, 2), _g(1, 4, 1), (None, None, None)); assert r['status'] == 'reverted' and p.current == 'before'


def test_a_failed_engine_leaves_the_board_alone(tmp_path, monkeypatch):
    p = Stub(tmp_path, {'before': gate(4, 64)}); _engine(monkeypatch, p, gate(0, 64), rc=2); assert p.tool_engine_repair()['status'] == 'engine_failed' and p.current == 'before'
    p = Stub(tmp_path, {'before': gate(4, 64)}); _engine(monkeypatch, p, gate(0, 64), rc=3, write=False); assert p.tool_engine_repair()['status'] == 'engine_failed' and p.current == 'before'


@pytest.mark.parametrize('cfg', [{'route_open_only': True}, {'strip_existing': False}])
def test_the_users_own_copper_is_never_offered_to_it(tmp_path, monkeypatch, cfg):
    p = Stub(tmp_path, {'before': gate(4, 64)}, cfg=cfg); e = _engine(monkeypatch, p, gate(0, 64))
    assert p.tool_engine_repair()['status'] == 'skipped_existing_copper' and e.cmd is None and p.current == 'before'


def test_the_focused_finish_is_its_own_step(tmp_path, monkeypatch):
    p = Stub(tmp_path, {'before': gate(4, 64)}); e = _engine(monkeypatch, p, gate(4, 64)); p.tool_engine_repair(); assert '--route-open-only' not in e.cmd
    e.cmd = None; assert p.tool_engine_repair(focused=True)['status'] == 'reverted'          # the same board, but another question
    assert e.cmd.count('--route-open-only') == 1 and int(e.cmd[e.cmd.index('--work') + 1]) <= pipeline.FOCUSED_WORK
    e.cmd = None; assert p.tool_engine_repair(focused=True)['status'] == 'same_board' and e.cmd is None
    assert [t for t, _r in p.records] == ['engine_repair', 'engine_finish']
    p = Stub(tmp_path, {'before': gate(4, 64)}); _engine(monkeypatch, p, gate(3, 64)); assert p.tool_engine_repair(focused=True)['status'] == 'accepted' and p.last_gate['unconnected_total'] == 3
    p = Stub(tmp_path, {'before': gate(4, 64)}); _engine(monkeypatch, p, gate(3, 65)); assert p.tool_engine_repair(focused=True)['status'] == 'reverted' and p.current == 'before'
    p = Stub(tmp_path, {'before': gate(4, 64)}, cfg={'strip_existing': False}); e = _engine(monkeypatch, p, gate(0, 64)); assert p.tool_engine_repair(focused=True)['status'] == 'skipped_existing_copper' and e.cmd is None


def test_it_does_not_repeat_itself_on_the_same_board(tmp_path, monkeypatch):
    p = Stub(tmp_path, {'before': gate(4, 64)}); e = _engine(monkeypatch, p, gate(4, 64)); assert p.tool_engine_repair()['status'] == 'reverted'
    e.cmd = None; assert p.tool_engine_repair()['status'] == 'same_board' and e.cmd is None
    p.current = 'other'; p.gates['other'] = p.last_gate = gate(3, 64); p.tool_engine_repair(); assert e.cmd
