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
"""Moving one small part, or two together, a little where the router got
stuck.

A finished board may miss its last connection only because a part stands
in the way, or its own pin is walled in.  plan() lists what could be
moved and where to: one part, or two where one alone does not free the pin
as much, because the second stands where the first would go or shuts the
pin in as well.  move() makes one of these moves: the parts' own tracks
near them go, and so does foreign copper their pads would now lie on.  The
caller routes what that opens and judges the result (pipeline.tool_nudge).
Runs inside the worker: it needs pcbnew.
"""
import math

import pcbnew

SMALL_PADS, SMALL_MM = 8, 9.0        # what counts as a small part
NEAR_MM = 3.0                        # how far from the open end it may stand
STEPS = (0.4, 0.8, 1.3, 2.0)
PER_PART = 8
PAIR_GAIN, ROOM_GAIN, PAIRS = 0.25, 0.08, 4     # how much more of the way out two parts must free than one, as the tracks lie and without any; how many pairs an open end gets


def _mm(v): return v / 1e6
def _nm(v): return int(round(v * 1e6))


def _box(it):
    b = it.GetBoundingBox(); return _mm(b.GetLeft()), _mm(b.GetTop()), _mm(b.GetRight()), _mm(b.GetBottom())


def _gap(a, b): return math.hypot(max(b[0] - a[2], a[0] - b[2], 0), max(b[1] - a[3], a[1] - b[3], 0))


def open_ends(b):
    """[(net, [pads of a piece that is cut off], [the net's other pads])],
    smallest piece first."""
    con = b.GetConnectivity(); con.Build(b); nets = {}
    for p in b.GetPads():
        if p.GetNetCode() > 0 and not p.GetNetname().startswith('unconnected-'): nets.setdefault(p.GetNetname(), []).append(p)
    out = []
    for net, pads in nets.items():
        left = {p.m_Uuid.AsString(): p for p in pads}; parts = []
        while left:
            k, p = next(iter(left.items())); ids = {i.m_Uuid.AsString() for i in con.GetConnectedItems(p) if i.Type() == pcbnew.PCB_PAD_T} | {k}
            parts.append([left.pop(i) for i in list(left) if i in ids])          # in the board's order, so that the same board gives the same plan
        parts = [q for q in parts if q]; parts.sort(key=len)
        for q in parts[:-1]: out.append((net, q, [p for r in parts if r is not q for p in r]))
    return sorted(out, key=lambda e: (len(e[1]), e[0]))


def _pads_hit(b, fp, pads, edge, clear, may=()):
    """Whether the part's pads or its courtyard collide with another part or
    leave the board.  With `may`, parts that could step aside: the one of
    them that is all that stands in the way, instead of True."""
    others = [(f, q) for f in b.GetFootprints() if f.m_Uuid.AsString() != fp.m_Uuid.AsString() for q in f.Pads()]; one = None
    for p in pads:
        c = p.GetPosition()
        if edge is not None and not edge.Contains(c): return True
        bx = _box(p)
        if edge is not None and any(not edge.Contains(pcbnew.VECTOR2I(_nm(x), _nm(y))) for x in (bx[0] - .3, bx[2] + .3) for y in (bx[1] - .3, bx[3] + .3)): return True
        for f, q in others:
            if _gap(bx, _box(q)) >= clear: continue
            if not any(p.IsOnLayer(l) and q.IsOnLayer(l) for l in (pcbnew.F_Cu, pcbnew.B_Cu)) and not (p.GetDrillSize().x or q.GetDrillSize().x): continue
            if one not in (None, f.GetReference()) or f.GetReference() not in may: return True
            one = f.GetReference()
    side = pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd; own = fp.GetCourtyard(side)
    for f in b.GetFootprints():
        if f.m_Uuid.AsString() == fp.m_Uuid.AsString() or f.IsFlipped() != fp.IsFlipped(): continue
        c = f.GetCourtyard(side)
        if not own.OutlineCount() or not c.OutlineCount(): continue
        x = pcbnew.SHAPE_POLY_SET(own); x.BooleanIntersection(c)
        if x.Area() > 1e6:
            if one not in (None, f.GetReference()) or f.GetReference() not in may: return True
            one = f.GetReference()
    return one or False


