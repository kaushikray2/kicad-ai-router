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
"""What the design-intent wizard knows and does, without a window.

Six steps: fab, stackup, net roles, limits, checks, write.  The window
(intent_dialog.py) only shows this model, so everything here runs in
tests without wx or KiCad."""
import copy, json, os, re, subprocess, tempfile

from . import fabs, hvdomains, intent as I, kicad_text as K, kicad_tools, kicad_writer, linesize, markings_model as mm, rolecheck

PAGES = ('Fab', 'Stackup', 'Net roles', 'Limits', 'Checks', 'Write')

ROLE_TEXT = {'power': 'Power', 'ground': 'Ground', 'switch_node': 'Switching node', 'clock': 'Clock', 'aggressor': 'Aggressor (noisy)', 'sense': 'Current or voltage sense',
             'analog': 'Quiet analog', 'rf': 'RF', 'differential': 'Differential pair', 'high_voltage': 'High voltage', 'crystal': 'Crystal', 'bus': 'Bus', 'signal': 'Plain signal'}
SOURCE_TEXT = {'user': 'you', 'suggest': 'net and part names', 'engine': 'the engine\'s part rules', 'llm': 'the AI model'}
RULE_TEXT = {'min_track_width': 'Track width', 'min_clearance': 'Clearance', 'min_via_diameter': 'Via diameter', 'min_through_hole_diameter': 'Hole diameter', 'min_via_annular_width': 'Via ring',
             'min_hole_clearance': 'Hole to copper', 'min_hole_to_hole': 'Hole to hole', 'min_copper_edge_clearance': 'Copper to board edge',
             'pad_annular': 'Ring of plated pads', 'pad_hole_clearance': 'Plated pad hole to copper', 'pad_hole_to_hole': 'Plated pad hole to hole'}

# Limits, in the order the page lists them: section -> (title, where it
# lives, who checks it, fields).  A field is (key, label, kind, extra).
_N, _T, _L, _B = 'num', 'text', 'list', 'flag'
SECTIONS = {
    'impedance': ('Impedance', ('rf', 'impedance'), 'KiCad and report', None),
    'differential': ('Differential pair', ('rf', 'differential'), 'KiCad and report', None),
    'length_groups': ('Length match', ('rf', 'length_groups'), 'KiCad and report', None),
    'power': ('Power rail', ('currents', 'rails'), 'report', None),
    'hv_domains': ('High voltage', ('hv',), 'KiCad and report', None),
    'quiet': ('Quiet net', ('quiet',), 'KiCad and report', None),
    'spacing': ('Clock or aggressor spacing', ('spacing',), 'KiCad and report', (
        ('name', 'Name', _T, None), ('kind', 'Kind', 'choice', ('clock', 'aggressor')), ('nets', 'Nets', 'nets', None),
        ('widths', 'Distance between track centres, in track widths', _N, 3), ('gap_mm', 'or a fixed gap in mm', _N, None),
        ('allow_nets', 'Nets that may come closer', 'nets', None), ('escape_mm', 'Not checked this close to its own pads (mm)', _N, None))),
    'xnets': ('Net through series parts', ('xnets',), 'report', (
        ('name', 'Name', _T, None), ('nets', 'Nets in order', 'nets', None), ('through', 'Series parts between them, in order', 'refs', None))),
    'kelvin': ('Kelvin sense', ('kelvin',), 'KiCad (vias) and report', (
        ('name', 'Name', _T, None), ('force_net', 'Net that carries the current', 'net', None), ('sense_nets', 'Sense net (or the two of a pair)', 'nets', None),
        ('ref', 'Part that is measured', 'ref', None), ('max_vias', 'Most vias on a sense net', _N, None), ('max_tap_mm', 'Net tie at most this far from the pad (mm)', _N, None))),
    'hot_loops': ('Switching loop', ('hot_loops',), 'KiCad (vias) and report', (
        ('name', 'Name', _T, None), ('switch_net', 'Switching node', 'net', None), ('nets', 'Other nets of the loop', 'nets', None), ('parts', 'Parts of the loop', 'refs', None),
        ('max_area_mm2', 'Largest area between its pads (mm\u00b2)', _N, None), ('allow_switch_vias', 'Vias allowed on the switching node', _B, None))),
    'thermal_pads': ('Thermal pad', ('thermal_pads',), 'KiCad (fill) and report', (
        ('ref', 'Part', 'ref', None), ('pad', 'Pad number (empty: the largest)', _T, None), ('min_vias', 'Fewest vias in it', _N, 9), ('drill_mm', 'Smallest hole (mm)', _N, None),
        ('pitch_mm', 'Vias at most this far apart (mm)', _N, None), ('protection', 'Via protection (IPC-4761 type)', 'choice', ('',) + tuple(I.VIA_TYPES)))),
    'testpoints': ('Test point', ('testpoints',), 'report', (
        ('net', 'Net', 'net', None), ('count', 'How many', _N, 1), ('side', 'Side', 'choice', ('any', 'top', 'bottom')), ('min_pad_mm', 'Smallest pad (mm)', _N, None),
        ('spacing_mm', 'Distance to the next test point (mm)', _N, None))),
    'anchors': ('Locked part', ('placement', 'anchors'), 'KiCad', (('ref', 'Part', 'ref', None),)),
    'clusters': ('Part group', ('placement', 'clusters'), 'KiCad', (('name', 'Name', _T, None), ('refs', 'Parts', 'refs', None))),
    'rooms': ('Room', ('placement', 'rooms'), 'KiCad', (('name', 'Name', _T, None), ('refs', 'Parts that must stay inside', 'refs', None), ('rect', 'Left, top, right, bottom (mm)', 'rect', None),
        ('side', 'Side', 'choice', ('', 'top', 'bottom')))),
    'separations': ('Keep parts apart', ('placement', 'separations'), 'KiCad', (('a', 'These parts', 'refs', None), ('b', 'from these', 'refs', None), ('mm', 'Distance between courtyards (mm)', _N, None))),
    'decap_assign': ('Decoupling capacitor', ('placement', 'decap_assign'), 'report', (('cap', 'Capacitor', 'ref', None), ('ic', 'Belongs to', 'ref', None), ('pin', 'Pin (empty: any)', _T, None), ('max_mm', 'At most this far (mm)', _N, None))),
    'keepouts': ('Keepout area', ('placement', 'keepouts'), 'KiCad and router', (('name', 'Name', _T, None), ('rect', 'Left, top, right, bottom (mm)', 'rect', None),
        ('block', 'Keeps out', 'multi', ('tracks', 'vias', 'copper', 'pads', 'footprints')), ('layers', 'Layers (empty: all)', _L, None))),
}
V1 = tuple(k for k, v in SECTIONS.items() if v[3] is None)


