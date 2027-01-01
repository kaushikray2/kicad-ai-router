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
"""The selection gate: which of several placements is the best one, and
what is wrong with it.  Three judges: KiCad's own checks on the parts,
the placement audit with the measured constraints, and a routing probe.

A candidate's key is compared term by term, smaller is better:
  (placement faults, broken hard rules, connections the probe left open,
   constraints missed, wire length, vias)
Of candidates equal in the first three, one with much more wire than the
shortest is out before the missed constraints are counted: see best().
"""
import collections
import json
import math
import os
import re
import shutil

from .. import engine_run, intent as intent_file, kicad_text, kicad_tools, library_rules, pipeline, placement_audit
from . import child, cluster

FAULT_KINDS = frozenset(('courtyards_overlap', 'pth_inside_courtyard', 'npth_inside_courtyard', 'copper_edge_clearance', 'clearance', 'shorting_items', 'solder_mask_bridge', 'hole_clearance', 'hole_to_hole', 'items_not_allowed'))
_REF = re.compile(r'(?:Footprint| of) (\S+)')
MORE_WIRE = 1.1                # a wish kept is not worth more than a tenth more wire
MORE_FAULTS = 1.25


def drc(board, out, cli=None, timeout_s=900, refill=True, parity=False):
    """kicad-cli's report on a board; raises when there is none, so a
    check that did not run never reads as a clean one."""
    if os.path.exists(out): os.remove(out)
    p = child.run([kicad_tools.kicad_cli(cli), 'pcb', 'drc', '--format', 'json', '--severity-all'] + (['--refill-zones'] if refill else []) + (['--schematic-parity'] if parity else []) + ['-o', out, board], timeout_s)
    if not os.path.isfile(out): raise RuntimeError('KiCad could not check the placed board: %s' % (p.stderr or p.stdout or 'no report').strip()[-300:])
    with open(out, encoding='utf-8') as f: return json.load(f)


def owners(b):
    """{uuid of a footprint or of anything in it: its reference}.  KiCad
    writes the descriptions in the user's language; the ids stay."""
    return {u: f['ref'] for f in b.footprints if f['ref'] for u in re.findall(r'\((?:uuid|tstamp) "?([0-9a-fA-F-]{36})', b.text[f['span'][0]:f['span'][1]])}


def part_of(item, own=None):
    """The part an item of KiCad's report belongs to, or None."""
    return (own or {}).get(item.get('uuid')) or (_REF.findall(item.get('description') or '') or [None])[0]


def faults(report, movable=None, own=None):
    """Errors between two parts, or a part and the board edge, that involve
    a part the placer moved: [{kind, refs, x, y, text}].  `own`: owners()."""
    out = []
    for v in report.get('violations') or []:
        if v.get('type') not in FAULT_KINDS or v.get('severity') != 'error' or v.get('excluded'): continue
        items = v.get('items') or []; refs = [part_of(i, own) for i in items]; named = [r for r in refs if r]
        if len(items) > 1 and len(named) == len(items) and len(set(named)) == 1: continue      # inside one footprint: a library matter
        if not named or (movable is not None and not set(named) & set(movable)): continue
        at = (items[0].get('pos') or {}) if items else {}
        out.append({'kind': v['type'], 'refs': sorted(set(named)), 'x': at.get('x'), 'y': at.get('y'), 'text': v.get('description') or v['type']})
    return out


def on_board(seg, x, y):
    """Whether a point is inside the outline: it crosses the edge an odd
    number of times on its way out.  Four ways out, so that a small gap in
    a hand-drawn edge does not decide; a file may hold several boards."""
    x += 1.3e-5; y += 1.7e-5; n = [0, 0, 0, 0]           # off the corners
    for x1, y1, x2, y2 in seg:
        if (y1 > y) != (y2 > y): n[x1 + (y - y1) * (x2 - x1) / (y2 - y1) > x] += 1
        if (x1 > x) != (x2 > x): n[2 + (y1 + (x - x1) * (y2 - y1) / (x2 - x1) > y)] += 1
    return sum(k % 2 for k in n) >= 2


