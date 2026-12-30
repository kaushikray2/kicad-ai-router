# SPDX-License-Identifier: GPL-3.0-or-later
"""What the review of the placement code before its merge found."""
import json, math, os, subprocess, sys, threading, time, types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, os.path.join(ROOT, 'docker'), HERE]
from ai_router import intent, kicad_text
from ai_router.place import child, cluster, flow, gate, precheck, review, solver
from fake_exe import write_fake_exe
from place_samples import FULL, PLACER, board, fp, two

U = '11111111-2222-3333-4444-%012d'


@pytest.fixture
def placed(tmp_path, monkeypatch):
    b = tmp_path / 'b.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); (tmp_path / 'b.kicad_pro').write_text('{}'); exe = write_fake_exe(str(tmp_path / 'tracemaker-place'), PLACER)
    monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [], 'unconnected_items': [{}] * ('probe' in out)}); monkeypatch.setattr(gate, 'probe', lambda *a: {'vias': 1, 'length_mm': 1.0})
    return b, lambda cfg=None, plan=None, **k: flow.place(str(b), plan, dict(cfg or {}, placer_path=exe), str(tmp_path / 'work'), log=lambda s: None, **k)


def full_route(open_, copper=None):
    """A stand-in for AUTO: what it leaves open, by the seed in the path."""
    def route(board, cfg, until, log):
        s = int(os.path.basename(os.path.dirname(board))[4:]); o = board + '.routed'; open(o, 'w', encoding='utf-8').write(open(board, encoding='utf-8').read()); return {'full_open': open_[s], 'full_copper': (copper or {}).get(s, 0), 'routed': o}
    return route


def test_parts_are_told_by_their_id_whatever_language_kicad_speaks():
    text = board(two('C1', '1u', 10, 10, 'A', 'B').replace('(property', '(uuid "%s") (property' % (U % 1), 1), two('C2', '1u', 10, 10, 'A', 'B').replace('(property', '(uuid "%s") (property' % (U % 2), 1)); b = kicad_text.Board(text); own = gate.owners(b)
    assert own == {U % 1: 'C1', U % 2: 'C2'}
    v = {'type': 'courtyards_overlap', 'severity': 'error', 'items': [{'description': 'Empreinte C1', 'uuid': U % 1}, {'description': '封装 C2', 'uuid': U % 2}]}
    assert [f['refs'] for f in gate.faults({'violations': [v]}, {'C1'}, own)] == [['C1', 'C2']]
    assert gate.part_of({'description': 'Pad 1 [A] of C7 on F.Cu', 'uuid': 'x'}, own) == 'C7' and gate.part_of({'description': 'Segment'}, own) is None


def test_of_the_fully_routed_tries_the_placement_faults_come_first(placed, monkeypatch):
    way = lambda n, open_, copper=0, *hard: {'faults': [0] * n, 'findings': [{'hard': True, 'kind': k} for k in hard], 'full_open': open_, 'full_copper': copper}
    first = lambda *w: w.index(gate.routed(w)[0])
    assert first(way(3, 0, 12), way(0, 1)) == 1 and first(way(0, 1), way(0, 0, 9)) == 1 and first(way(0, 1, 3), way(0, 1, 2)) == 1 and first(way(0, 0, 0, 'room'), way(0, 1)) == 1
    assert first(way(0, 4), way(0, 2, 0, 'walled')) == 1                       # a pin that is shut in is one of the two
    assert first(way(8, 1), way(9, 0)) == 1 and gate.routed([]) == []          # all have faults: as in order()
    _b, run = placed; monkeypatch.setattr(flow, 'nudge', lambda *a: {}); monkeypatch.setattr(flow, 'route_fully', full_route({1: 1, 2: 0}, {1: 0, 2: 12}))
    real = gate.judge; monkeypatch.setattr(gate, 'judge', lambda board, *a, **k: (lambda r: r.update(faults=[{'kind': 'x', 'refs': ['C2'], 'x': 0, 'y': 0, 'text': ''}] * (3 * ('seed2' in board)), key=gate.key(r)) or r)(real(board, *a, **k)))
    r = run(seeds=(1, 2), full=2); assert (r['seed'], r['full_open'], r['full_copper']) == (1, 1, 0) and 'copper' not in review.headline(r)
    assert '12 new copper faults' in review.headline(dict(r, copper_added=12))
    # what is wrong inside a footprint was there before the routing
    monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [{'type': 'hole_clearance', 'severity': 'error', 'items': []}] * 8, 'unconnected_items': [{}] * ('probe' in out)})
    monkeypatch.setattr(flow, 'route_fully', full_route({1: 0}, {1: 8})); r = run(seeds=(1,), full=1); assert (r['full_copper'], r['copper_added']) == (8, 0) and 'copper' not in review.headline(r)
    monkeypatch.setattr(flow, 'route_fully', full_route({1: 0}, {1: 9})); assert '1 new copper fault after' in review.headline(run(seeds=(1,), full=1))


