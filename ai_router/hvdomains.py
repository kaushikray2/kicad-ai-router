"""High-voltage domain spacing: IPC-2221B Table 6-1 as code plus
clearance / creepage measurement for issue #70.

The table values are the numeric values of IPC-2221B Table 6-1
as published by Sierra Circuits, San Francisco Circuits and EMA
Design Automation (cross-verified identical 2026-11-24; research
annex on issue #70).  IPC-2221 Table 6-1 is a single conductor-
spacing table: it does not split creepage from clearance, so the
required value is applied to BOTH measured quantities and the
report says so.  IEC 62368-1's separate creepage tables are not
implemented (recorded gap on the issue).

Measurement model (draft):
  clearance  -- minimum straight-line distance between the two
                domains' copper on a common layer (exact segment
                geometry); cross-layer pairs are reported via
                the stackup z distance when their XY projections
                overlap, else unmodelled.
  creepage   -- shortest surface path on the layer, computed by
                Dijkstra on a grid: copper of any net, board
                exterior and slot/cutout interiors are not
                surface.  A slot between the conductors therefore
                lengthens the measured path.  Under-component
                paths are unmodelled (no body data).
Above-500 V reading (#128 (B2)): the primary values use the
standard's own para. 6.3 form -- the 500 V band value plus the
excess voltage times the column rate (verified against the
IPC-A-610 appendix worked example).  Some published references
apply the rate to the WHOLE voltage instead, which reads larger;
both readings are computed (required_spacing_alt_mm) and the
report shows both above 500 V.  The table is IPC-2221B's;
IPC-2221C (Dec 2023) supersedes B and these values have not been
re-verified against C.

This is a design aid, not a certification.
"""
import heapq
import math, re, time

# (band top V, B1, B2, B3, B4, A5, A6, A7) -- IPC-2221B Table 6-1,
# mm.  The A columns (assembly: A5 conformal-coated conductors,
# A6 uncoated leads/terminations, A7 conformal-coated
# leads/terminations) were added for #127 (B1): three independent
# reproductions of the table (Sierra Circuits, Altair PollEx docs,
# protoflow) agree cell-for-cell on all seven columns, and the
# ANSI IPC-2221B preview names columns A5-A7 in sec. 6.3.5-6.3.7.
_BANDS = [
    (15,  0.05, 0.10, 0.10, 0.05, 0.13, 0.13, 0.13),
    (30,  0.05, 0.10, 0.10, 0.05, 0.13, 0.25, 0.13),
    (50,  0.10, 0.60, 0.60, 0.13, 0.13, 0.40, 0.13),
    (100, 0.10, 0.60, 1.50, 0.13, 0.13, 0.50, 0.13),
    (150, 0.20, 0.60, 3.20, 0.40, 0.40, 0.80, 0.40),
    (170, 0.20, 1.25, 3.20, 0.40, 0.40, 0.80, 0.40),
    (250, 0.20, 1.25, 6.40, 0.40, 0.40, 0.80, 0.40),
    (300, 0.20, 1.25, 12.5, 0.40, 0.40, 0.80, 0.80),
    (500, 0.25, 2.50, 12.5, 0.80, 0.80, 1.50, 0.80),
]
_RATES = {'B1': 0.0025, 'B2': 0.005, 'B3': 0.025, 'B4': 0.00305,
          'A5': 0.00305, 'A6': 0.00305, 'A7': 0.00305}
_COLIDX = {'B1': 1, 'B2': 2, 'B3': 3, 'B4': 4, 'A5': 5, 'A6': 6, 'A7': 7}


def required_spacing_mm(delta_v, column):
    """IPC-2221B Table 6-1 minimum spacing for a peak voltage
    difference; above 500 V the band value grows by the column's
    per-volt rate (the standard's own para. 6.3 form, verified
    against the IPC-A-610 appendix worked example: 600 V B1 ->
    0.25 + 100*0.0025 = 0.50 mm)."""
    if column not in _COLIDX:
        raise ValueError('unknown column %r' % (column,))
    dv = abs(float(delta_v))
    for band in _BANDS:
        if dv <= band[0]:
            return band[_COLIDX[column]]
    return _BANDS[-1][_COLIDX[column]] + (dv - 500.0) * _RATES[column]


