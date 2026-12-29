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
"""Reading and editing .kicad_pcb text without pcbnew.

Every edit is a replacement of one span, so what is not touched stays
byte for byte the same.  Used where no KiCad is running and wherever the
user's own formatting must survive."""
import math, re

# KiCad 9 wrote a pad's teardrop setting filter_ratio without its opening
# bracket, and reads it like that; here the word counts as the bracket.
_TOK = re.compile(r'"(?:[^"\\]|\\.)*"|[()]|(?<!\()\bfilter_ratio(?=\s)', re.S)
_NET = re.compile(r'\(net\s+(?:([^\s()"]+)\s*\)|(?:\d+\s+)?"((?:[^"\\]|\\.)*)")')
_ATOM = re.compile(r'"((?:[^"\\]|\\.)*)"|([()])|([^\s()"]+)', re.S)


def quote(s): return '"%s"' % str(s).replace('\\', '\\\\').replace('"', '\\"')


def _unq(s): return re.sub(r'\\(.)', r'\1', s, flags=re.S) if '\\' in s else s


def parse(text, start=0):
    """(tree, end) of the list that opens at text[start]; atoms are strings."""
    stack, root = [], None
    for m in _ATOM.finditer(text, start):
        q, par, bare = m.groups()
        if par == '(':
            new = []
            if stack: stack[-1].append(new)
            else: root = new
            stack.append(new)
        elif par == ')':
            stack.pop()
            if not stack: return root, m.end()
        elif bare == 'filter_ratio' and stack and stack[-1]:
            stack[-1].append([bare]); stack.append(stack[-1][-1])
        elif stack: stack[-1].append(_unq(q) if q is not None else bare)
    raise ValueError('unbalanced file')


def span_end(text, start):
    depth = 0
    for m in _TOK.finditer(text, start):
        c = text[m.start()]
        if c in '(f': depth += 1
        elif c == ')':
            depth -= 1
            if not depth: return m.end()
    raise ValueError('unbalanced file')


def children(text, start=None, end=None):
    """[(kind, start, end)] of the lists directly inside one."""
    if start is None: start = text.index('(')
    out, depth, at = [], 0, 0
    for m in _TOK.finditer(text, start, end if end is not None else len(text)):
        c = text[m.start()]
        if c in '(f':
            depth += 1
            if depth == 2: at = m.start()
        elif c == ')':
            depth -= 1
            if depth == 1: out.append((re.match(r'\(\s*([^\s()"]*)', text[at:at + 80]).group(1), at, m.end()))
            if depth == 0: break
    return out


def child_span(text, *path):
    """(start, end) of the first list at this path below the file's own,
    or None.  Stops as soon as it is found; words in strings do not count."""
    depth, want, at = 0, 1, 0
    for m in _TOK.finditer(text):
        c = text[m.start()]
        if c in '(f':
            depth += 1
            if depth == want + 1 and re.match(r'\(\s*%s[\s()]' % re.escape(path[want - 1]), text[m.start():m.start() + len(path[want - 1]) + 40]):
                if want == len(path): return m.start(), span_end(text, m.start())
                want += 1
        elif c == ')':
            depth -= 1
            if depth < want: return None   # the list we were in has ended
    return None


def stackup_span(text):
    """Where the board's own stackup is, or None."""
    return (0, len(text)) if text.startswith('(stackup') else child_span(text, 'setup', 'stackup') or child_span(text, 'stackup')


def get(tree, key):
    return next((n for n in tree if isinstance(n, list) and n and n[0] == key), None)


def _val(tree, key):
    n = get(tree, key)
    return n[1] if n and len(n) > 1 and isinstance(n[1], str) else None


def _pt(tree, key='at'):
    n = get(tree, key) or [key, '0', '0']
    return [float(v) for v in n[1:] if re.fullmatch(r'-?[\d.]+(e-?\d+)?', v)]