def _foreign(b, pads, clear):
    """Tracks and vias of other nets that the pads would lie on; None when
    one of them is locked."""
    out = {}
    for t in b.GetTracks():
        for p in pads:
            if t.GetNetCode() == p.GetNetCode() or _gap(_box(t), _box(p)) >= clear: continue
            lay = [l for l in (pcbnew.F_Cu, pcbnew.B_Cu) if p.IsOnLayer(l) and t.IsOnLayer(l)] or ([pcbnew.F_Cu] if p.GetDrillSize().x else [])
            if any(t.GetEffectiveShape(l if t.IsOnLayer(l) else t.GetLayer()).Collide(p.GetEffectiveShape(l), _nm(clear)) for l in lay): out[t.m_Uuid.AsString()] = t
    return None if any(t.IsLocked() for t in out.values()) else list(out.values())


def _shut(b):
    """[(outline, layers, copper areas allowed)] of the areas without tracks."""
    return [(z.Outline(), z.GetLayerSet(), not z.GetDoNotAllowZoneFills()) for z in b.Zones() if z.GetIsRuleArea() and z.GetDoNotAllowTracks()]


def _shut_in(pads, shut):
    """Whether a pad would lie where nothing can connect it: a pin through
    the board can still be reached on an inner layer that is not closed."""
    cu = [k for k in pcbnew.LSET.AllCuMask(pads[0].GetBoard().GetCopperLayerCount()).Seq()] if pads and shut else []
    return any(p.GetNetCode() > 0 and o.Contains(p.GetPosition()) and all(l.Contains(k) for k in cu if p.IsOnLayer(k)) for o, l, _pour in shut for p in pads)


def _shift(fp, dx, dy, rot):
    if rot: fp.Rotate(fp.GetPosition(), pcbnew.EDA_ANGLE(float(rot), pcbnew.DEGREES_T))
    if dx or dy: fp.Move(pcbnew.VECTOR2I(_nm(dx), _nm(dy)))
    fp.BuildCourtyardCaches()


def _clearance(b): return max(0.1, _mm(b.GetDesignSettings().m_MinClearance), _mm(b.GetDesignSettings().m_NetSettings.GetDefaultNetclass().GetClearance()))


