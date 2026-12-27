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
"""Write a design intent into KiCad's own files.

The board, project and rules go to a working copy; the user's files are
only read.  What KiCad 10 can hold and check goes in natively:

    impedance, pairs     netclasses, per-layer width and gap rules
    length groups        length / skew rules, tuning profiles for ps
    high voltage         netclass clearance and creepage rules
    quiet, keepouts      rule areas
    clock / aggressor    track-to-track spacing rules
    Kelvin, hot loop     via count rules
    thermal pads         via fill and cap rules
    placement            locks, groups, component classes, rooms, courtyard gaps
    fab profile          the project's minimum values and pad rules
    stackup preset       the board's stackup

Everything written carries an AIR- name (netclasses AI-IMP-, AI-DIFF-,
AI-HV-, AI-LEN-), so a second run removes it first and writes the same
thing again.  The board is edited as text: what is not ours stays byte
for byte.  A user's own rules come after ours in the rules file, and
KiCad takes the last rule that matches.

KiCad takes ONE rule per kind of limit, and a custom rule replaces the
netclass and the board minimum.  So nothing here may be weaker, or a
milder severity, than what it replaces: spacing is a physical_clearance,
which KiCad checks beside the clearance and not in place of it; widths
and pads keep the board's own minimum as an error."""
import copy, hashlib, json, math, os, re, shutil, time, uuid

from . import fabs, hvdomains, intent as intent_mod, kicad_text as K, linesize, quietnets
from .engineview import is_named_pair
from .markings import DEFAULT_TOL_PCT
from .netclasses import _nc_add, _nc_effective, _nc_label, _nc_open

OWN = 'AIR-'
CLASS_PREFIXES = ('AI-IMP-', 'AI-DIFF-', 'AI-HV-', 'AI-LEN-')
BEGIN, END = '# AIR-BEGIN written from the design intent; edit it there', '# AIR-END'
_NS = uuid.UUID('a17a0000-0000-5000-8000-000000000000')
_PS_PER_MM = 1e9 / 299792458.0          # in vacuum
_AS = 1e6                               # KiCad keeps delay in attoseconds per mm


def _uid(*parts): return str(uuid.uuid5(_NS, '/'.join(map(str, parts))))


_BAD = re.compile(r'[\'"\\*?\x00-\x1f\x7f]|\$\{')   # what a rule cannot quote, a wildcard, or a variable


def _safe(name): return bool(name) and not _BAD.search(name)


def _clean(name): return _BAD.sub('_', str(name))


def _ours(text, kind, a, z):
    """Did we write this zone or group?  By our name and our kind of id
    (KiCad gives its own objects version 4 ids)."""
    m = re.search(r'\(name "%s' % OWN if kind == 'zone' else r'^\(group "%s' % OWN, text[a:z]); i = re.search(r'\(uuid "?([0-9a-fA-F-]{36})', text[a:z])
    return bool(m and i and i.group(1)[14] == '5')


def _n(v): return ('%.4f' % v).rstrip('0').rstrip('.')


def _is(nets, who='A'): return '(%s)' % ' || '.join("%s.NetName == '%s'" % (who, n) for n in nets)


