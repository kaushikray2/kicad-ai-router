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
"""#262 P-D (Phase 1 item 5): ilp/finish leg execution hardening.

Before P-D, cmd_finish_attempt ran its whole clearance-bump ladder
in ONE child process: the bump re-plans are load+mutate cycles, and
this KiCad build's pcbnew degrades under repeated cycles in one
process -- in the #262 census 13 of 28 ilp legs died that way and
surfaced only as silent 'no_result' outcomes (the parent discarded
the child's stderr and the child wrote no result).

P-D: each ladder rung runs in a fresh child process
(finish_attempt_once, one load+plan+attempt cycle), exceptions in
a rung come back as a structured ladder verdict, the
cmd_finish_attempt coordinator turns a dead rung into an
error-with-reason result, and cmd_ilp_repair records such legs as
outcome 'error' with the reason and the child's stderr tail in the
#262 taxonomy (totals gain a legs_error bucket). A leg must never
end as a silent no_result again.

Run: python3 tests/test_ilp_leg_isolation.py  (needs pcbnew;
skips cleanly without it)"""
import importlib.machinery, importlib.util, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
try:
    import pcbnew
except ImportError:
    import pytest
    pcbnew = pytest.importorskip('pcbnew')
ld = importlib.machinery.SourceFileLoader('w', os.path.join(os.path.dirname(__file__), '..', 'ai_router', 'worker.py'))
sp = importlib.util.spec_from_loader('w', ld); w = importlib.util.module_from_spec(sp); sp.loader.exec_module(w)


def NM(v): return int(round(v * 1e6))


def _pad(b, ref, num, x, y, code):
    fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
    p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
    p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
    p.SetNetCode(code); p.SetName(num); fp.Add(p)


def _track(b, x1, y1, x2, y2, code):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
    t.SetWidth(NM(0.25)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)


def _split_board(path, net='SIGA'):
    b = pcbnew.BOARD()
    n = pcbnew.NETINFO_ITEM(b, net); b.Add(n); code = n.GetNetCode()
    _pad(b, 'U1', '1', 20, 20, code); _pad(b, 'U2', '1', 30, 20, code)
    _pad(b, 'U3', '1', 80, 20, code); _pad(b, 'U4', '1', 90, 20, code)
    _track(b, 20, 20, 30, 20, code); _track(b, 80, 20, 90, 20, code)
    pcbnew.SaveBoard(path, b)


def _cand(net, cost, segs, victims=()):
    return {'net': net, 'victims': tuple(victims), 'segs': list(segs), 'vias': [],
            'cost': float(cost), 'tw': 0.25, 'vr': 0.3}


class _FakeGen:
    def __init__(self, table): self.table = table; self.seen = set()
    def __call__(self, board_path, net, diag=None):
        if diag is not None:
            diag.update({'plan': 'ok', 'plan_reason': 'ok', 'exception': None,
                         'attempts': 1, 'priced': 1, 'dropped': {},
                         'candidates': len(self.table.get(net, []))})
        if net in self.seen: return []
        self.seen.add(net)
        return list(self.table.get(net, []))


def test_once_reports_plan_exception_structurally():
    orig = w._plan_path
    def boom(board, net, victims, bump=0.0): raise RuntimeError('swig degraded')
    w._plan_path = boom
    try:
        v = w.cmd_finish_attempt_once('x.kicad_pcb', 'y.kicad_pcb', 'SIGA', [], bump=0.05)
    finally:
        w._plan_path = orig
    assert v['ladder'] == 'error' and v['exception'] == 'RuntimeError', v
    assert 'swig degraded' in v['detail'], v


def test_once_early_exit_for_unknown_net():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _split_board(path)
    v = w.cmd_finish_attempt_once(path, out, 'GHOST', [])
    assert v['ladder'] == 'early' and v['result']['status'] == 'error', v


