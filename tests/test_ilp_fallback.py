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
"""#262 (Phase 1 item 5): next-candidate fallback in ilp_repair.

Before the fallback, when the ILP-selected candidate's leg failed,
the net's round ended as failed even when another priced,
compatible candidate for the same net existed. Now the round
tries the net's next compatible candidate (cost order), respecting
the conflict graph -- shared victims, geometry, and the #265
victim-net rule -- against legs already routed this round and
selected legs still pending, and skipping candidates the shared
tabu has recorded. Fallback legs are flagged in the diag.

Run: python3 tests/test_ilp_fallback.py  (needs pcbnew; skips
cleanly without it)"""
import importlib.machinery, importlib.util, os, shutil, sys, tempfile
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


def _run(table, nets, child):
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _split_board(path)
    orig_g, orig_c = w._ilp_candidates, w._worker_child
    w._ilp_candidates = _FakeGen(table); w._worker_child = child
    try:
        return w.cmd_ilp_repair(path, out, nets), path
    finally:
        w._ilp_candidates, w._worker_child = orig_g, orig_c


def _arg(cmdline, flag):
    return cmdline[cmdline.index(flag) + 1]


def _routed(cmdline, net):
    # A real routed leg writes its output board; emulate that.
    shutil.copy(_arg(cmdline, '--board'), _arg(cmdline, '--out'))
    return {'status': 'routed', 'net': net}, None


def test_selected_failure_falls_back_to_next_candidate():
    segs = [(0, 30.0, 20.0, 70.0, 20.0)]
    table = {'SIGA': [_cand('SIGA', 1.0, segs), _cand('SIGA', 2.0, [(0, 30.0, 60.0, 70.0, 60.0)], victims=('VX',))]}
    def child(cmdline, rpath, timeout):
        if _arg(cmdline, '--victims') == 'VX': return _routed(cmdline, 'SIGA')
        return {'status': 'failed'}, None
    res, _p = _run(table, ['SIGA'], child)
    assert res['nets'] == {'SIGA': 'routed'}, res['nets']
    legs = res['diag']['rounds'][0]['legs']
    assert len(legs) == 2, legs
    assert legs[0]['outcome'] == 'failed' and 'fallback' not in legs[0], legs
    assert legs[1]['outcome'] == 'routed' and legs[1]['fallback'] is True, legs
    assert res['diag']['totals']['legs_by_outcome'] == {'failed': 1, 'routed': 1}


def test_fallback_respects_conflict_with_routed_leg():
    shared = [(0, 30.0, 20.0, 70.0, 20.0)]
    table = {'SIGB': [_cand('SIGB', 0.5, shared)],
             'SIGA': [_cand('SIGA', 1.0, [(0, 30.0, 60.0, 70.0, 60.0)]),
                      _cand('SIGA', 2.0, shared, victims=('VX',))]}
    def child(cmdline, rpath, timeout):
        if _arg(cmdline, '--net') == 'SIGB': return _routed(cmdline, 'SIGB')
        return {'status': 'failed'}, None
    res, _p = _run(table, ['SIGA', 'SIGB'], child)
    assert res['nets'] == {'SIGA': 'failed', 'SIGB': 'routed'}, res['nets']
    legs = res['diag']['rounds'][0]['legs']
    # SIGB's routed leg + SIGA's selected leg only: SIGA's second
    # candidate conflicts with the routed SIGB leg and is skipped.
    assert len(legs) == 2, legs
    assert all('fallback' not in l for l in legs), legs


def test_fallback_skips_tabu_candidate():
    # The second candidate's triple enters the tabu DURING the
    # round (recorded by the first leg's child, standing in for an
    # in-round recording on the same board state): the fallback
    # must skip it and record the skip. (A candidate already tabu
    # at generation time is dropped earlier still -- commit 3's
    # tabu_dropped, covered in test_ilp_tabu.py.)
    segs = [(0, 30.0, 20.0, 70.0, 20.0)]
    table = {'SIGA': [_cand('SIGA', 1.0, segs), _cand('SIGA', 2.0, [(0, 30.0, 60.0, 70.0, 60.0)], victims=('VX',))]}
    td = tempfile.mkdtemp(); path = os.path.join(td, 'a.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _split_board(path)
    def child(cmdline, rpath, timeout):
        w._tabu_add(w._board_sha(path), 'SIGA', ('VX',))
        return {'status': 'failed'}, None
    orig_g, orig_c, orig_t = w._ilp_candidates, w._worker_child, w._TABU
    w._ilp_candidates = _FakeGen(table); w._worker_child = child; w._TABU = None
    try:
        res = w.cmd_ilp_repair(path, out, ['SIGA'])
    finally:
        w._ilp_candidates, w._worker_child, w._TABU = orig_g, orig_c, orig_t
    assert res['nets'] == {'SIGA': 'failed'}, res['nets']
    r1 = res['diag']['rounds'][0]
    assert len(r1['legs']) == 1, r1['legs']
    assert r1['fallback_tabu_skips'] == 1, r1


if __name__ == '__main__':
    test_selected_failure_falls_back_to_next_candidate()
    test_fallback_respects_conflict_with_routed_leg()
    test_fallback_skips_tabu_candidate()
    print('ilp fallback OK')
