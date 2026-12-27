# SPDX-License-Identifier: GPL-3.0-or-later
"""The board as the routing engine is shown it.

Two markings never reached the main routing pass (refs #326):

* The engine, like KiCad, knows a differential pair by its net names
  (ending in +/- or P/N).  A marked pair called Net-(J5-D+) and
  Net-(J5-D-) was routed as two separate nets.
* Quiet keepouts were only given to the finishing and repair steps.

prepare() writes a copy of the board in which such pairs have names the
engine knows and each quiet keepout is a rule area with a rule in the
.kicad_dru; restore() takes both out of the engine's output again.
Neither ever reaches the delivered board, its project or its DRC.
Text based and pure stdlib: the engine keeps what it does not change.
"""
import json
import os
import re
import shutil

PAIR = 'AIRPAIR'
AREA = 'AIRQUIET'


def pair_suffix(name):
    """(base, polarity, tail) by KiCad's rule, or None."""
    m = re.match(r'^(.*)([+\-PN])([0-9_]*)$', name or '', re.S)
    return m.groups() if m else None


def is_named_pair(a, b):
    x, y = pair_suffix(a), pair_suffix(b)
    return bool(x and y and x[0] == y[0] and x[2] == y[2]
                and {x[1], y[1]} in ({'+', '-'}, {'P', 'N'}))


def _sx(s):
    return '"%s"' % s.replace('\\', '\\\\').replace('"', '\\"')


def _js(s):
    return json.dumps(s)[1:-1]


def _span(text, start):
    """End of the s-expression that opens at text[start]."""
    depth, i, n = 0, start, len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == '\\' else 1
        elif ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError('unbalanced board file')


def _swap(text, old, new):
    """Rename a net everywhere a board file names one."""
    pat = re.compile(r'(\((?:net|net_name|add_net)\s+(?:\d+\s+)?)' + re.escape(_sx(old)))
    return pat.sub(lambda m: m.group(1) + _sx(new), text)


def _read(p):
    with open(p, encoding='utf-8', newline='') as f:
        return f.read()


def _write(p, s):
    with open(p, 'w', encoding='utf-8', newline='') as f:
        f.write(s)