def test_coordinator_dead_rung_is_error_with_reason():
    orig = w._worker_child
    w._worker_child = lambda cmdline, rpath, timeout, **kw: (None, {'reason': 'child_died:JSONDecodeError', 'stderr_tail': 'swig boom'})
    try:
        res = w.cmd_finish_attempt('x.kicad_pcb', 'y.kicad_pcb', 'SIGA', [])
    finally:
        w._worker_child = orig
    assert res['status'] == 'error' and res['reason'] == 'child_died:JSONDecodeError', res
    assert res['stderr_tail'] == 'swig boom', res


def test_coordinator_ladder_semantics():
    # rollback at bump 0, routed at bump 0.05 -> routed + clr_bump;
    # each rung must be its own child invocation with its own bump.
    orig = w._worker_child
    calls = []
    def fake(cmdline, rpath, timeout, **kw):
        bump = float(cmdline[cmdline.index('--bump') + 1]); calls.append(bump)
        if bump == 0.0: return {'ladder': 'rollback'}, None
        return {'ladder': 'routed', 'result': {'status': 'routed', 'net': 'SIGA'}}, None
    w._worker_child = fake
    td = tempfile.mkdtemp(); out = os.path.join(td, 'y.kicad_pcb')
    try:
        res = w.cmd_finish_attempt('x.kicad_pcb', out, 'SIGA', [])
    finally:
        w._worker_child = orig
    assert calls == [0.0, 0.05], calls
    assert res['status'] == 'routed' and res['clr_bump'] == 0.05, res


def test_coordinator_no_plan_at_bump0_ends_attempt():
    orig = w._worker_child
    calls = []
    def fake(cmdline, rpath, timeout, **kw):
        calls.append(cmdline[cmdline.index('--bump') + 1])
        return {'ladder': 'early', 'result': {'status': 'no_plan', 'net': 'SIGA'}}, None
    w._worker_child = fake
    try:
        res = w.cmd_finish_attempt('x.kicad_pcb', 'y.kicad_pcb', 'SIGA', [])
    finally:
        w._worker_child = orig
    assert calls == ['0.0'] and res['status'] == 'no_plan', (calls, res)


def test_ilp_dead_leg_is_error_with_reason_and_stderr():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _split_board(path)
    table = {'SIGA': [_cand('SIGA', 1.0, [(0, 30.0, 20.0, 70.0, 20.0)])]}
    orig_gen, orig_child = w._ilp_candidates, w._worker_child
    w._ilp_candidates = _FakeGen(table)
    w._worker_child = lambda cmdline, rpath, timeout, **kw: (None, {'reason': 'child_died:ValueError', 'stderr_tail': 'Zones gone'})
    try:
        res = w.cmd_ilp_repair(path, out, ['SIGA'])
    finally:
        w._ilp_candidates, w._worker_child = orig_gen, orig_child
    assert res['nets'] == {'SIGA': 'error'}, res['nets']
    leg = res['diag']['rounds'][0]['legs'][0]
    assert leg['outcome'] == 'error' and leg['reason'] == 'child_died:ValueError', leg
    assert leg['stderr_tail'] == 'Zones gone', leg
    t = res['diag']['totals']
    assert t['legs_error'] == {'child_died:ValueError': 1}, t
    assert t['legs_no_result'] == {}, t


def test_real_leg_still_routes_through_coordinator():
    # End-to-end on the open-field split board: the leg child chain
    # (ilp -> finish_attempt coordinator -> finish_attempt_once)
    # must still land the route.
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _split_board(path)
    res = w.cmd_ilp_repair(path, out, ['SIGA'])
    assert res['nets'] == {'SIGA': 'routed'}, res['nets']
    assert res['diag']['totals']['legs_by_outcome'] == {'routed': 1}, res['diag']['totals']


if __name__ == '__main__':
    test_once_reports_plan_exception_structurally()
    test_once_early_exit_for_unknown_net()
    test_coordinator_dead_rung_is_error_with_reason()
    test_coordinator_ladder_semantics()
    test_coordinator_no_plan_at_bump0_ends_attempt()
    test_ilp_dead_leg_is_error_with_reason_and_stderr()
    test_real_leg_still_routes_through_coordinator()
    print('ilp leg isolation OK')