class Writer:
    def __init__(self, board_text, project, dru_text, intent):
        self.text, self.pro, self.dru = board_text, copy.deepcopy(project) if isinstance(project, dict) else {}, dru_text or ''
        self.it = intent
        self.done, self.skipped, self.notes, self.rules, self.ranks, self.lined = [], [], [], [], {}, {}
        self.written = dict((intent.data.get('written') or {}))
        self.edits, self.zones, self.groups = [], [], []

    def skip(self, what, why): self.skipped.append({'what': what, 'why': why})

    def ok(self, what, how): self.done.append({'what': what, 'how': how})

    def rule(self, name, constraint, condition=None, layer=None, severity=None, rank=0):
        """rank: KiCad takes the last rule that matches, so of two rules
        that can meet on the same items the stricter has the higher one."""
        s = '(rule %s' % K.quote(OWN + _clean(name))
        if severity: s += '\n  (severity %s)' % severity
        if layer: s += '\n  (layer %s)' % K.quote(layer)
        for c in [constraint] if isinstance(constraint, str) else constraint: s += '\n  (constraint %s)' % c
        if condition: s += '\n  (condition %s)' % K.quote(condition)
        self.rules.append(s + ')\n'); self.ranks[s + ')\n'] = rank

    # -------------------------------------------------- take ours out
    def strip(self):
        """The three files as they were before any earlier write."""
        w = self.written; b = K.Board(self.text); edits = []
        for kind in ('zone', 'group'):
            for a, z in b.spans(kind):
                if _ours(self.text, kind, a, z): edits.append(K.drop_span(self.text, a, z))
        for f in b.footprints if w.get('locked') else []:
            if f['ref'] in w['locked'] and f['locked']:
                a, z = f['span']
                m = re.search(r'\(locked yes\)', self.text[a:z])
                if m: edits.append(K.drop_span(self.text, a + m.start(), a + m.end()))
        for v in b.vias if w.get('vias') else []:
            if [round(v['x'], 4), round(v['y'], 4)] in w['vias']:
                a, z = v['span']
                for k, s, e in K.children(self.text, a, z):
                    if k in ('capping', 'filling', 'covering', 'plugging', 'tenting'): edits.append(K.drop_span(self.text, s, e))
        if w.get('stackup_before') is not None:
            s = K.stackup_span(self.text)
            if s: edits.append((*s, w['stackup_before']) if w['stackup_before'] else K.drop_span(self.text, *s))
            if w.get('thickness_before'): self._thickness(b, w['thickness_before'], edits)
        self.text = K.replace_spans(self.text, edits)
        for p in CLASS_PREFIXES: self._classes(p)
        tp = self.pro.get('tuning_profiles')
        if isinstance(tp, dict):
            tp['tuning_profiles_impedance_geometric'] = [e for e in tp.get('tuning_profiles_impedance_geometric') or [] if not str(e.get('profile_name', '')).startswith(OWN)]
        cc = self.pro.get('component_class_settings')
        if isinstance(cc, dict): cc['assignments'] = [e for e in cc.get('assignments') or [] if not str(e.get('component_class', '')).startswith(OWN)]
        r = self._minima()
        for k, (before, ours) in (w.get('rules') or {}).items():
            if r.get(k) == ours:           # a value the user changed since is theirs
                if before is None: r.pop(k)
                else: r[k] = before
        dru = re.sub(r'%s\r?\n.*?%s(?:\r?\n)?' % (re.escape(BEGIN), re.escape(END)), '', self.dru, flags=re.S)
        if dru != self.dru: self.dru = '' if re.fullmatch(r'\s*\(version 1\)\s*', dru) else dru
        self.written = {}

    def _thickness(self, b, value, edits):
        g = b.spans('general')
        if g:
            m = re.compile(r'\(thickness [^)]*\)').search(self.text, g[0][0], g[0][1])
            if m: edits.append((m.start(), m.end(), '(thickness %s)' % value))

    def _minima(self):
        return self.pro.setdefault('board', {}).setdefault('design_settings', {}).setdefault('rules', {})

    def _classes(self, prefix):
        """This project's net settings without our `prefix` classes."""
        ns = self.pro.get('net_settings')
        if not isinstance(ns, dict) and prefix != 'new': return None
        self.pro, ns = _nc_open(self.pro, None if prefix == 'new' else prefix)
        return ns

    def _add_class(self, base, nets, change):
        """One class per set of values the nets have now (#325)."""
        ns = self._classes('new'); groups = []; names = []
        for net in nets:
            v = _nc_effective(ns, net); change(v)
            for vals, members in groups:
                if vals == v: members.append(net); break
            else: groups.append((v, [net]))
        for v, members in groups: names.append(_nc_add(ns, base, v, members))
        return names

    # -------------------------------------------------- build
    def run(self):
        self.strip()
        self.b = K.Board(self.text); self.refs = self.b.by_ref(); self.nets = self.b.nets(); self.same_name = {}
        for n in self.nets: self.same_name.setdefault(n.lower(), []).append(n)
        self.fab(); self.stackup()
        # sizes come from the stackup the board ends up with
        self.copper = K.Board(self.text).copper_model() if not self.edits else K.Board(K.replace_spans(self.text, self.edits)).copper_model()
        self.v1 = self.it.markings_dict()
        self.impedance(); self.pairs(); self.lengths(); self.hv(); self.quiet(); self.spacing(); self.kelvin(); self.loops()
        self.thermal(); self.via_in_pad(); self.placement()
        return self.finish()

    def for_route(self):
        """Only what the router needs and the board may lack: keepouts,
        the stackup preset and the fab's minimum values.  Safe to repeat on
        a board that already has them."""
        b = K.Board(self.text)
        self.text = K.replace_spans(self.text, [K.drop_span(self.text, a, z) for a, z in b.spans('zone') if '(name "%sKEEPOUT-' % OWN in self.text[a:z] and _ours(self.text, 'zone', a, z)])
        self.b = K.Board(self.text); self.fab()
        # of the pad rules only the hole to copper distance is the router's
        # to keep; the constrained copy checks the other two
        self.rules = [r for r in self.rules if 'pad_hole_clearance' in r and r not in self.dru.replace('\r\n', '\n')]
        st = fabs.stackup(self.it.get('stackup_ref').get('id') or '')
        if st and K.copper_model(K.stackup_entries(self.text), len(self.b.copper)) != K.copper_model(K.stackup_entries(K.stackup_text(st)), len(self.b.copper)): self.stackup()
        self.keepouts(self.it.data.get('placement') or {})
        return self.finish()

    def mark_vias(self):
        """Give the vias that sit in pads their protection (after routing)."""
        self.b = K.Board(self.text); self.refs = self.b.by_ref(); self.via_in_pad()
        return self.finish()

    def usable(self, what, nets):
        """Nets that are on the board and can be named in a rule."""
        out = []
        for n in nets:
            if n not in self.nets: self.skip(what, 'net %s is not on the board' % n)
            elif not _safe(n): self.skip(what, 'KiCad rules cannot name the net %s' % n)
            else:
                out.append(n)
                for o in sorted(self.same_name.get(n.lower(), ())):
                    if o != n: self.notes.append('%s: KiCad rules do not tell %s from %s (upper and lower case), so they also hold for %s' % (what, n, o, o))
        return out

    def fab(self):
        fp = self.it.get('fab_profile')
        if not fp: return
        lim = fabs.with_overrides(fp, len(self.b.copper))
        if not lim: self.skip('fab profile', 'no limits known for %r with %d copper layers' % (fp['id'], len(self.b.copper))); return
        r, kept, log = self._minima(), [], {}
        for k in fabs.RULES:
            if k not in lim: continue
            if fabs.board_min(r, k) >= lim[k] - 1e-9: kept.append(k); continue
            log[k] = [r.get(k), lim[k]]; r[k] = lim[k]
        if log: self.written['rules'] = log
        for k, con in (('pad_annular', 'annular_width'), ('pad_hole_clearance', 'hole_clearance'), ('pad_hole_to_hole', 'hole_to_hole')):
            if k in lim and lim[k] > fabs.board_min(r, k) + 1e-9: self.rule('FAB-' + k, '%s (min %smm)' % (con, _n(lim[k])), "A.Type == 'Pad' && A.isPlated()" + (" && B.Type == 'Pad' && B.isPlated()" if con == 'hole_to_hole' else ''))
        self.ok('fab profile %s' % fp['id'], '%d minimum values raised, %d already as strict' % (len(log), len(kept)))

    def stackup(self):
        ref = self.it.get('stackup_ref')
        if ref.get('source') != 'preset': return
        st = fabs.stackup(ref['id'])
        if not st: self.skip('stackup', 'unknown preset %r' % ref['id']); return
        if fabs.n_copper(st) != len(self.b.copper):
            self.skip('stackup', '%s has %d copper layers, the board %d' % (st['name'], fabs.n_copper(st), len(self.b.copper))); return
        new = K.stackup_text(st); at = K.stackup_span(self.text); edits = []
        if at:
            i, j = at; self.written['stackup_before'] = self.text[i:j]; edits.append((i, j, new))
        else:
            s = self.b.spans('setup')
            if not s: self.skip('stackup', 'the board file has no setup section'); return
            self.written['stackup_before'] = ''; at = s[0][0] + len('(setup'); edits.append((at, at, '\n\t\t' + new))
        g = self.b.spans('general')
        m = re.compile(r'\(thickness ([^)]*)\)').search(self.text, g[0][0], g[0][1]) if g else None
        if m: self.written['thickness_before'] = m.group(1); self._thickness(self.b, '%g' % K.stackup_thickness(st), edits)
        self.edits += edits
        self.ok('stackup', st['name'])

    def _layers(self, entry, nets):
        """Copper layers a net may use: the marking's, else all."""
        want = entry.get('layers')
        return [c for c in self.copper or [] if not want or c['name'] in want]

    def _profile(self, name, kind, ohm, rows, timed=False):
        if not rows: return
        tp = self.pro.setdefault('tuning_profiles', {}); tp.setdefault('meta', {'version': 0})
        idx = [c['name'] for c in self.copper]; out = []
        for c, w, gap, eps in rows:
            k = idx.index(c['name']); up = idx[k - 1] if k else None; dn = idx[k + 1] if k + 1 < len(idx) else None
            out.append({'signal_layer': c['name'], 'top_reference_layer': up or 'UNDEFINED', 'bottom_reference_layer': dn or 'UNDEFINED',
                        'width': int(round(w * 1e6)), 'diff_pair_gap': int(round((gap or 0) * 1e6)),
                        'delay': int(round(_PS_PER_MM * math.sqrt(eps or 1.0) * _AS))})
        eps = max((r[3] or 1.0 for r in rows), default=1.0)
        tp.setdefault('tuning_profiles_impedance_geometric', []).append(
            {'profile_name': name, 'type': kind, 'target_impedance': float(ohm), 'enable_time_domain_tuning': bool(timed), 'layer_entries': out,
             'via_prop_delay': int(round(_PS_PER_MM * math.sqrt(eps) * _AS)), 'via_overrides': []})

    def _timed(self, nets):
        """Is any of these nets matched by delay?"""
        pairs = {p['name']: p['nets'] for p in self.v1.get('differential') or []}
        return any(_by_delay(g) and set(g.get('nets') or pairs.get(g.get('pair')) or []) & set(nets)
                   for g in self.v1.get('length_groups') or [])

    def impedance(self):
        groups = {}
        for e in self.v1.get('impedance') or []:
            key = json.dumps({k: e.get(k) for k in ('z0_ohm', 'freq_hz', 'dk', 'model', 'gap_mm', 'mask', 'layers', 'tol_pct')}, sort_keys=True)
            groups.setdefault(key, (e, []))[1].append(e['net'])
        used = set()
        for e, nets in groups.values():
            what = '%g ohm on %s' % (e['z0_ohm'], ', '.join(nets))
            nets = self.usable(what, nets)
            if not nets: continue
            if not self.copper: self.skip(what, 'the board has no stackup, so no width can be worked out'); continue
            tol = (e.get('tol_pct') or DEFAULT_TOL_PCT) / 100.0; rows = []; bands = []
            for c in self._layers(e, nets):
                r = linesize.layer_width(e, c, len(self.copper))
                if not r.get('width_mm'): continue
                w = r['width_mm']; lo = linesize.layer_width(dict(e, z0_ohm=e['z0_ohm'] * (1 + tol)), c, len(self.copper)).get('width_mm') or w
                hi = linesize.layer_width(dict(e, z0_ohm=e['z0_ohm'] * (1 - tol)), c, len(self.copper)).get('width_mm') or w
                rows.append((c, w, None, r.get('eps_eff'))); bands.append((c['name'], min(lo, w), w, max(hi, w)))
            if not rows: self.skip(what, 'no layer of this stackup gives the impedance'); continue
            self._write_line('%gR' % e['z0_ohm'], 0, e['z0_ohm'], nets, rows, bands, used, what)

    def pairs(self):
        groups = {}; used = set()
        for p in self.v1.get('differential') or []:
            key = json.dumps({k: p.get(k) for k in ('zdiff_ohm', 'freq_hz', 'dk', 'gap_mm', 'width_mm', 'layers', 'tol_pct')}, sort_keys=True)
            groups.setdefault(key, (p, []))[1].extend(p['nets'])
        for p, nets in groups.values():
            what = '%g ohm pair on %s' % (p['zdiff_ohm'], ', '.join(nets))
            nets = self.usable(what, nets)
            if not nets: continue
            if not self.copper: self.skip(what, 'the board has no stackup, so no width can be worked out'); continue
            tol = (p.get('tol_pct') or DEFAULT_TOL_PCT) / 100.0; rows = []; bands = []
            for c in self._layers(p, nets):
                r = linesize.diff_layer(p, c, len(self.copper))
                if not r.get('width_mm'): continue
                w, g = r['width_mm'], r['gap_mm']; ends = []
                for f in (1 + tol, 1 - tol):
                    x = linesize.diff_layer(dict(p, zdiff_ohm=p['zdiff_ohm'] * f, gap_mm=g, width_mm=None), c, len(self.copper))
                    ends.append(x.get('width_mm') or w)
                rows.append((c, w, g, r.get('eps_eff') or r.get('eps_eff_odd') or self._eps(c)))
                bands.append((c['name'], min(ends + [w]), w, max(ends + [w])))
            if not rows: self.skip(what, 'no layer of this stackup gives the impedance'); continue
            self._write_line('%gR' % p['zdiff_ohm'], 1, p['zdiff_ohm'], nets, rows, bands, used, what)

    def _eps(self, c):
        d = [x for x in (c.get('diel_above'), c.get('diel_below')) if x and x.get('er')]
        if not d: return 4.0
        er = d[0]['er'] if len(d) == 1 else sum(x['er'] for x in d) / len(d)
        return er if c['class'] == 'inner' else (er + 1) / 2 + 0.1 * (er - 1)

    def _write_line(self, label, kind, ohm, nets, rows, bands, used, what):
        base = ('AI-DIFF-' if kind else 'AI-IMP-') + label; tag = ('DIFF-' if kind else 'Z-') + label; k = 2
        while tag in used: tag = '%s-%d' % (('DIFF-' if kind else 'Z-') + label, k); k += 1
        used.add(tag)
        for n in nets:
            if n in self.lined: self.notes.append('%s: %s is also marked as %s; KiCad checks the last one, the report checks both' % (what, n, self.lined[n]))
            else: self.lined[n] = what.split(' on ')[0]
        self._profile(OWN + tag, kind, ohm, rows, self._timed(nets))
        _c, w, g, _e = rows[0]
        if kind:
            wide = max([float(_nc_effective(self._classes('new'), n).get('clearance') or 0) for n in nets])
            if wide > g + 1e-6: self.notes.append('%s: between the two halves KiCad now uses the pair\'s gap of %s mm, not the netclass clearance of %s mm' % (what, _n(g), _n(wide)))
        def change(v):
            v['track_width'] = round(w, 4); v['tuning_profile'] = OWN + tag
            if kind: v['diff_pair_width'] = round(w, 4); v['diff_pair_gap'] = round(g, 4)
        self._add_class(base, nets, change)
        cond = _is(nets); least = fabs.board_min(self._minima(), 'min_track_width')
        for (layer, lo, w, hi), row in zip(bands, rows):
            if w >= least: lo = max(lo, least)
            # a narrower neck at a pad is normal, so these are warnings
            self.rule('%s-%s' % (tag, layer), 'track_width (min %smm) (opt %smm) (max %smm)' % (_n(math.floor(lo * 1e4) / 1e4), _n(w), _n(math.ceil(hi * 1e4) / 1e4)),
                      cond, layer, 'warning')
            if kind:
                self.rule('%s-gap-%s' % (tag, layer), 'diff_pair_gap (min %smm) (opt %smm) (max %smm)' % (_n(row[2] * .8), _n(row[2]), _n(row[2] * 1.2)),
                          cond + " && A.inDiffPair('*')", layer, 'warning')
        # below the board's own minimum it is still what KiCad says it is
        if least > 0: self.rule('FLOOR-' + tag, 'track_width (min %smm)' % _n(least), '%s && A.Width < %smm' % (cond, _n(least)))
        self.ok(what, ', '.join('%s %s mm%s' % (r[0]['name'], _n(r[1]), ' gap %s mm' % _n(r[2]) if r[2] else '') for r in rows))

    def lengths(self):
        pairs = {p['name']: p['nets'] for p in self.v1.get('differential') or []}
        xn = {x['name']: x['nets'] for x in self.it.get('xnets')}; grouped = {}
        for g in self.it.get('rf').get('length_groups') or []:
            what = 'length group %s' % g['name']; nets = g.get('nets') or pairs.get(g.get('pair')) or []
            if set(nets) & (set(xn) | {n for v in xn.values() for n in v}): self.skip(what, 'it matches extended nets; KiCad measures each net alone, so the plugin checks it'); continue
            nets = self.usable(what, nets)
            if len(nets) < 2: continue
            for n in nets:
                if n in grouped: self.notes.append('%s: %s is also in %s; KiCad checks a net in one group only, the report checks both' % (what, n, grouped[n]))
                else: grouped[n] = g['name']
            ps = _by_delay(g); tol = g['tolerance_ps'] if ps else g['tolerance_mm']; u = 'ps' if ps else 'mm'
            if g['target_mode'] == 'longest' and not ps and g.get('tolerance_ps') is not None: self.notes.append('%s: KiCad checks the %s mm; the report also checks the %s ps' % (what, _n(tol), _n(g['tolerance_ps'])))
            if ps:
                bare = [n for n in nets if not str(_nc_effective(self._classes('new'), n).get('tuning_profile') or '').startswith(OWN)]
                if not self.copper: self.skip(what, 'a match in ps needs a stackup'); continue
                if bare:
                    name = '%sDELAY-%s' % (OWN, _nc_label('', g['name'], 'G'))
                    self._profile(name, 0, 0, [(c, 0.0, None, self._eps(c)) for c in self.copper], True)
                    self._add_class(_nc_label('AI-LEN-', g['name'], 'G'), bare, lambda v: v.update(tuning_profile=name))
            if g['target_mode'] == 'longest': con = 'skew (max %s%s)' % (_n(tol), u)
            else: con = 'length (min %s%s) (opt %s%s) (max %s%s)' % (_n(max(g['target_value'] - tol, 0)), u, _n(g['target_value']), u, _n(g['target_value'] + tol), u)
            self.rule('LEN-' + g['name'], con, _is(nets))
            self.ok(what, con)

    def hv(self):
        doms = self.v1.get('hv_domains') or []; every = [n for d in doms for n in d['nets']]
        rest = {'name': 'the rest of the board', 'nets': None, 'peak_v': 0.0, 'voltage_v': 0.0, 'coating': 'uncoated', 'altitude_m': max([float(d.get('altitude_m') or 0) for d in doms] or [0])}
        for i, d in enumerate(doms):
            what = 'HV domain %s' % d['name']; nets = self.usable(what, d['nets'])
            if not nets: continue
            req = round(max(hvdomains.worst_pair_req_mm(d, doms), d.get('min_clearance_mm') or 0.0), 4)
            if req > 0:
                self._add_class(_nc_label('AI-HV-', d['name'], 'DOMAIN'), nets, lambda v: v.update(clearance=max(req, float(v.get('clearance') or 0))))
            n = 0
            for o in doms[i + 1:] + [rest]:
                dv = hvdomains.pair_delta_v(d, o)
                gap = max(hvdomains.pair_required_symmetric_mm(dv, True, d, o, True)[0] if dv > 0 else 0.0, d.get('min_creepage_mm') or 0.0, o.get('min_creepage_mm') or 0.0)
                if gap <= 0: continue
                if o is rest:
                    cond = _is(nets) + " && B.NetName != ''" + ''.join(" && B.NetName != '%s'" % x for x in every if _safe(x))
                else:
                    on = [x for x in o['nets'] if x in self.nets and _safe(x)]
                    if not on: continue
                    cond = _is(nets) + ' && ' + _is(on, 'B')
                self.rule('HV-%s-%s' % (d['name'], 'REST' if o is rest else o['name']), 'creepage (min %smm)' % _n(gap), cond, rank=gap); n += 1
            self.ok(what, 'clearance %s mm, %d creepage rules' % (_n(req), n))

    def quiet(self):
        by = {}
        for f in self.b.footprints:
            for p in f['pads']: by.setdefault(p['net'], []).append(p)
        for i, e in enumerate(self.v1.get('quiet') or []):
            cfg = quietnets.resolve(e); iso = cfg['isolation_mm']; what = 'quiet area %s' % cfg['name']
            if e.get('ref'):
                ps = (self.refs.get(e['ref']) or {}).get('pads') or []; nets = {p['net'] for p in ps if p['net']}
                bx = [K.pad_box(p, iso) for p in ps]; boxes = [_union(bx)] if bx else []
            else: nets, boxes = {e['net']}, []
            boxes += [K.pad_box(p, iso) for n in sorted(nets) if not e.get('ref') or not hvdomains.ground_like(n) for p in by.get(n, [])]
            if not boxes: self.skip(what, 'its part or net is not on the board'); continue
            allow = sorted(nets | set(cfg['allow_nets']) | ({cfg['guard_net']} if cfg.get('guard_net') else set()) | {n for n in self.nets if hvdomains.ground_like(n)})
            allow = [n for n in allow if n in self.nets]
            bad = [n for n in allow if not _safe(n)]
            if bad: self.skip(what, 'KiCad rules cannot name the net %s' % bad[0]); continue
            name = 'QUIET-%d' % (i + 1)
            for k, r in enumerate(boxes): self.area(name, r, k)
            self.rule(name, 'disallow track via', "A.intersectsArea('%s')" % (OWN + name) + ''.join(" && A.NetName != '%s'" % n for n in allow),
                      severity=None if e.get('materialise') else 'warning', rank=1 if e.get('materialise') else 0)
            self.ok(what, '%d areas, %s' % (len(boxes), 'an error' if e.get('materialise') else 'a warning'))

    def spacing(self):
        other = {n: next(m for m in p['nets'] if m != n) for p in self.v1.get('differential') or [] for n in p['nets']}
        for e in self.it.get('spacing'):
            other = dict(named_mates(e['nets']), **other)
            what = '%s spacing %s' % (e['kind'], e['name']); nets = self.usable(what, e['nets'])
            if not nets: continue
            ns = self._classes('new'); gaps = {}; least = fabs.board_min(self._minima(), 'min_clearance')
            for n in nets:
                g = round(max(gap_for(e, _nc_effective(ns, n)['track_width']), 0), 4)
                if max(least, float(_nc_effective(ns, n).get('clearance') or 0)) >= g: self.notes.append('%s: %s already keeps a wider clearance' % (what, n)); continue
                gaps.setdefault((g, other.get(n) or ''), []).append(n)
            allow = [n for n in e.get('allow_nets') or []]
            for n in allow:
                if not _safe(n): self.skip(what, 'KiCad rules cannot name the net %s, so it is not let closer' % n)
            for k, ((g, mate), members) in enumerate(sorted(gaps.items())):
                # the other half of a pair runs at the pair's own gap
                self.rule('GAP-%s%s' % (e['name'], '-%d' % (k + 1) if k else ''), 'physical_clearance (min %smm)' % _n(g),
                          "A.Type == 'Track' && B.Type == 'Track' && A.NetName != B.NetName && %s" % _is(members)
                          + ''.join(" && B.NetName != '%s'" % n for n in dict.fromkeys(allow + [mate]) if _safe(n)), severity='warning', rank=g)
            self.ok(what, ', '.join('%s mm track to track' % _n(g) for g in sorted({g for g, _m in gaps})) or 'already met by the netclass')

    def kelvin(self):
        for e in self.it.get('kelvin'):
            what = 'sense net %s' % e['name']; nets = self.usable(what, e['sense_nets'])
            if nets and e.get('max_vias') is not None:
                for n in nets: self.rule('KELVIN-%s-%s' % (e['name'], n), 'via_count (max %d)' % e['max_vias'], _is([n]), rank=-e['max_vias'])
                self.ok(what, 'at most %d vias' % e['max_vias'])
            elif nets: self.notes.append('%s: where it taps the pad is checked by the plugin' % what)

    def loops(self):
        for e in self.it.get('hot_loops'):
            what = 'switching loop %s' % e['name']; nets = self.usable(what, [e['switch_net']])
            if nets and e.get('allow_switch_vias') is False:
                self.rule('LOOP-' + e['name'], 'via_count (max 0)', _is(nets)); self.ok(what, 'no vias on %s' % nets[0])
            else: self.notes.append('%s: its area is checked by the plugin' % what)

    def _thermal_pads(self):
        for e in self.it.get('thermal_pads'):
            ps = [p for p in (self.refs.get(e['ref']) or {}).get('pads') or [] if (p['num'] == e['pad'] if e.get('pad') else True) and p['type'] == 'smd' and p['net']]
            if ps and not e.get('pad'): ps = [max(ps, key=K.pad_area)]
            yield e, ps

    def thermal(self):
        for e, ps in self._thermal_pads():
            what = 'thermal pad %s' % e['ref']
            if not ps: self.skip(what, 'no such SMD pad on the board'); continue
            prot = intent_mod.VIA_TYPES.get(e.get('protection') or (self.it.get('via_protection') or {}).get('in_pad') or '', ())
            want = [w for w in ("A.Filling == 'Filled'" if 'filled' in prot else '', "A.Capping == 'Capped'" if 'capped' in prot else '') if w]
            if not want: self.notes.append('%s: the number of vias is checked by the plugin' % what); continue
            name = _clean('THERMAL-%s-%s' % (e['ref'], ps[0]['num']))
            for k, p in enumerate(ps): self.area(name, K.pad_box(p), k)
            self.rule(name, 'assertion %s' % K.quote(' && '.join(want)), "A.Type == 'Via' && A.intersectsArea('%s')" % (OWN + name))
            self.ok(what, 'vias in it must be %s' % ' and '.join(prot))

    def via_in_pad(self):
        """Mark every via that sits in an SMD pad with its protection."""
        d = (self.it.get('via_protection') or {}).get('in_pad'); jobs = []
        for e, ps in self._thermal_pads():
            if e.get('protection'): jobs += [(p, e['protection']) for p in ps]
        special = {id(p) for p, _t in jobs}
        if d: jobs += [(p, d) for f in self.b.footprints for p in f['pads'] if p['type'] == 'smd' and id(p) not in special and any(l.endswith('.Cu') for l in p['layers'])]
        if not jobs: return
        hit = []; own = 0; kind = {id(p): t for p, t in reversed(jobs)}; find = K.pad_finder([p for p, _t in jobs])
        for v in self.b.vias:
            ps = find(v['x'], v['y'])
            if not ps: continue
            if v['keys'] & {'capping', 'filling', 'covering', 'plugging', 'tenting'}: own += 1; continue
            at = K.children(self.text, *v['span'])[-1][2]
            self.edits.append((at, at, protection_text(kind[id(ps[0])]))); hit.append([round(v['x'], 4), round(v['y'], 4)])
        if hit: self.written['vias'] = hit
        self.ok('vias in pads', '%d marked with their protection' % len(hit))
        if own: self.notes.append('vias in pads: %d have settings of their own and were left as they are; the report checks them' % own)

    # -------------------------------------------------- placement
    def _component_class(self, name, refs):
        cc = self.pro.setdefault('component_class_settings', {}); cc.setdefault('meta', {'version': 0}); cc.setdefault('sheet_component_classes', {'enabled': False})
        cc.setdefault('assignments', []).append({'component_class': OWN + name, 'conditions': {'REFERENCE': {'primary': ','.join(refs)}}, 'conditions_operator': 'ANY'})

    def _refs(self, what, refs, named=False):
        out = []
        for r in refs:
            if r not in self.refs: self.skip(what, 'part %s is not on the board' % r)
            elif named and (not _safe(r) or ',' in r): self.skip(what, 'KiCad cannot name the part %s in a rule' % r)
            else: out.append(r)
        return out

    def placement(self):
        p = self.it.data.get('placement') or {}; locked = []
        for e in p.get('anchors') or []:
            for r in self._refs('anchor', [e['ref']]):
                f = self.refs[r]
                if f['locked']: continue
                m = re.compile(r'\((?:footprint|module)\s+"(?:[^"\\]|\\.)*"').match(self.text, f['span'][0])
                if m: self.edits.append((m.end(), m.end(), '\n\t\t(locked yes)')); locked.append(r)
        if p.get('anchors'): self.ok('anchors', '%d parts locked, %d were already' % (len(locked), len(p['anchors']) - len(locked)))
        if locked: self.written['locked'] = locked
        taken = {}
        for a, z in self.b.spans('group'):
            t = K.parse(self.text, a)[0]
            for u in (K.get(t, 'members') or [])[1:]: taken[u] = t[1] if isinstance(t[1], str) else 'a group'
        for e in p.get('clusters') or []:
            what = 'cluster %s' % e['name']; refs = self._refs(what, e['refs']); ids = []
            for r in refs:
                u = self.refs[r]['uuid']
                if u in taken: self.skip(what, '%s is already in the group %s' % (r, taken[u] or 'without a name'))
                else: ids.append(u); taken[u] = OWN + e['name']
            if len(ids) > 1:
                self.groups.append('\t(group %s\n\t\t(uuid "%s")\n\t\t(members %s)\n\t)\n' % (K.quote(OWN + _clean(e['name'])), _uid('group', e['name']), ' '.join('"%s"' % u for u in ids)))
                self.ok(what, '%d parts grouped' % len(ids))
        for e in p.get('rooms') or []:
            what = 'room %s' % e['name']; refs = self._refs(what, e['refs'], True)
            if not refs: continue
            name = _clean('ROOM-' + e['name']); self._component_class(name, refs)
            self.area(name, e['rect'], 0, layers=['F.Cu', 'B.Cu'] if len(self.b.copper) > 1 else ['F.Cu'], room=OWN + name)
            c = "A.Type == 'Footprint' && A.hasComponentClass('%s')" % (OWN + name)
            self.rule(name, 'assertion %s' % K.quote("A.enclosedByArea('%s')" % (OWN + name)), c)
            if e.get('side'): self.rule(name + '-side', 'assertion %s' % K.quote("A.Layer == '%s'" % ('F.Cu' if e['side'] == 'top' else 'B.Cu')), c)
            self.ok(what, '%d parts must stay inside' % len(refs))
        for i, e in enumerate(p.get('separations') or []):
            what = 'separation %d' % (i + 1); a, b = self._refs(what, e['a'], True), self._refs(what, e['b'], True)
            if not a or not b: continue
            self._component_class('SEP-%dA' % (i + 1), a); self._component_class('SEP-%dB' % (i + 1), b)
            self.rule('SEP-%d' % (i + 1), 'courtyard_clearance (min %smm)' % _n(e['mm']), "A.hasComponentClass('%sSEP-%dA') && B.hasComponentClass('%sSEP-%dB')" % (OWN, i + 1, OWN, i + 1), rank=e['mm'])
            self.ok(what, '%s mm between courtyards' % _n(e['mm']))
            for r in a + b:
                if not self.refs[r]['courtyard']: self.notes.append('%s: %s has no courtyard, so KiCad cannot check it' % (what, r))
        self.keepouts(p)
        if p.get('decap_assign'): self.notes.append('decoupling distances are checked by the plugin')

    def keepouts(self, p):
        for e in p.get('keepouts') or []:
            self.area('KEEPOUT-' + e['name'], e['rect'], 0, layers=e.get('layers'), block=e['block']); self.ok('keepout %s' % e['name'], ', '.join(e['block']))

    def area(self, name, rect, k, layers=None, block=(), room=None):
        name = _clean(name); x0, y0, x1, y1 = rect; names = layers or [c for c, _u in self.b.copper]
        has = {u: c for c, u in self.b.copper}; names = [has.get(l, l) for l in names]
        z = lambda key, b=None: '(%s %s)' % (key, 'not_allowed' if (b or key) in block else 'allowed')
        s = ['\t(zone', '\t\t(layers %s)' % ' '.join(map(K.quote, names)), '\t\t(uuid "%s")' % _uid('zone', name, k), '\t\t(name %s)' % K.quote(OWN + name),
             '\t\t(hatch edge 0.5)', '\t\t(connect_pads', '\t\t\t(clearance 0)', '\t\t)', '\t\t(min_thickness 0.25)',
             '\t\t(keepout', '\t\t\t' + z('tracks'), '\t\t\t' + z('vias'), '\t\t\t' + z('pads'), '\t\t\t' + z('copperpour', 'copper'), '\t\t\t' + z('footprints'), '\t\t)']
        if room: s += ['\t\t(placement', '\t\t\t(enabled yes)', '\t\t\t(component_class %s)' % K.quote(room), '\t\t)']
        s += ['\t\t(fill', '\t\t\t(thermal_gap 0.5)', '\t\t\t(thermal_bridge_width 0.5)', '\t\t)', '\t\t(polygon', '\t\t\t(pts',
              '\t\t\t\t' + ' '.join('(xy %s %s)' % (_n(x), _n(y)) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))), '\t\t\t)', '\t\t)', '\t)']
        self.zones.append('\n'.join(s) + '\n')

    # -------------------------------------------------- put together
    def finish(self):
        nl = '\r\n' if '\r\n' in self.text[:4000] else '\n'
        add = ''.join(self.zones + self.groups)
        if add:
            end = self.text.rstrip().rindex(')'); at = len(self.text[:end].rstrip())
            self.edits.append((at, end, nl + add))
        self.text = K.replace_spans(self.text, [(a, b, new.replace('\r\n', '\n').replace('\n', nl)) for a, b, new in self.edits])
        if self.rules:
            nl = '\r\n' if '\r\n' in self.dru else '\n'
            block = '%s\n%s%s\n' % (BEGIN, ''.join(sorted(self.rules, key=self.ranks.get)), END)
            m = re.search(r'\(\s*version\s+\d+\s*\)[^\S\n]*\r?\n?', self.dru)
            if m: at = m.end(); head = self.dru[:at] + ('' if self.dru[:at].endswith('\n') else nl); tail = self.dru[at:]
            else: head, tail = '(version 1)' + nl, self.dru
            self.dru = head + block.replace('\n', nl) + tail
            if re.search(r'\(\s*constraint\s+(clearance|creepage|track_width)\b', tail): self.notes.append('your own custom rules come after these and win where both match')
        return self


