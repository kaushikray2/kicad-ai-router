# SPDX-License-Identifier: GPL-3.0-or-later
"""The board as the routing engine is shown it.

Two markings never reached the main routing pass (refs #326):

* The engine, like KiCad, knows a differential pair by its net names
  (ending in +/- or P/N).  A marked pair called Net-(J5-D+) and
  Net-(J5-D-) was routed as two separate nets.
* Quiet keepouts were only given to the finishing and repair steps.

* The design intent's rules are written for KiCad.  One that names nets
  makes the engine give up its precomputed clearances (ondras12345 with four
  clock limits: 486 s in the engine against 186 s), and one for plated pads only is
  kept round every via.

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
GAP = 'AIRGAP'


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
    with open(p, encoding='utf-8', errors='surrogateescape', newline='') as f:
        return f.read()


def _write(p, s):
    with open(p, 'w', encoding='utf-8', errors='surrogateescape', newline='') as f:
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
            if os.path.exists(p) and any(t in _read(p) for t in (PAIR, AREA, GAP)):
                os.remove(p)
        for group, enc in ((reports, _js), (logs, str)):
            for p in group:
                if p and os.path.exists(p):
                    with open(p, encoding='utf-8', errors='replace', newline='') as f:
                        s = f.read()
                    for old, new in self.names.items():
                        s = s.replace(enc(new), enc(old))
                    _write(p, s)


_RULE = re.compile(r'\(rule "AIR-(GAP-|FLOOR-|FAB-pad_annular|FAB-pad_hole_to_hole)')


_LINE = re.compile(r'\(rule "AIR-(Z|DIFF)-')


def rules_of_intent(dru):
    """Whether simplify() has anything to do: rules it can put better, or
    a line with a width, which comes with a tuning profile."""
    return bool(_RULE.search(dru or '') or _LINE.search(dru or ''))


def simplify(dru, ns, nc, nets=(), least=0.0):
    """The rules as the engine is better asked them; ns (net_settings) gets
    the classes they name.  nets: every net of the board; least: the
    board's minimum clearance.

    The intent's tuning profiles are for KiCad's own checks: the engine takes
    a profile's width right up to the pads (SK21's 2.84 mm pair: 104 of 106
    connections and no end after 12 minutes), while the rule for the same
    width lets it narrow there (all of them, 48 s).

    A spacing becomes a clearance by netclass, which the engine searches
    fast.  Such a rule replaces the clearance the two nets have, so it is
    never less than `least` and leaves out nets that need more.  Where a
    rule of the user compares a net's class name the net names stay."""
    out, last, gaps, has = [], 0, [], {}
    for c in ns['classes']:
        if str(c.get('tuning_profile') or '').startswith('AIR-'): c['tuning_profile'] = ''
    def clearance(n):
        if n not in has: has[n] = float(nc._nc_effective(ns, n).get('clearance') or 0)
        return has[n]
    def more_than(gap):
        if not any(float(c.get('clearance') or 0) > gap for c in ns['classes']): return []
        return [n for n in nets if n and clearance(n) > gap]
    for m in _RULE.finditer(dru):
        if m.start() < last: continue
        end = _span(dru, m.start()); rule = dru[m.start():end]; new = rule
        # routing changes neither a pad's ring nor the distance of two pads,
        # and never goes below the board's minimum; KiCad's own check has them
        if m.group(1) != 'GAP-': new = ''
        elif not re.search(r"\.NetClass\b|'Default'", dru):
            who = re.search(r"\((?:A\.NetName == '[^']*'(?: \|\| )?)+\)", rule); g = re.search(r'\(constraint physical_clearance \(min ([\d.]+)mm\)\)', rule)
            if who and g:
                gap = max(float(g.group(1)), least)
                allow = re.findall(r" && B\.NetName != '([^']*)'", rule); mine = re.findall(r"== '([^']*)'", who.group(0))
                allow = list(dict.fromkeys(allow + sorted(more_than(gap)))); mine = [n for n in mine if clearance(n) <= gap]
                if not mine: out.append(dru[last:m.start()]); last = end; continue
                gaps.append((mine, allow)); k = len(gaps)
                new = rule.replace(who.group(0), "A.hasNetclass('%s%dA')" % (GAP, k)).replace(g.group(0), '(constraint clearance (min %gmm))' % gap).replace(' && A.NetName != B.NetName', '')
                new = re.sub(r" && B\.NetName != '[^']*'", '', new).replace("B.Type == 'Track'", "B.Type == 'Track'" + (" && !B.hasNetclass('%s%dB')" % (GAP, k) if allow else ''), 1)
        out += [dru[last:m.start()], new]; last = end
    tokens = {}
    for k, (nets, allow) in enumerate(gaps, 1):
        for n in nets: tokens.setdefault(n, []).append('%s%dA' % (GAP, k))
        for n in allow: tokens.setdefault(n, []).append('%s%dB' % (GAP, k))
    # the engine judges all nets of one class alike, so nets that differ in
    # any limit or value get a class of their own, listed first; the classes
    # the rules name come last and give no values
    groups = {}
    for n, t in tokens.items():
        v = nc._nc_effective(ns, n); own = sorted({q.get('netclass') for q in ns['netclass_patterns'] if nc._nc_match(str(q.get('pattern') or ''), n)} | set(_as_list((ns.get('netclass_assignments') or {}).get(n))))
        groups.setdefault(json.dumps([t, v, own], sort_keys=True), (v, []))[1].append(n)
    for v, nets in groups.values(): nc._nc_add(ns, GAP + 'C', v, nets)
    for t in sorted({t for ts in tokens.values() for t in ts}):
        nets = [n for n, ts in tokens.items() if t in ts]
        ns['classes'].append(dict(nc._nc_effective(ns, nets[0]), name=t, priority=2147483646))
        ns['netclass_patterns'] += [{'netclass': t, 'pattern': n} for n in nets]
    return ''.join(out) + dru[last:], len(gaps)


def net_names(text):
    """Every net a board file names."""
    return sorted({re.sub(r'\\(.)', r'\1', n) for n in re.findall(r'\(net\s+(?:\d+\s+)?"((?:[^"\\]|\\.)*)"', text)} - {''})


def _as_list(v): return [v] if isinstance(v, str) else list(v or [])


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
    stem, src = os.path.splitext(outp)[0], os.path.splitext(board)[0]
    dru = _read(src + '.kicad_dru') if os.path.exists(src + '.kicad_dru') else '(version 1)\n'
    if not names and not keepouts and not rules_of_intent(dru):
        return None
    text = _read(board)
    if any(t in s for t in (PAIR, AREA, GAP) for s in (text, dru)):
        raise ValueError('the board already uses the names %s / %s' % (PAIR, '%s / %s' % (AREA, GAP)))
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
