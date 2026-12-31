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
"""Which parts belong together, read from the netlist (Phase 3, stage 1).

propose(board_text, intent) returns the placement constraints as plain data
the user can read and change:

  anchors      parts that must not move, and why
  ties         this pad close to that pad: a capacitor at its supply pin, a
               crystal at its oscillator pins, the parts of a switching loop
  clusters     a chip and the parts that serve it
  separations  parts to keep apart (feedback divider from the inductor)
  rooms        areas parts must stay inside

Names, values and pin names decide; positions never do, so a board whose
parts still lie in a heap gives the same answer.  The design intent wins
over anything found here."""
import collections
import heapq
import math
import re

from .. import hvdomains, kicad_text, suggest

VERSION = 1
SUPPLY_FN = re.compile(r'^(P?VIN\d*|VCC\w*|VDD\w*|V\+|VBAT\w*|VBUS|AVDD|DVDD|AVCC|IOVDD|VS|VSYS|VOUT\d*|3V3|5V|\+.*)$', re.I)
SW_FN = re.compile(r'^(SW|LX|PH|PHASE)\d*$', re.I)
FB_FN = re.compile(r'^(FB|VFB|ADJ|FEEDBACK)\d*$', re.I)
XTAL_LIB = re.compile(r'crystal|resonator', re.I)
ESD = re.compile(r'\b(ESD|TVS)|USBLC|PRTR|SRV05|SP05|IP4220|TPD\dE|PESD|SMAJ|SMBJ|SMF\d', re.I)
CARRIER = re.compile(r'arduino|devkit|nodemcu|pro.?micro|pro.?mini|raspberry|teensy|blue.?pill|feather|xiao', re.I)
_PREFIX = re.compile(r'^([A-Za-z]+)')
_MULT = {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, '\u00b5': 1e-6, '\u03bc': 1e-6, 'm': 1e-3, '': 1.0}


def farads(text):
    """'100nF', '4u7', '0.1 uF', '22p' -> farads; None when it does not say."""
    s = (text or '').strip().replace(',', '.')
    m = re.match(r'^(\d*\.?\d+)\s*([pnum\u00b5\u03bc])(\d*)\s*F?(?![A-Za-z0-9])', s, re.I)
    if not m: return None
    whole, mult, rest = m.groups()
    if rest and '.' in whole: return None
    mult = mult if mult in _MULT else mult.lower()
    return float(whole + ('.' + rest if rest else '')) * _MULT[mult]


class Net:
    __slots__ = ('name', 'pins', 'ground', 'rail')

    def __init__(self, name): self.name, self.pins, self.ground, self.rail = name, [], False, False


