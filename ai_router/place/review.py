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
"""What the placement review window knows: the results so far, what is
wrong with the latest one in plain words, the parts the user keeps, a
map of where tracks will be crowded, and the new board file at the end.
No window code here."""
import math
import os
import shutil

from .. import kicad_text, naming
from . import cluster, flow, gate, precheck, solver

FAULT_TEXT = {'courtyards_overlap': 'overlap', 'pth_inside_courtyard': 'a hole of one lies under the other', 'npth_inside_courtyard': 'a hole of one lies under the other', 'copper_edge_clearance': 'too close to the board edge',
              'clearance': 'copper too close', 'shorting_items': 'copper touches', 'solder_mask_bridge': 'solder mask openings run together', 'hole_clearance': 'copper too close to a hole', 'hole_to_hole': 'holes too close', 'items_not_allowed': 'inside a keepout', 'off_board': 'not on the board', 'bodies_overlap': 'one lies on the other'}


def picture(text):
    """What to draw: {'outline': [(x1, y1, x2, y2)], 'parts': {ref: {'box', 'side', 'locked'}}, 'box'}."""
    b = kicad_text.Board(text); seg = gate.outline(b); boxes = gate.pad_boxes(b); by = b.by_ref()
    parts = {r: {'box': bx, 'side': by[r]['side'], 'locked': bool(by[r]['locked'])} for r, bx in boxes.items() if r}
    xs = [v for s in seg for v in (s[0], s[2])] + [v for p in parts.values() for v in (p['box'][0], p['box'][2])]; ys = [v for s in seg for v in (s[1], s[3])] + [v for p in parts.values() for v in (p['box'][1], p['box'][3])]
    return {'outline': seg, 'parts': parts, 'box': (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 1, 1)}


def crowding(text, pitch=0.4, cell=2.0):
    """Where tracks will be crowded, before there are any: every net's
    shortest wire spread over the box round its pads, as a share of the
    tracks that fit.  {'x', 'y', 'cell', 'nx', 'ny', 'use': [row by row]}"""
    P = cluster.Parts(text); x0, y0, x1, y1 = picture(text)['box']; cell = max(cell, (x1 - x0) / 150, (y1 - y0) / 150)
    nx, ny = max(1, math.ceil((x1 - x0) / cell)), max(1, math.ceil((y1 - y0) / cell)); use = [0.0] * (nx * ny); layers = max(1, len(P.b.copper) - (2 if len(P.b.copper) >= 4 else 0))
    for n in P.nets.values():
        if n.ground or len(n.pins) < 2: continue                     # ground goes by the pour
        px = [P.parts[r]['pads'][i]['x'] for r, i in n.pins]; py = [P.parts[r]['pads'][i]['y'] for r, i in n.pins]
        a, c, z, d = min(px), min(py), max(px), max(py); wire = (z - a) + (d - c); w, h = max(z - a, cell), max(d - c, cell)
        i0, i1 = max(0, int((a - x0) / cell)), min(nx - 1, int((a + w - x0) / cell)); j0, j1 = max(0, int((c - y0) / cell)), min(ny - 1, int((c + h - y0) / cell))
        k = (i1 - i0 + 1) * (j1 - j0 + 1)
        if k < 1: continue
        for j in range(j0, j1 + 1):
            for i in range(i0, i1 + 1): use[j * nx + i] += wire / k
    room = cell * cell / pitch * layers
    return {'x': x0, 'y': y0, 'cell': cell, 'nx': nx, 'ny': ny, 'use': [u / room for u in use]}


