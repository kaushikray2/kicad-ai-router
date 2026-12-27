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
"""Checks for the net roles KiCad cannot hold on its own: extended nets
through series parts, clock and aggressor spacing, Kelvin sense, switching
loops, thermal pads, test points and vias in pads.

Each measures the board file as it is and says pass, fail or that there
is nothing to measure yet; none of them moves copper."""
import math, re

from . import hvdomains as H, intent as I, kicad_text as K
from .kicad_writer import gap_for, named_mates

SCOPE = 'Measured on the board file: geometry only, no signal or thermal simulation.'
ESCAPE_MM = 1.5          # stated default: track this close to its own pads may be tighter
_STEP = 0.25
AREA = '%s is joined by a copper area at best, which is not checked here'


def _row(role, name, status, detail, at=None):
    r = {'role': role, 'name': name, 'status': status, 'detail': detail}
    if at: r['at'] = [round(at[0], 3), round(at[1], 3)]
    return r


def _length(segs): return sum(math.hypot(s[3] - s[1], s[4] - s[2]) for s in segs)


def _pieces(segs):
    for l, x1, y1, x2, y2, w in segs:
        n = max(1, int(math.hypot(x2 - x1, y2 - y1) / _STEP) + 1)
        for i in range(n):
            a, b = i / n, (i + 1) / n
            yield l, x1 + (x2 - x1) * a, y1 + (y2 - y1) * a, x1 + (x2 - x1) * b, y1 + (y2 - y1) * b, w