def _split(text): return [x.strip() for x in re.split(r'[,\n]+', text or '') if x.strip()]


def blank(section):
    return {k: ('' if extra is None or kind == 'multi' else extra[0] if kind == 'choice' else '%g' % extra) if kind != _B else True
            for k, _l, kind, extra in SECTIONS[section][3]} if SECTIONS[section][3] else {}


def to_form(section, entry):
    """An entry as the strings a form shows."""
    out = {}
    for k, _l, kind, extra in SECTIONS[section][3]:
        v = entry.get(k)
        if kind == _B: out[k] = v is not False
        elif isinstance(v, list): out[k] = ', '.join('%g' % x if isinstance(x, (int, float)) else x for x in v)
        else: out[k] = '' if v is None else '%g' % v if isinstance(v, (int, float)) else v
    return out


def from_form(section, form, old=None):
    """The entry a form stands for, keys the form does not show kept."""
    out = {k: v for k, v in (old or {}).items() if k not in {f[0] for f in SECTIONS[section][3]}}
    for k, label, kind, _x in SECTIONS[section][3]:
        v = form.get(k)
        if kind == _B:
            if v is False: out[k] = False
            continue
        v = (v or '').strip()
        if not v: continue
        if kind == _N: out[k] = mm._finite(v, label)
        elif kind == 'rect':
            try: out[k] = [mm._finite(x, label) for x in _split(v)]
            except ValueError: raise ValueError('%s: four numbers, separated by commas' % label)
        elif kind in (_L, 'nets', 'refs', 'multi'): out[k] = _split(v)
        else: out[k] = v
        if k in ('max_vias', 'min_vias', 'count') and k in out:
            if out[k] != int(out[k]): raise ValueError('%s must be a whole number' % label)
            out[k] = int(out[k])
    probe = {'version': I.VERSION}; _place(probe, section).append(out)
    try: I.validate(probe)
    except I.IntentError as e: raise ValueError(re.sub(r'^[\w.]+\[0\]: ', '', str(e)))
    return out


def _place(data, section):
    node = data; path = SECTIONS[section][1]
    for k in path[:-1]: node = node.setdefault(k, {})
    return node.setdefault(path[-1], [])


