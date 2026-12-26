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
"""#262 (Phase 1 item 5): the shared attempt tabu.

Before the tabu, a failed (board, net, victims) attempt could be
re-executed by later rounds and later stages of the same run --
ilp_repair replays finish_leg's already-failed attempts on an
unchanged board by construction (the #262 B1 finding). Now a
failed attempt -- (board sha256, net, frozenset(victims)) plus the
environment it ran under (refs #315: reservation state, ban law,
layer-cost spec) -- is recorded once and never re-executed in the
run under that environment: the set is shared between
cmd_finish_leg and cmd_ilp_repair through a per-run JSON file the
pipeline passes to both worker processes (--tabu-file), and
process-locally when no file is given. Skips/drops are recorded
(finish_leg result['tabu_skips']; ilp diag tabu_dropped, aggregated
in the totals).

Run: python3 tests/test_ilp_tabu.py  (needs pcbnew; skips
cleanly without it)"""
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


class _tabu_env:
    # Point the worker's tabu at a fresh temp file, restore after.
    def __enter__(self):
        self._f, self._t = w.TABU_FILE, w._TABU
        td = tempfile.mkdtemp(); self.path = os.path.join(td, 'tabu.json')
        w.TABU_FILE = self.path; w._TABU = None
        return self.path
    def __exit__(self, *a):
        w.TABU_FILE, w._TABU = self._f, self._t


def test_tabu_file_roundtrip_across_processes():
    with _tabu_env() as tf:
        w._tabu_add('sha1', 'NET', ('A', 'B'))
        assert w._tabu_contains('sha1', 'NET', ('A', 'B'))
        assert not w._tabu_contains('sha1', 'NET', ('A',))
        assert not w._tabu_contains('sha2', 'NET', ('A', 'B'))
        w._TABU = None  # simulate a fresh worker process
        assert w._tabu_contains('sha1', 'NET', ('A', 'B'))
        import json; rows = json.load(open(tf))
        # refs #315: each row carries the attempt environment as a
        # 4th field (here the module defaults at add time).
        assert rows == [['sha1', 'NET', ['A', 'B'], w._tabu_env()]], rows


def test_finish_leg_skips_tabu_attempt():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _split_board(path)
    with _tabu_env():
        w._tabu_add(w._board_sha(path), 'SIGA', ())
        res = w.cmd_finish_leg(path, out, 'SIGA')
    assert res['status'] == 'no_path', res
    assert res['tabu_skips'] == [[]], res


def test_ilp_drops_tabu_candidate():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _split_board(path)
    table = {'SIGA': [_cand('SIGA', 1.0, [(0, 30.0, 20.0, 70.0, 20.0)])]}
    orig = w._ilp_candidates; w._ilp_candidates = _FakeGen(table)
    try:
        with _tabu_env():
            w._tabu_add(w._board_sha(path), 'SIGA', ())
            res = w.cmd_ilp_repair(path, out, ['SIGA'])
    finally:
        w._ilp_candidates = orig
    assert res['nets'] == {'SIGA': 'no_candidate'}, res['nets']
    assert res['diag']['totals']['tabu_dropped'] == 1, res['diag']['totals']
    assert res['diag']['totals']['legs_executed'] == 0, res['diag']['totals']


def test_ilp_failed_leg_enters_tabu():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _split_board(path)
    table = {'SIGA': [_cand('SIGA', 1.0, [(0, 30.0, 20.0, 70.0, 20.0)])]}
    orig_g, orig_c = w._ilp_candidates, w._worker_child
    w._ilp_candidates = _FakeGen(table)
    w._worker_child = lambda cmdline, rpath, timeout: ({'status': 'failed'}, None)
    try:
        with _tabu_env():
            res = w.cmd_ilp_repair(path, out, ['SIGA'])
            assert res['nets'] == {'SIGA': 'failed'}, res['nets']
            assert w._tabu_contains(w._board_sha(path), 'SIGA', ())
    finally:
        w._ilp_candidates, w._worker_child = orig_g, orig_c


if __name__ == '__main__':
    test_tabu_file_roundtrip_across_processes()
    test_finish_leg_skips_tabu_attempt()
    test_ilp_drops_tabu_candidate()
    test_ilp_failed_leg_enters_tabu()
    print('ilp tabu OK')