class Parts:
    """The netlist side of a board: parts, their kind, and nets."""

    def __init__(self, board, intent=None):
        self.b = kicad_text.Board(board) if isinstance(board, str) else board
        self.parts = {}; self.nets = {}; self.twice = set()
        count = collections.Counter(f['ref'] for f in self.b.footprints)
        for f in self.b.footprints:
            if not f['ref'] or f['ref'].startswith('REF**') or not any(p['net'] for p in f['pads']): continue
            if count[f['ref']] > 1: self.twice.add(f['ref'])     # a name used twice, if only by a logo, cannot be constrained by name
            else: self.parts[f['ref']] = f
        for r, f in self.parts.items():
            for i, p in enumerate(f['pads']):
                if p['net']: self.nets.setdefault(p['net'], Net(p['net'])).pins.append((r, i))
        roles = {}
        for e in (intent or {}).get('roles') or []:
            if e.get('confirmed'):
                for n in e['nets']: roles.setdefault(n, set()).add(e['role'])
        self.roles = roles
        for r, f in self.parts.items(): f['nets'] = sorted({p['net'] for p in f['pads'] if p['net']}); f['cls'] = self._kind(r, f)
        for n in self.nets.values():
            leaf = n.name.rsplit('/', 1)[-1].upper(); ro = roles.get(n.name, ())
            n.ground = 'ground' in ro or not ro and hvdomains.ground_like(n.name)
            n.rail = not n.ground and ('power' in ro or not ro and bool(suggest._RAIL_HEAD.match(leaf) or suggest._RAIL_VOLT.match(leaf) or suggest._RAIL_ANY.search(leaf)))
        # a supply without a telling name: two or more bypass capacitors to ground at a pin that takes power
        for n in self.nets.values():
            if n.ground or n.rail or roles.get(n.name): continue
            caps = sum(self.parts[r]['cls'] == 'cap' and self.bypass(r) == n.name and (farads(self.parts[r]['value']) or 0) >= 1e-8 for r, _i in n.pins)
            power = any(self.parts[r]['pads'][i]['kind'].startswith('power') for r, i in n.pins)
            n.rail = caps >= 1 and power or caps >= 2 and len({r for r, _i in n.pins}) >= 4

    def _kind(self, r, f):
        pre = (_PREFIX.match(r) or [None, ''])[1].upper(); n = len(f['nets']); text = f['lib'] + ' ' + f['value']; two = len({p['num'] for p in f['pads'] if p['net']}) == 2
        if XTAL_LIB.search(text) or pre in ('Y', 'XTAL') : return 'crystal'
        if pre in ('J', 'P', 'CN', 'CON', 'USB', 'X', 'JP', 'H', 'BT') or 'connector' in f['lib'].lower(): return 'conn'
        if pre in ('SW', 'S', 'BTN', 'KEY', 'K', 'MX', 'ENC'): return 'switch'
        if two and pre == 'C': return 'cap'
        if two and pre == 'R': return 'res'
        if two and (pre == 'FB' or 'ferrite' in text.lower()): return 'bead'
        if two and pre == 'L': return 'ind'
        if ESD.search(text): return 'esd'
        if pre == 'TP': return 'test'
        if two and pre in ('D', 'LED', 'F', 'CR'): return 'diode' if pre != 'F' else 'fuse'
        if pre in ('Q', 'T') and n <= 4: return 'fet'
        if pre in ('U', 'IC', 'MOD', 'M', 'A') or len(f['pads']) >= 5: return 'ic'
        return 'other'

    def bypass(self, r):
        """The supply a two-pin part ties to ground, or None."""
        n = self.parts[r]['nets']
        if len(n) != 2: return None
        g = [hvdomains.ground_like(x) or 'ground' in self.roles.get(x, ()) for x in n]
        return n[g.index(False)] if sum(g) == 1 else None

    def pads(self, r, net): return [i for i, p in enumerate(self.parts[r]['pads']) if p['net'] == net]


def _num(r): return int((re.findall(r'\d+', r) or ['0'])[-1])