class _Cells:
    """Things by the 2 mm squares their box covers."""

    def __init__(self): self.at, self.items = {}, []

    def add(self, item, box):
        k = len(self.items); self.items.append((item, box))
        for c in self._over(box): self.at.setdefault(c, []).append(k)

    @staticmethod
    def _over(box):
        return [(x, y) for x in range(int(box[0] // 2), int(box[2] // 2) + 1) for y in range(int(box[1] // 2), int(box[3] // 2) + 1)]

    def near(self, box):
        """Every item whose box touches this one, once."""
        hit = lambda b: b[0] <= box[2] and b[2] >= box[0] and b[1] <= box[3] and b[3] >= box[1]
        if (box[2] - box[0] + 2) * (box[3] - box[1] + 2) / 4 > len(self.at): return [i for i, b in self.items if hit(b)]
        return [self.items[k][0] for k in {k for c in self._over(box) for k in self.at.get(c, ())} if hit(self.items[k][1])]


def _box(s, grow): return min(s[1], s[3]) - grow, min(s[2], s[4]) - grow, max(s[1], s[3]) + grow, max(s[2], s[4]) + grow


class _Facts:
    def __init__(self, text):
        self.b = K.Board(text); self.tracks = self.b.tracks(); self.refs = self.b.by_ref(); self._layers = None; self._joined = {}
        # copper areas and copper shapes can join pads too, teardrops only follow a track
        self.areas = set()
        for a, z in [x for k in ('zone', 'gr_rect', 'gr_poly', 'gr_line', 'gr_arc', 'gr_circle', 'gr_curve') for x in self.b.spans(k)]:
            head = text[a:z].split('(filled_polygon')[0]; m = re.search(r'\((?:net_name|net)\s+"((?:[^"\\]|\\.)*)"', head)
            if m and '(teardrop' not in head.split('(polygon')[0]: self.areas.add(K._unq(m.group(1)))

    def state(self, nets):
        """(nets not routed, nets that only a copper area may join)"""
        got = {n: self.joined(n) for n in nets}
        return [n for n in nets if got[n] is False], [n for n in nets if got[n] is None]

    def joined(self, net):
        """Do tracks and vias join all pads of the net?  None: they do not,
        but the net has a copper area, which is not looked at here."""
        if net not in self._joined:
            ok = self._join(net); self._joined[net] = None if not ok and net in self.areas else ok
        return self._joined[net]

    def _join(self, net):
        pads = self.b.pads_of(net)
        if len(pads) < 2: return True
        order = [c for c, _u in self.b.copper]; cells = _Cells(); parts = []
        for s in self.tracks.get(net) or []: parts.append(('t', s, {s[0]}, _box(s, s[5] / 2)))
        for v in self.b.vias:
            if v['net'] == net:
                i, j = sorted(order.index(l) if l in order else k for l, k in zip((v['layers'] + ['', ''])[:2], (0, len(order) - 1)))
                r = v['d'] / 2; parts.append(('v', v, set(order[i:j + 1]), (v['x'] - r, v['y'] - r, v['x'] + r, v['y'] + r)))
        for p in pads:
            on = {l for l in order if l in p['layers'] or '*.Cu' in p['layers'] or 'F&B.Cu' in p['layers'] and l in ('F.Cu', 'B.Cu')}
            parts.append(('p', p, on, tuple(K.pad_box(p))))
        up = list(range(len(parts)))
        def root(i):
            while up[i] != i: up[i] = up[up[i]]; i = up[i]
            return i
        shape = lambda k, o: _shape(o) if k == 'p' else [([tuple(o[1:3]), tuple(o[3:5])], o[5] / 2)] if k == 't' else [([(o['x'], o['y'])] * 2, o['d'] / 2)]
        def touch(a, b):
            if a[0] == 'p' or b[0] == 'p':
                p, o = (a, b) if a[0] == 'p' else (b, a); return _gap(p[1], shape(*o[:2])) <= 1e-6
            (u, r), (v, q) = shape(*a[:2])[0], shape(*b[:2])[0]
            return H._seg_seg((*u[0], *u[1]), (*v[0], *v[1]))[0] <= r + q + 1e-6
        for i, a in enumerate(parts):
            for j in cells.near(a[3]):
                if a[2] & parts[j][2] and root(i) != root(j) and touch(a, parts[j]): up[root(i)] = root(j)
            cells.add(i, a[3])
        return len({root(i) for i, a in enumerate(parts) if a[0] == 'p'}) == 1

    def near(self, seg, r):
        """(net, track) of every track whose edge may be within r of this
        one's middle line, on its layer."""
        if self._layers is None:
            self._layers = {}
            for n, segs in self.tracks.items():
                for s in segs: self._layers.setdefault(s[0], _Cells()).add((n, s), _box(s, s[5] / 2))
        return self._layers[seg[0]].near(_box(seg, r)) if seg[0] in self._layers else []


def _shape(p):
    """[(points, radius)]: a pad as outlines, or a line for a round one."""
    if p['shape'] in ('circle', 'oval') and not p.get('polys'):
        r = min(p['w'], p['h']) / 2; q = K.pad_outlines(dict(p, w=max(p['w'] - 2 * r, 0), h=max(p['h'] - 2 * r, 0)))[0]
        return [([q[0], q[2]], r)]
    return [(o + o[:1], 0.0) for o in K.pad_outlines(p)]


def _gap(p, other):
    """Edge to edge distance from a pad to shapes of _shape's form; 0
    when they touch."""
    best = None
    for pts, r in _shape(p):
        for qts, s in other:
            if K.in_pad(*qts[0], p) or len(qts) > 2 and K._in_poly(*pts[0], qts[:-1], 0): return 0.0
            d = min(H._seg_seg((*a, *b), (*c, *e))[0] for a, b in zip(pts, pts[1:]) for c, e in zip(qts, qts[1:])) - r - s
            best = d if best is None else min(best, d)
    return max(best, 0.0)


def _xnets(it, f):
    for x in it.get('xnets'):
        bad = None
        for a, r, b in zip(x['nets'], x['through'], x['nets'][1:]):
            part = f.refs.get(r); on = {p['net'] for p in part['pads']} if part else set()
            if not part: bad = '%s is not on the board' % r
            elif not {a, b} <= on: bad = '%s does not join %s and %s' % (r, a, b)
            if bad: break
        if bad: yield _row('extended net', x['name'], 'FAIL', bad); continue
        gone, area = f.state(x['nets'])
        if gone: yield _row('extended net', x['name'], 'OPEN', '%s is not routed yet' % ', '.join(gone)); continue
        if area: yield _row('extended net', x['name'], 'WARN', AREA % ', '.join(area)); continue
        yield _row('extended net', x['name'], 'PASS', '%s through %s, %.2f mm of track in all' % (' - '.join(x['nets']), ', '.join(x['through']), sum(_length(f.tracks.get(n, [])) for n in x['nets'])))


def _xgroups(it, f):
    xs = {x['name']: x['nets'] for x in it.get('xnets')}; of = {n: x['nets'] for x in it.get('xnets') for n in x['nets']}
    for g in I._xnet_groups(it.data):
        sets = [xs.get(n) or of.get(n) or [n] for n in g['nets']]
        lens = [sum(_length(f.tracks.get(m, [])) for m in s) for s in sets]
        gone, area = f.state([m for s in sets for m in s])
        if gone or not all(lens): yield _row('length over extended nets', g['name'], 'OPEN', 'not every net is routed yet' + (': ' + ', '.join(gone) if gone else '')); continue
        if area: yield _row('length over extended nets', g['name'], 'WARN', AREA % ', '.join(area)); continue
        if g['target_mode'] == 'delay' or g.get('tolerance_mm') is None: yield _row('length over extended nets', g['name'], 'WARN', 'a tolerance in ps is not checked across series parts; give one in mm'); continue
        goal = g['target_value'] if g['target_mode'] == 'length' else max(lens)
        off = max(abs(v - goal) for v in lens)
        yield _row('length over extended nets', g['name'], 'PASS' if off <= g['tolerance_mm'] + 1e-6 else 'FAIL',
                   'lengths %s mm, off by %.2f of %g mm allowed' % (', '.join('%.2f' % v for v in lens), off, g['tolerance_mm']))


def _spacing(it, f):
    pairs = {}
    for p in it.markings_dict().get('differential') or []: pairs[p['nets'][0]], pairs[p['nets'][1]] = p['nets'][1], p['nets'][0]
    for e in it.get('spacing'):
        mates = dict(named_mates(e['nets']), **pairs); esc = e.get('escape_mm'); esc = ESCAPE_MM if esc is None else esc; worst = None; bad = 0.0; routed = seen = 0
        for n in e['nets']:
            pads = f.b.pads_of(n); free = {n, mates.get(n)} | set(e.get('allow_nets') or [])
            for s in f.tracks.get(n, []):
              w = s[5]; need = gap_for(e, w); close = [(m, q, _box(q, q[5] / 2)) for m, q in f.near(s, need + w / 2) if m not in free]
              for l, x1, y1, x2, y2, w in _pieces([s]):
                routed += 1; mx, my = (x1 + x2) / 2, (y1 + y2) / 2
                if any(K.in_pad(mx, my, p, esc) for p in pads): continue
                seen += 1; bx = _box((l, x1, y1, x2, y2), need + w / 2)
                got = min(((H._seg_seg((x1, y1, x2, y2), q[1:5])[0] - w / 2 - q[5] / 2, m) for m, q, b in close if b[0] <= bx[2] and b[2] >= bx[0] and b[1] <= bx[3] and b[3] >= bx[1]), default=None)
                if got and got[0] < need - 1e-3:
                    bad += math.hypot(x2 - x1, y2 - y1)
                    if worst is None or got[0] - need < worst[0] - worst[1]: worst = (got[0], need, n, got[1], (mx, my))
        if not routed: yield _row(e['kind'] + ' spacing', e['name'], 'OPEN', 'not routed yet')
        elif worst: yield _row(e['kind'] + ' spacing', e['name'], 'FAIL', '%s is %.3f mm from %s where %.3f mm is wanted; %.1f mm of track is too close' % (worst[2], worst[0], worst[3], worst[1], bad), worst[4])
        elif not seen: yield _row(e['kind'] + ' spacing', e['name'], 'WARN', 'nothing was measured: all its track lies within %.1f mm of its own pads' % esc)
        else:
            open_, area = f.state(e['nets'])
            yield _row(e['kind'] + ' spacing', e['name'], 'OPEN' if open_ else 'WARN' if area else 'PASS', AREA % ', '.join(area) + '; its tracks keep their distance' if area and not open_ else ('%s is not routed yet; the tracks there keep their distance' % ', '.join(open_) if open_ else
                       'every track keeps its distance to other tracks') + ' (%.1f mm around its own pads is not counted)' % esc)


def _kelvin(it, f):
    for e in it.get('kelvin'):
        part = f.refs.get(e['ref']); force = e['force_net']
        if not part: yield _row('Kelvin sense', e['name'], 'FAIL', '%s is not on the board' % e['ref']); continue
        fpads = [p for p in part['pads'] if p['net'] == force]; own = {p['net'] for p in part['pads']} - {''}; out = []; at = None
        for n in e['sense_nets']:
            if n in own: continue           # a four-terminal part has its own sense pads
            ties = [t for t in f.b.footprints if t['net_ties'] and {n} <= {p['net'] for p in t['pads']} and {p['net'] for p in t['pads']} & own]
            if not ties: out.append('%s does not reach %s: no pad on it and no net tie' % (n, e['ref'])); continue
            lim = e.get('max_tap_mm'); lim = 1.0 if lim is None else lim
            # from the pad's edge to the nearest edge of the tie on the same net
            d, t = min(((_gap(p, _shape(q)), t) for t in ties for p in part['pads'] for q in t['pads'] if p['net'] == q['net']), key=lambda x: x[0])
            if d > lim: out.append('the net tie %s is %.2f mm from the pad of %s (at most %g mm)' % (t['ref'], d, e['ref'], lim)); at = (t['x'], t['y'])
        if not fpads: out.append('%s has no pad on %s' % (e['ref'], force))
        vias = {n: sum(v['net'] == n for v in f.b.vias) for n in e['sense_nets']}
        if e.get('max_vias') is not None:
            out += ['%s has %d vias (at most %d)' % (n, k, e['max_vias']) for n, k in vias.items() if k > e['max_vias']]
        gone, area = f.state(e['sense_nets'])
        if not out and (gone or not all(f.tracks.get(n) for n in e['sense_nets'])): yield _row('Kelvin sense', e['name'], 'OPEN', 'the sense net is not routed yet'); continue
        if not out and area: yield _row('Kelvin sense', e['name'], 'WARN', AREA % ', '.join(area)); continue
        yield _row('Kelvin sense', e['name'], 'FAIL' if out else 'PASS', '; '.join(out) or '%s taps %s at the pad, %d vias' % (', '.join(e['sense_nets']), e['ref'], sum(vias.values())), at)


def hull(pts):
    pts = sorted(set(pts))
    if len(pts) < 3: return pts
    def half(ps):
        out = []
        for p in ps:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0: out.pop()
            out.append(p)
        return out[:-1]
    return half(pts) + half(pts[::-1])


def area(poly): return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1]))) / 2