def rows(result):
    """[{kind, level, refs, text, x, y}], worst first; level is 'fault',
    'broken' (a rule of the design intent or the library), 'wish' or 'note'."""
    out = [{'kind': 'fault', 'level': 'fault', 'refs': f['refs'], 'text': '%s: %s' % (' and '.join(f['refs']), FAULT_TEXT.get(f['kind'], f['text'])), 'x': f['x'], 'y': f['y']} for f in result['faults']]
    for f in sorted(result['findings'], key=lambda f: (not f['hard'], -((f['mm'] or 0) - (f['limit'] or 0)))):
        r = f['refs']
        t = {'tie': lambda: '%s is %.1f mm from %s; up to %g mm is good (%s)' % (r[0], f['mm'], r[1], f['limit'], f['why']),
             'separation': lambda: '%s and %s are %.1f mm apart; at least %g mm is wanted%s' % (r[0], r[1], f['mm'], f['limit'], ' (%s)' % f['why'] if f['why'] else ''),
             'no_tracks': lambda: '%s has a pin in an area where no tracks are allowed (%s), so it cannot be connected' % (r[0], f['why']),
             'walled': lambda: '%s of %s has no way out: %s shut%s it in, so it cannot be connected before a part moves' % (f['why'], r[0], ' and '.join([', '.join(r[1:-1])] * (len(r) > 2) + r[-1:]), 's' if len(r) == 2 else ''),
             'keepout': lambda: '%s lies in the area %s must have free (library rule)' % tuple(r),
             'decap': lambda: '%s, the nearest capacitor of %s, is %.1f mm away; its footprint asks for at most %g mm' % (r[0], r[1], f['mm'], f['limit']),
             'edge': lambda: '%s is %.1f mm from the board edge; its footprint asks for at least %g mm' % (r[0], f['mm'], f['limit']),
             'room': lambda: '%s is outside its area (%s)' % (r[0], f['why'])}[f['kind']]()
        out.append({'kind': f['kind'], 'level': 'broken' if f['hard'] else 'wish', 'refs': r, 'text': t, 'x': f['x'], 'y': f['y']})
    off = sorted({r for f in result['faults'] if f['kind'] == 'off_board' for r in f['refs']})
    if off and not result.get('both_sides'): out.append({'kind': 'note', 'level': 'note', 'refs': off, 'text': '%d part%s did not fit on the board. Letting parts go on both sides makes room; assembly on two sides costs more' % (len(off), '' if len(off) == 1 else 's'), 'x': None, 'y': None})
    if not off and result.get('packed') and result.get('open') and not result.get('both_sides'): out.append({'kind': 'note', 'level': 'note', 'refs': [], 'text': 'The parts only just fit, so there is little room for tracks. Letting parts go on both sides makes room; assembly on two sides costs more', 'x': None, 'y': None})
    over = [m['ref'] for m in result.get('moved') or [] if m.get('side0') and m['side0'] != m['side']]
    if over: out.append({'kind': 'note', 'level': 'note', 'refs': over, 'text': '%d part%s went to the other side of the board (%s%s)' % (len(over), '' if len(over) == 1 else 's', ', '.join(over[:8]), ', ...' if len(over) > 8 else ''), 'x': None, 'y': None})
    fix, left = result.get('repaired') or [], result.get('left_out') or []
    if left: out.append({'kind': 'left_out', 'level': 'part', 'refs': left, 'text': 'Not placed, because %s did not pass the parts check: %s. Put %s in place by hand, or repair %s in KiCad and place again' % (('it', precheck.some(left, 8), 'it', 'it') if len(left) == 1 else ('they', precheck.some(left, 8), 'them', 'them')), 'x': None, 'y': None})
    if fix: out.append({'kind': 'repaired', 'level': 'note', 'refs': fix, 'text': 'A courtyard was drawn on this board for %s. Correct the footprints in your library too, or Update Footprints from Library takes them away again' % precheck.some(fix, 8), 'x': None, 'y': None})
    held = {}
    for f in result.get('stayed') or []: held.setdefault(flow.STAYS.get(f['reason'], f['reason']), []).append(f['ref'])
    for why, q in held.items(): out.append({'kind': 'note', 'level': 'note', 'refs': q, 'text': 'Not moved (%s): %s. Put them where they belong in KiCad and place again' % (why, precheck.some(q, 8)), 'x': None, 'y': None})
    c = result.get('connectors')
    if c: out.append({'kind': 'note', 'level': 'note', 'refs': c, 'text': '%s free to move. Only you know where your enclosure needs a connector: put it there, lock it in KiCad and place again (%s%s)' % ('%d connectors were' % len(c) if len(c) > 1 else 'A connector was', ', '.join(c[:8]), ', ...' if len(c) > 8 else ''), 'x': None, 'y': None})
    return out