def _union(boxes): return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def named_mates(nets):
    """{net: the other half} of pairs KiCad knows by their names."""
    return {a: b for a in nets for b in nets if is_named_pair(a, b)}


def _by_delay(g):
    """Is this length group matched in ps?"""
    return g.get('target_mode') == 'delay' or g.get('tolerance_mm') is None


def gap_for(entry, width_mm):
    """Edge gap a spacing entry asks for: its own, or widths centre to centre."""
    return entry['gap_mm'] if entry.get('gap_mm') else ((entry.get('widths') or 3.0) - 1.0) * width_mm


def protection_text(kind):
    """A via's IPC-4761 protection as KiCad writes it."""
    has = intent_mod.VIA_TYPES[kind]; both = '\n\t\t(%s\n\t\t\t(front yes)\n\t\t\t(back yes)\n\t\t)'
    s = ''.join(both % k for k, w in (('tenting', 'tented'), ('covering', 'covered'), ('plugging', 'plugged')) if w in has)
    if 'filled' in has: s += '\n\t\t(filling yes)'
    if 'capped' in has: s += '\n\t\t(capping yes)'
    return s


def _read(p):
    # KiCad also reads a rules file in another encoding; its bytes go through as they are
    with open(p, encoding='utf-8', errors='surrogateescape', newline='') as f: return f.read()