def _spot(fp):
    """[x, y, angle] of a footprint: (at x y angle) up to KiCad 10,
    (transform (translate x y) (rotate angle) (scale 1 1)) from KiCad 11 on.
    A form not known here is refused: a part at 0, 0 is a wrong answer."""
    t = get(fp, 'transform')
    if t is None:
        if get(fp, 'at') is None: raise ValueError('where a part stands cannot be read')
        return (_pt(fp) + [0.0])[:3]
    if get(t, 'translate') is None or any(abs(abs(v) - 1) > 1e-9 for v in _pt(t, 'scale') if get(t, 'scale')): raise ValueError('where a part stands cannot be read')
    return _pt(t, 'translate')[:2] + (_pt(t, 'rotate')[:1] if get(t, 'rotate') else [0.0])


def load(path):
    """The Board of a file, or None when there is no such file or it is not
    a board.  Needs no KiCad and starts none."""
    try:
        with open(path, encoding='utf-8') as f: return Board(f.read())
    except (OSError, ValueError, TypeError): return None


def replace_spans(text, edits):
    """Apply [(start, end, new)]; the spans must not overlap."""
    out, pos = [], 0
    for a, b, new in sorted(edits, key=lambda e: (e[0], e[1])):
        out += [text[pos:a], new]; pos = b
    return ''.join(out) + text[pos:]


def drop_span(text, a, b):
    """An edit that removes a list with the line it stands on."""
    i = a
    while i and text[i - 1] in ' \t': i -= 1
    if i and text[i - 1] == '\n':
        i -= 1
        if i and text[i - 1] == '\r': i -= 1
    else: i = a
    return i, b, ''


# ------------------------------------------------------------ stackup
def _ply(atoms):
    out = {'thickness_mm': None, 'material': None, 'er': None, 'loss_tangent': None}
    keys = {'thickness': 'thickness_mm', 'epsilon_r': 'er', 'loss_tangent': 'loss_tangent'}
    for sub in atoms:
        if not (isinstance(sub, list) and len(sub) > 1): continue
        if sub[0] == 'material': out['material'] = sub[1]
        elif sub[0] in keys:
            try: out[keys[sub[0]]] = float(sub[1])
            except (TypeError, ValueError): pass
    return out


def stackup_tree(text):
    try:
        s = stackup_span(text)
        return parse(text, s[0])[0] if s else None
    except ValueError: return None


def stackup_entries(text):
    """The board's stackup layers from top to bottom, or None.  Plies of
    one dielectric are combined: thicknesses add, epsilon_r is the series
    mean (#143), loss tangent the thickness-weighted mean.  KiCad starts
    each further ply with the bare word addsublayer (#324)."""
    tree = stackup_tree(text)
    if tree is None: return None
    out = []
    for node in tree[1:]:
        if not (isinstance(node, list) and node and node[0] == 'layer'): continue
        e = {'name': node[1] if len(node) > 1 else '', 'type': None, 'thickness_mm': None, 'material': None, 'er': None, 'loss_tangent': None}
        atoms = [[]]
        for sub in node[2:]:
            if sub == 'addsublayer': atoms.append([])
            else: atoms[-1].append(sub)
        e['type'] = next((s[1] for s in atoms[0] if isinstance(s, list) and len(s) > 1 and s[0] == 'type'), None)
        plies = [_ply(x) for x in atoms]
        ths = [(q['thickness_mm'], q['er']) for q in plies if q['thickness_mm'] is not None]
        if ths: e['thickness_mm'] = sum(t for t, _e in ths)
        pairs = [(t, er) for t, er in ths if er]
        ers = [q['er'] for q in plies if q['er'] is not None]
        if pairs: e['er'] = sum(t for t, _e in pairs) / sum(t / er for t, er in pairs)
        elif ers: e['er'] = ers[0]
        lts = [(q['thickness_mm'], q['loss_tangent']) for q in plies if q['loss_tangent'] is not None]
        if lts:
            tot = sum(t for t, _l in lts if t is not None)
            e['loss_tangent'] = (sum((t or 0.0) * lt for t, lt in lts) / tot) if tot else lts[0][1]
        e['material'] = next((q['material'] for q in plies if q['material'] is not None), None)
        out.append(e)
    return out


def is_dielectric(e): return e['type'] in ('core', 'prepreg') or e['name'].startswith('dielectric')


def canon_layers(n): return ['F.Cu'] + ['In%d.Cu' % i for i in range(1, n - 1)] + ['B.Cu'] if n > 1 else ['F.Cu']