class IntentModel:
    def __init__(self, board_path, data=None, text=None, index=None, candidates=None):
        """data: an intent (None: from the board's file, or a new one);
        candidates: suggest.py's list, read from the board when None."""
        self.path = board_path
        if text is None:
            with open(board_path, encoding='utf-8') as f: text = f.read()
        self.text = text; self.board = K.Board(text)
        if data is None:
            it = I.load(board_path); data = it.data if it else {'version': I.VERSION, 'tool': 'ai-router-intent', 'board': os.path.basename(board_path)}
        self.data = I.validate(data); self.saved = copy.deepcopy(self.data); self.index = index
        self.nets, self.refs = sorted(self.board.nets()), sorted(r for r in self.board.by_ref() if r)
        self._cands = candidates; self.engine = None; self.notes = []

    # ------------------------------------------------------------ whole
    @property
    def dirty(self): return self.data != self.saved

    def intent(self): return I.Intent(I.validate(self.data))

    def save(self):
        d = copy.deepcopy(self.data); d.setdefault('board', os.path.basename(self.path))
        p = I.path_for(self.path); self.data = I.save(p, d); self.saved = copy.deepcopy(self.data)
        return p

    def ncopper(self): return len(self.board.copper)

    def project(self):
        from .naming import sidecar_paths
        pro, dru = sidecar_paths(self.path)
        try:
            with open(pro, encoding='utf-8') as f: return json.load(f), dru
        except (OSError, ValueError, TypeError): return {}, dru

    # ------------------------------------------------------------ fab
    def fab_choices(self): return [('', 'Keep the board\'s own rules')] + [(p['id'], p['name']) for p in fabs.profiles()]

    def set_fab(self, pid, overrides=None):
        if not pid: self.data.pop('fab_profile', None); return
        if not fabs.profile(pid): raise ValueError('unknown fab profile %r' % pid)
        o = {}
        for k, v in (overrides or {}).items():
            if v in (None, ''): continue
            v = mm._finite(v, RULE_TEXT.get(k, k))
            if v <= 0: raise ValueError('%s must be more than 0' % RULE_TEXT.get(k, k))
            o[k] = v
        self.data['fab_profile'] = dict({'id': pid}, **({'overrides': o} if o else {}))

    def fab_rows(self):
        """[(rule, the board's value now, the fab's, what will be written)]"""
        fp = self.data.get('fab_profile') or {}; lim = fabs.with_overrides(fp, self.ncopper()) if fp else {}
        now = (((self.project()[0].get('board') or {}).get('design_settings') or {}).get('rules') or {})
        return [(k, fabs.board_min(now, k), lim.get(k), max(fabs.board_min(now, k), lim.get(k) or 0)) for k in fabs.RULES + fabs.PAD_RULES]

    def fab_note(self):
        p = fabs.profile((self.data.get('fab_profile') or {}).get('id'))
        return '' if not p else '%s\nFrom %s, read %s.' % (p['note'], p['source'], p['read'])

    # ------------------------------------------------------------ stackup
    def copper(self):
        """The stackup as it will be: the chosen preset, else the board's."""
        ref = self.data.get('stackup_ref') or {}; st = fabs.stackup(ref.get('id')) if ref.get('source') == 'preset' else None
        return K.copper_model(K.stackup_entries(K.stackup_text(st)) if st else K.stackup_entries(self.text), self.ncopper())

    def preview_board(self, folder):
        """The file the older forms read their stackup from: the board, or
        a copy in folder that has the preset chosen here."""
        ref = self.data.get('stackup_ref') or {}; st = fabs.stackup(ref.get('id')) if ref.get('source') == 'preset' else None
        if not st: return self.path
        at = K.stackup_span(self.text); p = os.path.join(folder, os.path.basename(self.path))
        if at: text = self.text[:at[0]] + K.stackup_text(st) + self.text[at[1]:]
        else:
            i = K.child_span(self.text, 'setup')[0] + 6; text = self.text[:i] + ' ' + K.stackup_text(st) + self.text[i:]
        with open(p, 'w', encoding='utf-8') as f: f.write(text)
        return p

    def stackup_state(self):
        """('ok' | 'default' | 'missing', text)"""
        e = K.stackup_entries(self.text); m = K.copper_model(e, self.ncopper())
        if not m: return 'missing', 'This board has no stackup, so impedance cannot be worked out. Pick one below or set it in KiCad (Board Setup, Physical Stackup).'
        d = [x for x in e if K.is_dielectric(x)]
        if any(not x['thickness_mm'] for x in d): return 'missing', 'The stackup has a layer without a thickness.'
        if len(d) > 1 and len({(x['thickness_mm'], x['er']) for x in d}) == 1: return 'default', 'Every dielectric layer is the same, which is KiCad\'s starting value and seldom a real board. Compare it with your fab\'s.'
        return 'ok', 'The board has a stackup: %s.' % ', '.join('%g mm %s' % (x['thickness_mm'], x['material'] or 'dielectric') for x in d)

    def stackup_choices(self):
        fab = (self.data.get('fab_profile') or {}).get('id')
        return [('', 'Keep the board\'s own stackup')] + [(s['id'], s['name']) for s in sorted(fabs.stackups(self.ncopper()), key=lambda s: s['fab'] != fab)]

    def set_stackup(self, sid):
        if not sid: self.data['stackup_ref'] = {'source': 'board'}; return
        s = fabs.stackup(sid)
        if not s or fabs.n_copper(s) != self.ncopper(): raise ValueError('that stackup does not fit a board with %d copper layers' % self.ncopper())
        self.data['stackup_ref'] = {'source': 'preset', 'id': sid}

    def width_rows(self):
        """[(target, nets, layer, width, gap, note)] of every impedance."""
        out = []; cu = self.copper() or []; v1 = self.intent().markings_dict()
        for e in v1.get('impedance') or []:
            for c in cu:
                if not e.get('layers') or c['name'] in e['layers']:
                    r = linesize.layer_width(e, c, len(cu)); out.append(('%g \u03a9' % e['z0_ohm'], [e['net']], c['name'], r.get('width_mm'), None, r.get('error') or self._wide(r.get('width_mm'), [e['net']])))
        for p in v1.get('differential') or []:
            for c in cu:
                if not p.get('layers') or c['name'] in p['layers']:
                    r = linesize.diff_layer(p, c, len(cu)); out.append(('%g \u03a9 pair' % p['zdiff_ohm'], p['nets'], c['name'], r.get('width_mm'), r.get('gap_mm'), r.get('error') or self._wide(r.get('width_mm'), p['nets'])))
        return out

    def _wide(self, w, nets):
        pads = [min(p['w'], p['h']) for n in nets for p in self.board.pads_of(n)]
        return 'wider than its smallest pad (%.2f mm): hard to route on this stackup' % min(pads) if w and pads and w > 1.5 * min(pads) else ''

    # ------------------------------------------------------------ roles
    def role_rows(self): return self.data.get('roles') or []

    def proposals(self):
        """Roles from net and part names and, once run, the engine's rules;
        what is already in the list is left out."""
        have = {(r['role'], tuple(sorted(r['nets']))) for r in self.role_rows()}; out = []
        real = {n for n in self.nets if not n.startswith('unconnected-') and len(self.board.pads_of(n)) > 1}   # not a pin left open
        def add(role, nets, why, source, **extra):
            nets = [n for n in nets if n in real]; key = (role, tuple(sorted(nets)))
            if nets and key not in have: have.add(key); out.append(dict({'role': role, 'nets': nets, 'why': why, 'source': source}, **extra))
        by = {'differential_pair': 'differential', 'power_rail': 'power', 'crystal_load_caps': 'crystal', 'rf_chain': 'rf', 'bus_length_group': 'bus', 'hv_candidate': 'high_voltage'}
        for c in self.candidates():
            nets = c.get('nets') or c.get('path_nets') or ([c['net']] if c.get('net') else [])
            if c['kind'] == 'crystal_load_caps': nets = sorted({p['net'] for p in (self.board.by_ref().get(c['ref']) or {'pads': []})['pads'] if p['net'] and not hvdomains.ground_like(p['net'])})
            add(by[c['kind']], nets, c['label'], 'suggest', **({'ref': c['ref']} if c.get('ref') else {}))
        pair = {n: x['nets'] for x in out + self.role_rows() if x['role'] == 'differential' for n in x['nets']}
        for n in self.nets:
            if hvdomains.ground_like(n): add('ground', [n], 'Ground by its name', 'suggest')
            elif re.search(r'(^|[/_.-])(S?CLK|CLOCK|SCK|MCLK|XCLK)(\d*|[/_-].*)$', n, re.I): add('clock', pair.get(n, [n]), 'Clock by its name', 'suggest')
        for i in (self.engine or {}).get('instances') or []:
            ro = i.get('roles') or {}; one = lambda k: (ro.get(k) or {}).get('nets') or []; why = '%s at %s' % (i['category'], i['anchor'])
            if one('dp') and one('dm'): add('differential', [one('dp')[0], one('dm')[0]], why, 'engine')
            if one('sw'): add('switch_node', one('sw'), why, 'engine')
            for k in ('vin', 'vout', 'vbus'):
                for n in one(k): add('power', [n], why, 'engine')
        return out

    def candidates(self):
        if self._cands is None:
            from . import suggest
            data = suggest.load_board_data(self.path)
            if data is None:       # no pcbnew here: the same facts from the text
                data = {'nets': {}, 'footprints': {}}
                for f in self.board.footprints:
                    m = re.search(r'\(property "Value" "((?:[^"\\]|\\.)*)"', self.text[f['span'][0]:f['span'][1]])
                    data['footprints'][f['ref']] = {'value': m.group(1) if m else '', 'name': f['lib'].split(':')[-1]}
                    for p in f['pads']:
                        if p['net']: data['nets'].setdefault(p['net'], []).append([f['ref'], p['num']])
            self._cands = suggest.suggest_candidates(data)
        return self._cands

    def confirm(self, prop, role=None):
        """The user says yes to a proposal (or to it under another role)."""
        role = role or prop['role']
        if role not in I.ROLES: raise ValueError('unknown role %r' % role)
        e = {'role': role, 'nets': list(prop['nets']), 'source': prop.get('source', 'user'), 'confirmed': True}
        if prop.get('ref'): e['ref'] = prop['ref']
        rows = self.data.setdefault('roles', [])
        # a clock may also be a pair and a rail also high voltage, but ground
        # and plain signal stand alone; an entry that loses a net to them goes
        alone = ('ground', 'signal')
        rows[:] = [r for r in rows if not set(r['nets']) & set(e['nets']) or role not in alone and r['role'] not in alone and (r['role'], sorted(r['nets'])) != (role, sorted(e['nets']))] + [e]
        return e

    def drop_role(self, i): self.data['roles'].pop(i)

    def starters(self):
        """Limits a confirmed role usually needs and does not have: (section,
        entry with the values the user must still give left out, why)."""
        out = []
        used = lambda s: {n for e in self.entries(s) for n in (e.get('nets') or [e.get('net')])}
        pair = {n: r['nets'] for r in self.role_rows() if r['role'] == 'differential' for n in r['nets']}
        for r in self.role_rows():
            if not r.get('confirmed'): continue
            n = r['nets']; role = r['role']
            if role == 'differential' and len(n) == 2 and not set(n) & used('differential'): out.append(('differential', {'name': re.sub(r'[^A-Za-z0-9]+', '_', os.path.commonprefix(n)).strip('_') or 'pair', 'nets': n}, 'needs its impedance'))
            elif role == 'clock' and not set(n) & used('spacing'): out.append(('spacing', dict({'name': n[0].strip('/').replace('/', '_'), 'kind': 'clock', 'nets': n, 'widths': 3}, **({'allow_nets': pair[n[0]]} if n[0] in pair else {})), '3 track widths centre to centre'))
            elif role == 'crystal' and not set(n) & used('quiet') and not any(e.get('ref') == r.get('ref') for e in self.entries('quiet')): out.append(('quiet', dict({'ref': r['ref']} if r.get('ref') else {'net': n[0]}, profile='crystal'), 'keep other nets away'))
            elif role == 'high_voltage' and not set(n) & used('hv_domains'): out.append(('hv_domains', {'name': n[0].strip('/'), 'nets': n}, 'needs its peak voltage'))
            elif role == 'power' and not set(n) & used('power'): out.append(('power', {'net': n[0]}, 'needs its loads'))
            elif role == 'rf' and not set(n) & used('impedance'): out.append(('impedance', {'net': n[0]}, 'needs its impedance'))
            elif role == 'bus' and not set(n) & used('length_groups') and len(n) > 1: out.append(('length_groups', {'name': re.sub(r'[^A-Za-z0-9]+', '_', os.path.commonprefix(n)).strip('_') or 'bus', 'nets': n}, 'needs its tolerance'))
        return out

    # ------------------------------------------------------------ the AI model
    def ask_model(self, client):
        """Roles proposed by the configured AI model.  It gets net and part
        names and may only name nets and roles; numbers and positions in
        its answer are thrown away, and nothing counts until confirmed."""
        parts = {f['ref']: f['lib'].split(':')[-1] for f in self.board.footprints if f['ref']}
        ends = {}
        for f in self.board.footprints:
            for p in f['pads']:
                if p['net']: ends.setdefault(p['net'], []).append('%s.%s' % (f['ref'], p['num']))
        nets = {n: e[:12] for n, e in sorted(ends.items(), key=lambda x: -len(x[1]))[:400]}
        msg = client.chat([{'role': 'system', 'content': 'You classify nets of a circuit board. Answer with JSON only: {"roles": [{"role": one of %s, "nets": [names exactly as given], "why": "short reason"}]}. '
                            'Give no numbers, limits or coordinates. Leave out nets you are unsure of. A differential pair is one entry with two nets, positive first.' % json.dumps(I.ROLES[:-1])},
                           {'role': 'user', 'content': json.dumps({'parts': parts, 'nets': nets})}])
        return self.read_model_answer(msg.get('content') if isinstance(msg, dict) else msg)

    def read_model_answer(self, text):
        m = re.search(r'\{.*\}', text or '', re.S)
        try: rows = json.loads(m.group(0)).get('roles') if m else None
        except ValueError: rows = None
        if not isinstance(rows, list): raise ValueError('the AI model\'s answer could not be read')
        out = []; have = {(r['role'], tuple(sorted(r['nets']))) for r in self.role_rows()}
        for r in rows:
            if not isinstance(r, dict) or r.get('role') not in I.ROLES or not isinstance(r.get('nets'), list): continue
            nets = list(dict.fromkeys(n for n in r['nets'] if isinstance(n, str) and n in self.nets))
            if not nets or r['role'] == 'differential' and len(nets) != 2 or (r['role'], tuple(sorted(nets))) in have: continue
            out.append({'role': r['role'], 'nets': nets, 'source': 'llm', 'why': str(r.get('why') or '')[:120]})
        return out

    # ------------------------------------------------------------ limits
    def entries(self, section):
        node = self.data
        for k in SECTIONS[section][1]: node = (node or {}).get(k) if isinstance(node, dict) else None
        return node or []

    def set_entry(self, section, entry, i=None):
        """Add an entry, or replace number i; refused when it is not valid."""
        d = copy.deepcopy(self.data); rows = _place(d, section)
        if i is None: rows.append(entry); i = len(rows) - 1
        else: rows[i] = entry
        try: self.data = I.validate(d)
        except I.IntentError as e: raise ValueError(str(e))
        return i

    def drop_entry(self, section, i):
        d = copy.deepcopy(self.data); _place(d, section).pop(i); self.data = I.validate(d)

    def set_via_protection(self, kind):
        if kind: self.data['via_protection'] = {'in_pad': kind}
        else: self.data.pop('via_protection', None)

    def sheet(self):
        """The spreadsheet: one row per limit."""
        return [{'section': s, 'index': i, 'kind': SECTIONS[s][0], 'name': self._name(s, e), 'on': self._on(s, e), 'limit': self._limit(s, e), 'by': SECTIONS[s][2], 'problem': self._problem(e)}
                for s in SECTIONS for i, e in enumerate(self.entries(s))]

    def _name(self, s, e): return e.get('name') or e.get('net') or e.get('ref') or e.get('cap') or ', '.join(e.get('a') or [])

    def _on(self, s, e):
        v = e.get('nets') or e.get('refs') or e.get('parts') or e.get('sense_nets') or ([e['pair']] if e.get('pair') else None) or ([e['ic']] if e.get('ic') else None) or e.get('b')
        return ', '.join(v or [x for x in (e.get('net'), e.get('ref')) if x][:1])

    def _limit(self, s, e):
        g = lambda k, f: f % e[k] if e.get(k) is not None else ''
        parts = {'impedance': [g('z0_ohm', '%g \u03a9'), g('tol_pct', '\u00b1%g %%')], 'differential': [g('zdiff_ohm', '%g \u03a9'), g('gap_mm', 'gap %g mm')],
                 'length_groups': [g('target_value', '%g ' + ('ps' if e.get('target_mode') == 'delay' else 'mm')) if e.get('target_mode') != 'longest' else 'to the longest', g('tolerance_mm', '\u00b1%g mm'), g('tolerance_ps', '\u00b1%g ps')],
                 'power': [g('drop_budget_v', 'drop %g V'), '%d loads' % len(e.get('loads') or {})], 'hv_domains': [g('peak_v', '%g V peak'), g('min_clearance_mm', 'at least %g mm')],
                 'quiet': ['%g mm' % kicad_writer.quietnets.resolve(e)['isolation_mm']] if s == 'quiet' else [], 'spacing': [g('gap_mm', '%g mm') or '%g widths' % (e.get('widths') or 3)],
                 'xnets': ['through ' + ', '.join(e.get('through') or [])], 'kelvin': ['at ' + str(e.get('ref')), g('max_vias', 'at most %d vias')], 'hot_loops': [g('max_area_mm2', 'at most %g mm\u00b2'), 'no vias' if e.get('allow_switch_vias') is False else ''],
                 'thermal_pads': [g('min_vias', '%d vias'), g('protection', 'type %s')], 'testpoints': [str(e.get('count') or 1), e.get('side') or 'any side', g('min_pad_mm', 'pad %g mm')],
                 'rooms': [str(e.get('rect'))], 'keepouts': [', '.join(e.get('block') or [])], 'separations': [g('mm', '%g mm')], 'decap_assign': [g('max_mm', 'within %g mm')]}
        return ' \u00b7 '.join(x for x in parts.get(s, []) if x)

    def _problem(self, e):
        nets = [n for k in ('net', 'force_net', 'switch_net') for n in [e.get(k)] if n] + [n for k in ('nets', 'sense_nets') for n in e.get(k) or []]
        x = {x['name'] for x in self.data.get('xnets') or []}
        gone = [n for n in nets if n not in self.nets and n not in x] + [r for k in ('refs', 'parts', 'a', 'b', 'through') for r in e.get(k) or [] if r not in self.refs] + [r for k in ('ref', 'cap', 'ic') for r in [e.get(k)] if r and r not in self.refs]
        return 'not on the board: %s' % ', '.join(gone) if gone else ''

    # ------------------------------------------------------------ checks
    def run_engine_rules(self, engine, board=None):
        """The engine's part rules for this board; an error text, or ''."""
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, 'rules.json')
            try: p = subprocess.run([engine, 'rules', board or self.path, '--json', f], capture_output=True, encoding='utf-8', errors='replace', timeout=120)
            except (OSError, subprocess.SubprocessError) as e: return str(e)[:200]
            try:
                with open(f, encoding='utf-8') as fh: self.engine = json.load(fh)
            except (OSError, ValueError): return (p.stderr or p.stdout or 'no answer').strip()[-200:]
        return ''

    def cross_check(self):
        """Work out, with our own formulas, the impedance of each line the
        engine sized: [(what, layer, engine ohm, ours, 'PASS' | 'WARN')]."""
        cu = {c['name']: c for c in self.copper() or []}; out = []
        for i in (self.engine or {}).get('instances') or []:
            for r in i.get('rules') or []:
                for l in (r.get('impedance') or {}).get('lines') or []:
                    c = cu.get(l.get('layer')); w = l.get('width_mm')
                    if not c or not w: continue
                    try:
                        if l.get('differential'): z = linesize.diff_model({}, c)['diff_of'](w, l['gap_mm'])
                        elif 'cpw' in str(l.get('model') or l.get('structure') or ''): z = linesize.layer_model({'model': 'coplanar', 'gap_mm': l['gap_mm']}, c, len(cu))['fn'](w).z0
                        else: z = linesize.layer_model({'mask': 'bare'}, c, len(cu))['fn'](w).z0
                    except (KeyError, TypeError, ValueError): continue
                    z = getattr(z, 'zdiff', z)
                    out.append(('%s at %s' % (i['category'], i['anchor']), l['layer'], l['impedance_ohm'], round(z, 1), 'PASS' if abs(z / l['impedance_ohm'] - 1) <= .1 else 'WARN'))
        return out

    def checks(self, kicad_cli=None, engine=None, references=None, erc=True):
        """[{check, status: PASS | WARN | FAIL | NOT RUN, detail}]"""
        out = []; add = lambda c, s, d: out.append({'check': c, 'status': s, 'detail': d}); it = self.intent(); pro, dru = self.project()
        some = lambda v: ', '.join(v[:8]) + (' and %d more' % (len(v) - 8) if len(v) > 8 else '')
        bad = [r for r in self.sheet() if r['problem']]
        add('Nets and parts', 'FAIL' if bad else 'PASS', '; '.join('%s %s: %s' % (r['kind'], r['name'], r['problem']) for r in bad[:4]) or 'everything named is on the board')
        fp = self.data.get('fab_profile')
        if fp:
            lim = fabs.with_overrides(fp, self.ncopper()); low = []
            pairs = (('track_width', 'min_track_width'), ('clearance', 'min_clearance'), ('via_diameter', 'min_via_diameter'), ('via_drill', 'min_through_hole_diameter'), ('diff_pair_width', 'min_track_width'), ('diff_pair_gap', 'min_clearance'))
            for c in (pro.get('net_settings') or {}).get('classes') or []:
                low += ['netclass %s: %s %g mm, the fab needs %g' % (c.get('name'), k.replace('_', ' '), c[k], lim[r]) for k, r in pairs if r in lim and isinstance(c.get(k), (int, float)) and 0 < c[k] < lim[r] - 1e-9]
            low += ['%s %g \u03a9 needs %.3f mm on %s, the fab makes %g' % ('/'.join(n), float(t.split()[0]), w, l, lim['min_track_width']) for t, n, l, w, _g, _x in self.width_rows() if w and w < lim.get('min_track_width', 0) - 1e-9]
            add('Fab limits', 'WARN' if low else 'PASS', '; '.join(low[:4]) or 'the board\'s netclasses and widths can be made')
            cheap = (fabs.profile(fp['id']) or {}).get('cheap_via')
            if cheap:
                dear = [c.get('name') for c in (pro.get('net_settings') or {}).get('classes') or [] if (c.get('via_drill') or 1) < cheap.get('min_drill', 0) or ((c.get('via_drill') or 1) < cheap.get('or_drill', 0) and (c.get('via_diameter') or 1) < cheap.get('min_via_diameter', 0))]
                if dear: add('Via cost', 'WARN', 'the vias of netclass %s cost extra at this fab' % some(dear))
        needs = bool((self.data.get('rf') or {}).get('impedance') or (self.data.get('rf') or {}).get('differential'))
        state, text = self.stackup_state()
        if (self.data.get('stackup_ref') or {}).get('source') == 'preset': add('Stackup', 'PASS', fabs.stackup(self.data['stackup_ref']['id'])['name'])
        else: add('Stackup', 'PASS' if state == 'ok' else 'FAIL' if state == 'missing' and needs else 'WARN', text)
        for t, n, l, w, _g, note in self.width_rows():
            if note and w and l == 'F.Cu': add('Impedance width', 'WARN', '%s %s: %.2f mm, %s' % ('/'.join(n), t, w, note))
        bare = [f['ref'] or '?' for f in self.board.footprints if not f['courtyard']]
        add('Courtyards', 'WARN' if bare else 'PASS', 'missing on %s; KiCad cannot check their spacing' % some(bare) if bare else 'every part has one')
        from .pipeline import dru_preflight
        found = dru_preflight(dru) if dru else []
        add('Custom rules file', 'WARN' if found else 'PASS', '; '.join('line %s: %s' % (f['line'], f['detail']) for f in found[:3]) or ('no problems' if dru else 'the project has none'))
        rc = rolecheck.check(self.text, it)
        for r in (rc or {}).get('rows') or []:
            if r['role'] in ('thermal pad', 'test point', 'switching loop', 'extended net', 'decoupling', 'Kelvin sense') and r['status'] in ('FAIL', 'WARN'):
                # vias do not have to be there before routing
                if r['role'] == 'thermal pad' and 'no such' not in r['detail']: continue
                add('%s %s' % (r['role'][:1].upper() + r['role'][1:], r['name']), r['status'], r['detail'])
        if erc: add(*self._erc(kicad_cli))
        if engine:
            err = '' if self.engine else self.run_engine_rules(engine)
            rows = self.cross_check()
            if err: add('Impedance cross-check', 'NOT RUN', 'the engine said: %s' % err)
            elif rows: add('Impedance cross-check', 'WARN' if any(r[4] == 'WARN' for r in rows) else 'PASS', '; '.join('%s on %s: engine %.0f \u03a9, ours %.0f' % r[:4] for r in rows[:4]))
            else: add('Impedance cross-check', 'NOT RUN', 'the engine found no line on this board to work out')
            add(*self._footprints(engine, references))
        else:
            add('Impedance cross-check', 'NOT RUN', 'the TraceMaker engine is not on this computer')
            add('Footprint check', 'NOT RUN', 'the TraceMaker engine is not on this computer')
        return out

    def _erc(self, cli):
        from .naming import project_sidecar_path
        sch = project_sidecar_path(self.path, '.kicad_sch')
        if not os.path.exists(sch): return 'Electrical rules (ERC)', 'NOT RUN', 'no schematic beside the board'
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, 'erc.json')
            try:
                subprocess.run([kicad_tools.kicad_cli(cli), 'sch', 'erc', '--format', 'json', '--severity-error', '-o', f, sch], capture_output=True, encoding='utf-8', errors='replace', timeout=120)
                with open(f, encoding='utf-8') as fh: v = [x for s in json.load(fh).get('sheets') or [] for x in s.get('violations') or []]
            except (OSError, ValueError, subprocess.SubprocessError) as e: return 'Electrical rules (ERC)', 'NOT RUN', 'KiCad could not run it: %s' % str(e)[:120]
        return 'Electrical rules (ERC)', 'FAIL' if v else 'PASS', '%d errors, the first: %s' % (len(v), v[0].get('description')) if v else 'no errors'

    def _footprints(self, engine, refs):
        if not refs: return 'Footprint check', 'NOT RUN', 'no library of datasheet land patterns is set'
        try: p = subprocess.run([engine, 'footprint-check', self.path, '--refs', refs], capture_output=True, encoding='utf-8', errors='replace', timeout=180)
        except (OSError, subprocess.SubprocessError) as e: return 'Footprint check', 'NOT RUN', str(e)[:120]
        lines = [l.strip() for l in p.stdout.splitlines() if l.strip()]
        return 'Footprint check', 'PASS' if not p.returncode else 'FAIL', (lines or [p.stderr.strip()])[-1][:200]

    # ------------------------------------------------------------ write
    def copy_dir(self): return os.path.join(os.path.dirname(os.path.abspath(self.path)), os.path.splitext(os.path.basename(self.path))[0] + '-constrained')

    def write(self, out_dir=None, keep=False):
        """Save the intent and write the constrained working copy.  Raises
        kicad_writer.CopyChanged when that copy holds other work, unless
        `keep`, which puts that work into a folder beside it first."""
        self.save()
        return kicad_writer.write(self.path, out_dir or self.copy_dir(), self.intent(), keep=keep)