def _loops(it, f):
    for e in it.get('hot_loops'):
        gone = [r for r in e['parts'] if r not in f.refs]
        if gone: yield _row('switching loop', e['name'], 'FAIL', '%s is not on the board' % ', '.join(gone)); continue
        want = set(e['nets']) | {e['switch_net']}
        pads = [p for r in e['parts'] for p in f.refs[r]['pads'] if p['net'] in want]; h = hull([(round(x, 4), round(y, 4)) for p in pads for o in K.pad_outlines(p) for x, y in o])
        idle = [r for r in e['parts'] if not any(p['net'] in want for p in f.refs[r]['pads'])]
        a = area(h); lim = e.get('max_area_mm2'); out = []; k = sum(v['net'] == e['switch_net'] for v in f.b.vias)
        if idle: out.append('%s has no pad on the loop\'s nets' % ', '.join(idle))
        if len({f.refs[r]['side'] for r in e['parts']}) > 1: out.append('its parts are on both sides of the board')
        if lim and a > lim: out.append('the loop spans %.1f mm2 (at most %g)' % (a, lim))
        if e.get('allow_switch_vias') is False and k: out.append('%d vias on %s' % (k, e['switch_net']))
        c = (sum(p['x'] for p in pads) / len(pads), sum(p['y'] for p in pads) / len(pads)) if pads else None
        yield _row('switching loop', e['name'], 'FAIL' if out else 'PASS' if lim else 'WARN',
                   '; '.join(out) or 'spans %.1f mm2 around its pads%s' % (a, '' if lim else '; no limit was given'), c if out else None)