def copper_model(entries, ncu):
    """One dict per copper layer with what lies above and below it, the
    form linesize.py takes; None when the stackup does not fit the board."""
    coppers = [e for e in entries or [] if e['type'] == 'copper']
    if not entries or len(coppers) != ncu: return None
    d = lambda e: None if e is None else {k: e[k] for k in ('thickness_mm', 'er', 'loss_tangent', 'material')}
    out = []
    for k, (name, fe) in enumerate(zip(canon_layers(ncu), coppers)):
        j = next(i for i, e in enumerate(entries) if e is fe)
        up, down = entries[:j][::-1], entries[j + 1:]
        side = up if k == 0 else down if k == ncu - 1 else []
        m = next((e for e in side if e['type'] and 'Solder Mask' in e['type']), None)
        out.append({'name': name, 'thickness_mm': fe['thickness_mm'],
                    'class': 'surface_top' if k == 0 else 'surface_bottom' if k == ncu - 1 else 'inner',
                    'diel_above': d(next((e for e in up if is_dielectric(e)), None)),
                    'diel_below': d(next((e for e in down if is_dielectric(e)), None)),
                    'mask': None if m is None else {'thickness_mm': m['thickness_mm'], 'er': m['er']}})
    return out


def stackup_text(stack, finish='None'):
    """(stackup ...) for a preset of fab_profiles.json, as KiCad writes it."""
    t = '\t\t'; rows = []
    mask = stack.get('mask') or {'thickness': 0.01}
    def layer(name, kind, thick=None, material=None, er=None):
        s = '%s\t(layer %s\n%s\t\t(type %s)' % (t, quote(name), t, quote(kind))
        if thick is not None: s += '\n%s\t\t(thickness %g)' % (t, thick)
        if material: s += '\n%s\t\t(material %s)' % (t, quote(material))
        if er: s += '\n%s\t\t(epsilon_r %g)' % (t, er)
        rows.append(s + '\n%s\t)' % t)
    def outer(side, word):
        seq = [('%s.SilkS' % side, '%s Silk Screen' % word, None, None), ('%s.Paste' % side, '%s Solder Paste' % word, None, None),
               ('%s.Mask' % side, '%s Solder Mask' % word, mask['thickness'], mask.get('er'))]
        for n, k, th, er in (seq if side == 'F' else seq[::-1]): layer(n, k, th, None, er)
    names = iter(canon_layers(sum(l['type'] == 'copper' for l in stack['layers']))); nd = 0
    outer('F', 'Top')
    for l in stack['layers']:
        if l['type'] == 'copper': layer(next(names), 'copper', l['thickness'])
        else: nd += 1; layer('dielectric %d' % nd, l['type'], l['thickness'], l.get('material'), l.get('er'))
    outer('B', 'Bottom')
    return '(stackup\n%s\n%s\t(copper_finish %s)\n%s\t(dielectric_constraints no)\n%s)' % ('\n'.join(rows), t, quote(finish), t, t)


def stackup_thickness(stack):
    return round(sum(l['thickness'] for l in stack['layers']) + 2 * (stack.get('mask') or {'thickness': 0.01})['thickness'], 4)


