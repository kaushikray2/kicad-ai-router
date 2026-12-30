# SPDX-License-Identifier: GPL-3.0-or-later
"""Moving a small part where the router got stuck: the loop that judges the
moves, its place in the flow, and pins no track can reach."""
import os, sys, types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_router import kicad_text, orchestrator, pipeline
from ai_router.place import flow, gate, review
from place_samples import FULL

MOVES = [{'ref': 'C1', 'dx': 0.4, 'dy': 0.0, 'rot': 0, 'net': 'GND'}, {'ref': 'C2', 'dx': 0.0, 'dy': 0.0, 'rot': 180, 'net': 'GND'}, {'ref': 'R1', 'dx': 0.8, 'dy': 0.0, 'rot': 0, 'net': 'GND'}]


class Pipe:
    """The parts of a Pipeline that tool_nudge uses, over a made-up router:
    `left` says how many connections stay open once a part has moved."""
    tool_nudge = pipeline.Pipeline.tool_nudge; _finish_open = pipeline.Pipeline._finish_open

    def __init__(self, tmp_path, left, start=1, faults=None, late=99):
        self.workdir = str(tmp_path); self.current = 'start'; self.last_gate = None; self.left = left; self.start = start; self.faults = faults or {}; self.late = late; self.moved = []; self.routed = []; self.n = 0; self.notes = []; self.split = []; self.easy = (); self.legs = []

    def deadline_passed(self): return self.n >= self.late
    def _out(self, tag): self.n += 1; return os.path.join(self.workdir, '%s-%d.kicad_pcb' % (tag, self.n))
    def _sidecars(self, p): pass
    def log(self, m): self.notes.append(m)
    def _record(self, step, data): self.notes.append(data)

    def _worker(self, cmd, *a):
        a = dict(zip(a[::2], a[1::2]))
        if cmd == 'nudge_plan': return {'moves': [m for m in MOVES if m['ref'] not in self.current]}
        m = __import__('json').load(open(a['--spec'])); self.moved.append(m['ref'])
        if self.left.get(m['ref']) == 'locked': return {'status': 'locked'}
        self.names = getattr(self, 'names', {}); self.names[a['--out']] = m['ref']; open(a['--out'], 'w').close(); return {'status': 'moved'}

    def tool_gate(self, *a):
        ref = getattr(self, 'names', {}).get(self.current); open_ = self.start if ref is None else self.left[ref] + (0 if self.current in self.routed else 1)
        self.last_gate = {'unconnected_total': open_, 'copper_violations': self.faults.get(ref, 0), 'split_signal_nets': [], 'split_pour_nets': [], 'split_nets': self.split, 'pour_nets': ['GND'], 'pour_items': 1, 'splits': {}, 'net_splits': {}, 'board': self.current}; return self.last_gate

    def tool_finish_leg(self, net): self.legs.append(net); self.left[self.names[self.current]] -= net in self.easy

    def tool_stitch(self): self.legs.append('stitch')

    def tool_engine_repair(self, focused=False): assert focused; self.routed.append(self.current)


def test_a_move_stands_only_when_fewer_connections_are_open(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, '_keep_step', lambda after, before: after['copper_violations'] <= before['copper_violations'])
    p = Pipe(tmp_path, {'C1': 1, 'C2': 0, 'R1': 0}); r = p.tool_nudge({'C1', 'C2'})
    assert (r['status'], r['open'], [m['ref'] for m in r['moves']]) == ('accepted', 0, ['C2']) and p.moved == ['C1', 'C2'] and p.names[p.current] == 'C2'   # stops when all are connected
    p = Pipe(tmp_path, {'C1': 1, 'C2': 1, 'R1': 1}); r = p.tool_nudge({'C1'}); assert r['status'] == 'nothing_found' and p.current == 'start' and p.last_gate['board'] == 'start'
    p = Pipe(tmp_path, {'C1': 0, 'C2': 'locked', 'R1': 1}, faults={'C1': 1}); r = p.tool_nudge({'C1'}); assert not r['moves'] and p.current == 'start'         # a connection never costs a fault
    p = Pipe(tmp_path, {'C1': 0}, start=pipeline.NUDGE_OPEN + 1); assert p.tool_nudge({'C1'})['tried'] == 0                                               # not for a board that is far from done
    p = Pipe(tmp_path, {'C1': 0}, start=0); assert p.tool_nudge({'C1'})['tried'] == 0
    p = Pipe(tmp_path, {'C1': 1, 'C2': 0}, late=1); r = p.tool_nudge({'C1'}); assert r['tried'] == 1 and p.current == 'start'                             # out of time: the board as it was
    p = Pipe(tmp_path, {'C1': 1, 'C2': 0}); assert p.tool_nudge({'C1'}, tries=1)['tried'] == 1


