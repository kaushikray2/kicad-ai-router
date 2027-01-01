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
"""Automatic placement from board file to judged result.  Never writes to
the board it is given: the outcome is a new file for the user to look at
and apply.

  place(board, intent, cfg, work, ...) -> {placed, key, faults, findings, candidates, ...}
"""
import json
import os
import re
import shutil
import subprocess
import time

from .. import intent as intent_file, kicad_text, naming, pipeline
from . import child, cluster, gate, precheck, solver

# what may go wrong with one try; the others go on
FAILED = (RuntimeError, OSError, ValueError, subprocess.SubprocessError, pipeline.PipelineError)


# why the placer leaves a part where it is, where the user may not expect it
STAYS = {'has a keepout': 'an area of their own that must stay free', 'has Edge.Cuts': 'a piece of the board outline in the footprint', 'single pad (via, test point, fiducial)': 'only one pad', 'mounting hole': 'mounting holes', 'edge connector': 'connectors at the board edge'}


def _write(path, text):
    with open(path, 'w', encoding='utf-8', newline='') as f: f.write(text)


_TEAR = re.compile(r'\(attr\s+\(teardrop\b')


def strip_copper(text):
    """The board without tracks and vias: the parts they join are about to
    move.  Zones stay; locked tracks and vias too.  Teardrops go: they are
    copper at the old places of the pads, and KiCad makes new ones when it
    fills the zones."""
    b = kicad_text.Board(text); drop = []; tears = [s for s in b.spans('zone') if _TEAR.search(text, s[0], s[1])]
    for kind in ('segment', 'arc', 'via'):
        for s in b.spans(kind):
            t = kicad_text.parse(text, s[0])[0]
            if 'locked' in t or kicad_text._val(t, 'locked') == 'yes': continue
            drop.append(s)
    return kicad_text.replace_spans(text, [kicad_text.drop_span(text, *s) for s in drop + tears]), len(drop)


def unfill(text):
    """The board with its zones not filled: the copper in the file was poured
    round the old places of the pads, and the router goes round it.  KiCad and
    AUTO fill zones anew."""
    return kicad_text.replace_spans(text, [kicad_text.drop_span(text, u, v) for a, z in kicad_text.Board(text).spans('zone') for k, u, v in kicad_text.children(text, a, z) if k == 'filled_polygon'])


def positions(text):
    return {f['ref']: (f['x'], f['y'], f['rot'], f['side']) for f in kicad_text.Board(text).footprints if f['ref']}


def moved(before, after):
    """[{ref, x0, y0, rot0, side0, x, y, rot, side}] of the parts that changed."""
    out = []
    for r, a in sorted(before.items()):
        z = after.get(r)
        if z and (abs(a[0] - z[0]) > 1e-4 or abs(a[1] - z[1]) > 1e-4 or abs((a[2] - z[2] + 180) % 360 - 180) > 1e-3 or a[3] != z[3]): out.append({'ref': r, 'x0': a[0], 'y0': a[1], 'rot0': a[2], 'side0': a[3], 'x': z[0], 'y': z[1], 'rot': z[2], 'side': z[3]})
    return out


def edge_rooms(b, rules, taken):
    """A room for each part whose footprint asks for a distance to the
    board edge, unless it already has one or would not fit."""
    seg = gate.outline(b); box = gate.pad_boxes(b); out = []
    if not seg: return out
    x0, x1 = min(min(s[0], s[2]) for s in seg), max(max(s[0], s[2]) for s in seg); y0, y1 = min(min(s[1], s[3]) for s in seg), max(max(s[1], s[3]) for s in seg)
    for r, f in sorted(rules.items()):
        mm = cluster.rule_mm(f.get('AIRuleEdgeClearanceMm'))
        if not mm or r in taken or r not in box: continue
        need = 2 * mm + max(box[r][2] - box[r][0], box[r][3] - box[r][1])
        if need < min(x1 - x0, y1 - y0): out.append({'name': '%g mm from the board edge, library rule' % mm, 'refs': [r], 'rect': [round(v, 3) for v in (x0 + mm, y0 + mm, x1 - mm, y1 - mm)]})
    return out