def off_board(b, movable=None):
    """Parts the placer moved with a pad that is not on the board: it sets
    those it finds no room for down beside it."""
    seg = outline(b); out = []
    if not seg: return out
    for f in sorted(b.footprints, key=lambda f: f['ref']):
        if not f['ref'] or movable is not None and f['ref'] not in movable: continue
        p = next((p for p in f['pads'] if p['type'] != 'np_thru_hole' and not on_board(seg, p['x'], p['y'])), None)    # its middle may lie over a cutout
        if p: out.append({'kind': 'off_board', 'refs': [f['ref']], 'x': p['x'], 'y': p['y'], 'text': 'not on the board'})
    return out


def _own_box(f):
    """The box over the pads in the footprint's own frame, as four corners
    on the board, with its size and the area of the pads in it."""
    a = math.radians(f['rot'] or 0); c, s = math.cos(a), math.sin(a); xs, ys, area = [], [], 0
    for p in f['pads']:
        x0, y0, x1, y1 = kicad_text.pad_box(p); area += (x1 - x0) * (y1 - y0); h = min(x1 - x0, y1 - y0) / 2
        x, y = (x0 + x1) / 2 - f['x'], (y0 + y1) / 2 - f['y']; u, v = x * c - y * s, x * s + y * c; xs += [u - h, u + h]; ys += [v - h, v + h]
    if not xs: return None
    q = [(min(xs), min(ys)), (max(xs), min(ys)), (max(xs), max(ys)), (min(xs), max(ys))]
    return [(f['x'] + u * c + v * s, f['y'] - u * s + v * c) for u, v in q], (max(xs) - min(xs)) * (max(ys) - min(ys)), area


def _depth(p, q):
    """How far two convex outlines are into each other; 0 or less: apart."""
    best = math.inf
    for r in (p, q):
        for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1]):
            n = math.hypot(x2 - x1, y2 - y1)
            if n < 1e-9: continue
            nx, ny = (y2 - y1) / n, (x1 - x2) / n; a = [x * nx + y * ny for x, y in p]; b = [x * nx + y * ny for x, y in q]
            best = min(best, min(max(a), max(b)) - max(min(a), min(b)))
    return best


def bodies(b, movable=None):
    """Parts on one side that lie on each other where KiCad says nothing
    because a footprint has no courtyard: a module on two rows of pins has
    a body between them.  Neighbours may reach a little into each other's box
    (key switches do).  What spans a quarter of the board, or is fixed and
    mostly empty (a shield, a frame), may have parts inside."""
    seg = outline(b); area = (max(max(s[0], s[2]) for s in seg) - min(min(s[0], s[2]) for s in seg)) * (max(max(s[1], s[3]) for s in seg) - min(min(s[1], s[3]) for s in seg)) if seg else math.inf; box = []; out = []
    for f in sorted(b.footprints, key=lambda f: f['ref'] or ''):
        o = _own_box(f) if f['ref'] and not f['ref'].startswith('REF**') and len(f['pads']) > 1 else None
        if not o or o[1] >= area / 4: continue
        can = movable is None or f['ref'] in movable
        if can or o[2] >= .2 * o[1]: box.append((f, o[0], can))
    for i, (f, p, m) in enumerate(box):
        for g, q, k in box[:i]:
            if (m or k) and f['side'] == g['side'] and not (f['courtyard'] and g['courtyard']) and _depth(p, q) > .25 * min(math.dist(p[0], p[1]), math.dist(p[1], p[2]), math.dist(q[0], q[1]), math.dist(q[1], q[2])): out.append({'kind': 'bodies_overlap', 'refs': sorted((f['ref'], g['ref'])), 'x': f['x'], 'y': f['y'], 'text': 'one part lies on the other'})
    return out


def _gap(a, b):
    return math.hypot(max(b[0] - a[2], a[0] - b[2], 0), max(b[1] - a[3], a[1] - b[3], 0))


def outline(b):
    """The board edge as short lines: [(x1, y1, x2, y2)]."""
    out = []
    for kind in _EDGE:
        for a, _z in b.spans('gr_' + kind):
            t = kicad_text.parse(b.text, a)[0]
            if kicad_text._val(t, 'layer') == 'Edge.Cuts': q = _edge(kind, t); out += [(*u, *v) for u, v in zip(q, q[1:])]
    for f in b.footprints:                        # an outline may come as a footprint
        if 'Edge.Cuts' not in b.text[f['span'][0]:f['span'][1]]: continue
        a = math.radians(f['rot'] or 0); c, s = math.cos(a), math.sin(a)
        for t in kicad_text.parse(b.text, f['span'][0])[0]:
            if not (isinstance(t, list) and t and str(t[0]).startswith('fp_') and t[0][3:] in _EDGE) or kicad_text._val(t, 'layer') != 'Edge.Cuts': continue
            q = [(f['x'] + x * c + y * s, f['y'] - x * s + y * c) for x, y in _edge(t[0][3:], t)]; out += [(*u, *v) for u, v in zip(q, q[1:])]
    return out