# ------------------------------------------------------------ board
class Board:
    """What the design intent needs to know of a board file."""

    def __init__(self, text):
        self.text = text
        self.kids = children(text)
        if text[self.kids[-1][2] if self.kids else 0:].split() != [')'] and self.kids: raise ValueError('the board file cannot be read to its end')
        self.copper = []          # [(canonical name, the board's name)]
        lay = next((k for k in self.kids if k[0] == 'layers'), None)
        if lay:
            for n in parse(text, lay[1])[0][1:]:
                if len(n) < 3 or not isinstance(n[1], str): continue
                if n[1].endswith('.Cu'): self.copper.append((n[1], n[3] if len(n) > 3 and isinstance(n[3], str) and n[3] != 'hide' else n[1]))
                # KiCad 5 and before: the user's name stands in place of the layer's own, and the number says which it is
                elif n[2] in ('signal', 'power', 'mixed', 'jumper') and n[0].isdigit() and int(n[0]) < 32:
                    self.copper.append(({0: 'F.Cu', 31: 'B.Cu'}.get(int(n[0]), 'In%s.Cu' % n[0]), n[1]))
        self._fps = self._vias = None
        # KiCad 9 and before number the nets; tracks and vias give the number only
        self.numbered = {n: _unq(q) or w for n, q, w in re.findall(r'\(net\s+(\d+)\s+(?:"((?:[^"\\]|\\.)*)"|([^\s()"]+))\s*\)', text)}

    def _net(self, tree):
        n = get(tree, 'net')
        if not n or len(n) < 2: return ''
        return n[-1] if len(n) > 2 else self.numbered.get(n[1], n[1])

    def spans(self, kind): return [(a, b) for k, a, b in self.kids if k == kind]

    @property
    def footprints(self):
        if self._fps is None:
            self._fps = [self._footprint(a, b) for k in ('footprint', 'module') for a, b in self.spans(k)]
        return self._fps

    def by_ref(self):
        out = {}
        for f in self.footprints: out.setdefault(f['ref'], f)
        return out

    def _footprint(self, a, b):
        t = parse(self.text, a)[0]
        x, y, ang = _spot(t)
        ref = next((n[2] for n in t if isinstance(n, list) and len(n) > 2 and ((n[0] == 'property' and n[1] == 'Reference') or (n[0] == 'fp_text' and n[1] == 'reference'))), '')
        c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        f = {'ref': ref, 'uuid': _val(t, 'uuid') or _val(t, 'tstamp'), 'x': x, 'y': y, 'rot': ang, 'side': 'bottom' if (_val(t, 'layer') or '').startswith('B') else 'top',
             'locked': 'locked' in t or (_val(t, 'locked') == 'yes'), 'span': (a, b), 'lib': t[1] if len(t) > 1 and isinstance(t[1], str) else '', 'pads': []}
        f['courtyard'] = any(isinstance(n, list) and (_val(n, 'layer') or '').endswith('.CrtYd') for n in t)
        f['net_ties'] = [g for g in (get(t, 'net_tie_pad_groups') or [])[1:]]
        f['value'] = next((n[2] for n in t if isinstance(n, list) and len(n) > 2 and ((n[0] == 'property' and n[1] == 'Value') or (n[0] == 'fp_text' and n[1] == 'value'))), '')
        f['rules'] = {n[1]: n[2] for n in t if isinstance(n, list) and len(n) > 2 and n[0] == 'property' and isinstance(n[1], str) and n[1].startswith('AIRule')}
        for n in t:
            if not (isinstance(n, list) and n and n[0] == 'pad'): continue
            p = _pt(n); w, h = (_pt(n, 'size') + [0, 0])[:2]
            drill = get(n, 'drill')
            d = [float(v) for v in (drill or [])[1:] if isinstance(v, str) and re.fullmatch(r'[\d.]+', v)]
            # the copper may sit beside the hole; its offset turns with the pad
            hx, hy = x + p[0] * c + p[1] * s, y - p[0] * s + p[1] * c; o = _pt(drill or [], 'offset')[:2]; q = math.radians(p[2] if len(p) > 2 else 0.0)
            f['pads'].append({'num': n[1], 'type': n[2], 'shape': n[3], 'hx': hx, 'hy': hy, 'x': hx + o[0] * math.cos(q) + o[1] * math.sin(q), 'y': hy - o[0] * math.sin(q) + o[1] * math.cos(q),
                              'rot': p[2] if len(p) > 2 else 0.0, 'w': w, 'h': h, 'drill': min(d) if d else None,
                              'net': self._net(n), 'polys': _primitives(n) if n[3] == 'custom' else [], 'layers': (get(n, 'layers') or [])[1:], 'ref': ref, 'uuid': _val(n, 'uuid')})
        return f

    @property
    def vias(self):
        if self._vias is None:
            self._vias = []
            for a, b in self.spans('via'):
                t = parse(self.text, a)[0]; p = _pt(t)
                self._vias.append({'x': p[0], 'y': p[1], 'd': float(_val(t, 'size') or 0), 'drill': float(_val(t, 'drill') or 0), 'net': self._net(t), 'layers': (get(t, 'layers') or [])[1:],
                                   'span': (a, b), 'keys': {n[0] for n in t if isinstance(n, list) and n}, 'sides': {k: _both(get(t, k)) for k in ('tenting', 'covering', 'plugging')}, 'capping': _val(t, 'capping') == 'yes', 'filling': _val(t, 'filling') == 'yes'})
        return self._vias

    def tracks(self):
        """{net: [(layer, x1, y1, x2, y2, width)]}; arcs as short chords."""
        out = {}
        for kind in ('segment', 'arc'):
            for a, b in self.spans(kind):
                t = parse(self.text, a)[0]; w = float(_val(t, 'width') or 0); lay = _val(t, 'layer')
                pts = [_pt(t, 'start')[:2], _pt(t, 'end')[:2]]
                if kind == 'arc': pts = arc_points(pts[0], _pt(t, 'mid')[:2], pts[1])
                out.setdefault(self._net(t), []).extend((lay, *p, *q, w) for p, q in zip(pts, pts[1:]))
        return out

    def nets(self):
        # \(net "x") in KiCad 10, (net 3 "x") before
        return {n for f in self.footprints for n in (p['net'] for p in f['pads']) if n}

    def zones(self):
        """[{'net', 'layers' (canonical copper names), 'rule_area'}] of the board's own zones."""
        names = [c for c, _n in self.copper]; own = {n: c for c, n in self.copper}; out = []
        for a, b in self.spans('zone'):
            t = parse(self.text, a)[0]; lay = []
            for v in ((get(t, 'layers') or [])[1:] or (get(t, 'layer') or [])[1:]):
                if v == '*.Cu': lay += names
                elif v == 'F&B.Cu': lay += ['F.Cu', 'B.Cu']
                else: lay.append(own.get(v, v))
            out.append({'net': _val(t, 'net_name') or self._net(t), 'layers': [n for n in names if n in lay], 'rule_area': get(t, 'keepout') is not None})
        return out

    def track_nets(self):
        """The nets of the tracks, arcs and vias, without reading their shapes."""
        out = set()
        for k, a, b in self.kids:
            if k in ('segment', 'arc', 'via'):
                m = _NET.search(self.text, a, b)
                if m: out.add(self.numbered.get(m.group(1), m.group(1)) if m.group(1) else _unq(m.group(2)))
        return out - {''}

    def pads_of(self, net): return [p for f in self.footprints for p in f['pads'] if p['net'] == net]

    def copper_model(self): return copper_model(stackup_entries(self.text), len(self.copper))