def plan(path, movable):
    """{opens, moves: [{ref, dx, dy, rot, net, own, cost, also}]}, the most
    promising first; `also` is what a second part does at the same time."""
    b = pcbnew.LoadBoard(path); pcbnew.ZONE_FILLER(b).Fill(b.Zones()); clear = _clearance(b); via = max(.45, _mm(b.GetDesignSettings().m_NetSettings.GetDefaultNetclass().GetViaDiameter())); ends = open_ends(b); edge = pcbnew.SHAPE_POLY_SET()
    if not b.GetBoardPolygonOutlines(edge, True): edge = None
    shut = _shut(b)
    for f in b.GetFootprints(): f.BuildCourtyardCaches()
    small = [f for f in b.GetFootprints() if f.GetReference() in movable and not f.IsLocked() and 0 < f.GetPadCount() <= SMALL_PADS]
    small = [f for f in small if max(_box(f)[2] - _box(f)[0], _box(f)[3] - _box(f)[1]) <= 2 * SMALL_MM and all(True for _ in f.Pads())]
    refs = [f.GetReference() for f in b.GetFootprints()]; names = {f.GetReference(): f for f in small if f.GetReference() and refs.count(f.GetReference()) == 1}      # what can be named can step aside
    moves = {}
    for net, cut, rest in ends:
        near = sorted(((math.dist((p.GetPosition().x, p.GetPosition().y), (q.GetPosition().x, q.GetPosition().y)), i, j) for i, p in enumerate(cut) for j, q in enumerate(rest)))[:2]
        spots = {}; way = lambda fs, hit: max(_ways_out(b, p, fs, {t.m_Uuid.AsString() for t in hit}, edge, clear, via, shut) for p in cut)
        for _d, i, j in near: spots[cut[i].m_Uuid.AsString()] = cut[i]; spots[rest[j].m_Uuid.AsString()] = rest[j]
        best = way((), ()); near_by = {}; blocked = []
        for f in small:
            d = min(_gap(_box(p), _box(s)) for p in f.Pads() for s in spots.values())
            if d > NEAR_MM: continue
            own = any(p.m_Uuid.AsString() in spots for p in f.Pads()); mine = any(p.m_Uuid.AsString() == q.m_Uuid.AsString() for p in f.Pads() for q in cut); here = []
            start = way((f,), ())
            for rot in (0, 180, 90, 270):
                for step in (0,) + STEPS:
                    for ang in range(0, 360, 45) if step else (0,):
                        if not step and not rot: continue
                        if rot and step > .8: continue
                        here.append((round(step * math.cos(math.radians(ang)), 3), round(step * math.sin(math.radians(ang)), 3), rot))
            good = []
            for dx, dy, rot in here:
                _shift(f, dx, dy, rot); pads = list(f.Pads())
                bar = _shut_in(pads, shut) or _pads_hit(b, f, pads, edge, clear, names)
                if isinstance(bar, str): blocked.append((step_of(dx, dy, rot), f, dx, dy, rot, bar))
                if not bar:
                    hit = _foreign(b, pads, clear)
                    if hit is not None:
                        # a way out for the pin that is cut off, now against before; and room beside it where the part is a neighbour
                        out = way((f,), hit); best = max(best, out); gain = 2.0 * (out - start); gain -= gain <= 0        # what frees nothing comes after what does
                        if not own: gain += min(1.0, min(_gap(_box(p), _box(s)) for p in pads for s in spots.values()) - d)
                        n = len({t.GetNetCode() for t in hit})
                        good.append({'ref': f.GetReference(), 'dx': dx, 'dy': dy, 'rot': rot, 'net': net, 'own': own, 'hit': n, 'cost': round(1.0 * n + .4 * math.hypot(dx, dy) + (.2 if rot else 0) - gain + (0 if mine else .8), 3)})
                _shift(f, -dx, -dy, 0)
                if rot: _shift(f, 0, 0, -rot)
            good.sort(key=lambda m: (m['cost'], m['dx'], m['dy'], m['rot']))
            for m in good[:PER_PART]:
                k = (m['ref'], m['dx'], m['dy'], m['rot'])
                if k not in moves or m['cost'] < moves[k]['cost']: moves[k] = m
            if f.GetReference() in names: near_by[f.GetReference()] = (f, d, good[:PER_PART])
        room = lambda fs=(), less=(): max(_ways_out(b, p, fs, None, edge, clear, via, shut, less) for p in cut)
        for m in _pairs(b, best, near_by, blocked, names, way, room, edge, clear, shut, {p.GetParentFootprint().GetReference() for p in cut}):
            k = (m['ref'], m['dx'], m['dy'], m['rot']) + tuple(m['also'][0].values()); m['net'] = net
            if k not in moves or m['cost'] < moves[k]['cost']: moves[k] = m
    who = lambda m: '+'.join(sorted([m['ref']] + [a['ref'] for a in m.get('also', ())])); order = sorted(moves.values(), key=lambda m: (m['cost'], who(m))); seen = {}; out = []
    for m in order: seen[who(m)] = seen.get(who(m), 0) + 1; out.append((seen[who(m)], m))   # the best of every part before the second best of any
    return {'status': 'ok', 'opens': [{'net': n, 'pads': [p.GetParentFootprint().GetReference() + '.' + p.GetNumber() for p in c][:6]} for n, c, _r in ends], 'moves': [m for _n, m in sorted(out, key=lambda e: (e[0], e[1]['cost']))]}