def test_auto_gets_the_design_intent_for_the_tracks_too(placed, monkeypatch):
    _b, run = placed; seen = []; route = full_route({1: 0})
    def look(board, *a): seen.append(intent.load(flow._full_board(board))); return route(board, *a)
    monkeypatch.setattr(flow, 'route_fully', look); plan = intent.validate({'version': 2, 'placement': {'anchors': [{'ref': 'U1'}]}})
    run(plan=plan, seeds=(1,), full=1); assert seen[0].data['placement']['anchors'] == [{'ref': 'U1'}]


def test_one_step_that_takes_too_long_costs_one_try(placed, monkeypatch):
    _b, run = placed; ok = gate.drc
    def slow(board, out, cli=None, **k):
        if 'seed2' in out: raise subprocess.TimeoutExpired('kicad-cli', 900)
        return ok(board, out, cli, **k)
    monkeypatch.setattr(gate, 'drc', slow); r = run(seeds=(1, 2)); assert r['seed'] == 1 and len(r['errors']) == 1 and '900' in r['errors'][0]
    monkeypatch.setattr(flow, 'route_fully', lambda *a: (_ for _ in ()).throw(subprocess.TimeoutExpired('tm', 5))); r = run(seeds=(1,), full=1); assert r['full_open'] is None and 'full route' in r['errors'][0]


def test_the_placer_is_looked_for_beside_the_router():
    assert solver.placer_path({'tracemaker_path': os.path.join('a', 'tracemaker.exe')}) == os.path.join('a', 'tracemaker-place.exe') and solver.placer_path({'tracemaker_path': os.path.join('a', 'tracemaker')}) == os.path.join('a', 'tracemaker-place')
    assert solver.placer_path({'tracemaker_path': 'x.exe', 'placer_path': 'mine'}) == 'mine' and solver.placer_path({}) == ''


def test_a_mounting_hole_can_be_kept(placed):
    b, run = placed; b.write_text(FULL.rstrip()[:-1] + fp('H1', 'M3', 70, 50, [('1', '', '', 0, 0)]) + ')\n', encoding='utf-8')
    r = run(seeds=(1,), keep=('H1',)); c = json.loads((b.parent / 'work' / 'seed1' / 'placed.kicad_pcb.constraints.json').read_text(encoding='utf-8')); assert 'H1' in c['fixed'] and r['seed'] == 1
    with pytest.raises(ValueError, match='not on the board: Q9'): run(seeds=(1,), keep=('Q9',))


def test_a_part_left_out_gets_its_lock_taken_off_again_however_kicad_writes_it():
    t = board(two('R1', '1k', 10, 10, 'A', 'B'), two('R2', '1k', 20, 10, 'A', 'B').replace(' (property', ' (locked yes) (property', 1)); assert precheck.loose(t, ['R1', 'R2']) == {'R1'}      # one the user locked stays locked
    on = precheck.hold(t, {'R1'}); saved = on.replace(precheck._LOCK, '\n\t\t(locked yes)', 1); assert precheck.hold(on, {'R1'}, on=False) == t
    off = kicad_text.Board(precheck.hold(saved, {'R1'}, on=False)).by_ref(); assert not off['R1']['locked'] and off['R2']['locked'] and off['R1']['pads']