def arc_points(a, m, b, step=math.pi / 18):
    """Points along the arc from a through m to b."""
    d = 2 * (a[0] * (m[1] - b[1]) + m[0] * (b[1] - a[1]) + b[0] * (a[1] - m[1]))
    if abs(d) < 1e-12: return [a, m, b]
    s = [p[0] ** 2 + p[1] ** 2 for p in (a, m, b)]
    cx = (s[0] * (m[1] - b[1]) + s[1] * (b[1] - a[1]) + s[2] * (a[1] - m[1])) / d
    cy = (s[0] * (b[0] - m[0]) + s[1] * (a[0] - b[0]) + s[2] * (m[0] - a[0])) / d
    r = math.hypot(a[0] - cx, a[1] - cy); t = [math.atan2(p[1] - cy, p[0] - cx) for p in (a, m, b)]
    up = lambda x: x % (2 * math.pi)
    span = up(t[2] - t[0]) if up(t[1] - t[0]) <= up(t[2] - t[0]) else up(t[2] - t[0]) - 2 * math.pi
    n = max(2, int(abs(span) / step) + 1)
    return [a] + [[cx + r * math.cos(t[0] + span * i / n), cy + r * math.sin(t[0] + span * i / n)] for i in range(1, n)] + [b]


def _both(node):
    """Is a via's tenting, covering or plugging on, front and back?"""
    if not node: return False
    sides = {n[0]: n[1:] == ['yes'] for n in node[1:] if isinstance(n, list) and n}
    return bool(sides.get('front') and sides.get('back')) if sides else 'front' in node and 'back' in node