def step_of(dx, dy, rot): return round(math.hypot(dx, dy) + (.2 if rot else 0), 3)


def _pairs(b, best, near, blocked, names, way, room, edge, clear, shut, held):
    """Moves of two parts that free the pin clearly more than the `best` move
    of one: a part that goes where another stands, which steps aside, and
    two parts beside the pin that both make way.  `room` is the way out with
    no tracks there: they can be routed again, a part cannot."""
    if best >= 1.0 - PAIR_GAIN or not near: return []
    most = room(less=set(near) | {e[5] for e in blocked}) if not held & set(near) else 1.0   # with every part gone that could go
    if most < best + PAIR_GAIN and most < room() + ROOM_GAIN: return []
    out = {}; alone = room()
    for f, _d, ms in near.values():
        for m in ms:
            _shift(f, m['dx'], m['dy'], m['rot']); alone = max(alone, room((f,))); _shift(f, -m['dx'], -m['dy'], 0)
            if m['rot']: _shift(f, 0, 0, -m['rot'])
    if most < best + PAIR_GAIN and most < alone + ROOM_GAIN: return []
    def judge(f, m, g, n):
        # both have moved
        if any(_shut_in(list(x.Pads()), shut) or _pads_hit(b, x, list(x.Pads()), edge, clear) for x in (g, f)): return False
        hit = _foreign(b, list(f.Pads()) + list(g.Pads()), clear)
        if hit is None: return False
        free, wide = way((f, g), hit), room((f, g))
        if free < best + PAIR_GAIN and wide < alone + ROOM_GAIN: return True
        cost = round(1.0 * len({t.GetNetCode() for t in hit}) + .4 * (step_of(*m) + step_of(*n)) + .3 - 2.0 * max(free - best, wide - alone), 3); a, c = sorted(((f.GetReference(), m), (g.GetReference(), n)))
        k = (a[0], c[0]); mv = lambda x: dict(zip(('ref', 'dx', 'dy', 'rot'), (x[0],) + tuple(x[1])))
        if k not in out or cost < out[k]['cost']: out[k] = dict(mv(a), own=False, hit=len(hit), cost=cost, free=round(free, 2), room=round(wide, 2), also=[mv(c)])
        return True
    def both(f, m, g, n):
        _shift(f, *m); _shift(g, *n)
        try: return judge(f, m, g, n)
        finally:
            for x, (dx, dy, rot) in ((g, n), (f, m)):
                _shift(x, -dx, -dy, 0)
                if rot: _shift(x, 0, 0, -rot)
    for _s, f, dx, dy, rot, ref in sorted(blocked, key=lambda e: (e[0], e[1].GetReference(), e[5], e[2], e[3], e[4])):
        g = names[ref]                                          # the smallest step aside that makes room
        for step in STEPS:
            if any([both(f, (dx, dy, rot), g, (round(step * math.cos(math.radians(a)), 3), round(step * math.sin(math.radians(a)), 3), 0)) for a in range(0, 360, 45)]): break
    parts = sorted(near.values(), key=lambda e: (e[1], e[0].GetReference()))[:6]
    for i, (f, _d, ms) in enumerate(parts):
        for g, _e, ns in parts[i + 1:]:
            for m in ms[:4]:
                for n in ns[:4]: both(f, (m['dx'], m['dy'], m['rot']), g, (n['dx'], n['dy'], n['rot']))
    return sorted(out.values(), key=lambda m: (m['cost'], m['ref'], m['also'][0]['ref']))[:PAIRS]


