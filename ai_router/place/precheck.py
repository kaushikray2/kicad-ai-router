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
"""The parts check: is every part fit to be placed?  It runs before the
placer.  A part that lacks something is repaired where that is safe; one
that cannot be repaired is not placed until its symbol or footprint is.

  check(path, text, ...)   what is wrong: rows, see `row`
  repair(text, rows)       the board with the parts that can be repaired
  settle(rows, fix, out)   the rows that still stand in the way

Levels: 'part' stops the part, 'board' stops the whole placement, 'note'
stops nothing.  A 'part' row with `fix` can be repaired here."""
import collections
import json
import math
import os
import re
import subprocess
import tempfile

from .. import kicad_text, kicad_tools, naming
from . import child, cluster, gate

MARGIN = 0.25          # mm of courtyard round body and pads (IPC-7351, KiCad's own libraries)
KICAD = {              # KiCad's checks that make a part unfit: (what is wrong, what to do in KiCad)
    'malformed_courtyard': ('the courtyard is not a closed shape', ''),
    'padstack_invalid': ('a pad is not drawn properly', 'correct the pad in the footprint editor'),
    'through_hole_pad_without_hole': ('a through-hole pad has no hole', 'give the pad a hole, or make it an SMD pad, in the footprint editor'),
    'shorting_items': ('two of its own pads with different nets touch', 'correct the footprint, or its symbol\'s pin numbers'),
    'net_conflict': ('its pads and the pins of its symbol do not agree', 'correct the symbol or the footprint, then use Update PCB from Schematic'),
    'duplicate_footprints': ('its name is used by another part too', 'annotate the schematic again, then use Update PCB from Schematic')}


class NotReady(RuntimeError):
    """Parts are not fit to be placed; `rows` says which and why."""
    def __init__(self, rows): self.rows = rows; super().__init__('not placed, the parts are not ready: ' + '; '.join(r['text'] for r in rows[:6]) + (' and %d more' % (len(rows) - 6) if len(rows) > 6 else ''))


def name(f):
    """What a part is called here.  Parts without a name are told apart by the
    end of their id, which stays the same when they move."""
    return f['ref'] or '(no name, id %s)' % f['uuid'][-8:] if f['ref'] or f['uuid'] else '(no name, at %g %g)' % (f['x'], f['y'])


def some(refs, n=4): return ', '.join(refs[:n]) + (' and %d more' % (len(refs) - n) if len(refs) > n else '')


def row(level, kind, refs, text, how='', fix=False, at=None):
    refs = sorted(set(refs), key=lambda r: (re.sub(r'\d+', '', r), int((re.findall(r'\d+', r) or [0])[-1]))); lead = some(refs) + ': ' if refs else ''
    return {'level': level, 'kind': kind, 'refs': refs, 'text': lead + text + ('. To do: ' + how if how else ''), 'fix': fix, 'x': at and at[0], 'y': at and at[1]}


# ------------------------------------------------------------ one footprint
def _points(n):
    q = [kicad_text._pt(n, k)[:2] for k in ('start', 'mid', 'end') if kicad_text.get(n, k)]
    if n[0] == 'fp_circle': c, e = kicad_text._pt(n, 'center')[:2], kicad_text._pt(n, 'end')[:2]; r = math.dist(c, e); q = [[c[0] - r, c[1] - r], [c[0] + r, c[1] + r]]
    if n[0] == 'fp_arc' and not kicad_text.get(n, 'mid'): return []          # the old form: start is the centre
    return q + [[float(v[1]), float(v[2])] for v in (kicad_text.get(n, 'pts') or [])[1:] if isinstance(v, list) and v and v[0] == 'xy']


def _box(q): return (min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)) if q else None


def _area(b): return (b[2] - b[0]) * (b[3] - b[1]) if b else 0.0


