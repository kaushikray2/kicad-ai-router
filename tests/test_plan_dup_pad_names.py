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
rounded position, but _comp_of keys components by pad name
(REF.NUMBER): duplicate pad numbers in one footprint (a common
pattern) or duplicate footprint references make the later pad
overwrite the earlier one's component, the closest-pair loop
finds no cross-component pair, `best` stays None and the unpack
raised -- killing the worker (ilp_repair / finish_leg /
finish_attempt all die with no result). The guard returns the
existing no-plan outcome instead. This is the crash behind the
b52dd17e job's three dead ilp_repair calls (backend 1.10.2).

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
    # _plan_attempts must return its no-plan outcome (None), not raise.
    assert w._plan_attempts(path, 'SIG') is None
    # _plan_path must return its no_plan early result, not raise.
    early, A, Bp, simp, window, cost = w._plan_path(path, 'SIG', [])
    assert early is not None and early.get('status') == 'no_plan', early
    assert simp is None
    # _ilp_candidates (the ilp_repair entry) maps it to no candidates.
    assert w._ilp_candidates(path, 'SIG') == []


def test_duplicate_pad_numbers_do_not_crash_planning():
    _check(_board_dup_pad_numbers)


def test_duplicate_references_do_not_crash_planning():
    _check(_board_dup_refs)


if __name__ == '__main__':
    test_duplicate_pad_numbers_do_not_crash_planning()
    test_duplicate_references_do_not_crash_planning()
    print('plan dup pad names OK')