def _ways_out(b, pin, parts, gone, edge, clear, via, shut=(), less=()):
    """How freely a pin can reach its net: the share of 48 places round it
    where a via would fit, land in its net's area and
    where the way there is clear.  `gone`: tracks that will be taken out,
    None for all; `less`: parts seen as not there;
    the parts' own near ones are routed again as well."""
    c = pin.GetPosition(); x0, y0 = _mm(c.x), _mm(c.y); net = pin.GetNetCode(); r = via / 2 + clear; near = []
    pp = [p for f in parts for p in f.Pads()]; own = [_box(p) for p in pp]; mine = {p.GetNetCode() for p in pp}; bx = (x0 - 2.2, y0 - 2.2, x0 + 2.2, y0 + 2.2)
    for t in b.GetTracks() if gone is not None else ():
        if t.GetNetCode() == net or t.m_Uuid.AsString() in gone or _gap(_box(t), bx) > 0: continue
        if t.GetNetCode() in mine and not t.IsLocked() and min(_gap(_box(t), q) for q in own) < 1.5: continue
        near.append(t)
    pads = [p for p in b.GetPads() if p.GetNetCode() != net and _gap(_box(p), bx) <= 0 and (not less or p.GetParentFootprint().GetReference() not in less)]; hit = 0
    areas = [z.Outline() for z in b.Zones() if not z.GetIsRuleArea() and z.GetNetCode() == net]      # as drawn: today's fill has the tracks in it that will go
    def free(x, y, r, l=None):
        at = pcbnew.VECTOR2I(_nm(x), _nm(y))
        if any(o.Collide(at, _nm(r - clear)) and (l is None or k.Contains(l)) for o, k, _p in shut): return False
        if edge is not None and not (edge.Contains(at) and not edge.CollideEdge(at, None, _nm(r - clear + .25))): return False
        for i in near + pads:
            if l is not None and not i.IsOnLayer(l): continue
            if _gap(_box(i), (x, y, x, y)) >= r: continue
            if i.GetEffectiveShape(l if l is not None else (pcbnew.F_Cu if i.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu)).Collide(at, _nm(r)): return False
        return True
    lay = pcbnew.F_Cu if pin.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu
    for d in (.6, 1.0, 1.5):
        for k in range(16):
            a = k * math.pi / 8; x, y = x0 + d * math.cos(a), y0 + d * math.sin(a); at = pcbnew.VECTOR2I(_nm(x), _nm(y))
            if areas and not any(z.Contains(at) for z in areas): continue
            if free(x, y, r) and all(free(x0 + d * f * math.cos(a), y0 + d * f * math.sin(a), .1 + clear, lay) for f in (.4, .7)): hit += 1
    return min(1.0, hit / 12)


def move(path, out, ref, dx, dy, rot, also=()):
    """The board with one part moved, or two, their own tracks near them and
    the foreign ones under their pads taken out."""
    b = pcbnew.LoadBoard(path); parts = []
    for m in [{'ref': ref, 'dx': dx, 'dy': dy, 'rot': rot}] + list(also):
        fp = next((f for f in b.GetFootprints() if f.GetReference() == m['ref']), None)
        if fp is None or fp.IsLocked(): return {'status': 'error', 'detail': 'no such part'}
        parts.append((fp, m))
    ends = {}
    for t in b.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T: ends.setdefault(t.GetNetCode(), []).append(t)
    vias = [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]; drop = {}
    for fp, p in [(fp, p) for fp, _m in parts for p in fp.Pads()]:
        fixed = [q for f in b.GetFootprints() if f.m_Uuid.AsString() != fp.m_Uuid.AsString() for q in f.Pads()]
        at = [p.GetPosition()]; own = ends.get(p.GetNetCode(), []); first = True
        while at:                                               # along the track to the first pad, via or fork
            c = at.pop(); here = [t for t in own if t.m_Uuid.AsString() not in drop and any((p.HitTest(e) if first else e == c) for e in (t.GetStart(), t.GetEnd()))]
            if not first and (len(here) != 1 or any(v.GetPosition() == c for v in vias) or any(q.GetNetCode() == p.GetNetCode() and q.HitTest(c) for q in fixed)): continue
            for t in here:
                if t.IsLocked(): continue
                drop[t.m_Uuid.AsString()] = t; at.append(t.GetEnd() if (p.HitTest(t.GetStart()) if first else t.GetStart() == c) else t.GetStart())
            first = False
    for fp, m in parts: _shift(fp, m['dx'], m['dy'], m['rot'])
    hit = _foreign(b, [p for fp, _m in parts for p in fp.Pads()], _clearance(b))
    if hit is None: return {'status': 'locked'}
    for t in hit: drop[t.m_Uuid.AsString()] = t
    nets = sorted({p.GetNetname() for fp, _m in parts for p in fp.Pads()} | {t.GetNetname() for t in drop.values()})
    for t in drop.values(): b.Delete(t)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones()); pcbnew.SaveBoard(out, b)
    return {'status': 'moved', 'removed': len(drop), 'nets': nets}


