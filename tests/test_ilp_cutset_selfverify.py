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
"""#262 P-C (Phase 1 item 5): self-verifying cutset.

_plan_attempts' cutset stage proposes ONE victim set from a
soft-grid search; pricing then re-plans on the hard grid. In the
#262 census, 16 of 23 cutset-only net-rounds (70%) died at pricing
-- the proposed set was not hard-sufficient and the net, whose
only candidate it was, ended no_candidate.

P-C: each proposed set is verified on the hard grid (route_plan
ignoring exactly that set -- the same plan _plan_path runs for
pricing; _plan_path builds its grid with ignore = {net} | victims,
so pricing does honour the set it is given). A failing set
escalates its victims' phi and the search proposes the next set,
up to CUTSET_MAX_TRIES = 3 sets; only a verified set is offered.
Tries are recorded in diag['cutset_tries'].

The board: a split net facing TWO parallel walls (different nets,
both copper layers, spanning the planning window). No single
victim suffices (singles probe empty), so the cutset is the only
candidate source. A scripted first cutset proposal (a bogus net)
stands in for a hard-insufficient real proposal: before P-C it was
offered unverified and died at pricing (0 candidates); after P-C
the next proposal is generated, verified, priced.

Run: python3 tests/test_ilp_cutset_selfverify.py  (needs pcbnew;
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


def _track(b, x1, y1, x2, y2, code, layer=None):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
    t.SetWidth(NM(0.25)); t.SetLayer(layer if layer is not None else pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)


def _walled_board(path):
    b = pcbnew.BOARD()
    codes = {}
    for name in ('SIG', 'WX', 'WY'):
        n = pcbnew.NETINFO_ITEM(b, name); b.Add(n); codes[name] = n.GetNetCode()
    _pad(b, 'U1', '1', 20, 20, codes['SIG']); _pad(b, 'U2', '1', 30, 20, codes['SIG'])
    _pad(b, 'U3', '1', 80, 20, codes['SIG']); _pad(b, 'U4', '1', 90, 20, codes['SIG'])
    _track(b, 20, 20, 30, 20, codes['SIG']); _track(b, 80, 20, 90, 20, codes['SIG'])
    for x, net in ((45, 'WX'), (55, 'WY')):
        _track(b, x, 8, x, 32, codes[net], pcbnew.F_Cu)
        _track(b, x, 8, x, 32, codes[net], pcbnew.B_Cu)
    pcbnew.SaveBoard(path, b)


def test_cutset_is_the_only_source_and_is_verified():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'w.kicad_pcb')
    _walled_board(path)
    diag = {}
    plan = w._plan_attempts(path, 'SIG', diag=diag)
    assert plan is not None, diag
    _A, _Bp, attempts = plan
    assert diag['singles'] == 0, diag
    assert attempts == [('WX', 'WY')] or attempts == [('WY', 'WX')], attempts
    assert diag['cutset_tries'] == [{'victims': list(attempts[0]), 'hard_plan': True}], diag
    cands = w._ilp_candidates(path, 'SIG')
    assert len(cands) == 1 and set(cands[0]['victims']) == {'WX', 'WY'}, cands


def test_hard_insufficient_first_set_generates_next():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'w.kicad_pcb')
    _walled_board(path)
    orig = w.Grid.cutset_astar
    calls = {'n': 0}
    def fake(self, *args, **kw):
        calls['n'] += 1
        if calls['n'] == 1:
            return ([(0, 30.0, 20.0), (0, 80.0, 20.0)], ('ZZZ',))
        return orig(self, *args, **kw)
    w.Grid.cutset_astar = fake
    try:
        diag = {}
        plan = w._plan_attempts(path, 'SIG', diag=diag)
        cands = w._ilp_candidates(path, 'SIG', diag={})
    finally:
        w.Grid.cutset_astar = orig
    _A, _Bp, attempts = plan
    assert calls['n'] == 3, calls  # 2 in _plan_attempts (bogus, real) + 1 re-plan inside _ilp_candidates
    assert diag['cutset_tries'][0] == {'victims': ['ZZZ'], 'hard_plan': False}, diag
    assert diag['cutset_tries'][1]['hard_plan'] is True, diag
    assert len(attempts) == 1 and set(attempts[0]) == {'WX', 'WY'}, attempts
    assert len(cands) == 1, cands


def test_cutset_exhaustion_is_bounded_and_recorded():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'w.kicad_pcb')
    _walled_board(path)
    orig = w.Grid.cutset_astar
    w.Grid.cutset_astar = lambda self, *a, **kw: ([(0, 30.0, 20.0), (0, 80.0, 20.0)], ('ZZZ',))
    try:
        diag = {}
        plan = w._plan_attempts(path, 'SIG', diag=diag)
    finally:
        w.Grid.cutset_astar = orig
    _A, _Bp, attempts = plan
    assert attempts == [], attempts
    assert len(diag['cutset_tries']) == w.CUTSET_MAX_TRIES == 3, diag
    assert all(t['hard_plan'] is False for t in diag['cutset_tries']), diag
    assert 'cutset_victims' not in diag, diag


if __name__ == '__main__':
    test_cutset_is_the_only_source_and_is_verified()
    test_hard_insufficient_first_set_generates_next()
    test_cutset_exhaustion_is_bounded_and_recorded()
    print('ilp cutset self-verify OK')
