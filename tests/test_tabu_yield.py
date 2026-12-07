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
"""refs #315: the skeleton yield vs the #262 attempt tabu, and the
_with_yield timeout merge.

62b08cc keyed the shared attempt tabu on (board sha, net, victims)
alone. An attempt that fails ONLY because the pour-skeleton
reservation was on -- the leg plans identically in both states, but
the victim re-bridge inside the attempt cannot cross a reserved
corridor -- was recorded under that bare key, and the _with_yield
retry (which stands the reservation down precisely so the attempt
can run unreserved) filtered the very same attempt out before
executing it: the board that would route on the retry never got it.
The tabu key now carries the attempt environment (reservation
state, ban law, layer-cost spec): a failure is evidence about the
attempt under the environment it ran in, not in every environment.

_with_yield also dropped one run's timeout fields: a first run
that timed out followed by a clean retry returned a result with no
timeout_hit, and a timed-out retry's fields were lost when both
runs failed. Both runs' timeout_hit / timeout_children now merge
into the returned result.

Run: python3 tests/test_tabu_yield.py  (needs pcbnew; skips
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


class _tabu_env:
    # Point the worker's tabu at a fresh temp file, restore after.
    def __enter__(self):
        self._f, self._t = w.TABU_FILE, w._TABU
        td = tempfile.mkdtemp(); self.path = os.path.join(td, 'tabu.json')
        w.TABU_FILE = self.path; w._TABU = None
        return self.path
    def __exit__(self, *a):
        w.TABU_FILE, w._TABU = self._f, self._t


def _smd_pad(b, ref, x, y, code):
    fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
    p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    p.SetSize(pcbnew.VECTOR2I(NM(1), NM(1)))
    p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
    p.SetNetCode(code); p.SetName('1'); fp.Add(p)


def _pth_pad(b, ref, x, y, code):
    fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
    p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_CIRCLE); p.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
    p.SetSize(pcbnew.VECTOR2I(NM(1.6), NM(1.6)))
    p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); ls.AddLayer(pcbnew.B_Cu); p.SetLayerSet(ls)
    p.SetDrillSize(pcbnew.VECTOR2I(NM(0.8), NM(0.8)))
    p.SetNetCode(code); p.SetName('1'); fp.Add(p)


def _track(b, x1, y1, x2, y2, code, layer=None):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
    t.SetWidth(NM(0.25)); t.SetLayer(layer if layer is not None else pcbnew.F_Cu); t.SetNetCode(code); b.Add(t)


def _bridge_board(path):
    # GND pour band y in [18, 32] across the whole board, reserved on
    # both copper layers; its skeleton edge runs along y=25. VICTIM is a single
    # track down x=50 joining its pads at (50, 4) and (50, 48). SIG's
    # pads at (42, 44) / (58, 44) connect only by ripping VICTIM where
    # it crosses y=44 -- south of the band and outside the leg's own
    # planning window, so the leg plans identically with the
    # reservation on or off. Executing the attempt removes VICTIM's
    # only track, so the re-bridge must join (50, 4) to (50, 48)
    # across the band: with the reservation on, the corridor spans
    # every bridge window and the attempt fails; with it off, the
    # bridge crosses freely and the leg routes.
    b = pcbnew.BOARD()
    gnd = pcbnew.NETINFO_ITEM(b, 'GND'); b.Add(gnd); gc = gnd.GetNetCode()
    vic = pcbnew.NETINFO_ITEM(b, 'VICTIM'); b.Add(vic); vc = vic.GetNetCode()
    sig = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(sig); sc = sig.GetNetCode()
    z = pcbnew.ZONE(b)
    zls = pcbnew.LSET(); zls.AddLayer(pcbnew.F_Cu); zls.AddLayer(pcbnew.B_Cu)
    z.SetLayerSet(zls); z.SetNetCode(gc); z.SetMinThickness(NM(0.25))
    o = z.Outline(); o.NewOutline(); ch = o.Outline(0)
    for (x, y) in [(0, 18), (100, 18), (100, 32), (0, 32)]:
        ch.Append(pcbnew.VECTOR2I(NM(x), NM(y)))
    ch.SetClosed(True)
    b.Add(z)
    _pth_pad(b, 'G1', 5, 25, gc); _pth_pad(b, 'G2', 95, 25, gc)
    _smd_pad(b, 'V1', 50, 4, vc); _smd_pad(b, 'V2', 50, 48, vc)
    _track(b, 50, 2, 50, 58, vc)  # past the leg window's edge: a track ending at the window boundary leaves an endpoint gap the A* slips through
    _track(b, 50, 36, 50, 52, vc, layer=pcbnew.B_Cu)  # B.Cu wall across the leg window only: without it the leg via-hops under the F.Cu wall. It touches no VICTIM pad, so the pad-cluster counts never see it; it only stops being a wall once VICTIM is ignored.
    _smd_pad(b, 'S1', 42, 44, sc); _smd_pad(b, 'S2', 58, 44, sc)
    pcbnew.SaveBoard(path, b)


def _is_fail(r):
    return r.get('status') not in ('routed', 'already_connected')


# --- the tabu key ----------------------------------------------------

def test_tabu_key_carries_reservation_state():
    with _tabu_env():
        try:
            w.SKELETON_ON = True
            w._tabu_add('sha1', 'NET', ('A',))
            assert w._tabu_contains('sha1', 'NET', ('A',))
            w.SKELETON_ON = False
            assert not w._tabu_contains('sha1', 'NET', ('A',)), \
                'a failure under the reservation tabu-blocks the yielded retry'
            w._TABU = None  # fresh process: the environment survives the file round-trip
            assert not w._tabu_contains('sha1', 'NET', ('A',))
            w.SKELETON_ON = True
            assert w._tabu_contains('sha1', 'NET', ('A',))
        finally:
            w.SKELETON_ON = False


def test_tabu_key_carries_law_and_cost():
    with _tabu_env():
        w._tabu_add('sha1', 'NET', ('A',))
        assert w._tabu_contains('sha1', 'NET', ('A',))
        try:
            w.LAYER_COST_RAW = 'F.Cu:2.0'
            assert not w._tabu_contains('sha1', 'NET', ('A',)), \
                'an attempt priced under another layer-cost spec is a different attempt'
            w.LAYER_COST_RAW = None
            w.NO_TRACKS_ON_RAW = 'In1.Cu'
            assert not w._tabu_contains('sha1', 'NET', ('A',)), \
                'an attempt planned under another ban law is a different attempt'
        finally:
            w.LAYER_COST_RAW = None; w.NO_TRACKS_ON_RAW = None
        assert w._tabu_contains('sha1', 'NET', ('A',))


# --- _with_yield timeout merge ---------------------------------------

def _yield_over(results):
    it = iter(results)
    try:
        w.SKELETON_ON = True
        return w._with_yield(lambda: next(it), _is_fail)
    finally:
        w.SKELETON_ON = False


def test_yield_merge_keeps_first_run_timeout_on_clean_retry():
    res = _yield_over([
        {'status': 'failed', 'timeout_hit': True, 'timeout_children': ['finish_attempt']},
        {'status': 'routed'}])
    assert res['status'] == 'routed' and res.get('skeleton_yield') is True
    assert res.get('timeout_hit') is True, res
    assert res.get('timeout_children') == ['finish_attempt'], res


def test_yield_merge_keeps_retry_timeout_when_both_fail():
    res = _yield_over([
        {'status': 'failed'},
        {'status': 'failed', 'timeout_hit': True, 'timeout_children': ['finish_probe']}])
    assert res['status'] == 'failed'
    assert res.get('timeout_hit') is True, res
    assert res.get('timeout_children') == ['finish_probe'], res


def test_yield_merge_unions_timeout_children():
    res = _yield_over([
        {'status': 'failed', 'timeout_hit': True, 'timeout_children': ['finish_probe']},
        {'status': 'failed', 'timeout_hit': True, 'timeout_children': ['finish_attempt']}])
    assert res.get('timeout_hit') is True
    assert res.get('timeout_children') == ['finish_attempt', 'finish_probe'], res


def test_yield_no_retry_returns_first_result_untouched():
    first = {'status': 'routed', 'timeout_hit': True, 'timeout_children': ['finish_attempt']}
    res = _yield_over([first])
    assert res is first and 'skeleton_yield' not in res


# --- the board-level regression --------------------------------------

def test_reserved_failure_tabu_does_not_block_unreserved_call():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'b.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _bridge_board(path)
    with _tabu_env():
        try:
            w.SKELETON_ON = True
            res1 = w.cmd_finish_leg(path, out, 'SIG')
            assert res1['status'] != 'routed', res1  # the bridge cannot cross the corridor
            sha = w._board_sha(path)
            assert w._tabu_contains(sha, 'SIG', ('VICTIM',)), 'the failed attempt must be tabu under the reserved environment'
            w.SKELETON_ON = False
            assert not w._tabu_contains(sha, 'SIG', ('VICTIM',)), \
                'the same attempt under the stood-down reservation is a different tabu key'
            res2 = w.cmd_finish_leg(path, out, 'SIG')
        finally:
            w.SKELETON_ON = False
    assert res2['status'] == 'routed', res2


def test_reservation_only_failure_routes_on_yield_retry():
    td = tempfile.mkdtemp(); path = os.path.join(td, 'b.kicad_pcb'); out = os.path.join(td, 'o.kicad_pcb')
    _bridge_board(path)
    with _tabu_env():
        try:
            w.SKELETON_ON = True
            res = w._with_yield(lambda: w.cmd_finish_leg(path, out, 'SIG'), _is_fail)
        finally:
            w.SKELETON_ON = False
    assert res['status'] == 'routed', res
    assert res.get('skeleton_yield') is True, res
    b = pcbnew.LoadBoard(out); conn = b.GetConnectivity(); conn.Build(b)
    _p, sig_clusters = w._pad_clusters(b, conn, 'SIG')
    assert len(sig_clusters) <= 1, 'SIG must be connected on the delivered board'
    _p2, vic_clusters = w._pad_clusters(b, conn, 'VICTIM')
    assert len(vic_clusters) <= 1, 'VICTIM must be re-bridged on the delivered board'


if __name__ == '__main__':
    test_tabu_key_carries_reservation_state()
    test_tabu_key_carries_law_and_cost()
    test_yield_merge_keeps_first_run_timeout_on_clean_retry()
    test_yield_merge_keeps_retry_timeout_when_both_fail()
    test_yield_merge_unions_timeout_children()
    test_yield_no_retry_returns_first_result_untouched()
    test_reserved_failure_tabu_does_not_block_unreserved_call()
    test_reservation_only_failure_routes_on_yield_retry()
    print('tabu yield OK')