def _primitives(pad):
    """The copper of a custom pad beyond its anchor, as outlines in the
    pad's own frame."""
    out = []
    for g in (get(pad, 'primitives') or [])[1:]:
        if not isinstance(g, list) or not g: continue
        w = float(_val(g, 'width') or 0) / 2
        if g[0] == 'gr_poly': out.append([tuple(float(v) for v in p[1:3]) for p in (get(g, 'pts') or [])[1:] if isinstance(p, list) and p[0] == 'xy'])
        elif g[0] == 'gr_circle':
            c, e = _pt(g, 'center'), _pt(g, 'end'); r = math.dist(c[:2], e[:2]) + w
            out.append([(c[0] + r * math.cos(k * math.pi / 12), c[1] + r * math.sin(k * math.pi / 12)) for k in range(24)])
        elif g[0] == 'gr_rect':
            (x0, x1), (y0, y1) = [sorted(q) for q in zip(_pt(g, 'start')[:2], _pt(g, 'end')[:2])]
            out.append([(x0 - w, y0 - w), (x1 + w, y0 - w), (x1 + w, y1 + w), (x0 - w, y1 + w)])
        elif g[0] in ('gr_line', 'gr_arc'):
            pts = [_pt(g, 'start')[:2], _pt(g, 'end')[:2]]
            if g[0] == 'gr_arc': pts = arc_points(pts[0], _pt(g, 'mid')[:2], pts[1])
            for p, q in zip(pts, pts[1:]):
                d = math.dist(p, q) or 1.0; ux, uy = (q[0] - p[0]) / d * w, (q[1] - p[1]) / d * w
                out.append([(p[0] - ux - uy, p[1] - uy + ux), (q[0] + ux - uy, q[1] + uy + ux), (q[0] + ux + uy, q[1] + uy - ux), (p[0] - ux + uy, p[1] - uy - ux)])
    return [p for p in out if len(p) > 2]


def _in_poly(u, v, poly, grow):
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > v) != (y2 > v) and u < (x2 - x1) * (v - y1) / (y2 - y1) + x1: inside = not inside
        if grow > 0:
            dx, dy = x2 - x1, y2 - y1; n = dx * dx + dy * dy
            t = max(0.0, min(1.0, ((u - x1) * dx + (v - y1) * dy) / n)) if n else 0.0
            if math.hypot(u - x1 - t * dx, v - y1 - t * dy) <= grow: return True
    return inside


def in_pad(x, y, p, grow=0.0):
    a = math.radians(p['rot']); dx, dy = x - p['x'], y - p['y']
    u, v = dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)
    return abs(u) <= p['w'] / 2 + grow and abs(v) <= p['h'] / 2 + grow or any(_in_poly(u, v, q, grow) for q in p.get('polys') or ())


def pad_outlines(p):
    """The pad's anchor and its other copper as outlines on the board."""
    a = math.radians(p['rot']); c, s = math.cos(a), math.sin(a); w, h = p['w'] / 2, p['h'] / 2
    return [[(p['x'] + u * c + v * s, p['y'] - u * s + v * c) for u, v in q] for q in [[(-w, -h), (w, -h), (w, h), (-w, h)]] + (p.get('polys') or [])]


def pad_box(p, grow=0.0):
    pts = [q for o in pad_outlines(p) for q in o]; xs, ys = zip(*pts)
    return [min(xs) - grow, min(ys) - grow, max(xs) + grow, max(ys) + grow]


def pad_area(p):
    x0, y0, x1, y1 = pad_box(dict(p, rot=0.0)); return (x1 - x0) * (y1 - y0)


def pad_finder(pads, cell=5.0):
    """find(x, y) -> the pads whose copper covers the point."""
    at = {}
    for p in pads:
        x0, y0, x1, y1 = pad_box(p)
        for gx in range(int(x0 // cell), int(x1 // cell) + 1):
            for gy in range(int(y0 // cell), int(y1 // cell) + 1): at.setdefault((gx, gy), []).append(p)
    return lambda x, y: [p for p in at.get((int(x // cell), int(y // cell)), ()) if in_pad(x, y, p)]