def required_spacing_alt_mm(delta_v, column):
    """The alternative above-500 V reading (#128 (B2)): the
    column rate applied to the WHOLE voltage.  Identical to
    required_spacing_mm at and below 500 V; larger above it
    (600 V B1: 1.50 mm vs the primary 0.50 mm).  Reported
    alongside the primary reading, never used for the verdict."""
    if column not in _COLIDX:
        raise ValueError('unknown column %r' % (column,))
    dv = abs(float(delta_v))
    if dv <= 500.0:
        return required_spacing_mm(dv, column)
    return dv * _RATES[column]


def column_for(surface, coating='uncoated', altitude_m=0):
    """Table column for a layer's CONDUCTORS: internal -> B1;
    external with a declared permanent polymer coating -> B4;
    external with conformal coating over the assembly -> A5;
    external uncoated above 3050 m -> B3; else B2."""
    if not surface:
        return 'B1'
    if coating == 'polymer':
        return 'B4'
    if coating == 'conformal':
        return 'A5'
    if altitude_m and altitude_m > 3050:
        return 'B3'
    return 'B2'


def termination_column(coating='uncoated'):
    """Table column for a component lead / termination (a pad):
    A7 under conformal coating, else A6.  Pads are openings in
    solder mask, so a polymer-coated board's pads are NOT B4."""
    return 'A7' if coating == 'conformal' else 'A6'


def _pair_required(delta_v, surface, coating, altitude_m,
                   termination, spacing_fn):
    col = column_for(surface, coating, altitude_m)
    req = spacing_fn(delta_v, col)
    eff = col
    if termination and surface:
        tcol = termination_column(coating)
        treq = spacing_fn(delta_v, tcol)
        if treq > req:
            req, eff = treq, tcol
    return req, eff, col


def pair_required_mm(delta_v, surface, coating='uncoated',
                     altitude_m=0, termination=False):
    """(required_mm, effective_column, conductor_column) for one
    domain on one layer of a pair.  #127 (B1): when the pair's
    closest approach involves a termination on a surface layer,
    the termination column applies as well and the requirement is
    the larger of the conductor and termination values."""
    return _pair_required(delta_v, surface, coating, altitude_m,
                          termination, required_spacing_mm)


def pair_required_alt_mm(delta_v, surface, coating='uncoated',
                         altitude_m=0, termination=False):
    """pair_required_mm under the whole-voltage above-500 V
    reading (#128 (B2)) -- for disclosure in the report."""
    return _pair_required(delta_v, surface, coating, altitude_m,
                          termination, required_spacing_alt_mm)


def ground_like(name):
    """Does a net name say ground?  GND anywhere, VSS, 0V, EARTH, with
    any sheet path in front."""
    leaf = str(name or '').upper().rsplit('/', 1)[-1]
    return 'GND' in leaf or re.fullmatch(r'[AD]?VSS[A-Z0-9_]*|0V[AD]?|EARTH|GROUND', leaf) is not None


def pair_delta_v(a, b):
    """Worst-case peak voltage between two domains (#323).  Two DC
    domains: the signed difference.  With AC on either side the
    waveform swings to both polarities, so the peaks add -- unless
    both sides are AC and declare the same "phase", when they swing
    together and the signed difference holds again."""
    va, vb = (float(x.get('peak_v', x.get('voltage_v')) or 0.0) for x in (a, b))
    if a.get('ac') or b.get('ac'):
        pa, pb = ((x.get('phase') or '').strip() for x in (a, b))
        if not (a.get('ac') and b.get('ac') and pa and pa == pb):
            return abs(va) + abs(vb)
    return abs(va - vb)


def effective_rms_v(domain):
    """The RMS working voltage of a domain for IEC 62368-1 /
    60664-1 purposes (Tier 1, #70 follow-up): the declared
    rms_v when present; else |peak_v| / sqrt(2) for an AC domain
    (the peak of a sine), else |peak_v| (DC)."""
    if domain.get('rms_v'):
        return float(domain['rms_v'])
    pk = abs(float(domain.get('peak_v') or 0.0))
    return pk / math.sqrt(2.0) if domain.get('ac') else pk