class _Finder:
    def __init__(self, P): self.P = P; self.ties = []; self.tied = {}; self.sep = []; self.host = {}; self.load = {}

    def tie(self, r, net, to, pad, mm, weight, why):
        """Pull r's pad on `net` to `to`'s pad."""
        P = self.P; mine = P.pads(r, net)
        if r == to or not mine: return False
        if r in self.tied and why not in ('crystal', 'switching inductor'): return False
        q = P.parts[to]['pads'][pad]
        self.ties.append({'part': r, 'pad': P.parts[r]['pads'][mine[0]]['num'], 'to': to, 'to_pad': q['num'], 'net': net, 'max_mm': mm, 'weight': weight, 'why': why})
        self.tied[r] = why; self.host.setdefault(r, to); self.load[(to, pad)] = self.load.get((to, pad), 0) + 1
        return True

    # -- crystals: at the pins that drive them, load capacitors at the crystal
    def crystals(self):
        P = self.P
        for y, f in P.parts.items():
            if f['cls'] != 'crystal': continue
            sig = [n for n in f['nets'] if not P.nets[n].ground and not P.nets[n].rail]; reach = []
            for n in sig:
                for r, i in P.nets[n].pins:
                    if P.parts[r]['cls'] == 'ic': reach.append((n, r, i))
                    elif P.parts[r]['cls'] == 'res':         # a series resistor in the drive line
                        for m in P.parts[r]['nets']:
                            if m not in sig: reach += [(n, a, i2) for a, i2 in P.nets[m].pins if P.parts[a]['cls'] == 'ic']
            if not reach: continue
            hosts = [r for _n, r, _i in reach]; ic = max(sorted(set(hosts)), key=hosts.count); done = set()
            for n, r, i in reach:
                if r == ic and n not in done: done.add(n); self.tie(y, n, r, i, 10, 20, 'crystal')
            for n in sig:
                for r, _i in P.nets[n].pins:
                    c = farads(P.parts[r]['value'])
                    if P.parts[r]['cls'] == 'cap' and P.bypass(r) == n and (c is None or c < 1e-9): self.tie(r, n, y, P.pads(y, n)[0], 4, 15, 'crystal load')
                    elif P.parts[r]['cls'] == 'res': self.tie(r, n, y, P.pads(y, n)[0], 6, 12, 'crystal series')
                    self.host[r] = ic if P.parts[r]['cls'] in ('cap', 'res') else self.host.get(r, ic)

    # -- switching regulators: loop parts at the pins of the loop
    def switchers(self):
        P = self.P
        for l, f in P.parts.items():
            if f['cls'] != 'ind' or len(f['nets']) != 2: continue
            for sw in f['nets']:
                n = P.nets[sw]
                if n.ground: continue
                at = [(r, i) for r, i in n.pins if P.parts[r]['cls'] in ('ic', 'fet')]
                named = [(r, i) for r, i in at if SW_FN.match(P.parts[r]['pads'][i]['fn'])]
                if not named and (n.rail or not at or len({r for r, _i in n.pins}) > 6 or any(P.parts[r]['cls'] == 'conn' for r, _i in n.pins)): continue
                ic, pad = (named or at)[0]
                if not named and not any(P.parts[r]['cls'] in ('diode', 'fet', 'cap') for r, _i in n.pins if r != ic): continue
                far = next(x for x in f['nets'] if x != sw)
                self.tie(l, sw, ic, pad, 5, 20, 'switching inductor')
                for r, _i in n.pins:                                              # catch diode, boot capacitor
                    k = P.parts[r]['cls']
                    if r in (ic, l): continue
                    if k == 'diode' or k == 'fet': self.tie(r, sw, ic, pad, 5, 18, 'switching diode' if k == 'diode' else 'switching transistor')
                    elif k == 'cap':
                        o = next((x for x in P.parts[r]['nets'] if x != sw), None)
                        if o and P.pads(ic, o) and not P.nets[o].ground: self.tie(r, o, ic, P.pads(ic, o)[0], 4, 16, 'boot capacitor')
                vin = [(p['net'], i) for i, p in enumerate(P.parts[ic]['pads']) if p['net'] and p['net'] not in (sw,) and not P.nets[p['net']].ground
                       and (re.match(r'^P?V?IN\d*$', p['fn'], re.I) or not p['fn'] and P.nets[p['net']].rail)]
                if vin: self._caps(vin[0][0], ic, vin[0][1], 3, 4, 18, 'regulator input')
                boost = any(x == far for x, _i in vin)                             # the inductor feeds from the input: the output is past the diode
                out = far
                if boost:
                    out = next((x for r, _i in n.pins if P.parts[r]['cls'] == 'diode' for x in P.parts[r]['nets'] if x != sw), None)
                if out and not P.nets[out].ground: self._caps(out, l if not boost else ic, None, 3, 6, 14, 'regulator output')
                self._feedback(ic, [l])

    def _feedback(self, ic, noisy):
        P = self.P
        for i, p in enumerate(P.parts[ic]['pads']):
            if p['net'] and FB_FN.match(p['fn']) and not P.nets[p['net']].ground and not P.nets[p['net']].rail:   # on a rail: a fixed output, no divider
                near = sorted({r for r, _i in P.nets[p['net']].pins if r != ic and P.parts[r]['cls'] in ('res', 'cap')})
                if len(near) > 4: continue
                for r in near: self.tie(r, p['net'], ic, i, 4, 14, 'feedback divider')
                if near and noisy: self.sep.append({'a': sorted(near), 'b': sorted(noisy), 'mm': 4, 'soft': True, 'why': 'feedback away from the switching node'})

    def _caps(self, net, to, pad, most, mm, weight, why):
        """The smallest capacitors on a net first: they carry the fastest edges."""
        P = self.P
        c = sorted((farads(P.parts[r]['value']) or 1e-6, _num(r), r) for r, _i in P.nets[net].pins if P.parts[r]['cls'] == 'cap' and P.bypass(r) == net and r not in self.tied)
        near = [x for x in c if P.parts[x[2]]['sheet'] == P.parts[to]['sheet']] or c
        # the closest numbers were drawn next to it
        if len({r for r, _i in P.nets[net].pins if P.parts[r]['cls'] == 'ic'}) > 3: most = min(most, 1)     # a rail with many users: their capacitors are not the regulator's
        near = sorted(sorted(near, key=lambda x: abs(x[1] - _num(to)))[:most])
        for _f, _n, r in near:
            i = pad if pad is not None else (P.pads(to, net) or [None])[0]
            if i is not None: self.tie(r, net, to, i, mm if (_f or 0) < 4e-6 else mm * 2, weight if (_f or 0) < 4e-6 else max(6, weight - 6), why)

    # -- linear regulators
    def linear(self):
        P = self.P
        for u, f in P.parts.items():
            if f['cls'] != 'ic' or len(f['pads']) > 10: continue
            fn = {p['fn'].upper(): i for i, p in enumerate(f['pads']) if p['net'] and p['fn']}
            i = next((fn[k] for k in ('VIN', 'IN', 'VI', 'INPUT') if k in fn), None); o = next((fn[k] for k in ('VOUT', 'OUT', 'VO', 'OUTPUT', 'VOUT_2') if k in fn), None)
            if i is None or o is None or any(SW_FN.match(k) for k in fn): continue
            for k, why in ((i, 'regulator input'), (o, 'regulator output')):
                if not P.nets[f['pads'][k]['net']].ground: self._caps(f['pads'][k]['net'], u, k, 2, 5, 14, why)
            self._feedback(u, [])

    # -- supply bypass: every chip gets its capacitors, its supply pins in turn
    def decaps(self):
        P = self.P
        for net, n in P.nets.items():
            if n.ground: continue
            caps = [r for r in dict.fromkeys(r for r, _i in n.pins) if P.parts[r]['cls'] == 'cap' and P.bypass(r) == net and r not in self.tied]
            small = [r for r in caps if (farads(P.parts[r]['value']) or 1e-7) <= 1.01e-6 and (farads(P.parts[r]['value']) or 1e-7) >= 0.99e-9]
            if not (n.rail or any(P.parts[r]['pads'][i]['kind'].startswith('power') or SUPPLY_FN.match(P.parts[r]['pads'][i]['fn']) for r, i in n.pins if P.parts[r]['cls'] == 'ic')): 
                # not a supply: a filter capacitor belongs to the pin it filters
                for r in caps:
                    at = [(a, i) for a, i in n.pins if P.parts[a]['cls'] == 'ic']
                    if len({a for a, _i in at}) == 1: self.tie(r, net, at[0][0], at[0][1], 5, 10, 'filter capacitor')
                continue
            pins = {}
            for a, i in n.pins:
                if P.parts[a]['cls'] == 'ic' and not CARRIER.search(P.parts[a]['lib'] + ' ' + P.parts[a]['value']): pins.setdefault(a, []).append(i)
            if not pins: continue
            for r in sorted(small, key=_num):
                s = P.parts[r]['sheet']; best = None
                for a, ii in pins.items():
                    supply = [i for i in ii if P.parts[a]['pads'][i]['kind'].startswith('power')] or ii
                    i = min(supply, key=lambda i: (self.load.get((a, i), 0), i)); have = sum(self.load.get((a, k), 0) for k in ii)
                    # own sheet first; every chip one before any gets its second; then by free supply pins; then drawn close
                    key = (P.parts[a]['sheet'] != s, have > 0, have / len(supply) if have else 0, abs(_num(a) - _num(r)), a)
                    if best is None or key < best[0]: best = (key, a, i)
                self.tie(r, net, best[1], best[2], 3, 12, 'decoupling')
            for r in caps:                                                           # bulk: near where the supply enters
                if r in self.tied: continue
                src = [(a, i) for a, i in n.pins if P.parts[a]['cls'] == 'ic' and re.match(r'^V?(OUT|O)\d*$', P.parts[a]['pads'][i]['fn'], re.I)] or [(a, i) for a, i in n.pins if P.parts[a]['cls'] in ('conn', 'ind')]
                src = src or [(a, ii[0]) for a, ii in pins.items()]
                a, i = min(src, key=lambda x: (P.parts[x[0]]['sheet'] != P.parts[r]['sheet'], abs(_num(x[0]) - _num(r)), x)); self.tie(r, net, a, i, 10, 6, 'bulk capacitor')

    # -- protection parts at the connector they protect
    def protection(self):
        P = self.P
        for d, f in P.parts.items():
            if f['cls'] != 'esd': continue
            best = {}
            for n in f['nets']:
                if P.nets[n].ground: continue
                for r, i in P.nets[n].pins:
                    if P.parts[r]['cls'] == 'conn': best.setdefault(r, []).append((n, i))
            if best:
                r = max(sorted(best), key=lambda k: len(best[k])); sig = [x for x in best[r] if not P.nets[x[0]].rail] or best[r]
                for n, i in sig[:2]:
                    self.tied.pop(d, None); self.tie(d, n, r, i, 8, 14, 'protection at the connector')

    # -- everything small that is left: to the chip it reaches through the fewest small parts
    def groups(self):
        P = self.P; main = [r for r, f in P.parts.items() if f['cls'] == 'ic' or f['cls'] == 'conn' and len(f['nets']) >= 3]
        small = {r for r, f in P.parts.items() if f['cls'] in ('cap', 'res', 'ind', 'bead', 'diode', 'fuse', 'fet', 'crystal', 'esd', 'other') and len(f['nets']) <= 4}
        dist = {r: (0.0, r) for r in main}; q = [(0.0, r, r) for r in sorted(main)]; heapq.heapify(q)
        while q:
            d, r, root = heapq.heappop(q)
            if dist.get(r, (9e9,))[0] < d or r not in small and r != root: continue
            for n in P.parts[r]['nets']:
                N = P.nets[n]; k = len({a for a, _i in N.pins})
                if N.ground or N.rail and k >= 4 or k > 12: continue
                step = (1.0 if k == 2 else 1.6 if k <= 4 else 3.0) * (0.8 if P.parts[r]['cls'] == 'res' else 1.0)
                for a in sorted({a for a, _i in N.pins}):
                    if a not in small: continue
                    e = d + step + (1.5 if P.parts[a]['sheet'] != P.parts[root]['sheet'] else 0) + (0.7 if P.parts[root]['cls'] == 'conn' else 0)
                    if e < dist.get(a, (9e9,))[0] - 1e-9: dist[a] = (e, root); heapq.heappush(q, (e, a, root))
        def top(r, seen=()):
            h = self.host.get(r)
            return r if h is None or h in seen else top(h, seen + (r,))
        out = {}
        for r in sorted(small):
            h = top(r) if r in self.host else dist.get(r, (0, None))[1]
            if h in small and h in dist: h = dist[h][1]
            if h and h != r: out.setdefault(h, []).append(r)
        return [{'name': h, 'refs': [h] + sorted(v, key=lambda r: (_PREFIX.match(r) and _PREFIX.match(r)[1], _num(r))), 'why': 'parts that serve %s' % h} for h, v in sorted(out.items())]