_EDGE = ('line', 'rect', 'arc', 'circle', 'poly', 'curve')


def _edge(kind, t):
    """The points of one drawing."""
    p = lambda k: tuple(kicad_text._pt(t, k)[:2]); xy = lambda: [(float(n[1]), float(n[2])) for n in (kicad_text.get(t, 'pts') or [])[1:] if isinstance(n, list) and n[0] == 'xy']
    if kind == 'line': return [p('start'), p('end')]
    if kind == 'rect': (x0, y0), (x1, y1) = p('start'), p('end'); return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    if kind == 'arc': return kicad_text.arc_points(p('start'), p('mid'), p('end')) if kicad_text.get(t, 'mid') else []
    if kind == 'circle': c, e = p('center'), p('end'); r = math.dist(c, e); return [(c[0] + r * math.cos(i * math.pi / 18), c[1] + r * math.sin(i * math.pi / 18)) for i in range(37)]
    q = xy()
    if kind == 'poly': return q + q[:1]
    if len(q) != 4: return q
    b = lambda u: ((1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u ** 3)
    return [tuple(sum(w * z[i] for w, z in zip(b(k / 16), q)) for i in (0, 1)) for k in range(17)]


def pad_boxes(b):
    """{ref: box over its pads}."""
    out = {}
    for f in b.footprints:
        bx = [kicad_text.pad_box(p) for p in f['pads']]
        if bx: out[f['ref']] = (min(x[0] for x in bx), min(x[1] for x in bx), max(x[2] for x in bx), max(x[3] for x in bx))
    return out


def findings(board, spec, movable=None):
    """The constraints a placement misses: [{kind, refs, mm, limit, hard,
    x, y, why}].  Only what the placer could have changed is listed."""
    b = kicad_text.Board(board) if isinstance(board, str) else board; by = b.by_ref(); box = pad_boxes(b); out = []
    can = lambda *refs: movable is None or any(r in movable for r in refs)
    for t, mm in cluster.measure(b, spec):
        if t.get('max_mm') and mm > t['max_mm'] and can(t['part'], t['to']):
            f = by[t['part']]; out.append({'kind': 'tie', 'refs': [t['part'], t['to']], 'mm': round(mm, 2), 'limit': t['max_mm'], 'hard': False, 'x': f['x'], 'y': f['y'], 'why': t['why']})
    for s in spec['separations']:
        for r in s['a']:
            for q in s['b']:
                if r == q or r not in box or q not in box or not can(r, q): continue
                d = _gap(box[r], box[q])
                if d < s['mm'] - 1e-3: out.append({'kind': 'separation', 'refs': [r, q], 'mm': round(d, 2), 'limit': s['mm'], 'hard': not s.get('soft'), 'x': by[r]['x'], 'y': by[r]['y'], 'why': s.get('why') or ''})
    for m in spec['rooms']:
        for r in m['refs']:
            if r not in box or not can(r): continue
            q, w = box[r], m['rect']
            if q[0] < w[0] - 1e-3 or q[1] < w[1] - 1e-3 or q[2] > w[2] + 1e-3 or q[3] > w[3] + 1e-3: out.append({'kind': 'room', 'refs': [r], 'mm': None, 'limit': None, 'hard': True, 'x': by[r]['x'], 'y': by[r]['y'], 'why': m.get('name') or 'outside its area'})
    return out


def shut_in(b, movable=None):
    """Pins in an area where no track may run, as around an antenna: they
    can never be connected.  A net with a copper area reaches its pins there
    without a track, where copper areas are allowed."""
    areas, poured = [], set(); K = kicad_text; n = collections.Counter(p['net'] for f in b.footprints for p in f['pads']); out = []; user = dict(b.copper)
    for a, _z in b.spans('zone'):
        t = K.parse(b.text, a)[0]; k = K.get(t, 'keepout')
        if not k: poured.add(K._val(t, 'net_name') or b._net(t)); continue
        k = {q[0]: q[1] for q in k[1:] if isinstance(q, list) and len(q) > 1}
        if k.get('tracks') != 'not_allowed': continue
        lay = (K.get(t, 'layers') or K.get(t, 'layer') or [])[1:]; pts = [(float(q[1]), float(q[2])) for q in (K.get(K.get(t, 'polygon') or [], 'pts') or [])[1:] if isinstance(q, list) and q[0] == 'xy']
        if len(pts) > 2: areas.append((pts, {c for c in user if {c, user[c], '*.Cu'} & set(lay) or 'F&B.Cu' in lay and c in ('F.Cu', 'B.Cu')}, k.get('copperpour') != 'not_allowed'))
    for f in b.footprints if areas else ():
        if movable is not None and f['ref'] not in movable: continue
        for p in f['pads']:
            if not p['net'] or n[p['net']] < 2: continue
            on = set(user) if '*.Cu' in p['layers'] else {c for c in user if {c, user[c]} & set(p['layers']) or 'F&B.Cu' in p['layers'] and c in ('F.Cu', 'B.Cu')}
            if on and any(on <= l and not (pour and p['net'] in poured) and K._in_poly(p['x'], p['y'], q, 0) for q, l, pour in areas):
                out.append({'kind': 'no_tracks', 'refs': [f['ref']], 'mm': None, 'limit': None, 'hard': True, 'x': p['x'], 'y': p['y'], 'why': 'pin %s' % p['num']}); break
    return out


def walled(b, report, movable=None):
    """Pins the parts round them shut in: the router's own proof over the bare
    placement (its report's why_open), so such a connection cannot be made
    before something moves.  A pin that only its own part shuts in is no
    fault of the placement."""
    by = b.by_ref(); out = []; done = set()
    for e in ((report or {}).get('why_open') or {}).get('proved') or []:
        ref, _d, num = str(e.get('pin') or '').rpartition('.'); near = [str(w).rpartition('.')[0] for w in e.get('walls') or []]
        near = [r for r in dict.fromkeys(near) if r in by and r != ref]
        if ref not in by or (ref, num) in done or not near or movable is not None and not movable & {ref, *near}: continue
        done.add((ref, num)); p = next((p for p in by[ref]['pads'] if p['num'] == num), by[ref]); out.append({'kind': 'walled', 'refs': [ref] + near, 'mm': None, 'limit': None, 'hard': True, 'x': p['x'], 'y': p['y'], 'why': 'pin %s' % num})
    return out


def library(board_path, b):
    """The rules of the footprints a board uses: ({fpid: library rules or
    None}, {ref: AIRule fields}).  The board's own fields win, as in the audit."""
    lib = library_rules.rules_for(library_rules.load_library_rules(board_path), [f['lib'] for f in b.footprints])
    return lib, {f['ref']: f['rules'] or dict((lib.get(f['lib']) or {}).get('properties') or {}) for f in b.footprints}


def audit_facts(board, work):
    """What the placement audit needs to know, read by KiCad itself."""
    out = os.path.join(work, 'audit.json')
    if os.path.exists(out): os.remove(out)
    p = child.run([kicad_tools.python_exe(), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'worker.py'), 'auditgeom', '--board', board, '--result', out], 600, env=kicad_tools.child_env())
    if not os.path.isfile(out): raise RuntimeError('the placement audit did not run: %s' % (p.stderr or p.stdout or 'no report').strip()[-300:])
    with open(out, encoding='utf-8') as f: return json.load(f)