def shape(b, f):
    """What a footprint consists of, in its own frame: {'pads': [boxes],
    'body': box of what is drawn on the fabrication and silkscreen layers
    of its side, 'courtyard': box}."""
    a = math.radians(f['rot'] or 0); c, s = math.cos(a), math.sin(a); side = 'B.' if f['side'] == 'bottom' else 'F.'; drawn = []; yard = []
    for n in kicad_text.parse(b.text, f['span'][0])[0]:
        if not (isinstance(n, list) and n and str(n[0]).startswith('fp_')) or n[0] in ('fp_text', 'fp_text_box'): continue
        lay = kicad_text._val(n, 'layer') or ''
        if lay in (side + 'Fab', side + 'SilkS', side + 'Silkscreen'): drawn += _points(n)
        elif lay.endswith('.CrtYd') or lay.endswith('.Courtyard'): yard += _points(n)
    pads = [_box([((x - f['x']) * c - (y - f['y']) * s, (x - f['x']) * s + (y - f['y']) * c) for o in kicad_text.pad_outlines(p) for x, y in o]) for p in f['pads']]
    return {'pads': [p for p in pads if p], 'body': _box(drawn), 'courtyard': _box(yard)}


def outline_of(boxes):
    """The outline round boxes that touch or overlap, as corners; None when
    they do not hang together."""
    X = sorted({v for b in boxes for v in (b[0], b[2])}); Y = sorted({v for b in boxes for v in (b[1], b[3])})
    on = {(i, j) for i in range(len(X) - 1) for j in range(len(Y) - 1) if any(b[0] <= X[i] and X[i + 1] <= b[2] and b[1] <= Y[j] and Y[j + 1] <= b[3] for b in boxes)}
    # holes are filled: what is not reached from outside belongs to the part
    todo = [(-1, -1)]; out = {(-1, -1)}
    while todo:
        i, j = todo.pop()
        for q in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if -1 <= q[0] < len(X) and -1 <= q[1] < len(Y) and q not in out and q not in on: out.add(q); todo.append(q)
    on = {(i, j) for i in range(len(X) - 1) for j in range(len(Y) - 1)} - out; step = collections.defaultdict(list)
    for i, j in on:                                       # the edges of the cells with nothing beyond, clockwise
        if (i, j - 1) not in on: step[(i, j)].append((i + 1, j))
        if (i + 1, j) not in on: step[(i + 1, j)].append((i + 1, j + 1))
        if (i, j + 1) not in on: step[(i + 1, j + 1)].append((i, j + 1))
        if (i - 1, j) not in on: step[(i, j + 1)].append((i, j))
    if not on or any(len(v) > 1 for v in step.values()): return None                 # two pieces that meet in a corner
    a = p = min(step); q = []
    while True:
        q.append(p); p = step.pop(p)[0]
        if p == a: break
    if step: return None                                                              # more than one piece
    q = [v for u, v, w in zip(q[-1:] + q[:-1], q, q[1:] + q[:1]) if not (u[0] == v[0] == w[0] or u[1] == v[1] == w[1])]
    return [(X[i], Y[j]) for i, j in q]


def centre(b, f):
    """Where the middle of the body probably is, in the part's own frame:
    the footprint's origin, unless that lies on a pad with a net (pin 1, as
    is usual for through-hole parts) or outside the pads."""
    pads = shape(b, f)['pads']; q = _box([p for z in pads for p in (z[:2], z[2:])]); on = lambda z: z[0] <= 0 <= z[2] and z[1] <= 0 <= z[3]
    if not q or on(q) and not any(on(z) for z, p in zip(pads, f['pads']) if p['net']): return 0.0, 0.0
    return round((q[0] + q[2]) / 2, 3), round((q[1] + q[3]) / 2, 3)