def test_the_time_limit_of_a_job_holds_for_a_placement(placed, monkeypatch):
    _b, run = placed; r = run({'deadline_epoch': 1.}, seeds=(1, 2, 3), full=2, finals=1); assert len(r['candidates']) == 1 and r['deadline_hit'] and 'time limit' in review.headline(r)
    r = run({'deadline_epoch': time.time() + 9999}, seeds=(1, 2)); assert len(r['candidates']) == 2 and not r['deadline_hit']
    got = []; end = time.time() + 50; monkeypatch.setattr(flow, 'route_fully', lambda b, c, until, log: got.append(until) or full_route({1: 1})(b, c, until, log)); monkeypatch.setattr(flow, 'nudge', lambda r, c, stop, log: got.append(stop) or {})
    run({'deadline_epoch': end}, seeds=(1,), full=1, full_s=7200); assert got == [end, end]


def test_a_part_in_two_areas_gets_what_they_share():
    m = lambda name, refs, *rect: {'name': name, 'refs': refs, 'rect': list(rect)}
    assert solver.one_room([m('a', ['C1', 'C2'], 0, 0, 10, 10), m('b', ['C1', 'C3'], 5, 2, 20, 8)]) == [{'refs': ['C1'], 'rect': [5, 2, 10, 8]}, {'refs': ['C2'], 'rect': [0, 0, 10, 10]}, {'refs': ['C3'], 'rect': [5, 2, 20, 8]}]
    apart = [m('left', ['C1'], 0, 0, 5, 5), m('right', ['C1'], 6, 0, 9, 5)]
    with pytest.raises(ValueError, match='C1.*left and right'): solver.one_room(apart)
    assert solver.one_room(apart, {'C1'}) == [] and solver.one_room([m('a', [], 0, 0, 1, 1)]) == []           # it stays anyway


def test_the_board_edge_may_be_curved_or_come_from_a_footprint():
    curve = '(kicad_pcb (version 20260206) (gr_curve (pts (xy 0 0) (xy 0 10) (xy 10 10) (xy 10 0)) (layer "Edge.Cuts")) (gr_line (start 10 0) (end 0 0) (layer "Edge.Cuts")))'; s = gate.outline(kicad_text.Board(curve))
    assert len(s) == 17 and gate.on_board(s, 5, 5) and not gate.on_board(s, 5, 9)
    foot = '(kicad_pcb (version 20260206) (footprint "E" (layer "F.Cu") (at 50 50 90) (property "Reference" "E1" (at 0 0)) (fp_rect (start 0 0) (end 20 10) (layer "Edge.Cuts"))))'; s = gate.outline(kicad_text.Board(foot))
    assert {(round(x, 6), round(y, 6)) for q in s for x, y in (q[:2], q[2:])} == {(50, 50), (50, 30), (60, 30), (60, 50)}


def test_a_new_courtyard_is_drawn_on_both_sides_where_there_were_two():
    both = ''.join('(fp_line (start 0 0) (end 1 0) (stroke (width 0.05) (type solid)) (layer "%s.CrtYd"))' % s for s in 'FB'); t = board(two('R1', '1k', 10, 10, 'A', 'B', yard=False).replace('\n(pad', both + '\n(pad', 1))
    out, done = precheck.repair(t, [{'fix': True, 'refs': ['R1']}]); assert done == ['R1'] and out.count('fp_poly') == 2 and 'B.CrtYd' in out and 'F.CrtYd' in out and 'fp_line' not in out