def headline(r):
    """The result in one line."""
    n = len(r['moved']); f = len(r['faults']); hard = sum(x['hard'] for x in r['findings']); soft = len(r['findings']) - hard; bits = ['%d part%s placed' % (n, '' if n == 1 else 's'), '%d placement fault%s' % (f, '' if f == 1 else 's') if f else 'no placement faults']
    if r.get('copper_added'): bits.append('%d new copper fault%s after routing' % (r['copper_added'], '' if r['copper_added'] == 1 else 's'))
    if r.get('deadline_hit'): bits.append('stopped at the time limit')
    if hard: bits.append('%d rule%s not met' % (hard, '' if hard == 1 else 's'))
    if r.get('full_open') is not None: bits.append('fully routed' if not r['full_open'] else 'routed, %d connection%s still open' % (r['full_open'], '' if r['full_open'] == 1 else 's'))
    elif r['open'] is not None: bits.append('the test route completed' if not r['open'] else 'the test route left %d connection%s open' % (r['open'], '' if r['open'] == 1 else 's'))
    if soft: bits.append('%d suggestion%s not met' % (soft, '' if soft == 1 else 's'))
    return ' \u00b7 '.join(bits)


def _mark_layer(text):
    """A layer for drawings that only this copy has."""
    names = []
    lay = next(((a, z) for k, a, z in kicad_text.children(text) if k == 'layers'), None)
    if lay: names = [n[1] for n in kicad_text.parse(text, lay[0])[0][1:] if len(n) > 1]
    used = {n for n in names if '(layer "%s")' % n in text}
    return next((n for n in names if n.startswith('User.') and n not in used), None) or next((n for n in ('Cmts.User', 'Dwgs.User') if n in names), None)


def marked_copy(text, found, crowd=None):
    """The placed board with the findings and the crowding map drawn on a
    drawing layer, to look at in KiCad and throw away.  (text, layer)"""
    lay = _mark_layer(text)
    if not lay: return text, None
    out = []
    if crowd:
        s = crowd['cell']
        for k, u in enumerate(crowd['use']):
            if u < 0.5: continue
            x, y = crowd['x'] + k % crowd['nx'] * s, crowd['y'] + k // crowd['nx'] * s; g = s * (0.5 - min(u, 1.0) * 0.4) / 2     # fuller squares where it is more crowded
            out.append('(gr_rect (start %.4f %.4f) (end %.4f %.4f) (stroke (width 0) (type solid)) (fill yes) (layer "%s"))' % (x + g, y + g, x + s - g, y + s - g, lay))
    for i, f in enumerate(found, 1):
        if f['x'] is None: continue
        out.append('(gr_circle (center %.4f %.4f) (end %.4f %.4f) (stroke (width 0.2) (type solid)) (fill no) (layer "%s"))' % (f['x'], f['y'], f['x'] + 1.5, f['y'], lay))
        out.append('(gr_text %s (at %.4f %.4f) (layer "%s") (effects (font (size 1 1) (thickness 0.15))))' % (kicad_text.quote('%d' % i), f['x'] + 2.2, f['y'], lay))
    end = text.rstrip().rfind(')'); return text[:end] + '\n'.join(out) + '\n' + text[end:], lay