def test_what_the_engine_leaves_beside_a_moved_part_goes_to_the_finishers(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, '_keep_step', lambda after, before: True)
    p = Pipe(tmp_path, {'C1': 1}); p.split = ['GND', 'SIG']; p.easy = ('SIG',); r = p.tool_nudge({'C1'}, tries=1); assert r['open'] == 0 and p.legs == ['SIG', 'GND']      # signals first; nothing left for the stitching
    p = Pipe(tmp_path, {'C1': 1}); p.split = ['GND']; p.tool_nudge({'C1'}, tries=1); assert p.legs == ['GND', 'stitch'] and p.current == 'start'
    p = Pipe(tmp_path, {'C1': 3}); p.split = ['SIG']; p.tool_nudge({'C1'}, tries=1); assert p.legs == []                                                                    # worse than before: not worth the time


def test_the_flow_moves_parts_only_on_a_nearly_finished_board(tmp_path, monkeypatch):
    b = tmp_path / 'placed.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); (tmp_path / 'placed.kicad_pro').write_text('{}'); open_ = [2]; made = []; asked = []
    class P:
        def __init__(self, cfg, board, log): made.append(cfg)
        def nudge_final(self, final, movable): asked.append((final, movable)); return {'moves': MOVES[1:2], 'open': 0, 'copper': 3, 'routed': 'g'}
        def move_parts(self, board, out, moves): assert board == str(b) and moves == MOVES[1:2]; open(out, 'w').close()
    monkeypatch.setattr(pipeline, 'Pipeline', P); monkeypatch.setattr(flow.time, 'sleep', lambda s: None)
    monkeypatch.setattr(orchestrator, 'run_auto', lambda cfg, pipe, log: {'final_board': 'f', 'no_tracks_on': 'In1.Cu,In2.Cu', 'gate': {'unconnected_total': open_[0], 'copper_violations': 7}})
    r = flow.route_fully(str(b), {}, movable=['C2']); assert (r['full_open'], r['full_copper'], r['routed'], r['nudged']) == (0, 3, 'g', MOVES[1:2]) and asked == [('f', ['C2'])]
    assert r['board'] != str(b) and os.path.isfile(r['board'][:-3] + 'pro') and made[-1]['no_tracks_on'] == 'In1.Cu,In2.Cu'                                # the layers the winning variant kept free stay free
    for n, mv in ((0, ['C2']), (pipeline.NUDGE_OPEN + 1, ['C2']), (2, [])):
        open_[0] = n; r = flow.route_fully(str(b), {}, movable=mv); assert len(asked) == 1 and 'board' not in r and r['routed'] == 'f'


def _area(layers='"F.Cu" "B.Cu"', tracks='not_allowed', pour='not_allowed', box=(0, 0, 100, 100)):
    x0, y0, x1, y1 = box
    return '(zone (net 0) (net_name "") (layers %s) (hatch edge 0.5) (keepout (tracks %s) (vias not_allowed) (pads allowed) (copperpour %s) (footprints allowed)) (polygon (pts (xy %g %g) (xy %g %g) (xy %g %g) (xy %g %g))))\n' % (layers, tracks, pour, x0, y0, x1, y0, x1, y1, x0, y1)


def test_a_pin_no_track_can_reach_is_a_finding():
    c = kicad_text.Board(FULL).by_ref()['C1']; p = c['pads'][0]; at = (p['x'] - .1, p['y'] - .1, p['x'] + .1, p['y'] + .1)
    def refs(area, extra='', **k): return [f['refs'] for f in gate.shut_in(kicad_text.Board(FULL.rstrip()[:-1] + area + extra + ')'), **k)]
    assert refs('') == [] and refs(_area(box=at)) == [['C1']] and refs(_area(box=at), movable={'C2'}) == []
    assert refs(_area(box=at, tracks='allowed')) == [] and refs(_area('"B.Cu"', box=at)) == [] and refs(_area('"F.Cu"', box=at)) == [['C1']]
    own = '(zone (net 1) (net_name "%s") (layer "F.Cu") (polygon (pts (xy 0 0) (xy 100 0) (xy 100 100))))' % p['net']
    assert refs(_area(box=at, pour='allowed'), own) == [] and refs(_area(box=at), own) == [['C1']]                                                         # the net's copper area may go in, or may not
    f = gate.shut_in(kicad_text.Board(FULL.rstrip()[:-1] + _area(box=at) + ')'))[0]; assert f['hard']
    t = review.rows({'faults': [], 'findings': [f]})[0]; assert t['level'] == 'broken' and 'no tracks are allowed' in t['text']