def rule_mm(v):
    try: v = float(v)
    except (TypeError, ValueError): return None
    return v if v > 0 else None


def propose(board, intent=None, rules=None):
    """The constraints of one board.  `intent` is the design intent's data,
    `rules` the AIRule fields of each part's footprint: {ref: {name: value}}."""
    P = Parts(board, intent); f = _Finder(P); intent = intent or {}; pl = intent.get('placement') or {}; notes = []
    for e in pl.get('decap_assign') or []:                # said by the user: before anything is found
        c, u = P.parts.get(e['cap']), P.parts.get(e['ic'])
        if not c or not u: notes.append('decoupling %s for %s: not on the board' % (e['cap'], e['ic'])); continue
        i = next((i for i, p in enumerate(u['pads']) if p['net'] and p['net'] in c['nets'] and not P.nets[p['net']].ground and (not e.get('pin') or p['num'] == e['pin'])), None)
        if i is None: notes.append('decoupling %s for %s: they share no supply' % (e['cap'], e['ic'])); continue
        f.tie(e['cap'], u['pads'][i]['net'], e['ic'], i, e.get('max_mm') or 3, 20, 'design intent')
    f.crystals(); f.switchers(); f.linear(); f.protection(); f.decaps()
    for t in f.ties:
        mm = rule_mm(((rules or {}).get(t['to']) or {}).get('AIRuleDecapMm'))
        if mm and t['why'] == 'decoupling': t.update(max_mm=mm, weight=18, why='decoupling, library rule')
    clusters = f.groups(); said = {}
    for e in pl.get('clusters') or []:
        for r in e['refs']: said[r] = e['name']
    clusters = [dict(c, refs=[r for r in c['refs'] if r not in said]) for c in clusters]
    clusters = [{'name': e['name'], 'refs': list(e['refs']), 'why': 'design intent'} for e in pl.get('clusters') or []] + [c for c in clusters if len(c['refs']) > 1]
    sep = [{'a': list(e['a']), 'b': list(e['b']), 'mm': e['mm'], 'why': 'design intent'} for e in pl.get('separations') or []] + f.sep
    anchors = [{'ref': e['ref'], 'why': 'design intent'} for e in pl.get('anchors') or []]
    rooms = [{k: e[k] for k in ('name', 'refs', 'rect', 'side') if k in e} for e in pl.get('rooms') or []]
    if P.twice: notes.append('used by more than one part, so left alone: ' + ', '.join(sorted(P.twice)[:12]))
    return {'version': VERSION, 'anchors': anchors, 'ties': f.ties, 'clusters': clusters, 'separations': sep, 'rooms': rooms, 'notes': notes}


def measure(board, spec):
    """How far each tie's two pads are apart on a board: [(tie, mm)]."""
    b = kicad_text.Board(board) if isinstance(board, str) else board; by = b.by_ref(); out = []
    for t in spec['ties']:
        f, g = by.get(t['part']), by.get(t['to'])
        if not f or not g: continue
        a = [p for p in f['pads'] if p['num'] == t['pad'] and p['net'] == t['net']]; c = [p for p in g['pads'] if p['num'] == t['to_pad'] and p['net'] == t['net']]
        if a and c: out.append((t, min(math.hypot(p['x'] - q['x'], p['y'] - q['y']) for p in a for q in c)))
    return out