def rule_findings(b, facts, lib, movable=None):
    """The placement audit's (#42) complaints the placer could have avoided,
    in the form of findings()."""
    by = b.by_ref(); user = dict(b.copper); out = []; can = lambda *refs: movable is None or any(r in movable for r in refs)
    def add(kind, refs, mm, limit): f = by[refs[0]]; out.append({'kind': kind, 'refs': refs, 'mm': mm, 'limit': limit, 'hard': True, 'x': f['x'], 'y': f['y'], 'why': 'library rule'})
    def reaches(r, layers): f = by[r]; return any(p['drill'] for p in f['pads']) or user.get('B.Cu' if f['side'] == 'bottom' else 'F.Cu') in layers
    for ref, item in sorted(placement_audit.audit(facts, lib)['footprints'].items()):
        for c in item['checks']:
            if c['kind'] == 'keepout_intrusion':
                q = c['intruder']
                if q in by and by[q]['pads'] and can(ref, q) and reaches(q, c['layers'] or []) and not any(o['kind'] == 'keepout' and o['refs'] == [q, ref] for o in out): add('keepout', [q, ref], None, None)
            elif c['kind'] == 'decoupling' and not c['ok'] and c['nearest_cap'] and can(ref, c['nearest_cap']): add('decap', [c['nearest_cap'], ref], c['distance_mm'], c['budget_mm'])
            elif c['kind'] == 'edge_clearance' and not c['ok'] and can(ref): add('edge', [ref], c['distance_mm'], c['budget_mm'])
    return out