def _drilled(f, p):
    """[(x, y, drill, protected)] of holes inside a pad: vias, and the plated
    holes many footprints bring along."""
    out = [(v['x'], v['y'], v['drill'], v) for v in f.b.vias if v['net'] == p['net'] and K.in_pad(v['x'], v['y'], p)]
    return out + [(q['hx'], q['hy'], q['drill'], None) for q in f.refs[p['ref']]['pads'] if q['drill'] and q['net'] == p['net'] and K.in_pad(q['hx'], q['hy'], p)]


def _protected(v, kind):
    """Does the via carry this protection?  None: it is a footprint's hole."""
    if v is None: return None
    has = I.VIA_TYPES[kind]
    return not ('filled' in has and not v['filling'] or 'capped' in has and not v['capping']
                or any(w in has and not v['sides'][k] for w, k in (('tented', 'tenting'), ('covered', 'covering'), ('plugged', 'plugging'))))


def _thermal(it, f):
    default = it.get('via_protection').get('in_pad') if it.get('via_protection') else None
    for e in it.get('thermal_pads'):
        part = f.refs.get(e['ref']); ps = [p for p in (part or {'pads': []})['pads'] if p['type'] == 'smd' and p['net'] and (not e.get('pad') or p['num'] == e['pad'])]
        if not ps: yield _row('thermal pad', e['ref'], 'FAIL', 'no such SMD pad on the board'); continue
        p = max(ps, key=K.pad_area); holes = _drilled(f, p); out = []
        if len(holes) < e['min_vias']: out.append('%d vias in the pad, %d wanted' % (len(holes), e['min_vias']))
        if e.get('drill_mm') and any((h[2] or 0) < e['drill_mm'] - 1e-6 for h in holes): out.append('a hole is under %g mm' % e['drill_mm'])
        if e.get('pitch_mm') and len(holes) > 1:
            far = max(min(math.hypot(a[0] - b[0], a[1] - b[1]) for b in holes if b is not a) for a in holes)
            if far > e['pitch_mm'] + 1e-6: out.append('vias are up to %.2f mm apart (at most %g)' % (far, e['pitch_mm']))
        kind = e.get('protection') or default
        if kind and any(_protected(h[3], kind) is False for h in holes): out.append('vias without IPC-4761 type %s' % kind)
        yield _row('thermal pad', '%s pad %s' % (e['ref'], p['num']), 'FAIL' if out else 'PASS', '; '.join(out) or '%d vias in the pad' % len(holes), (p['x'], p['y']) if out else None)