def _put(p, s):
    with open(p + '.tmp', 'w', encoding='utf-8', errors='surrogateescape', newline='') as f: f.write(s)
    os.replace(p + '.tmp', p)


def prepare_route(board, project, intent):
    """Give the router's copy of the board (and its project file) what the
    intent adds for routing; None when there is nothing to add."""
    d = intent.data
    if not (d.get('fab_profile') or (d.get('stackup_ref') or {}).get('source') == 'preset' or (d.get('placement') or {}).get('keepouts')): return None
    dru = os.path.splitext(board)[0] + '.kicad_dru'
    w = Writer(_read(board), json.loads(_read(project)) if os.path.exists(project) else {}, _read(dru) if os.path.exists(dru) else '', intent).for_route()
    _put(board, w.text); _put(project, json.dumps(w.pro, indent=2, ensure_ascii=False) + '\n')
    if w.rules: _put(dru, w.dru)
    return {'done': w.done, 'skipped': w.skipped, 'notes': w.notes}


def finish_route(board, intent):
    """Mark the routed board's vias in pads; the number marked."""
    if not (intent.get('via_protection').get('in_pad') or any(e.get('protection') for e in intent.get('thermal_pads'))): return 0
    w = Writer(_read(board), {}, '', intent).mark_vias(); n = len(w.written.get('vias') or [])
    if n: _put(board, w.text)
    return n


