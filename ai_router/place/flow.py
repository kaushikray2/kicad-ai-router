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
import shutil
import time

from .. import kicad_text, naming
from . import cluster, gate, solver


def _write(path, text):
    with open(path, 'w', encoding='utf-8', newline='') as f: f.write(text)


def strip_copper(text):
    """The board without tracks and vias: the parts they join are about to
    move.  Zones stay; locked tracks and vias too."""
    b = kicad_text.Board(text); drop = []
    for kind in ('segment', 'arc', 'via'):
        for s in b.spans(kind):
            t = kicad_text.parse(text, s[0])[0]
            if 'locked' in t or kicad_text._val(t, 'locked') == 'yes': continue
            drop.append(s)
    return kicad_text.replace_spans(text, [kicad_text.drop_span(text, *s) for s in drop]), len(drop)


def positions(text):
    return {f['ref']: (f['x'], f['y'], f['rot'], f['side']) for f in kicad_text.Board(text).footprints if f['ref']}


def moved(before, after):
    """[{ref, x0, y0, rot0, x, y, rot, side}] of the parts that changed."""
    out = []
    for r, a in sorted(before.items()):
        z = after.get(r)
        if z and (abs(a[0] - z[0]) > 1e-4 or abs(a[1] - z[1]) > 1e-4 or abs((a[2] - z[2] + 180) % 360 - 180) > 1e-3 or a[3] != z[3]): out.append({'ref': r, 'x0': a[0], 'y0': a[1], 'rot0': a[2], 'x': z[0], 'y': z[1], 'rot': z[2], 'side': z[3]})
    return out


def place(board_path, intent, cfg, work, seeds=(1, 2, 3), keep=(), scratch=True, route=True, probe_s=300, threads=8, effort=1.0, engine=None, log=print, cancelled=lambda: False):
    """`keep`: references that stay where they are ("lock what I like").
    `scratch`: from nothing; False improves the placement it finds."""
    t0 = time.time(); os.makedirs(work, exist_ok=True)
    with open(board_path, encoding='utf-8', newline='') as f: text = f.read()
    parts = cluster.Parts(text, intent); spec = cluster.propose(text, intent)
    unknown = sorted(set(keep) - set(parts.parts))
    if unknown: raise ValueError('not on the board: %s' % ', '.join(unknown))
    have = {a['ref'] for a in spec['anchors']}; spec['anchors'] += [{'ref': r, 'why': 'kept by you'} for r in sorted(set(keep) - have)]
    bare, gone = strip_copper(text); src = os.path.join(work, 'input.kicad_pcb'); _write(src, bare)
    side = [(s, e) for s, e in zip(naming.sidecar_paths(board_path), ('.kicad_pro', '.kicad_dru')) if s]
    for s, e in side: shutil.copyfile(s, os.path.join(work, 'input' + e))
    track, gap = solver.track_and_gap(board_path); cons = solver.constraint_file(spec, parts, track, gap)
    engine = engine or solver.EnginePlacer(solver.placer_path(cfg), threads, effort)
    log('placement: %d parts, %d ties, %d groups, %d parts stay' % (len(parts.parts), len(spec['ties']), len(spec['clusters']), len(spec['anchors'])))
    res = []; errors = []
    for s in seeds:
        if cancelled(): break
        d = os.path.join(work, 'seed%d' % s); os.makedirs(d, exist_ok=True); out = os.path.join(d, 'placed.kicad_pcb')
        for f, e in side: shutil.copyfile(f, os.path.join(d, 'placed' + e))
        try:
            rep = engine.run(src, cons, out, seed=s, scratch=scratch); mv = {p['ref'] for p in rep.get('placement') or [] if p.get('movable')}
            r = gate.judge(out, spec, d, cfg, movable=mv or None, route=route, time_s=probe_s, threads=threads)
        except (solver.SolverError, RuntimeError, OSError, ValueError) as e:
            errors.append('try %d: %s' % (s, e)); log(errors[-1]); continue
        r.update(seed=s, legal=rep['legal'], movable=len(mv)); res.append(r)
        log('try %d: %d placement faults, %s connections left open by the test route, %d wishes missed' % (s, len(r['faults']), '-' if r['open'] is None else r['open'], len(r['findings'])))
    if not res: raise RuntimeError('no placement came out. ' + '; '.join(errors))
    w = res[gate.best(res)]
    with open(w['board'], encoding='utf-8', newline='') as f: placed = f.read()
    final = os.path.join(work, 'placed.kicad_pcb'); _write(final, placed)
    for s, e in side: shutil.copyfile(s, os.path.join(work, 'placed' + e))
    out = {'version': 1, 'placed': final, 'seed': w['seed'], 'legal': w['legal'], 'faults': w['faults'], 'findings': w['findings'], 'open': w['open'], 'vias': w['vias'], 'length_mm': w['length_mm'],
           'moved': moved(positions(bare), positions(placed)), 'spec': spec, 'removed_copper': gone, 'errors': errors, 'seconds': round(time.time() - t0, 1),
           'candidates': [{k: r[k] for k in ('seed', 'legal', 'open', 'vias', 'length_mm')} | {'faults': len(r['faults']), 'missed': len(r['findings'])} for r in res]}
    _write(os.path.join(work, 'result.json'), json.dumps(out, indent=1)); return out