def _is_testpoint(fp): return fp['ref'].upper().startswith('TP') or 'testpoint' in fp['lib'].lower().replace('_', '').replace('-', '')


def _testpoints(it, f):
    tps = [(fp, p) for fp in f.b.footprints if _is_testpoint(fp) for p in fp['pads']]
    for e in it.get('testpoints'):
        want = e.get('count') or 1; side = e.get('side') or 'any'; small = e.get('min_pad_mm') or 0; good, why = [], []
        for fp, p in tps:
            if p['net'] != e['net']: continue
            if side != 'any' and p['type'] == 'smd' and fp['side'] != side: why.append('%s is on the %s' % (fp['ref'], fp['side'])); continue
            if min(p['w'], p['h']) < small - 1e-6: why.append('%s is %.2f mm wide (%g wanted)' % (fp['ref'], min(p['w'], p['h']), small)); continue
            near = min((math.hypot(p['x'] - q['x'], p['y'] - q['y']) for g, q in tps if g is not fp), default=None)
            if e.get('spacing_mm') and near is not None and near < e['spacing_mm'] - 1e-6: why.append('%s is %.2f mm from the next test point (%g wanted)' % (fp['ref'], near, e['spacing_mm'])); continue
            good.append(fp['ref'])
        ok = len(good) >= want
        yield _row('test point', e['net'], 'PASS' if ok else 'FAIL', ', '.join(good) if ok else '%d of %d usable%s' % (len(good), want, ': ' + '; '.join(why) if why else ''))