def courtyard(b, f, size=None):
    """The courtyard a part should have, in its own frame: round the body
    and each pad.  None when nobody can tell how big the part is.  `size`:
    what the user read in its datasheet, (width, height) of the body or
    (width, height, x, y) with its middle."""
    s = shape(b, f); body, old = s['body'], s['courtyard']; pads = _box([p for q in s['pads'] for p in (q[:2], q[2:])])
    if not pads: return None
    if size: w, h, x, y = tuple(size) + (() if len(size) == 4 else centre(b, f)); body = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
    elif _area(body) < 0.3 * _area(pads):                 # only a mark is drawn, or nothing
        if not old and len(s['pads']) > 1 and any(p['drill'] for p in f['pads']): return None      # a switch, a plug, a module: the pads say little about its size
        body = pads
    grow = lambda q: tuple(round(v + d, 3) for v, d in zip(q, (-MARGIN, -MARGIN, MARGIN, MARGIN)))
    boxes = [grow(q) for q in [body] + s['pads']] + ([old] if old else [])
    return outline_of(boxes) or [(x, y) for x0, y0, x1, y1 in (_box([p for q in boxes for p in (q[:2], q[2:])]),) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


# ------------------------------------------------------------ datasheets
_MPN = re.compile(r'(manuf\w*|mfr|mfg)?[ _.-]*(mpn|part[ _.-]*(number|no|num)|pn|p/n)', re.I); _SHOP = re.compile(r'(lcsc|jlc|digi-?key|mouser|farnell|supplier|distributor)', re.I)
_PLAIN = frozenset(('res', 'cap', 'bead', 'ind', 'test'))      # what a size code describes well enough


def _fields(node):
    """(datasheet link, part number) of a footprint or a symbol."""
    link = mpn = shop = ''
    for n in node:
        if not (isinstance(n, list) and len(n) > 2 and n[0] == 'property' and isinstance(n[1], str) and isinstance(n[2], str)): continue
        k, v = n[1].strip(), n[2].strip(' ~')
        if not v: continue
        if re.match(r'(https?|ftp|file)://', v) and (k.lower() == 'datasheet' or not link and 'datasheet' in (k + v).lower()): link = v
        elif k.lower() == 'datasheet' and not link: link = v                       # a file beside the project
        elif _SHOP.match(k) and re.search(r'\d', v) and not v.lower().startswith('http') and 'price' not in k.lower(): shop = shop or '%s %s' % (k, v)
        elif _MPN.fullmatch(k): mpn = mpn or v
    return link, mpn or shop


def datasheets(path, b):
    """{part: (link, part number)}, from the board and, where that says
    nothing, from the symbols in the schematic beside it."""
    out = {name(f): _fields(kicad_text.parse(b.text, f['span'][0])[0]) for f in b.footprints if f['pads']}; todo = [naming.project_sidecar_path(path, '.kicad_sch')]; seen = set()
    while todo:
        p = os.path.normpath(todo.pop())
        if p in seen or not os.path.isfile(p): continue
        seen.add(p)
        try:
            with open(p, encoding='utf-8') as f: t = f.read()
            for kind, a, _z in kicad_text.children(t):
                if kind not in ('symbol', 'sheet'): continue
                n = kicad_text.parse(t, a)[0]
                if kind == 'sheet': todo += [os.path.join(os.path.dirname(p), q[2]) for q in n if isinstance(q, list) and len(q) > 2 and q[0] == 'property' and q[1] in ('Sheetfile', 'Sheet file')]; continue
                got = _fields(n); refs = {q[2] for q in n if isinstance(q, list) and len(q) > 2 and q[0] == 'property' and q[1] == 'Reference'} | set(re.findall(r'\(reference "([^"]+)"', t[a:_z]))
                for r in refs & set(out): out[r] = tuple(x or y for x, y in zip(out[r], got))
        except (OSError, ValueError, IndexError): continue
    return out


def _source(d):
    """Where the size of a part can be looked up, as the end of a hint."""
    return ' from its datasheet: %s' % d[0] if d[0] else ' from the datasheet of %s' % d[1] if d[1] else '. It has no datasheet link and no part number either: give its symbol one'


def _land_patterns(path, engine, refs):
    """The engine's comparison with the user's own library of datasheet
    land patterns: [(part, what differs)]."""
    with tempfile.TemporaryDirectory() as t:
        out = os.path.join(t, 'fp.json'); p = child.run([engine, 'footprint-check', path, '--refs', refs, '--json', out], 180)
        if not os.path.isfile(out): raise RuntimeError((p.stderr or p.stdout or 'no report').strip()[-200:])
        with open(out, encoding='utf-8') as f: j = json.load(f)
    return [(f.get('ref'), next((i.get('message') for i in f.get('issues') or [] if i.get('message')), 'its pads differ')) for f in j.get('footprints') or [] if f.get('status') == 'mismatch']


# ------------------------------------------------------------ the check
def _kicad(path, cli):
    """KiCad's own report on the board as it is, with the schematic beside
    it if there is one: ([violations], had a schematic)."""
    sch = naming.project_sidecar_path(path, '.kicad_sch'); has = os.path.isfile(sch)
    with tempfile.TemporaryDirectory() as t:
        r = gate.drc(path, os.path.join(t, 'parts.json'), cli, refill=False, **({'parity': True} if has else {}))
    return (r.get('violations') or []) + (r.get('schematic_parity') or []), has


def _erc(path, cli):
    with tempfile.TemporaryDirectory() as t:
        out = os.path.join(t, 'erc.json')
        child.run([kicad_tools.kicad_cli(cli), 'sch', 'erc', '--format', 'json', '--severity-error', '-o', out, naming.project_sidecar_path(path, '.kicad_sch')], 300)
        with open(out, encoding='utf-8') as f: return [v for s in json.load(f).get('sheets') or [] for v in s.get('violations') or []]


def _held(b, f):
    """Why the placer leaves this part where it is, or None."""
    text = b.text[f['span'][0]:f['span'][1]]; ref = (f['ref'] or '').upper()
    if f['keepouts']: return 'an area of its own that must stay free (often an antenna)'
    if '"Edge.Cuts"' in text: return 'a piece of the board outline in it'
    if 'MOUNTINGHOLE' in f['lib'].upper() or re.match(r'MH|H\d', ref) and not any(p['net'] for p in f['pads']): return 'the use of a mounting hole'
    if 'board_only' in f['attr'] or ref.startswith('REF**'): return 'no symbol'
    return 'only one pad' if len(f['pads']) == 1 else None


def check(path, text=None, cli=None, keep=(), schematic=True, engine=None, references=None):
    """Everything that is wrong with the parts of a board.  Parts that stay
    where they are (locked, or in `keep`) are not placed and not judged.
    `references`: the user's library of datasheet land patterns, which
    `engine` compares the footprints with."""
    if text is None:
        with open(path, encoding='utf-8', newline='') as f: text = f.read()
    b = kicad_text.Board(text); keep = set(keep); P = cluster.Parts(b); out = []; F = [f for f in b.footprints if f['pads'] and not f['locked'] and f['ref'] not in keep]; go = {name(f) for f in F}
    seg = gate.outline(b)
    if not seg: out.append(row('board', 'no_outline', [], 'the board has no outline', 'draw it on layer Edge.Cuts'))
    if not F: out.append(row('board', 'nothing', [], 'there is no part to place: all are locked or kept'))
    elif not P.nets: out.append(row('board', 'no_nets', [], 'no pad has a net, so nothing says which parts belong together', 'use Update PCB from Schematic in KiCad'))
    paper = datasheets(path, b); group = collections.OrderedDict(); where = {name(f): (f['x'], f['y']) for f in F}
    def add(kind, ref, text, how='', fix=False): group.setdefault((kind, text, how, fix), []).append(ref)
    for f in F:
        if not f['courtyard']:
            if courtyard(b, f): add('no_courtyard', name(f), 'no courtyard, so nothing says how much room the part needs. One can be drawn round its body and pads', fix=True)
            else: add('no_size', name(f), 'no courtyard, and the footprint does not show the size of the body', 'enter the size of its body when you place, or draw the courtyard (layer F.Courtyard) in the footprint editor' + _source(paper[name(f)]))
    if seg:
        w, h = sorted((max(max(s[0], s[2]) for s in seg) - min(min(s[0], s[2]) for s in seg), max(max(s[1], s[3]) for s in seg) - min(min(s[1], s[3]) for s in seg)))
        for f in F:
            q = _box([p for z in shape(b, f)['pads'] for p in (z[:2], z[2:])])
            if not q: continue
            u, v = sorted((q[2] - q[0], q[3] - q[1]))
            if (u > w or v > h) and math.hypot(u, v) > math.hypot(w, h): add('too_big', name(f), 'larger than the board', 'check the footprint and the board outline')
    twice = collections.Counter(f['ref'] for f in b.footprints if f['ref'] and not f['ref'].startswith('REF**') and any(p['net'] for p in f['pads']))
    for r, n in twice.items():
        if n > 1 and (r in go or r in keep): add('duplicate_footprints', r, *KICAD['duplicate_footprints'])      # nor can a name used twice be kept
    for f in F:
        why = seg and not any(gate.on_board(seg, p['x'], p['y']) for p in f['pads']) and _held(b, f)
        if why: add('beside', name(f), 'not on the board, and the placer does not move a part with %s' % why, 'put it in its place in KiCad')
    had = False; own = gate.owners(b)
    try:
        found, had = _kicad(path, cli) if schematic else (_kicad(path, cli)[0], False); lost = []; other = []
        for v in found:
            refs = [gate.part_of(i, own) for i in v.get('items') or []]; k = v.get('type')
            if v.get('excluded') or k == 'shorting_items' and (len(refs) < 2 or len(set(refs)) > 1): continue
            if k == 'missing_footprint': lost.append((re.findall(r'footprint (\S+)', v.get('description') or '') or re.findall(r'\b[A-Za-z_]+\d+\b', v.get('description') or '') or ['?'])[0])
            elif k in KICAD:
                for r in {r for r in refs if r in go}: add(k, r, *KICAD[k], fix=k == 'malformed_courtyard' and bool(courtyard(b, b.by_ref()[r])))
            elif k == 'extra_footprint':
                for r in refs:
                    if r in go and r in P.parts: add(k, r, 'it has nets but no symbol in the schematic', 'add its symbol, or delete the part')
            elif k == 'footprint_symbol_mismatch': other += [r for r in refs if r in go]
        if lost: out.append(row('part', 'missing_footprint', lost, 'in the schematic but not on the board, so not placed', 'give the symbol a footprint and use Update PCB from Schematic'))
        if other: out.append(row('note', 'symbol_differs', other, 'the value or footprint is another one in the schematic'))
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e: out.append(row('note', 'not_run', [], 'KiCad could not check the parts: %s' % str(e)[:200]))
    if had:
        try:
            e = _erc(path, cli)
            if e: out.append(row('note', 'erc', [], 'the schematic has %d electrical error%s, the first: %s' % (len(e), '' if len(e) == 1 else 's', e[0].get('description'))))
        except (OSError, ValueError, subprocess.SubprocessError): out.append(row('note', 'not_run', [], 'KiCad could not run the electrical check of the schematic'))
    elif schematic: out.append(row('note', 'no_schematic', [], 'no schematic beside the board, so the symbols were not compared with the footprints'))
    if engine and references:
        try:
            for r, t in _land_patterns(path, engine, references):
                if r in go: add('land_pattern', r, 'the footprint differs from its datasheet: %s' % t, 'correct the pads in the footprint editor')
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e: out.append(row('note', 'not_run', [], 'the footprints were not compared with your datasheet library: %s' % str(e)[:200]))
    for (kind, t, how, fix), refs in group.items():
        r = row('part', kind, refs, t, how, fix, where.get(refs[0])); r['link'] = next((paper[q][0] for q in refs if q in paper and paper[q][0].startswith(('http://', 'https://'))), ''); same = next((q for q in out if q['kind'] == kind and q['refs'] == r['refs']), None)
        if not same: out.append(r)
    blank = [r for r, f in P.parts.items() if r in go and f['cls'] == 'cap' and not f['value']]; mute = [r for r, f in P.parts.items() if r in go and f['cls'] == 'ic' and not any(p['fn'] for p in f['pads'])]
    if blank: out.append(row('note', 'no_value', blank, 'no value, so it is not known which chip pin the capacitor serves'))
    if mute: out.append(row('note', 'no_pin_names', mute, 'the pads carry no pin names from the symbol, so supply pins are told from net names only'))
    loose = [r for r, f in P.parts.items() if r in go and f['cls'] == 'conn' and not r.startswith('JP')]
    bare = [r for r, f in P.parts.items() if r in go and f['cls'] not in _PLAIN and not any(paper[r])]
    stays = [name(f) for f in b.footprints if f['pads'] and f not in F and f['ref'] and not f['ref'].startswith('REF**') and not f['courtyard'] and not courtyard(b, f)]
    if stays: out.append(row('note', 'fixed_no_size', stays, 'stay where they are, but their footprint does not show the size of the body, so other parts may be placed under them', 'enter the size of the body when you place'))
    if bare: out.append(row('note', 'no_datasheet', bare, 'no datasheet link and no part number, so nobody can look up whether the footprint is right'))
    if loose: out.append(row('note', 'loose_connector', loose, 'not locked, so free to move. Lock what your enclosure fixes'))
    order = {'board': 0, 'part': 1, 'note': 2}; return sorted(out, key=lambda r: (order[r['level']], r['fix']))


# ------------------------------------------------------------ what to do about it
def settle(rows, fix=False, leave_out=()):
    """The rows that still stand in the way of placing."""
    gone = set(leave_out); return [r for r in rows if r['level'] == 'board' or r['level'] == 'part' and not (fix and r['fix']) and r['kind'] != 'missing_footprint' and not set(r['refs']) <= gone]


def unfit(rows):
    """The parts that can only be repaired in KiCad."""
    return sorted({q for r in rows if r['level'] == 'part' and not r['fix'] and r['kind'] != 'missing_footprint' for q in r['refs']})


UNSIZED = ('no_size', 'fixed_no_size')


def sized(rows, sizes):
    """(the rows without the parts whose size the user gave, the rows to
    repair with these sizes)."""
    rest, own = [], []
    for r in rows:
        got = [q for q in r['refs'] if q in (sizes or {})] if r['kind'] in UNSIZED else []
        if got: own.append(row('part', 'own_size', got, 'its courtyard is drawn from the size you entered', fix=True))
        left = [q for q in r['refs'] if q not in got]
        if left or not got: rest.append(dict(r, refs=left, text=some(left) + ': ' + r['text'].split(': ', 1)[1]) if got else r)
    return rest, own


def unsized(b, rows, paper):
    """What to ask the user: the parts of unknown size, those with the same
    footprint together.  [{lib, refs, side, pads, centre, link, part}]"""
    out = collections.OrderedDict(); by = {name(f): f for f in b.footprints if f['pads']}
    for q in (q for r in rows if r['kind'] in UNSIZED for q in r['refs']):
        f = by[q]; pads = shape(b, f)['pads']; k = (f['lib'], f['side'], centre(b, f), tuple(round(v, 1) for v in _box([p for z in pads for p in (z[:2], z[2:])])))
        g = out.setdefault(k, {'lib': f['lib'], 'refs': [], 'pads': pads, 'centre': k[2], 'side': f['side'], 'link': '', 'part': ''}); g['refs'].append(q); link, part = paper.get(q, ('', '')); g['link'] = g['link'] or link; g['part'] = g['part'] or part
    return list(out.values())


def repair(text, rows, sizes=None):
    """(board text, repaired parts): a courtyard for the parts whose row
    says it can be drawn; a broken one is replaced.  `sizes`: {part: size},
    see `courtyard`."""
    want = {q for r in rows if r['fix'] for q in r['refs']}; b = kicad_text.Board(text); edits = []; done = []
    for f in b.footprints:
        if name(f) not in want or not f['pads'] or f['locked'] and name(f) not in (sizes or {}): continue
        q = courtyard(b, f, (sizes or {}).get(name(f)))
        if not q: continue
        a, z = f['span']; body = text[a:z]; sides = {'B' if f['side'] == 'bottom' else 'F'}
        for u, v in reversed([(u, v) for _k, u, v in kicad_text.children(text, a, z) if re.match(r'\(fp_(?!text)', text[u:v]) and re.search(r'\(layer "?[FB]\.(CrtYd|Courtyard)"?\)', text[u:v])]): sides.add(re.search(r'\(layer "?([FB])', text[u:v]).group(1)); body = body[:u - a] + body[v - a:]
        end = body.rstrip().rfind(')'); draw = ''.join('(fp_poly (pts %s) (stroke (width 0.05) (type solid)) (fill no) (layer "%s"))' % (' '.join('(xy %.3f %.3f)' % p for p in q), side + '.CrtYd') for side in sorted(sides))      # both sides, where it had both
        edits.append((a, z, body[:end] + draw + '\n' + body[end:])); done.append(name(f))
    return kicad_text.replace_spans(text, edits), sorted(set(done))


_HEAD = re.compile(r'\((?:footprint|module)\s+(?:"(?:[^"\\]|\\.)*"|[^\s()]+)'); _LOCK = ' (locked yes)'


def loose(text, refs):
    """Those of the named parts that are not locked."""
    return {name(f) for f in kicad_text.Board(text).footprints if name(f) in set(refs) and not f['locked']}


def hold(text, refs, on=True):
    """Lock the named parts, which are not locked, or let them go again."""
    refs = set(refs); edits = []
    for f in kicad_text.Board(text).footprints:
        if name(f) not in refs or on == bool(f['locked']): continue
        a, z = f['span']; m = _HEAD.match(text, a).end()
        if on: edits.append((m, m, _LOCK)); continue
        for k, u, v in kicad_text.children(text, a, z):         # KiCad puts it on a line of its own when it saves
            if k == 'locked': edits.append((len(text[:u].rstrip()), v, ''))
    return kicad_text.replace_spans(text, edits)