def test_stop_ends_the_program_that_is_running(placed, monkeypatch):
    t0 = time.time(); stop = threading.Event(); threading.Timer(.5, stop.set).start(); cmd = [sys.executable, '-c', 'import time; time.sleep(60)']
    with child.stopping(stop.is_set), pytest.raises(child.Cancelled): child.run(cmd, 60)
    assert time.time() - t0 < 20
    with pytest.raises(subprocess.TimeoutExpired): child.run(cmd, .5)
    p = child.run([sys.executable, '-c', 'import sys; sys.stdout.write("x" * 300000); sys.stderr.write("e"); sys.exit(3)'], 60); assert (len(p.stdout), p.stderr, p.returncode) == (300000, 'e', 3)
    _b, run = placed; n = []; monkeypatch.setattr(gate, 'probe', lambda *a: n.append(1) or child.run(cmd, 60) if n else n.append(1) or {'vias': 1, 'length_mm': 1.0}); stop.clear(); threading.Timer(3, stop.set).start()
    r = run(seeds=(1, 2, 3), cancelled=stop.is_set); assert [c['seed'] for c in r['candidates']] == [1]


def dialog(monkeypatch, client, cfg=None):
    """The window's remote part without a window."""
    pytest.importorskip('wx'); from ai_router import place_dialog as D
    monkeypatch.setattr(D, 'backend_client', client); d = types.SimpleNamespace(cfg=cfg or {}, stop=threading.Event(), said=[], rev=types.SimpleNamespace(source=lambda: ('b', []), seeds=lambda n: [1], fix=False, leave=[], sizes={}, intent=None))
    def say(m):
        if d.stop.is_set(): raise D.Stopped()
        d.said.append(m)
    d._say = say; d._follow = lambda *a: D.PlaceDialog._follow(d, *a); wait = d.stop.wait; d.stop.wait = lambda t: wait(0); return D, d


def test_stop_reaches_the_backend_whenever_it_comes(monkeypatch):
    ended = []; c = types.SimpleNamespace(submit_place=lambda *a, **k: d.stop.set() or 'j1', cancel=lambda u, t, j: ended.append(j)); D, d = dialog(monkeypatch, c)
    with pytest.raises(D.Stopped): D.PlaceDialog._remote(d, 1, True)
    assert ended == ['j1']                                                     # stopped while the board was being sent
    c.submit_place = lambda *a, **k: 'j2'; c.get_job = lambda *a: d.stop.set() or {'log_tail': '[job] a'}; d.stop.clear()
    with pytest.raises(D.Stopped): D.PlaceDialog._remote(d, 1, True)
    assert ended == ['j1', 'j2']


def test_a_lost_answer_does_not_lose_the_job(monkeypatch):
    say = iter([{'log_tail': '[job] a\n[job] same\n'}, OSError('gone'), {'log_tail': '[job] same\n[job] same\n[job] b\n'}, {'log_tail': '[job] b\n', 'status': 'done'}])
    def get(*a):
        r = next(say)
        if isinstance(r, Exception): raise r
        return r
    D, d = dialog(monkeypatch, types.SimpleNamespace(get_job=get)); D.PlaceDialog._follow(d, '', '', 'j'); assert d.said == ['a', 'same', 'same', 'b']
    monkeypatch.setattr(D, 'LOST', 3); d.said.clear(); D.backend_client.get_job = lambda *a: (_ for _ in ()).throw(OSError('gone'))
    with pytest.raises(RuntimeError, match='Job j may still be running'): D.PlaceDialog._follow(d, '', '', 'j')


def test_the_record_of_a_backend_job_names_no_server_folder(tmp_path, monkeypatch):
    import run_job
    j = tmp_path / 'job'; j.mkdir(); (j / 'input.kicad_pcb').write_text(FULL, encoding='utf-8'); exe = write_fake_exe(str(tmp_path / 'tracemaker-place'), PLACER); rec = {}
    monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [], 'unconnected_items': [{}] * ('probe' in out)}); monkeypatch.setattr(gate, 'probe', lambda *a: {'vias': 0, 'length_mm': 1.0}); monkeypatch.setattr(flow, 'route_fully', full_route({1: 0}, {1: 2}))
    run_job.run_place({'placer_path': exe, 'deadline_epoch': time.time() + 9999}, str(j), {'tries': 1, 'full_min': 1}, lambda **k: rec.update(k)); r = json.loads((j / 'place.json').read_text(encoding='utf-8'))
    assert r['routed'] == 'placed.kicad_pcb.routed' and rec['placement']['copper_faults_added'] == 2 and rec['deadline_hit'] is False and rec['nondeterministic'] is False
