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
"""#263: _plan_attempts / _plan_path crashed with
"TypeError: cannot unpack non-iterable NoneType object" on a split
net whose pads share a NAME. _pad_clusters counts clusters by
rounded position, but _comp_of keyed components by pad name
(REF.NUMBER): duplicate pad numbers in one footprint (a common
pattern) or duplicate footprint references made the later pad
overwrite the earlier one's component, the closest-pair loop
found no cross-component pair, `best` stayed None and the unpack
raised -- killing the worker (ilp_repair / finish_leg /
finish_attempt all die with no result). This is the crash behind
the b52dd17e job's three dead ilp_repair calls (backend 1.10.2).

The #263 guard (return the existing no-plan outcome) was the
interim fix. #267 is the root repair: _comp_of keys by pad UUID,
so the same-named pads are distinct components and planning now
returns a real cross-component plan. These tests pin BOTH halves:
no call may raise, and planning must produce a plan (a regression
to name keying would fail the plan assertions, not just crash).

Run: python3 tests/test_plan_dup_pad_names.py  (needs pcbnew;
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


def _pad(b, fp, num, x, y, code):
    p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
    p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
    p.SetNetCode(code); p.SetName(num); fp.Add(p)


def _board_dup_pad_numbers(path):
    b = pcbnew.BOARD()
    sig = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(sig); code = sig.GetNetCode()
    fp = pcbnew.FOOTPRINT(b); fp.SetReference('U1'); b.Add(fp)
    _pad(b, fp, '1', 20, 20, code)
    _pad(b, fp, '1', 80, 20, code)  # same number, unconnected
    pcbnew.SaveBoard(path, b)


def _board_dup_refs(path):
    b = pcbnew.BOARD()
    sig = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(sig); code = sig.GetNetCode()
    for x in (20, 80):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference('U1'); b.Add(fp)
        _pad(b, fp, '1', x, 20, code)
    pcbnew.SaveBoard(path, b)


def _check(board_builder):
    td = tempfile.mkdtemp(); path = os.path.join(td, 'dup.kicad_pcb')
    board_builder(path)
    # No-crash (#263): none of these calls may raise. Root repair
    # (#267): _plan_attempts must return a real plan between the
    # two distinct same-named pads, not the guard's None outcome.
    plan = w._plan_attempts(path, 'SIG')
    assert plan is not None, 'duplicate pad names still collapse planning'
    A, Bp, attempts = plan
    assert A[4].m_Uuid.AsString() != Bp[4].m_Uuid.AsString()
    assert attempts, attempts
    # _plan_path must plan the leg (early None, path present).
    early, A, Bp, simp, window, cost = w._plan_path(path, 'SIG', [])
    assert early is None and simp is not None, early
    # _ilp_candidates (the ilp_repair entry) prices >= 1 candidate.
    assert len(w._ilp_candidates(path, 'SIG')) >= 1


def test_duplicate_pad_numbers_do_not_crash_planning():
    _check(_board_dup_pad_numbers)


def test_duplicate_references_do_not_crash_planning():
    _check(_board_dup_refs)


if __name__ == '__main__':
    test_duplicate_pad_numbers_do_not_crash_planning()
    test_duplicate_references_do_not_crash_planning()
    print('plan dup pad names OK')