def pair_required_symmetric_mm(delta_v, surface, dom_a, dom_b,
                               termination=False):
    """(required_mm, effective_column, conductor_column) for a
    domain PAIR, evaluated from BOTH sides -- each side's own
    coating/altitude -- with the larger requirement governing
    (#200: the materialise path used to consult only one side,
    so an uncoated neighbour never dominated a coated domain).
    dom_a/dom_b are markings-style dicts with optional 'coating'
    and 'altitude_m'.  Ties go to side A, matching the check
    path's historic pick."""
    ra = pair_required_mm(delta_v, surface,
                          dom_a.get('coating', 'uncoated'),
                          dom_a.get('altitude_m', 0), termination)
    rb = pair_required_mm(delta_v, surface,
                          dom_b.get('coating', 'uncoated'),
                          dom_b.get('altitude_m', 0), termination)
    return ra if ra[0] >= rb[0] else rb


def pair_required_alt_symmetric_mm(delta_v, surface, dom_a, dom_b,
                                   termination=False):
    """The whole-voltage above-500 V reading (#128 (B2)) of
    pair_required_symmetric_mm -- the larger of the two sides'
    alt readings, for disclosure alongside the primary value."""
    ra = pair_required_alt_mm(delta_v, surface,
                              dom_a.get('coating', 'uncoated'),
                              dom_a.get('altitude_m', 0), termination)
    rb = pair_required_alt_mm(delta_v, surface,
                              dom_b.get('coating', 'uncoated'),
                              dom_b.get('altitude_m', 0), termination)
    return max(ra[0], rb[0])


# ------------------------------------------------------------ geometry
def worst_pair_req_mm(d, doms, terminations=True):
    """#200: the worst IPC-2221B spacing (mm) domain `d` must keep
    against the whole declared domain set -- every other declared
    domain AND the implicit rest-of-board domain at 0 V (coating
    'uncoated', altitude the max over the declared set) -- with
    each pair evaluated from BOTH sides (hvdomains'
    pair_required_symmetric_mm) so the governing side's coating /
    altitude wins.  terminations=True (the default) applies the
    A6/A7 termination columns alongside the conductor columns:
    the materialise paths stamp around PADS, and pads are
    terminations, not conductors (at 30 V uncoated the conductor
    column B2 reads 0.10 mm where terminations require 0.25 mm).
    Shared by _domain_setup, _eng_patch_pro_hv and (through the
    symmetric primitive) the tool_hv_domains check path, so all
    three HV paths agree on the domain set and the requirement."""
    implicit = {'peak_v': 0.0, 'voltage_v': 0.0,
                'coating': 'uncoated',
                'altitude_m': max([float(x.get('altitude_m') or 0)
                                   for x in doms] or [0])}
    req = 0.0
    for o in list(doms) + [implicit]:
        if o is d:
            continue
        dv = pair_delta_v(d, o)  # #323: AC peaks add
        if dv <= 0:
            continue
        req = max(req, pair_required_symmetric_mm(
            dv, True, d, o, terminations)[0])
    return req


def _pt_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 <= 0:
        t = 0.0
    else:
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    qx, qy = ax + t * dx, ay + t * dy
    return math.hypot(px - qx, py - qy), (qx, qy)


def _seg_seg(a, b):
    """(distance, point on a, point on b) between two segments
    given as (x1, y1, x2, y2)."""
    def orient(px, py, qx, qy, rx, ry):
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    d1 = orient(bx1, by1, bx2, by2, ax1, ay1)
    d2 = orient(bx1, by1, bx2, by2, ax2, ay2)
    d3 = orient(ax1, ay1, ax2, ay2, bx1, by1)
    d4 = orient(ax1, ay1, ax2, ay2, bx2, by2)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) \
            and d1 != 0 and d2 != 0 and d3 != 0 and d4 != 0:
        # #89: report the actual intersection, not the start points
        t = ((bx1 - ax1) * (by2 - by1) - (by1 - ay1) * (bx2 - bx1)) / float(
            (ax2 - ax1) * (by2 - by1) - (ay2 - ay1) * (bx2 - bx1))
        ix, iy = ax1 + t * (ax2 - ax1), ay1 + t * (ay2 - ay1)
        return 0.0, (ix, iy), (ix, iy)
    best = None
    for (px, py, seg, on_a) in ((ax1, ay1, b, True), (ax2, ay2, b, True),
                                (bx1, by1, a, False), (bx2, by2, a, False)):
        d, q = _pt_seg(px, py, seg[0], seg[1], seg[2], seg[3])
        cand = (d, (px, py), q) if on_a else (d, q, (px, py))
        if best is None or cand[0] < best[0]:
            best = cand
    return best