def crossing(p, q):
    """Where two lines from end to end cross, or None (also when parallel)."""
    ax, ay, bx, by = p[2] - p[0], p[3] - p[1], q[2] - q[0], q[3] - q[1]; d = ax * by - ay * bx
    if not d: return None
    u = ((q[0] - p[0]) * by - (q[1] - p[1]) * bx) / d; v = ((q[0] - p[0]) * ay - (q[1] - p[1]) * ax) / d
    return (int(round(p[0] + u * ax)), int(round(p[1] + u * ay))) if 0 <= u <= 1 and 0 <= v <= 1 else None


def _cut_back(b, t):
    """Shortens a loose track to where it crosses another of its net."""
    if t.Type() != pcbnew.PCB_TRACE_T: return False
    s, e = t.GetStart(), t.GetEnd(); on = []
    others = [q for q in b.GetTracks() if q.GetNetCode() == t.GetNetCode() and q.m_Uuid.AsString() != t.m_Uuid.AsString() and q.IsOnLayer(t.GetLayer())]
    held = lambda p: any(q.HitTest(p) for q in others) or any(q.GetNetCode() == t.GetNetCode() and q.IsOnLayer(t.GetLayer()) and q.HitTest(p) for q in b.GetPads())
    if held(s) == held(e): return False
    free, end = (e, s) if held(s) else (s, e)
    for q in others:
        x = crossing((s.x, s.y, e.x, e.y), (q.GetStart().x, q.GetStart().y, q.GetEnd().x, q.GetEnd().y)) if q.Type() == pcbnew.PCB_TRACE_T else None
        if x and x != (end.x, end.y): on.append((math.dist(x, (free.x, free.y)), *x))
    if not on: return False
    x = pcbnew.VECTOR2I(*min(on)[1:]); (t.SetEnd if free == e else t.SetStart)(x); return True


def trim(path, out, nets=None):
    """Takes out the loose ends of old routes: tracks and vias of these nets
    (None: of every net) that lead nowhere by KiCad's own test, as long as there are any and no
    pad loses its way."""
    b = pcbnew.LoadBoard(path); nets = None if nets is None else set(nets); n = 0; pcbnew.ZONE_FILLER(b).Fill(b.Zones()); had = len(open_ends(b))
    while True:
        con = b.GetConnectivity(); con.Build(b)
        loose = [t for t in b.GetTracks() if (nets is None or t.GetNetname() in nets) and not t.IsLocked() and con.TestTrackEndpointDangling(t, True)]
        if not loose: break
        for t in loose:
            if not _cut_back(b, t): b.Delete(t)
        pcbnew.ZONE_FILLER(b).Fill(b.Zones())
        if len(open_ends(b)) > had: break
        n += len(loose); pcbnew.SaveBoard(out, b)
    return {'status': 'ok', 'trimmed': n}