def closed_layers(b, cfg):
    """(the layers AUTO keeps free of tracks in its first run on this board,
    its --layer-cost), as orchestrator.run_auto and Pipeline._effective_policy
    settle them."""
    cfg = cfg or {}; names = {k.strip().lower(): c for c, u in b.copper for k in (u, c)}; raw = [x.strip() for x in str(cfg.get('no_tracks_on', 'In1.Cu')).split(',') if x.strip()]
    price, _bad = pipeline.parse_layer_cost(cfg.get('layer_cost', ''))
    if not price and cfg.get('layer_law_policy', 'auto') == 'auto' and {names.get(x.lower(), x) for x in raw or ['In1.Cu']} == {'In1.Cu'} and len(b.copper) >= 4 and _poured(b, 'In2.Cu', names): raw = ['In1.Cu', 'In2.Cu']
    cost = pipeline.resolve_cost_names(price or [], names)[0]; paid = {n for n, _f in cost}
    return [n for n in pipeline.resolve_ban_names(raw, names)[0] if n not in paid], pipeline.format_layer_cost(cost)


def _poured(b, layer, names):
    """Whether a net has a copper area on this layer."""
    for a, _z in b.spans('zone'):
        t = kicad_text.parse(b.text, a)[0]
        if kicad_text.get(t, 'keepout') or not (kicad_text._val(t, 'net_name') or b._net(t)): continue
        on = (kicad_text.get(t, 'layers') or kicad_text.get(t, 'layer') or [])[1:]
        if '*.Cu' in on or any(names.get(str(x).lower()) == layer for x in on): return True
    return False


def _intent_copy(board, cfg, intent, closed):
    """AUTO's own working copy of a placed board, with what the design intent
    adds before anything is routed: areas, net classes, rules.  A Pipeline."""
    d = os.path.join(os.path.dirname(board), 'probe-in'); shutil.rmtree(d, ignore_errors=True); os.makedirs(d); b = os.path.join(d, 'board.kicad_pcb'); shutil.copyfile(board, b)
    for e in ('.kicad_pro', '.kicad_dru'):
        s = os.path.splitext(board)[0] + e
        if os.path.isfile(s): shutil.copyfile(s, os.path.splitext(b)[0] + e)
    intent_file.save(os.path.splitext(b)[0] + intent_file.SUFFIX, intent)
    return pipeline.Pipeline(dict(cfg, mode='auto', strip_existing=True, route_open_only=False, no_tracks_on=','.join(closed)), b, lambda m: None)


def probe(board, out, cfg, time_s=600, threads=8, intent=None):
    """Routes a copy of the placed board as AUTO's main leg does in its first
    run, with the same layers closed and the design intent in force; judge()
    counts what stays open."""
    exe = (cfg or {}).get('tracemaker_path')
    if not exe or not os.path.isfile(exe): raise RuntimeError('no router engine to test the placement with')
    rep = out + '.json'
    for f in (out, rep):
        if os.path.exists(f): os.remove(f)
    with open(board, encoding='utf-8') as f: closed, cost = closed_layers(kicad_text.Board(f.read()), cfg)
    src, view, pipe = board, None, _intent_copy(board, cfg, intent, closed) if intent and cfg.get('engineered_nets', True) else None
    if pipe: src, view = pipe._engine_view(pipe.base, out)
    more = (['--no-tracks-on', ','.join(closed)] if closed else []) + (['--layer-cost', cost] if cost else [])
    p = child.run([exe, 'route', src, '-o', out, '--relax', '--json', rep] + engine_run.VARIANT_FLAGS + more + engine_run.route_flags(dict(cfg, engine_memory=False), cfg.get('work', 40000000), time_s, relax=True) + ['--threads', str(threads)], time_s * 2 + 600)
    if not os.path.isfile(out): raise RuntimeError('the test route stopped with code %s: %s' % (p.returncode, (p.stderr or p.stdout or '').strip()[-300:]))
    if pipe: pipe._engine_restore(view, out, [rep], [])
    for e in ('.kicad_pro', '.kicad_dru'):                # the rules it was routed by
        s = os.path.splitext(pipe.base if pipe else board)[0] + e
        if os.path.isfile(s): shutil.copyfile(s, os.path.splitext(out)[0] + e)
    try:
        with open(rep, encoding='utf-8', errors='replace') as f: t = json.load(f)
        limited = bool(t.get('time_limited') or t.get('stopped_by') == 'time')
    except (OSError, ValueError, AttributeError): limited = False
    with open(out, encoding='utf-8') as f: b = kicad_text.Board(f.read())
    return {**({'timed': ['test_route_time']} if limited else {}), 'vias': len(b.vias), 'length_mm': round(sum(math.hypot(x2 - x1, y2 - y1) for segs in b.tracks().values() for _l, x1, y1, x2, y2, _w in segs), 1)}