def _via_in_pad(it, f):
    kind = it.get('via_protection').get('in_pad') if it.get('via_protection') else None
    if not kind: return
    n, bare = 0, []
    # a thermal pad may ask for another type than the rest
    special = [(p, e['protection']) for e in it.get('thermal_pads') if e.get('protection') for p in (f.refs.get(e['ref']) or {'pads': []})['pads'] if not e.get('pad') or p['num'] == e['pad']]
    over = lambda v: next((t for p, t in special if K.in_pad(v['x'], v['y'], p)), kind)
    pads = [p for fp in f.b.footprints for p in fp['pads'] if p['type'] == 'smd' and any(l.endswith('.Cu') for l in p['layers'])]
    find = K.pad_finder(pads)
    for v in f.b.vias:
        if find(v['x'], v['y']):
            n += 1
            if not _protected(v, over(v)): bare.append(v)
    yield _row('via in pad', 'type ' + kind, 'FAIL' if bare else 'PASS', '%d of %d vias in pads lack the protection' % (len(bare), n) if bare else '%d vias in pads, all protected' % n, (bare[0]['x'], bare[0]['y']) if bare else None)


def _decaps(it, f):
    for e in it.data.get('placement', {}).get('decap_assign') or []:
        c, u = f.refs.get(e['cap']), f.refs.get(e['ic']); name = '%s for %s' % (e['cap'], e['ic'])
        if not c or not u: yield _row('decoupling', name, 'FAIL', '%s is not on the board' % (e['ic'] if c else e['cap'])); continue
        ds = [math.hypot(p['x'] - q['x'], p['y'] - q['y']) for p in c['pads'] for q in u['pads'] if p['net'] and p['net'] == q['net'] and not H.ground_like(p['net']) and (not e.get('pin') or q['num'] == e['pin'])]
        if not ds: yield _row('decoupling', name, 'FAIL', 'they share no supply net' + (' at pin %s' % e['pin'] if e.get('pin') else '')); continue
        lim = e.get('max_mm')
        yield _row('decoupling', name, 'FAIL' if lim and min(ds) > lim else 'PASS' if lim else 'WARN', '%.2f mm from pin to capacitor%s' % (min(ds), ' (at most %g)' % lim if lim else '; no limit was given'))


def check(board_text, it):
    """{'scope', 'rows': [{role, name, status, detail, at?}]} or None when
    the intent has nothing of this kind.  Status: PASS, FAIL, WARN, OPEN
    (nothing to measure yet)."""
    if not (it.has_new_sections()): return None
    f = _Facts(board_text); rows = []
    for fn in (_xnets, _xgroups, _spacing, _kelvin, _loops, _thermal, _testpoints, _via_in_pad, _decaps):
        try: rows += list(fn(it, f))
        except Exception as e: rows.append(_row(fn.__name__.strip('_'), '', 'WARN', 'could not be checked: %s' % e))
    return {'scope': SCOPE, 'rows': rows}