def _area(k, rule, rect, layers):
    x0, y0, x1, y1 = rect
    pts = ' '.join('(xy %.6f %.6f)' % p for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
    return ('\t(zone\n\t\t(layers %s)\n\t\t(uuid "a1700000-0000-4000-8000-%012x")\n\t\t(name "%s%d")\n'
            '\t\t(hatch edge 0.5)\n\t\t(connect_pads (clearance 0))\n\t\t(min_thickness 0.25)\n'
            '\t\t(keepout (tracks allowed) (vias allowed) (pads allowed) (copperpour allowed) (footprints allowed))\n'
            '\t\t(fill (thermal_gap 0.5) (thermal_bridge_width 0.5))\n\t\t(polygon (pts %s))\n\t)\n'
            % (' '.join(_sx(l) for l in layers), k, AREA, rule, pts))


def _rule(k, allowed):
    cond = "A.intersectsArea('%s%d')" % (AREA, k)
    cond += ''.join(" && A.NetName != '%s'" % n for n in sorted(allowed) if n)
    return '(rule "%s%d"\n  (constraint disallow track via)\n  (condition "%s"))\n' % (AREA, k, cond)


class View:
    def __init__(self, path, names, areas, skipped):
        self.path, self.names, self.areas, self.skipped = path, names, areas, skipped

    def to_engine(self, path):
        """Rename the pairs in a JSON file written for the engine."""
        s = _read(path)
        for old, new in self.names.items():
            s = s.replace('"%s"' % _js(old), '"%s"' % _js(new))
        _write(path, s)

    def restore(self, outp, reports=(), logs=()):
        """Put the real names back and take the keepouts out."""
        if os.path.exists(outp):
            s = _read(outp)
            for old, new in self.names.items():
                s = _swap(s, new, old)
            for m in reversed(list(re.finditer(r'\n[ \t]*\(zone\b', s))):
                a = s.index('(', m.start())
                z = _span(s, a)
                if '(name "%s' % AREA in s[a:z]:
                    s = s[:m.start()] + s[z:]
            if PAIR in s or AREA in s:
                raise ValueError('the engine board still carries temporary names')
            tmp = outp + '.tmp'
            _write(tmp, s)
            os.replace(tmp, outp)
        # the engine carries the project and rules along with its board
        for ext in ('.kicad_pro', '.kicad_dru'):
            p = os.path.splitext(outp)[0] + ext
            if os.path.exists(p) and any(t in _read(p) for t in (PAIR, AREA)):
                os.remove(p)
        for group, enc in ((reports, _js), (logs, str)):
            for p in group:
                if p and os.path.exists(p):
                    with open(p, encoding='utf-8', errors='replace', newline='') as f:
                        s = f.read()
                    for old, new in self.names.items():
                        s = s.replace(enc(new), enc(old))
                    _write(p, s)


def prepare(board, outp, pairs, keepouts):
    """Write the engine's copy of `board` to `outp` with its project and
    rules; None when the board needs none.

    pairs: [(net, net)]; keepouts: [{'rect': [x0, y0, x1, y1],
    'allowed': [net, ...]}] in mm, on every copper layer."""
    names, used = {}, set()
    for a, b in pairs:
        if a and b and a != b and not is_named_pair(a, b) and not {a, b} & used:
            used |= {a, b}
            k = len(names) // 2 + 1
            names[a], names[b] = '%s%d+' % (PAIR, k), '%s%d-' % (PAIR, k)
    if not names and not keepouts:
        return None
    text = _read(board)
    stem, src = os.path.splitext(outp)[0], os.path.splitext(board)[0]
    dru = _read(src + '.kicad_dru') if os.path.exists(src + '.kicad_dru') else '(version 1)\n'
    if any(t in s for t in (PAIR, AREA) for s in (text, dru)):
        raise ValueError('the board already uses the names %s / %s' % (PAIR, AREA))
    for old, new in names.items():
        text = _swap(text, old, new)
        dru = dru.replace("'%s'" % old, "'%s'" % new)
    areas, skipped = [], 0
    for ko in keepouts:
        allowed = {names.get(n, n) for n in ko['allowed']}
        if any("'" in n or '"' in n or '\\' in n for n in allowed):
            skipped += 1   # the rule language has no way to write such a name
            continue
        areas.append((ko['rect'], frozenset(allowed)))
    # areas with the same exceptions share a name and one rule: the engine
    # asks every rule at every step
    rules = list(dict.fromkeys(a for _r, a in areas))
    if areas:
        a = re.search(r'\n[ \t]*\(layers\s', text).start() + 1
        layers = re.findall(r'\(\d+\s+"([^"]+\.Cu)"', text[a:_span(text, text.index('(', a))])
        end = text.rstrip().rindex(')')
        text = (text[:end].rstrip() + '\n' + ''.join(_area(i + 1, rules.index(a) + 1, r, layers) for i, (r, a) in enumerate(areas))
                + text[end:])
        dru = dru.rstrip() + '\n\n' + '\n'.join(_rule(i + 1, a) for i, a in enumerate(rules))
    _write(outp, text)
    if areas or os.path.exists(src + '.kicad_dru'):
        _write(stem + '.kicad_dru', dru)
    if os.path.exists(src + '.kicad_pro'):
        shutil.copy(src + '.kicad_pro', stem + '.kicad_pro')
    return View(outp, names, len(areas), skipped)


def alias_netclasses(ns, names, match):
    """Give each temporary name the netclasses of the net it stands for,
    in the same places of the list (the first match counts)."""
    out = []
    for q in ns.get('netclass_patterns') or []:
        out.append(q)
        if isinstance(q, dict):
            out += [dict(q, pattern=new) for old, new in names.items()
                    if match(str(q.get('pattern') or ''), old) and not match(str(q.get('pattern') or ''), new)]
    ns['netclass_patterns'] = out
    asg = ns.get('netclass_assignments')
    if isinstance(asg, dict):
        for old, new in names.items():
            if asg.get(old):
                asg[new] = asg[old]