def judge(board, spec, work, cfg, movable=None, route=True, time_s=600, threads=8, lib=None, intent=None):
    """All judges on one placed board: {key, faults, findings, open, ...}.
    `lib`: the library rules of its footprints, from library(); `intent`: the
    design intent the test route has to keep."""
    cli = (cfg or {}).get('kicad_cli'); r = {'board': board}
    with open(board, encoding='utf-8') as f: text = f.read()
    b = kicad_text.Board(text); j = drc(board, os.path.join(work, 'placed.drc.json'), cli); r['faults'] = off_board(b, movable) + bodies(b, movable) + faults(j, movable, owners(b)); r['own_copper'] = sum(v.get('type') in pipeline.COPPER_CLASSES and not v.get('excluded') for v in j.get('violations') or []); r['findings'] = findings(b, spec, movable) + shut_in(b, movable)
    if any(f['rules'] or f['keepouts'] for f in b.footprints) or any(v and (v.get('properties') or v.get('zones')) for v in (lib or {}).values()): r['findings'] += rule_findings(b, audit_facts(board, work), lib or {}, movable)
    r['open'], r['vias'], r['length_mm'] = None, None, None
    if route:
        o = os.path.join(work, 'probe.kicad_pcb'); r.update(probe(board, o, cfg, time_s, threads, intent))
        j = drc(o, os.path.join(work, 'probe.drc.json'), cli); r['open'] = len(j.get('unconnected_items') or [])
        if r['open'] and os.path.isfile(o + '.json'):
            with open(o + '.json', encoding='utf-8', errors='replace') as f: r['findings'] += walled(b, json.load(f), movable)
    r['key'] = key(r); return r


def key(r):
    hard = sum(f['hard'] for f in r['findings']); big = float('inf')
    return (len(r['faults']), hard, big if r['open'] is None else r['open'], len(r['findings']) - hard, big if r['length_mm'] is None else r['length_mm'], big if r['vias'] is None else r['vias'])


def order(results):
    """The indices of the candidates, best first; the first of equals first.
    Where every candidate has faults, the parts do not fit and somebody has
    to look at them anyway: up to a quarter more of them does not outweigh
    a connection."""
    if not results: return []
    lo = min(r['key'][0] for r in results); near = lambda r: 0 if r['key'][0] <= lo * MORE_FAULTS else r['key'][0]
    top = {i: (near(r),) + r['key'][1:3] + r['key'][:1] for i, r in enumerate(results)}; wire = {}
    for i, r in enumerate(results): wire[top[i]] = min(wire.get(top[i], r['key'][4]), r['key'][4])
    return sorted(top, key=lambda i: (top[i], results[i]['key'][4] > wire[top[i]] * MORE_WIRE, results[i]['key'], i))


def routed(ways):
    """The fully routed tries, best first: in the order of order(), with
    what the whole router left open.  A pin that is shut in is one of those
    connections and does not count twice; copper faults come last, as in
    AUTO's own choice between runs."""
    lo = min((len(r['faults']) for r in ways), default=0); n = lambda r: len(r['faults'])
    return sorted(ways, key=lambda r: (0 if n(r) <= lo * MORE_FAULTS else n(r), sum(f['hard'] and f['kind'] != 'walled' for f in r['findings']), r['full_open'], n(r), float('inf') if r.get('full_copper') is None else r['full_copper']))


def best(results):
    """The index of the best candidate; the first of equals."""
    return (order(results) or [None])[0]


def by_kind(items):
    return dict(collections.Counter(i['kind'] for i in items))