def _item_dist(p, q):
    """Distance between two copper items minus their extents.
    Items: ('seg', x1, y1, x2, y2, halfwidth) or
    ('disc', x, y, r).  Returns (gap_mm, point_p, point_q)."""
    if p[0] == 'disc' and q[0] == 'disc':
        d = math.hypot(p[1] - q[1], p[2] - q[2])
        return d - p[3] - q[3], (p[1], p[2]), (q[1], q[2])
    if p[0] == 'disc':
        d, pt = _pt_seg(p[1], p[2], q[1], q[2], q[3], q[4])
        return d - p[3] - q[5], (p[1], p[2]), pt
    if q[0] == 'disc':
        d, pt = _pt_seg(q[1], q[2], p[1], p[2], p[3], p[4])
        return d - q[3] - p[5], pt, (q[1], q[2])
    d, pa, pb = _seg_seg(p[1:5], q[1:5])
    return d - p[5] - q[5], pa, pb


def min_clearance(items_a, items_b):
    """(gap_mm, loc_a, loc_b) -- the minimum copper-to-copper gap
    between two item sets on one layer, with the limiting points."""
    best = None
    for p in items_a:
        for q in items_b:
            r = _item_dist(p, q)
            if best is None or r[0] < best[0]:
                best = r
    return best