class Review:
    """The loop: place, look, keep what is good, place the rest again."""

    def __init__(self, board_path, intent, work):
        self.path, self.intent, self.work = board_path, intent, work; self.results = []; self.keep = set(); self.checked = None; self.fix = False; self.leave = []; self.sizes = {}; self.asked = set()
        with open(board_path, encoding='utf-8', newline='') as f: self.before = f.read()
        self.start = flow.positions(self.before)

    @property
    def last(self): return self.results[-1] if self.results else None

    def source(self):
        """(board to place from, parts that stay).  Again means: from the
        latest result, so the kept parts stay where they are now, but without
        its tracks and the areas they were routed round."""
        return ((self.last.get('unrouted') or self.last['placed']) if self.last else self.path), sorted(self.keep)

    def check(self, cfg):
        """The parts check on the user's own board, where the schematic is.
        Rows the user has to decide about; none once that is settled."""
        self.checked = precheck.check(self.path, self.before, (cfg or {}).get('kicad_cli'), {a['ref'] for a in ((self.intent or {}).get('placement') or {}).get('anchors') or []} | self.keep, engine=(cfg or {}).get('tracemaker_path'), references=(cfg or {}).get('footprint_refs'))
        return self.bad()

    def bad(self):
        rows, _own = precheck.sized(self.checked, self.sizes)
        return precheck.settle(rows, self.fix, self.leave) + ([r for r in rows if r['kind'] == 'missing_footprint'] if not self.fix and not self.leave else [])

    def unsized(self):
        """The footprints whose size only the user can tell, and has not been
        asked for yet (`asked`), or that stand in the way now: a part that
        stayed needed no size, and does once it is let go."""
        rows, _own = precheck.sized(self.checked, self.sizes); b = kicad_text.Board(self.before); need = {q for r in rows if r['kind'] == 'no_size' for q in r['refs']} - set(self.leave)
        return [g for g in precheck.unsized(b, rows, precheck.datasheets(self.path, b)) if not set(g['refs']) <= self.asked or need & set(g['refs'])] if any(r['kind'] in precheck.UNSIZED for r in rows) else []

    def settle(self):
        """The user's yes: repair what can be repaired, place the rest without
        the parts that cannot.  False when even that is no way on."""
        rows, _own = precheck.sized(self.checked, self.sizes); self.fix, self.leave = True, precheck.unfit(rows); return not precheck.settle(rows, self.fix, self.leave)

    def round_dir(self): return os.path.join(self.work, 'round%d' % (len(self.results) + 1))

    def run_here(self, cfg, tries, scratch, threads=8, log=print, cancelled=lambda: False, engine=None, both_sides=False, full_min=0):
        src, keep = self.source()
        return flow.place(src, self.intent, cfg, self.round_dir(), seeds=self.seeds(tries), keep=keep, scratch=scratch, threads=threads, engine=engine, log=log, cancelled=cancelled, both_sides=both_sides, full=flow.FINALS if full_min else 0, full_s=60 * full_min, fix_parts=self.fix, leave_out=self.leave, sizes=self.sizes, origin=self.path)

    def seeds(self, tries): n = 100 * len(self.results); return range(n + 1, n + tries + 1)      # a new round tries something new

    def add(self, result):
        with open(result['placed'], encoding='utf-8', newline='') as f: text = f.read()
        now = flow.positions(text); self.keep &= set(now); drawn = set(self.last.get('repaired') or []) if self.last else set()      # courtyards of the round before are still there
        self.results.append(dict(result, moved=flow.moved(self.start, now), text=text, repaired=sorted(drawn | set(result.get('repaired') or [])))); return self.last

    def back(self):
        """Drop the latest result."""
        if len(self.results) > 1: self.results.pop()
        return self.last

    def toggle(self, ref):
        self.keep ^= {ref}; return ref in self.keep

    def nearest(self, x, y):
        """The part at a point; of several the smallest."""
        hit = [((b[2] - b[0]) * (b[3] - b[1]), r) for r, p in picture(self.last['text'] if self.last else self.before)['parts'].items() for b in (p['box'],) if b[0] - .3 <= x <= b[2] + .3 and b[1] - .3 <= y <= b[3] + .3]
        return min(hit)[1] if hit else None

    def _beside(self, dest, text):
        """The board with its project and rules: the result's own, which the
        tracks were routed by."""
        with open(dest, 'w', encoding='utf-8', newline='') as f: f.write(text)
        for own, ext in zip(naming.sidecar_paths(self.path), ('.kicad_pro', '.kicad_dru')):
            s = os.path.splitext(self.last['placed'])[0] + ext; s = s if os.path.isfile(s) else own
            if s: shutil.copyfile(s, os.path.splitext(dest)[0] + ext)
        return dest

    def save(self):
        """The placement as a new board beside the user's own, which is not
        touched.  The design intent goes along, so routing knows it."""
        if not self.last: raise ValueError('there is no placement yet')
        d = self._beside(placed_path(self.path), self.last['text'])
        from .. import intent as I
        for suffix in (I.SUFFIX, I.MARKINGS_SUFFIX):
            s = naming.project_sidecar_path(self.path, suffix)
            if os.path.isfile(s): shutil.copyfile(s, os.path.splitext(d)[0] + suffix)
        return d

    def save_marked(self):
        """A copy with the marks, in the work folder: for looking at only."""
        track, gap = solver.track_and_gap(self.path); text, lay = marked_copy(self.last['text'], rows(self.last), crowding(self.last['text'], track + gap)); os.makedirs(self.work, exist_ok=True)
        return self._beside(os.path.join(self.work, 'review-%s' % os.path.basename(self.path)), text), lay


def placed_path(board):
    """<board>-placed.kicad_pcb, or the next free number."""
    stem = os.path.splitext(board)[0] + '-placed'; n = 1; p = stem + '.kicad_pcb'
    while os.path.exists(p) or os.path.exists(os.path.splitext(p)[0] + '.kicad_pro'): n += 1; p = '%s-%d.kicad_pcb' % (stem, n)
    return p