class CopyChanged(ValueError):
    """The working copy holds work that writing it again would destroy."""

    def __init__(self, files):
        super().__init__('%s changed since the copy was written' % ', '.join(files)); self.files = files


_PARTS = ('.kicad_pcb', '.kicad_pro', '.kicad_dru')


def _marks(base):
    """Fingerprints of a working copy's files as they are now."""
    out = {}
    for e in _PARTS:
        if os.path.exists(base + e):
            with open(base + e, 'rb') as f: out[e] = hashlib.sha256(f.read()).hexdigest()
    return out


def _intent_mark(data): return hashlib.sha256(json.dumps({k: v for k, v in data.items() if k != 'written'}, sort_keys=True).encode()).hexdigest()


def changed_files(base):
    """Files of the working copy that are not as write() left them."""
    now = _marks(base); was = {}; side = base + intent_mod.SUFFIX
    try: data = intent_mod.read(side).data; was = (data.get('written') or {}).get('files') or {}
    except intent_mod.IntentError: data = None
    out = [e for e, h in now.items() if was.get(e) != h]
    if os.path.exists(side) and (data is None or was and was.get('intent') != _intent_mark(data)): out.append(intent_mod.SUFFIX)
    return [os.path.basename(base) + e for e in out]


def write(board_path, out_dir, intent, name=None, keep=False):
    """A constrained working copy of the board, its project and rules in
    `out_dir`.  Returns {'board', 'done', 'skipped', 'notes', 'kept'}.

    A copy that was changed after it was written raises CopyChanged; with
    `keep` its files go to a folder beside it first ('kept')."""
    from .naming import project_stem, sidecar_paths
    pro, dru = sidecar_paths(board_path); stem = name or project_stem(board_path)
    out = os.path.join(out_dir, stem + '.kicad_pcb')
    if os.path.exists(out) and os.path.samefile(out, board_path): raise ValueError('the working copy cannot replace the board itself')
    try: project = json.loads(_read(pro)) if pro else {}
    except ValueError as e: raise ValueError('cannot read %s: %s' % (os.path.basename(pro), e))
    base = os.path.join(out_dir, stem); changed = changed_files(base); kept = None
    if changed and not keep: raise CopyChanged(changed)
    w = Writer(_read(board_path), project, _read(dru) if dru else '', intent).run()
    os.makedirs(out_dir, exist_ok=True)
    if changed:
        kept = stamp = '%s-kept-%s' % (os.path.abspath(out_dir), time.strftime('%Y%m%d-%H%M%S')); k = 2
        while os.path.exists(kept): kept = '%s-%d' % (stamp, k); k += 1
        os.makedirs(kept)
        for e in _PARTS + (intent_mod.SUFFIX,):
            if os.path.exists(base + e): shutil.copy2(base + e, os.path.join(kept, stem + e))
    data = dict(intent.data); data.pop('written', None)
    if not w.pro.get('meta'): w.pro['meta'] = {'filename': stem + '.kicad_pro', 'version': 3}
    _put(out, w.text)
    _put(os.path.join(out_dir, stem + '.kicad_pro'), json.dumps(w.pro, indent=2, ensure_ascii=False) + '\n')
    d = os.path.join(out_dir, stem + '.kicad_dru')
    if w.dru.strip(): _put(d, w.dru)
    elif os.path.exists(d): os.remove(d)
    data = intent_mod.validate(data)
    data['written'] = dict(w.written, files=dict(_marks(base), intent=_intent_mark(data)))
    intent_mod.save(base + intent_mod.SUFFIX, data)
    return {'board': out, 'done': w.done, 'skipped': w.skipped, 'notes': list(dict.fromkeys(w.notes)), 'kept': kept}