def _point_in_poly(x, y, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xi:
                inside = not inside
    return inside


def _near_item(x, y, item, extra=0.0):
    if item[0] == 'disc':
        return math.hypot(x - item[1], y - item[2]) <= item[3] + extra
    d, _ = _pt_seg(x, y, item[1], item[2], item[3], item[4])
    return d <= item[5] + extra


def _box(items):
    """Bounding box of copper items, extents included."""
    x0 = y0 = float('inf')
    x1 = y1 = float('-inf')
    for it in items:
        xs, ys, r = (((it[1], it[3]), (it[2], it[4]), it[5]) if it[0] == 'seg'
                     else ((it[1],), (it[2],), it[3]))
        x0 = min(x0, min(xs) - r); x1 = max(x1, max(xs) + r)
        y0 = min(y0, min(ys) - r); y1 = max(y1, max(ys) + r)
    return (x0, y0, x1, y1)


def _box_gap(a, b):
    return math.hypot(max(0.0, a[0] - b[2], b[0] - a[2]),
                      max(0.0, a[1] - b[3], b[1] - a[3]))


def _straight(p, q, outline, cutouts):
    """Does the straight line p-q stay on the board surface?"""
    line = (p[0], p[1], q[0], q[1])
    mid = ((p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0)
    if outline and not _point_in_poly(mid[0], mid[1], outline):
        return False
    if any(_point_in_poly(mid[0], mid[1], c) for c in cutouts):
        return False
    return not any(_seg_seg(line, tuple(c[k]) + tuple(c[(k + 1) % len(c)]))[0] <= 1e-9
                   for c in ([outline] if outline else []) + list(cutouts)
                   for k in range(len(c)))


def creepage_bound(items_a, items_b, foreign, outline, cutouts, need, budget_s=10.0):
    """(mm, exact): the shortest chain of straight insulating gaps from
    A to B, stepping on foreign copper on the way (#326).

    Slots can only lengthen a surface path, so the real creepage is never
    less than `mm`; with exact=True no slot or board edge is in the way
    and it IS the creepage.  Search stops at `need`: a result of `need`
    means at least that much.  (None, False) = out of time.
    foreign: [(net, items, polygon or None)]."""
    t0 = time.monotonic()
    nodes = [(net, [(_box([it]), it) for it in its], _box(its), poly)
             for net, its, poly in [(None, items_a, None), (None, items_b, None)] + list(foreign) if its]
    best, done, pq = {0: 0.0}, set(), [(0.0, 0, True)]
    while pq:
        d, k, exact = heapq.heappop(pq)
        if k == 1:
            return d, exact
        if k in done:
            continue
        done.add(k)
        net, src, sbox, spoly = nodes[k]
        for j, (tnet, tgt, tbox, tpoly) in enumerate(nodes):
            left = need - d
            if j in done or _box_gap(sbox, tbox) >= left:
                continue
            if time.monotonic() - t0 >= budget_s:
                return None, False
            near = [it for bx, it in src if _box_gap(bx, tbox) < left]
            nbox = _box(near) if near else None
            hop = None
            for p in near:
                for bx, q in tgt:
                    if _box_gap(nbox, bx) >= left: continue
                    r = _item_dist(p, q)
                    if hop is None or r[0] < hop[0]: hop = r
            if hop is None:
                continue
            gap, pa, pb = max(0.0, hop[0]), hop[1], hop[2]
            ok = gap <= 1e-9 or _straight(pa, pb, outline, cutouts)
            if net is not None and net == tnet and any(
                    poly and _point_in_poly(at[0], at[1], poly) for poly, at in ((tpoly, pa), (spoly, pb))):
                gap, ok = 0.0, True  # it sits in its own net's pour
            nd = d + gap
            if nd < need and nd < best.get(j, need):
                best[j] = nd
                heapq.heappush(pq, (nd, j, exact and ok))
    return need, True


# An eight-way grid path is at most this much longer than the true one.
GRID_STRETCH = 1.0824


def creepage_path(items_a, items_b, blockers, outline, cutouts,
                  pitch=0.25, filled=(), budget_s=20.0, own_filled=()):
    """Shortest surface path (mm) between two copper sets on one
    layer, as (value_mm_or_None, pitch_used_mm) (#146 (B21): the
    pitch actually used is reported -- above the cell cap it is
    enlarged; the search also honours a wall-clock budget, set-up
    included (#326), and returns None when it is exhausted, which
    callers must report as 'not verified', never as a pass).
    Only needed where a slot or board edge is in the way: see
    creepage_bound for everything else.
    Grid Dijkstra: cells outside the board outline or inside a
    cutout are not surface.  Cells covered by FOREIGN copper
    (blockers / filled zones) cost nothing to cross (#87): an
    intervening conductor bridges the surface, so creepage is the sum
    of the insulating gaps on either side of it.  The path starts and
    ends with the exact distance from the copper to the nearest free
    cells (#326: those two ends used to be left out)."""
    t0 = time.monotonic()
    bx = _box(items_a + items_b)
    x0, y0, x1, y1 = bx[0] - 3.0, bx[1] - 3.0, bx[2] + 3.0, bx[3] + 3.0
    if outline:
        # the surface path may detour anywhere on the board (e.g.
        # around the far end of a slot) -- model the whole board
        x0 = min(x0, min(p[0] for p in outline))
        x1 = max(x1, max(p[0] for p in outline))
        y0 = min(y0, min(p[1] for p in outline))
        y1 = max(y1, max(p[1] for p in outline))
    nx = max(2, int((x1 - x0) / pitch) + 1)
    ny = max(2, int((y1 - y0) / pitch) + 1)
    if nx * ny > 400000:
        pitch = pitch * math.sqrt(nx * ny / 400000.0)
        nx = max(2, int((x1 - x0) / pitch) + 1)
        ny = max(2, int((y1 - y0) / pitch) + 1)

    blocked = [[False] * nx for _ in range(ny)]
    metal = [[False] * nx for _ in range(ny)]
    own = [[False] * nx for _ in range(ny)]
    starts, goals = {}, {}
    boxed = lambda its: [(_box([it]), it) for it in its]
    poly_boxed = lambda ps: [((min(q[0] for q in p), min(q[1] for q in p),
                               max(q[0] for q in p), max(q[1] for q in p)), p) for p in ps]
    sa, sb, sm = boxed(items_a), boxed(items_b), boxed(blockers)
    pf, po = poly_boxed(filled), poly_boxed(own_filled)
    dot = ('disc',)
    for j in range(ny):
        if time.monotonic() - t0 >= budget_s:  # >=: a coarse clock can read 0
            return None, pitch
        cy = y0 + j * pitch
        ra, rb = ([e for e in s if e[0][1] - pitch <= cy <= e[0][3] + pitch] for s in (sa, sb))
        rm, rf, ro = ([e for e in s if e[0][1] <= cy <= e[0][3]] for s in (sm, pf, po))
        for i in range(nx):
            cx = x0 + i * pitch
            if ((outline and not _point_in_poly(cx, cy, outline))
                    or any(_point_in_poly(cx, cy, c) for c in cutouts)):
                blocked[j][i] = True
                continue
            here = dot + (cx, cy, 0.0)
            for row, ends in ((ra, starts), (rb, goals)):
                near = [_item_dist(here, it)[0] for b, it in row
                        if b[0] - pitch <= cx <= b[2] + pitch]
                if near and min(near) <= 0.0: own[j][i] = True
                elif near and min(near) <= pitch: ends[(i, j)] = min(near)
            if any(b[0] <= cx <= b[2] and _point_in_poly(cx, cy, p) for b, p in ro):
                own[j][i] = True
            if own[j][i]:
                starts.pop((i, j), None); goals.pop((i, j), None)
            elif (any(b[0] <= cx <= b[2] and _point_in_poly(cx, cy, p) for b, p in rf)
                    or any(b[0] <= cx <= b[2] and _near_item(cx, cy, it) for b, it in rm)):
                metal[j][i] = True
    if not starts or not goals:
        return None, pitch
    dist = dict(starts)
    pq = [(d, s) for s, d in starts.items()]
    heapq.heapify(pq)
    diag = pitch * math.sqrt(2.0)
    pops, best = 0, None
    while pq:
        d, (i, j) = heapq.heappop(pq)
        if best is not None and d >= best:
            break
        pops += 1
        if pops % 1024 == 0 and time.monotonic() - t0 >= budget_s:
            return None, pitch  # budget exhausted: not verified
        if d > dist.get((i, j), 1e18):
            continue
        if (i, j) in goals:
            best = min(d + goals[(i, j)], best if best is not None else 1e18)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                if di == 0 and dj == 0:
                    continue
                ni, nj = i + di, j + dj
                if not (0 <= ni < nx and 0 <= nj < ny) \
                        or blocked[nj][ni] or own[nj][ni]:
                    continue
                if di and dj and (blocked[j][ni] or blocked[nj][i]):
                    continue   # #88: no diagonal corner cuts -- the
                    # step would squeeze through the point where two
                    # blocked cells touch, a sub-pitch surface gap
                # a step on or off copper crosses only part of a cell:
                # free, so a bridged path is never read too long
                nd = d + (0.0 if metal[nj][ni] or metal[j][i]
                          else (diag if di and dj else pitch))
                if nd < dist.get((ni, nj), 1e18):
                    dist[(ni, nj)] = nd
                    heapq.heappush(pq, (nd, (ni, nj)))
    return best, pitch


def creepage(items_a, items_b, foreign, outline, cutouts, need, own_filled=()):
    """Creepage between two copper sets, judged against `need` (mm):
    {'mm', 'at_least', 'status': 'ok'|'violation'|'not_verified',
    'pitch'}.  Exact where the way is straight; the grid only serves
    paths around a slot or board edge, and there the verdict uses the
    shortest the path could really be (#326 (G12, G13))."""
    clear = min_clearance(items_a, items_b)[0]
    low, exact = creepage_bound(items_a, items_b, foreign, outline, cutouts,
                                max(need, clear) + 1e-6, budget_s=5.0)
    if low is None:
        low, exact = creepage_bound(items_a, items_b, foreign, outline, cutouts, need)
        if low is None:
            return {'mm': None, 'at_least': None, 'status': 'not_verified', 'pitch': None}
        if low >= need - 1e-9:
            return {'mm': None, 'at_least': need, 'status': 'ok', 'pitch': None}
    if exact:
        return {'mm': low, 'at_least': low, 'pitch': None,
                'status': 'ok' if low >= need - 1e-9 else 'violation'}
    bl = [it for _n, its, poly in foreign if poly is None for it in its]
    cr, pitch = creepage_path(items_a, items_b, bl, outline, cutouts,
                              filled=[p for _n, _i, p in foreign if p], own_filled=own_filled)
    if cr is None:
        return {'mm': None, 'at_least': low, 'pitch': pitch,
                'status': 'ok' if low >= need - 1e-9 else 'not_verified'}
    low = max(low, cr / GRID_STRETCH - pitch)
    return {'mm': max(cr, low), 'at_least': low, 'pitch': pitch,
            'status': 'ok' if low >= need - 1e-9 else 'violation'}
