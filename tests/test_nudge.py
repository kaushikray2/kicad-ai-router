# SPDX-License-Identifier: GPL-3.0-or-later
"""Moving a small part where the router got stuck: the loop that judges the
moves, its place in the flow, and pins no track can reach."""
import os, sys, types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_router import kicad_text, pipeline
from ai_router.place import flow, gate, review
from place_samples import FULL

MOVES = [{'ref': 'C1', 'dx': 0.4, 'dy': 0.0, 'rot': 0, 'net': 'GND'}, {'ref': 'C2', 'dx': 0.0, 'dy': 0.0, 'rot': 180, 'net': 'GND'}, {'ref': 'R1', 'dx': 0.8, 'dy': 0.0, 'rot': 0, 'net': 'GND'}]


class Pipe:
    """The parts of a Pipeline that tool_nudge uses, over a made-up router:
    `left` says how many connections stay open once a part has moved."""
    tool_nudge = pipeline.Pipeline.tool_nudge; _trim_loose = pipeline.Pipeline._trim_loose; _finish_open = pipeline.Pipeline._finish_open

    def __init__(self, tmp_path, left, start=1, faults=None, late=99):
        self.workdir = str(tmp_path); self.current = 'start'; self.last_gate = None; self.left = left; self.start = start; self.faults = faults or {}; self.late = late; self.moved = []; self.routed = []; self.n = 0; self.notes = []; self.split = []; self.easy = (); self.legs = []; self.nets = []

    def deadline_passed(self): return self.n >= self.late
    def _out(self, tag): self.n += 1; return os.path.join(self.workdir, '%s-%d.kicad_pcb' % (tag, self.n))
    def _sidecars(self, p): pass
    def log(self, m): self.notes.append(m)
    def _record(self, step, data): self.notes.append(data)

    def _worker(self, cmd, *a):
        a = dict(zip(a[::2], a[1::2]))
        if cmd == 'nudge_plan': return {'moves': [m for m in MOVES if m['ref'] not in self.current]}
        m = __import__('json').load(open(a['--spec']))
        if cmd == 'nudge_trim':
            assert m['nets'] == ['SIG']; self.names[a['--out']] = 'trimmed'; self.left['trimmed'] = self.left[self.names[a['--board']]] - 1; open(a['--out'], 'w').close(); return {'trimmed': 1}
        self.moved.append(m['ref'])
        if self.left.get(m['ref']) == 'locked': return {'status': 'locked'}
        self.names = getattr(self, 'names', {}); self.names[a['--out']] = m['ref']; open(a['--out'], 'w').close(); return {'status': 'moved', 'nets': self.nets}

    def tool_gate(self, *a):
        ref = getattr(self, 'names', {}).get(self.current); open_ = self.start if ref is None else self.left[ref] + (0 if self.current in self.routed else 1)
        self.last_gate = {'unconnected_total': open_, 'copper_violations': self.faults.get(ref, 0), 'split_signal_nets': [], 'split_pour_nets': [], 'split_nets': self.split, 'pour_nets': ['GND'], 'pour_items': 1, 'splits': {}, 'net_splits': {}, 'board': self.current}; return self.last_gate

    def tool_finish_leg(self, net): self.legs.append(net); self.left[self.names[self.current]] -= net in self.easy

    def tool_stitch(self): self.legs.append('stitch')
    def tool_heal(self): self.legs.append('heal')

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


def test_two_parts_that_move_together_are_two_moves_in_the_result(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, '_keep_step', lambda after, before: True); also = [{'ref': 'R1', 'dx': 0.0, 'dy': 0.8, 'rot': 90}]; monkeypatch.setitem(MOVES[0], 'also', also)
    p = Pipe(tmp_path, {'C1': 0}); r = p.tool_nudge({'C1', 'R1'}, tries=1); assert r['moves'] == [{'ref': 'C1', 'dx': 0.4, 'dy': 0.0, 'rot': 0}] + also and 'C1 by 0.4, 0 mm, 0 degrees and R1 by 0, 0.8 mm, 90 degrees: kept' in p.notes[-1]


def test_what_the_engine_leaves_beside_a_moved_part_goes_to_the_finishers(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, '_keep_step', lambda after, before: True)
    p = Pipe(tmp_path, {'C1': 1}); p.split = ['GND', 'SIG']; p.easy = ('SIG',); r = p.tool_nudge({'C1'}, tries=1); assert r['open'] == 0 and p.legs == ['SIG', 'GND']      # signals first; nothing left for the stitching
    p = Pipe(tmp_path, {'C1': 1}); p.split = ['GND']; p.tool_nudge({'C1'}, tries=1); assert p.legs == ['GND', 'stitch', 'heal'] and p.current == 'start'
    p = Pipe(tmp_path, {'C1': 3}); p.split = ['SIG']; p.tool_nudge({'C1'}, tries=1); assert p.legs == []                                                                    # worse than before: not worth the time


def test_a_loose_end_of_the_old_route_does_not_cost_the_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, '_keep_step', lambda after, before: after['copper_violations'] <= before['copper_violations'])
    p = Pipe(tmp_path, {'C1': 0}, faults={'C1': 1}); p.nets = ['SIG']; r = p.tool_nudge({'C1'}, tries=1); assert r['moves'] and p.names[p.current] == 'trimmed'
    p = Pipe(tmp_path, {'C1': 0}, faults={'trimmed': 2}); p.nets = ['SIG']; r = p.tool_nudge({'C1'}, tries=1); assert r['moves'] and p.names[p.current] == 'C1'      # trimming that adds faults is undone


def test_the_flow_moves_parts_only_on_a_nearly_finished_board(tmp_path, monkeypatch):
    b = tmp_path / 'placed.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); (tmp_path / 'placed.kicad_pro').write_text('{}'); made = []; asked = []; got = {'moves': MOVES[1:2], 'open': 0, 'copper': 3, 'routed': 'g'}
    class P:
        def __init__(self, cfg, board, log): made.append(cfg)
        def nudge_final(self, final, movable): asked.append((final, movable)); return got
        def move_parts(self, board, out, moves): assert board == str(b) and moves == MOVES[1:2]; open(out, 'w').close()
    monkeypatch.setattr(pipeline, 'Pipeline', P); monkeypatch.setattr(flow.time, 'sleep', lambda s: None)
    r = {'board': str(b), 'movable': ['C2'], 'full_open': 2, 'routed': 'f', 'law': 'In1.Cu,In2.Cu'}; n = flow.nudge(r, {}, 99.)
    assert (n['full_open'], n['full_copper'], n['routed'], n['nudged']) == (0, 3, 'g', MOVES[1:2]) and asked == [('f', ['C2'])]
    assert n['board'] != str(b) and os.path.isfile(n['board'][:-3] + 'pro') and made[-1]['no_tracks_on'] == 'In1.Cu,In2.Cu' and made[-1]['deadline_epoch'] == 99.      # the layers the routed board kept free stay free
    for k, v in (('full_open', 0), ('full_open', pipeline.NUDGE_OPEN + 1), ('movable', [])): assert flow.nudge(dict(r, **{k: v}), {}) == {} and len(asked) == 1
    got['open'] = 2; assert flow.nudge(r, {}) == {}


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