# With more tries than FINALS each gets a test route of QUICK_S seconds, and
# the best FINALS the long one.  Measured on 12 placements of 8 boards: the
# short route ranks them only roughly, so four finalists, not two; ten tries
# and four finalists come within 1 % of ten long routes in about half the time.
TRIES, FINALS, QUICK_S = 10, 4, 45
EFFORT, EFFORT_PARTS = 10.0, 80   # the placer's search per try (at 1 it stops with 7 to 19 % more wire on the boards measured), and up to how many parts


def circuits(P):
    """The parts as electrically separate circuits: no net joins two of them."""
    up = {}
    def top(x):
        while up.setdefault(x, x) != x: up[x] = up[up[x]]; x = up[x]
        return x
    for r, f in P.parts.items():
        for n in f['nets']: up[top(('net', n))] = top(r)
    out = {}
    for r in P.parts: out.setdefault(top(r), []).append(r)
    return [sorted(v) for v in out.values()]


def panel_rooms(P, fixed):
    """Two circuits on one panel, each with fixed parts on its own piece: the
    pieces will be snapped apart, so each circuit gets its piece as a room.
    A piece ends where the board narrows to a few bridges."""
    seg = gate.outline(P.b); box = gate.pad_boxes(P.b); out = []
    if not seg: return out
    X0, X1, Y0, Y1 = min(min(s[0], s[2]) for s in seg), max(max(s[0], s[2]) for s in seg), min(min(s[1], s[3]) for s in seg), max(max(s[1], s[3]) for s in seg)
    def width(k, v):                                    # how much board a straight cut at v goes through
        v += 1.3e-5; c = sorted(s[1 - k] + (v - s[k]) * (s[3 - k] - s[1 - k]) / (s[2 + k] - s[k]) for s in seg if (s[k] > v) != (s[2 + k] > v))
        return sum(b - a for a, b in zip(c[::2], c[1::2]))
    big = [(c, [box[r] for r in c if r in fixed and r in box and gate.on_board(seg, P.parts[r]['x'], P.parts[r]['y'])]) for c in circuits(P) if len(c) >= 5]
    big = [(c, b) for c, b in big if b]
    if len(big) < 2: return out
    for k, lo, hi in ((0, X0, X1), (1, Y0, Y1)):
        big.sort(key=lambda e: min(b[k] for b in e[1])); cuts = [lo]
        for (_c, a), (_d, b) in zip(big, big[1:]):
            u, v = max(x[k + 2] for x in a), min(x[k] for x in b)
            if v <= u: break
            at = [u + (v - u) * i / 400 for i in range(1, 400)]; w = [width(k, x) for x in at]; m = min(w); i = [j for j, x in enumerate(w) if x <= m + .01]; cuts.append(at[i[len(i) // 2]])
            if m > .3 * min(max(width(k, x) for x in at[:200]), max(width(k, x) for x in at[200:])): break       # one solid board, not a panel
        else:
            cuts.append(hi)
            for (c, _b), a, b in zip(big, cuts, cuts[1:]): out.append({'name': 'its own piece of the panel: nothing connects it to the other circuit', 'refs': [r for r in c if r not in fixed], 'rect': [round(x, 3) for x in ((a, Y0, b, Y1) if k == 0 else (X0, a, X1, b))]})
            return [m for m in out if m['refs']]
    return []


def join_rooms(rooms, more):
    """`rooms` with `more` laid over them: the placer takes one room for each
    part, so a part in both gets what they share."""
    out = []; left = [dict(m, refs=list(m['refs'])) for m in more]
    for m in rooms:
        stay = list(m['refs'])
        for q in left:
            both = [r for r in stay if r in q['refs']]; a, b = m['rect'], q['rect']; c = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
            if both and c[0] < c[2] and c[1] < c[3]: out.append(dict(m, refs=both, rect=c)); stay = [r for r in stay if r not in both]
            q['refs'] = [r for r in q['refs'] if r not in m['refs']]
        if stay: out.append(dict(m, refs=stay))
    return out + [q for q in left if q['refs']]


def stay_on_side(spec, P):
    """With both sides allowed: what must not change side.  Connectors,
    switches and lights face the user; a room may name its side."""
    side = {r for m in spec['rooms'] if m.get('side') for r in m['refs']}
    return sorted(r for r, f in P.parts.items() if r in side or f['cls'] in ('conn', 'switch') or r.upper().startswith('LED') or 'led' in re.split(r'[^a-z]+', (f['lib'] + ' ' + f['value']).lower()))


def search(n):
    """The effort for a board of n parts.  The time grows with its square,
    so beyond EFFORT_PARTS the moves stay the same."""
    return round(EFFORT * min(1.0, EFFORT_PARTS / max(n, 1)), 2)


def arrangement(seed, kept):
    """Which arrangement of the big parts a try starts from (0 = the
    placer's own).  The first try of a round is the usual placement; more
    seeds alone would end with the big chips in the same places again.
    With parts kept the list is a new one, else a new round goes on in it."""
    rnd, i = divmod(seed - 1, 100); return 0 if not i else i + (0 if kept else 23 * rnd)


def _full_board(board): return os.path.join(os.path.dirname(board), 'full', 'board.kicad_pcb')


def route_fully(board, cfg, until=None, log=print):
    """AUTO on a copy of a placed board: {full_open, full_copper, routed, law}.
    `until`: when to stop and count the best so far (epoch seconds)."""
    from .. import orchestrator
    b = _full_board(board); os.makedirs(os.path.dirname(b), exist_ok=True); shutil.copyfile(board, b); _sidecars(board, b)
    c = dict(cfg or {}, mode='auto', strip_existing=True, route_open_only=False)
    if until: c['deadline_epoch'] = until
    r = orchestrator.run_auto(c, pipeline.Pipeline(c, b, log), log); g = r.get('gate') or {}
    if g.get('unconnected_total') is None: raise RuntimeError('the full route came to no result')
    return {**_timed(r.get('deadline_hit'), r.get('nondeterministic')), 'full_open': g['unconnected_total'], 'full_copper': g.get('copper_violations'), 'routed': r['final_board'], 'law': r.get('no_tracks_on'), 'ledgers': [_ledger(r['final_board'])], **_before(r['final_board'])}


def _timed(limit, child):
    """What the clock decided in an AUTO run of a placement."""
    t = ['full_route_time'] * bool(limit) + ['full_route_step'] * bool(child)
    return {'timed': t} if t else {}


def _ledger(routed): return os.path.join(os.path.dirname(routed), 'ledger.json')


def _before(routed):
    """{'own_copper'}: the copper faults AUTO itself counted before it routed,
    by the same rules as those after."""
    try:
        with open(_ledger(routed), encoding='utf-8', errors='replace') as f: g = next(e['data'] for e in json.load(f) if e.get('step') == 'gate')
        return {'own_copper': g['copper_violations']} if os.path.basename(g['board']) == 'base.kicad_pcb' and g.get('copper_violations') is not None else {}
    except (OSError, ValueError, KeyError, TypeError, StopIteration): return {}


def nudge(r, cfg, until=None, log=print):
    """Small movable parts beside the last open connections of a routed try
    are moved a little (Pipeline.tool_nudge).  What route_fully() found, for
    the better board, with `board`, the placement with those moves, and
    `nudged`, what they were; {} when nothing helped."""
    if not r['movable'] or not 0 < r['full_open'] <= pipeline.NUDGE_OPEN: return {}
    c = dict(cfg or {}, mode='auto', strip_existing=True, route_open_only=False)
    if until: c['deadline_epoch'] = until
    if r.get('law'): c['no_tracks_on'] = r['law']  # the layers the routed board kept free
    time.sleep(1.1)                               # a working folder of its own
    p = pipeline.Pipeline(c, _full_board(r['board']), log); n = p.nudge_final(r['routed'], r['movable'])
    r.update(_timed(p.deadline_hit, p.nondeterministic))       # also where nothing came of it
    if not n['moves'] or n['open'] is None or n['open'] >= r['full_open']: return {}
    b = os.path.join(os.path.dirname(r['board']), 'nudged.kicad_pcb'); p.move_parts(r['board'], b, n['moves']); _sidecars(r['board'], b)
    return {'full_open': n['open'], 'full_copper': n['copper'], 'routed': n['routed'], 'nudged': n['moves'], 'board': b, 'ledgers': (r.get('ledgers') or []) + [_ledger(n['routed'])]}


def _give_intent(board, intent):
    """The design intent beside the copy AUTO routes, where it looks for it:
    the tracks have to keep its rules too."""
    p = os.path.splitext(_full_board(board))[0] + intent_file.SUFFIX
    if intent: os.makedirs(os.path.dirname(p), exist_ok=True); intent_file.save(p, intent)


def _sidecars(src, dst):
    for e in ('.kicad_pro', '.kicad_dru'):
        s = os.path.splitext(src)[0] + e
        if os.path.isfile(s): shutil.copyfile(s, os.path.splitext(dst)[0] + e)


def place(board_path, intent, cfg, work, cancelled=lambda: False, **options):
    """_place(), whose running program is stopped as soon as `cancelled`."""
    with child.stopping(cancelled): return _place(board_path, intent, cfg, work, cancelled=cancelled, **options)


def _place(board_path, intent, cfg, work, seeds=range(1, TRIES + 1), keep=(), scratch=True, route=True, probe_s=300, threads=8, effort=None, engine=None, log=print, cancelled=lambda: False, both_sides=False, finals=FINALS, quick_s=QUICK_S, full=0, full_s=0, fix_parts=False, leave_out=(), sizes=None, origin=None):
    """`keep`: references that stay where they are ("lock what I like").
    `scratch`: from nothing; False improves the placement it finds.
    `both_sides`: small parts may move to the other side of the board.
    `full`: when the winner's test route leaves connections open, so many of
    the best are routed by AUTO itself, within `full_s` seconds in all (0: no
    limit), up to the first that comes out complete; the result then has its
    tracks.  Where none is complete, small parts beside the last open ends
    are moved, the best try first, for at most pipeline.NUDGE_S seconds more.
    cfg['deadline_epoch']: when to stop with the best so far; the first try
    is always finished, and the result says `deadline_hit`.
    Parts that fail the parts check are not placed: `fix_parts` repairs
    those that can be, on the new board; those in `leave_out` stay where
    they are; `sizes` gives the body of parts whose footprint does not show
    it ({ref: (width, height) or (width, height, x, y)}, see
    precheck.courtyard); with any other, precheck.NotReady is raised.
    `origin`: the user's own board where `board_path` is an earlier result;
    the project's footprint libraries are beside it.
    The result: `placed`, with its tracks where it was fully routed, and
    `unrouted`, the same placement without anything routing added, which the
    next round starts from."""
    t0 = time.time(); os.makedirs(work, exist_ok=True); end = (cfg or {}).get('deadline_epoch'); hit = []; timed = set()
    def over(): return bool(end and time.time() >= end and (hit or hit.append(1) or True))
    with open(board_path, encoding='utf-8', newline='') as f: text = f.read()
    checked = precheck.check(board_path, text, (cfg or {}).get('kicad_cli'), set(keep) | {a['ref'] for a in ((intent or {}).get('placement') or {}).get('anchors') or []}, schematic=False, engine=(cfg or {}).get('tracemaker_path'), references=(cfg or {}).get('footprint_refs')); checked, own = precheck.sized(checked, sizes); bad = precheck.settle(checked, fix_parts, leave_out)
    if bad: raise precheck.NotReady(bad)
    leave_out = sorted(set(leave_out)); held = precheck.loose(text, leave_out); text = precheck.hold(text, held); text, fixed = precheck.repair(text, (checked if fix_parts else []) + own, sizes)
    if fixed: log('repaired before placing (a courtyard was drawn): ' + precheck.some(fixed, 12))
    if leave_out: log('not placed, because they did not pass the parts check: ' + precheck.some(leave_out, 12))
    parts = cluster.Parts(text, intent); lib, rules = gate.library(origin or board_path, parts.b); spec = cluster.propose(text, intent, rules)
    unknown = sorted(set(keep) - {f['ref'] for f in parts.b.footprints})
    if unknown: raise ValueError('not on the board: %s' % ', '.join(unknown))
    have = {a['ref'] for a in spec['anchors']}; spec['anchors'] += [{'ref': r, 'why': 'kept by you'} for r in sorted(set(keep) - have)]
    spec['rooms'] += edge_rooms(parts.b, {r: f for r, f in rules.items() if r in parts.parts}, {r for m in spec['rooms'] for r in m['refs']} | {a['ref'] for a in spec['anchors']} | {r for r, f in parts.parts.items() if f['locked']})
    spec['rooms'] = join_rooms(spec['rooms'], panel_rooms(parts, {a['ref'] for a in spec['anchors']} | {r for r, f in parts.parts.items() if f['locked']}))
    bare, gone = strip_copper(text); bare = unfill(bare); src = os.path.join(work, 'input.kicad_pcb'); _write(src, bare)
    side = [(s, e) for s, e in zip(naming.sidecar_paths(board_path), ('.kicad_pro', '.kicad_dru')) if s]
    for s, e in side: shutil.copyfile(s, os.path.join(work, 'input' + e))
    track, gap = solver.track_and_gap(board_path); cons = solver.constraint_file(spec, parts, track, gap)
    engine = engine or solver.EnginePlacer(solver.placer_path(cfg), threads, effort or search(len(parts.parts)))
    log('placement: %d parts, %d ties, %d groups, %d parts stay' % (len(parts.parts), len(spec['ties']), len(spec['clusters']), len(spec['anchors'])))
    sides = solver.side_flags(engine, stay_on_side(spec, parts)) if both_sides else []; arrange = scratch and solver.can_arrange(engine)
    seeds = list(seeds); short = route and len(seeds) > finals; res = []; errors = []
    def clock(r): timed.update(r.pop('timed', None) or ()); return r
    def slow(e):
        if isinstance(e, (solver.TooSlow, subprocess.TimeoutExpired)): timed.add('placer_time' if isinstance(e, solver.TooSlow) else 'step_timeout')
    def judged(out, d, mv, t): return clock(gate.judge(out, spec, d, cfg, movable=mv or None, route=route, time_s=t, threads=threads, lib=lib, intent=intent))
    def said(s, r, how=''): log('try %d%s: %d placement faults, %s connections left open by the %stest route, %d wishes missed' % (s, ' again' if how else '', len(r['faults']), '-' if r['open'] is None else r['open'], how or ('short ' if short else ''), len(r['findings'])))
    for s in seeds:
        if cancelled() or res and over(): break
        d = os.path.join(work, 'seed%d' % s); os.makedirs(d, exist_ok=True); out = os.path.join(d, 'placed.kicad_pcb')
        for f, e in side: shutil.copyfile(f, os.path.join(d, 'placed' + e))
        try:
            k = arrangement(s, keep) if arrange else 0; extra = sides + (['--arrange', str(k)] if k else [])
            rep = engine.run(src, cons, out, seed=s, scratch=scratch, **({'extra': extra} if extra else {})); mv = {p['ref'] for p in rep.get('placement') or [] if p.get('movable')}
            r = judged(out, d, mv, quick_s if short else probe_s)
        except child.Cancelled: break
        except FAILED as e:
            slow(e); errors.append('try %d: %s' % (s, e)); log(errors[-1]); continue
        r.update(seed=s, legal=rep['legal'], movable=sorted(mv), stayed=[f for f in rep.get('fixed_parts') or [] if f.get('reason') in STAYS and f.get('ref')], arrangement=(rep.get('arrange') or {}).get('index', 0), packed=bool((rep.get('legalise') or {}).get('packed'))); res.append(r); said(s, r)
    if not res: raise RuntimeError('no placement came out. ' + '; '.join(errors))
    ranked = [res[i] for i in gate.order(res)]; w = ranked[0]
    if short and w['open']:                       # nothing complete yet: the best few get the time the winner deserves
        last = []
        for r in ranked[:finals]:
            if cancelled() or over(): break
            try: n = judged(r['board'], os.path.dirname(r['board']), set(r['movable']), probe_s)
            except child.Cancelled: break
            except FAILED as e: slow(e); errors.append('try %d again: %s' % (r['seed'], e)); log(errors[-1]); continue
            n['short_open'] = r['open']; r.update(n); last.append(r); said(r['seed'], r, 'long ')
        ranked = [last[i] for i in gate.order(last)] + [r for r in ranked if not any(r is q for q in last)]; w = ranked[0]
    ways = []                                     # the test route has no finishing steps: where it leaves connections open, only the real thing tells
    if full and route and w['open']:
        until = min((t for t in (time.time() + full_s if full_s else None, end) if t), default=None)
        for r in ranked[:full]:
            if cancelled() or over(): break
            if until and time.time() >= until: timed.add('full_route_time'); break
            t1 = time.time(); log('try %d: routing it fully' % r['seed'])
            try: _give_intent(r['board'], intent); r['bare_copper'] = r.get('own_copper') or 0; r.update(clock(route_fully(r['board'], cfg, until, log)))
            except child.Cancelled: break
            except FAILED as e: slow(e); errors.append('try %d, full route: %s' % (r['seed'], e)); log(errors[-1]); continue
            r['full_s'] = round(time.time() - t1); ways.append(r); log('try %d: %s connections open after the full route' % (r['seed'], r['full_open']))
            if r['full_open'] == 0: break
        if ways: w = gate.routed(ways)[0]
        stop = min(time.time() + pipeline.NUDGE_S, end or float('inf'))     # its own time: full routes that ran into their limit would leave none
        for r in gate.routed(ways):
            if not w['full_open'] or cancelled() or over(): break
            if time.time() >= stop: timed.add('nudge_budget'); break
            try:
                try: n = nudge(r, cfg, stop, log)
                finally: clock(r)
                if not n: continue
                j = gate.judge(n['board'], spec, os.path.dirname(n['board']), cfg, movable=set(r['movable']) or None, route=False, lib=lib); n.update(faults=j['faults'], findings=j['findings'], bare_copper=j['own_copper'], own_copper=max(0, (r.get('own_copper') or 0) + j['own_copper'] - r['bare_copper'])); n['findings'] += [f for f in r['findings'] if f['kind'] == 'walled' and not {m['ref'] for m in n['nudged']} & set(f['refs'])]; new = dict(r, **n)
                if gate.routed([r, new])[0] is new: r.update(n); w = gate.routed(ways)[0]
                else: log('try %d: the moves are not kept: they connect more but cost a rule or a placement fault' % r['seed'])
            except child.Cancelled: break
            except FAILED as e: slow(e); errors.append('try %d, moving parts: %s' % (r['seed'], e)); log(errors[-1])
        if w.get('full_open'): over()                 # the limit may have cut the last step short
    def finish(path, name, fill):
        with open(path, encoding='utf-8', newline='') as f: t = precheck.hold(f.read(), held, on=False)
        p = os.path.join(work, name + '.kicad_pcb'); _write(p, t if fill else unfill(t))
        for s, e in side: shutil.copyfile(s, os.path.join(work, name + e))
        return p, t
    start, placed = finish(w['board'], 'unrouted', False); final, placed = finish(w.get('routed') or w['board'], 'placed', bool(w.get('routed')))
    if w.get('routed'): _sidecars(w['routed'], final)         # with the net classes and rules the design intent added for the tracks
    out = {'version': 1, 'placed': final, 'unrouted': start, 'seed': w['seed'], 'legal': w['legal'], 'faults': w['faults'], 'findings': w['findings'], 'open': w['open'], 'full_open': w.get('full_open'), 'full_copper': w.get('full_copper'), 'copper_added': None if w.get('full_copper') is None else max(0, w['full_copper'] - (w.get('own_copper') or 0)), 'routed': w.get('routed'), 'ledgers': w.get('ledgers') or [], 'nudged': w.get('nudged') or [], 'vias': w['vias'], 'length_mm': w['length_mm'],
           'moved': moved(positions(bare), positions(placed)), 'spec': spec, 'connectors': [r for r in w['movable'] if (parts.parts.get(r) or {}).get('cls') == 'conn' and not r.startswith('JP')], 'removed_copper': gone, 'both_sides': bool(both_sides), 'packed': w['packed'], 'stayed': w.get('stayed') or [], 'repaired': fixed, 'left_out': leave_out, 'part_notes': [r for r in checked if r['level'] == 'note'], 'errors': errors, 'deadline_hit': bool(hit), 'nondeterministic': bool(hit or timed), 'time_limits': sorted(timed), 'seconds': round(time.time() - t0, 1),
           'candidates': [{k: r[k] for k in ('seed', 'arrangement', 'legal', 'open', 'vias', 'length_mm', 'short_open', 'full_open', 'full_copper', 'full_s') if k in r} | {'faults': len(r['faults']), 'missed': len(r['findings'])} for r in res]}
    _write(os.path.join(work, 'result.json'), json.dumps(out, indent=1)); return out
