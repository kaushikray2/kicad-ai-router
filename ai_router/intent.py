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
"""Design Intent v2: one file per project, <project>.ai-router-intent.json.

It holds what the wizard asks for -- fab, stackup, net roles and limits --
and replaces the markings sidecar (<project>.ai-router-markings.json).
The markings sections live here under the plan's names:

    v1 markings      v2 intent
    impedance        rf.impedance
    differential     rf.differential
    length_groups    rf.length_groups
    power            currents.rails
    power_corners    currents.corners
    hv_domains       hv
    quiet            quiet

markings_view() gives the v1 form, which is what the pipeline, the
editor and the report read, so there is one set of rules for both files.
A markings file still works on its own; the first save writes the intent
file beside it and the markings file is left as it was.

Anything KiCad can hold is written into KiCad (kicad_writer.py); this
file keeps the source of it and the rest.  Keys this version does not
know are kept.
"""
import copy, hashlib, json, os

try:
    from . import naming as _naming
except ImportError:
    import naming as _naming

VERSION = 2
SUFFIX = '.ai-router-intent.json'
MARKINGS_SUFFIX = '.ai-router-markings.json'

# v1 section -> where it lives here
_MAP = (('impedance', ('rf', 'impedance')), ('differential', ('rf', 'differential')),
        ('length_groups', ('rf', 'length_groups')), ('power', ('currents', 'rails')),
        ('power_corners', ('currents', 'corners')), ('hv_domains', ('hv',)), ('quiet', ('quiet',)))
_V1_KEYS = {a for a, _b in _MAP} | {'version', 'tool', 'board'}
_OWN = {'version', 'tool', 'board', 'migrated_from', 'markings_extra', 'written'}

ROLES = ('power', 'ground', 'switch_node', 'clock', 'aggressor', 'sense', 'analog',
         'rf', 'differential', 'high_voltage', 'crystal', 'bus', 'signal')
SOURCES = ('user', 'suggest', 'engine', 'llm')
VIA_TYPES = {  # IPC-4761 type -> what KiCad's via settings say
    'I': ('tented',), 'II': ('tented', 'covered'), 'III': ('plugged',), 'IV': ('plugged', 'covered'),
    'V': ('filled',), 'VI': ('filled', 'covered'), 'VII': ('filled', 'capped')}
LIST_SECTIONS = ('roles', 'xnets', 'spacing', 'kelvin', 'hot_loops', 'thermal_pads', 'testpoints')
PLACEMENT_LISTS = ('anchors', 'clusters', 'rooms', 'separations', 'decap_assign', 'keepouts')


class IntentError(ValueError):
    """The intent file is there but not usable; the text says why."""


def path_for(board_path):
    return _naming.project_sidecar_path(board_path, SUFFIX)


# ------------------------------------------------------------ checks
def _markings():
    try:
        from . import markings
    except ImportError:
        import markings
    return markings


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class _Check:
    """Field checks that name the place: spacing[2]: "gap_mm" must be ..."""

    def __init__(self, where, entry):
        if not isinstance(entry, dict):
            raise IntentError('%s: entry must be an object' % where)
        self.w, self.e = where, entry

    def fail(self, text):
        raise IntentError('%s: %s' % (self.w, text))

    def text(self, key, need=True, among=None):
        v = self.e.get(key)
        if v is None and not need:
            return None
        if not isinstance(v, str) or not v.strip():
            self.fail('"%s" must be a non-empty string' % key)
        if among and v not in among:
            self.fail('"%s" must be one of %s' % (key, ', '.join(among)))
        return v

    def names(self, key, least=1, need=True):
        v = self.e.get(key)
        if v is None and not need:
            return []
        if (not isinstance(v, list) or len(v) < least or len(set(map(str, v))) != len(v)
                or not all(isinstance(n, str) and n for n in v)):
            self.fail('"%s" must be a list of %s different names' % (key, 'at least %d' % least if least else 'zero or more'))
        return v

    def num(self, key, need=False, zero=False, whole=False, most=1000):
        v = self.e.get(key)
        if v is None and not need:
            return None
        if not _isnum(v) or v < 0 or (v == 0 and not zero) or (whole and v != int(v)):
            self.fail('"%s" must be a %s%s number' % (key, 'whole ' if whole else '', 'non-negative' if zero else 'positive'))
        if v > most: self.fail('"%s" must be at most %g' % (key, most))
        return v

    def flag(self, key):
        if self.e.get(key) is not None and not isinstance(self.e[key], bool):
            self.fail('"%s" must be true or false' % key)

    def rect(self, key):
        v = self.e.get(key)
        if not (isinstance(v, list) and len(v) == 4 and all(_isnum(x) and abs(x) <= 2000 for x in v) and v[0] < v[2] and v[1] < v[3]):
            self.fail('"%s" must be [left, top, right, bottom] in mm' % key)


def _role(c):
    c.names('nets'); c.text('role', among=ROLES); c.text('source', need=False, among=SOURCES); c.flag('confirmed')


def _xnet(c):
    c.text('name'); nets = c.names('nets', 2); parts = c.names('through')
    if len(parts) != len(nets) - 1:
        c.fail('"through" needs one series part between each two nets (%d nets, %d parts)' % (len(nets), len(parts)))


def _spacing(c):
    # 3W: centre lines at least `widths` track widths apart, or an edge gap in mm
    c.text('name'); c.text('kind', among=('clock', 'aggressor')); c.names('nets'); c.names('allow_nets', 0, need=False)
    c.num('escape_mm', zero=True); w = c.num('widths', most=20); c.num('gap_mm', most=20)
    if w is not None and w <= 1:
        c.fail('"widths" is centre to centre, so it must be more than 1 (3 is the 3W rule)')


def _kelvin(c):
    c.text('name'); f = c.text('force_net'); s = c.names('sense_nets'); c.text('ref'); c.num('max_vias', zero=True, whole=True); c.num('max_tap_mm', zero=True)
    if len(s) > 2: c.fail('"sense_nets" is one net, or the two of a pair')
    if f in s: c.fail('the sense net has the same name as the force net: KiCad cannot tell them apart; '
                      'split it in the schematic with a net tie')


def _hot_loop(c):
    c.text('name'); c.text('switch_net'); c.names('parts', 2); c.names('nets', 1); c.num('max_area_mm2', most=1e6); c.flag('allow_switch_vias')


def _thermal(c):
    c.text('ref'); c.text('pad', need=False); c.num('min_vias', need=True, whole=True); c.num('drill_mm'); c.num('pitch_mm')
    c.text('protection', need=False, among=tuple(VIA_TYPES))


def _testpoint(c):
    c.text('net'); c.num('count', whole=True); c.text('side', need=False, among=('top', 'bottom', 'any')); c.num('min_pad_mm'); c.num('spacing_mm')


_ENTRY = {'roles': _role, 'xnets': _xnet, 'spacing': _spacing, 'kelvin': _kelvin, 'hot_loops': _hot_loop,
          'thermal_pads': _thermal, 'testpoints': _testpoint}


def _placement(d):
    for k in PLACEMENT_LISTS:
        v = d.get(k, [])
        if not isinstance(v, list): raise IntentError('placement.%s must be a list' % k)
        for i, e in enumerate(v):
            c = _Check('placement.%s[%d]' % (k, i), e)
            if k == 'anchors': c.text('ref')
            elif k == 'clusters': c.text('name'); c.names('refs', 2)
            elif k == 'rooms': c.text('name'); c.names('refs'); c.rect('rect'); c.text('side', need=False, among=('top', 'bottom'))
            elif k == 'separations': c.names('a'); c.names('b'); c.num('mm', need=True)
            elif k == 'decap_assign': c.text('cap'); c.text('ic'); c.text('pin', need=False); c.num('max_mm')
            else:
                c.text('name'); c.rect('rect'); c.names('layers', need=False)
                c.names('block')
                if set(e['block']) - {'tracks', 'vias', 'pads', 'copper', 'footprints'}:
                    c.fail('"block" is any of tracks, vias, pads, copper, footprints')


def _named_once(out, key, where):
    seen = set()
    for i, e in enumerate(out.get(key) or []):
        if e['name'] in seen: raise IntentError('%s[%d]: the name %r is used twice' % (where, i, e['name']))
        seen.add(e['name'])


def _written(w):
    """What the KiCad writer noted down in a working copy (kicad_writer.py)."""
    if not isinstance(w, dict): raise IntentError('"written" must be an object')
    xy = lambda v: isinstance(v, list) and len(v) == 2
    ok = {'rules': lambda v: isinstance(v, dict) and all(xy(x) and all(y is None or _isnum(y) for y in x) for x in v.values()),
          'locked': lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v),
          'vias': lambda v: isinstance(v, list) and all(xy(x) and all(map(_isnum, x)) for x in v),
          'files': lambda v: isinstance(v, dict) and all(isinstance(x, str) for x in v.values()),
          'stackup_before': lambda v: isinstance(v, str), 'thickness_before': lambda v: isinstance(v, str)}
    for k, v in w.items():
        if k in ok and not ok[k](v): raise IntentError('written: "%s" is not as the plugin writes it' % k)


def _overrides(v):
    if v is None: return
    if not isinstance(v, dict) or not all(_isnum(x) and 0 < x <= 100 for x in v.values()):
        raise IntentError('fab_profile: "overrides" must give a positive number of mm for each rule')


def validate(data):
    """Checked and normalised copy; IntentError names the first problem."""
    try: return _validate(data)
    except RecursionError: raise IntentError('the intent file is nested too deeply')


def _validate(data):
    if not isinstance(data, dict):
        raise IntentError('the intent file must hold a JSON object')
    M = _markings()
    try:
        M._refuse_non_finite(data, '')
    except M.MarkingsError as e:
        raise IntentError(str(e))
    if data.get('version') != VERSION:
        raise IntentError('unsupported intent version: %r' % (data.get('version'),))
    out = copy.deepcopy(data)
    for k in ('rf', 'currents', 'placement', 'stitch', 'via_protection', 'fab_profile', 'stackup_ref', 'markings_extra'):
        if out.get(k) is not None and not isinstance(out[k], dict):
            raise IntentError('"%s" must be an object' % k)
    try:   # the v1 sections keep their own rules
        v1 = M.validate(markings_view(out, expand=False))
    except M.MarkingsError as e:
        raise IntentError(str(e))
    _put_v1(out, v1)
    for k in LIST_SECTIONS:
        v = out.get(k, [])
        if not isinstance(v, list): raise IntentError('"%s" must be a list' % k)
        for i, e in enumerate(v):
            _ENTRY[k](_Check('%s[%d]' % (k, i), e))
    for k in ('xnets', 'spacing', 'kelvin', 'hot_loops'): _named_once(out, k, k)
    owner = {}
    for x in out.get('xnets') or []:
        for n in x['nets']:
            if n in owner: raise IntentError('net %r is in two extended nets (%s, %s)' % (n, owner[n], x['name']))
            owner[n] = x['name']
    p = out.get('placement') or {}
    _placement(p)
    for k in ('clusters', 'rooms', 'keepouts'): _named_once(p, k, 'placement.' + k)
    vp = out.get('via_protection') or {}
    if vp.get('in_pad') is not None and not (isinstance(vp['in_pad'], str) and vp['in_pad'] in VIA_TYPES):
        raise IntentError('via_protection: "in_pad" must be an IPC-4761 type: %s' % ', '.join(VIA_TYPES))
    fp = out.get('fab_profile') or {}
    if fp: _Check('fab_profile', fp).text('id'); _overrides(fp.get('overrides'))
    if out.get('written') is not None: _written(out['written'])
    sr = out.get('stackup_ref') or {}
    if sr:
        c = _Check('stackup_ref', sr); c.text('source', among=('board', 'preset'))
        if sr['source'] == 'preset': c.text('id')
    return out


# ------------------------------------------------------------ the v1 view
def _put_v1(out, v1):
    for a, where in _MAP:
        v = v1.get(a)
        node = out
        for k in where[:-1]:
            node = node.setdefault(k, {}) if v else node.get(k) or {}
        if v: node[where[-1]] = v
        else: node.pop(where[-1], None)
    for k in ('rf', 'currents'):
        if k in out and not out[k]: del out[k]


def _xnet_groups(data):
    """Length groups that match extended nets, by name or by member.  The
    v1 checks measure single nets, so rolecheck.py has these."""
    names = {n for x in data.get('xnets') or [] for n in [x['name']] + x['nets']}
    return [g for g in (data.get('rf') or {}).get('length_groups') or [] if names & set(g.get('nets') or [])]


def markings_view(data, expand=True):
    """The v1 markings dict this intent stands for.  With `expand`, an
    impedance target on one part of an extended net holds for the rest,
    and length groups over extended nets are left out."""
    out = {'version': 1, 'tool': 'ai-router-intent'}
    if data.get('board'): out['board'] = data['board']
    for k, v in (data.get('markings_extra') or {}).items(): out.setdefault(k, copy.deepcopy(v))
    for a, where in _MAP:
        node = data
        for k in where: node = (node or {}).get(k) if isinstance(node, dict) else None
        if node: out[a] = copy.deepcopy(node)
    if expand:
        away = _xnet_groups(data)
        if away: out['length_groups'] = [g for g in out['length_groups'] if g not in away]
        have = {e.get('net') for e in out.get('impedance') or []}
        for x in data.get('xnets') or []:
            lead = next((e for e in out.get('impedance') or [] if e.get('net') in x['nets']), None)
            for n in x['nets']:
                if lead and n not in have:
                    out['impedance'].append(dict(lead, net=n, via_xnet=x['name'])); have.add(n)
    return out


def with_markings(data, v1):
    """`data` with its v1 sections replaced by an edited v1 dict."""
    out = copy.deepcopy(data) if data else {'version': VERSION, 'tool': 'ai-router-intent'}
    v1 = copy.deepcopy(v1)
    # entries that only stand for an extended net are not the user's
    if v1.get('impedance'): v1['impedance'] = [e for e in v1['impedance'] if not e.get('via_xnet')]
    away = _xnet_groups(out)   # not shown to the v1 editor, so not its to drop
    if away: v1['length_groups'] = [g for g in v1.get('length_groups') or [] if g not in away] + away
    _put_v1(out, v1)
    if v1.get('board'): out['board'] = v1['board']
    extra = {k: v for k, v in v1.items() if k not in _V1_KEYS}
    if extra: out['markings_extra'] = extra
    else: out.pop('markings_extra', None)
    return out


def from_markings(v1, name=None, raw=None):
    """A v1 markings dict as intent v2; nothing is lost."""
    out = with_markings(None, v1)
    if name:
        out['migrated_from'] = {'file': name, 'sha256': hashlib.sha256(raw).hexdigest() if raw is not None else None}
    return out


# ------------------------------------------------------------ files
class Intent:
    def __init__(self, data, path=None):
        self.data, self.path = data, path

    def get(self, section):
        node = self.data
        for k in section.split('.'): node = (node or {}).get(k)
        return node or ([] if section.split('.')[-1] in LIST_SECTIONS + PLACEMENT_LISTS else {})

    def markings_dict(self):
        return markings_view(self.data)

    def xnet_of(self, net):
        return next((x for x in self.data.get('xnets') or [] if net in x['nets']), None)

    def nets_with_role(self, *roles):
        """Confirmed roles only: a proposal has no effect."""
        return sorted({n for r in self.data.get('roles') or [] if r['role'] in roles and r.get('confirmed') for n in r['nets']})

    def has_new_sections(self):
        """Anything the v1 markings could not say?"""
        return any(self.data.get(k) for k in LIST_SECTIONS if k != 'roles') or any((self.data.get('placement') or {}).values()) \
            or bool(self.data.get('fab_profile') or self.data.get('via_protection')
                    or (self.data.get('stackup_ref') or {}).get('source') == 'preset')


def _no_constant(name):
    raise IntentError('%s is not a number' % name)


def read(path):
    try:
        with open(path, encoding='utf-8') as f: data = json.load(f, parse_constant=_no_constant)
    except (OSError, ValueError, RecursionError) as e:
        raise e if isinstance(e, IntentError) else IntentError('cannot read %s: %s' % (os.path.basename(path), e))
    return Intent(validate(data), path)


def load(board_path, migrate=True):
    """The board's intent; made from its markings file when it only has
    one of those; None when it has neither."""
    p = path_for(board_path)
    if os.path.exists(p): return read(p)
    old = _naming.project_sidecar_path(board_path, MARKINGS_SUFFIX)
    if not migrate or not os.path.exists(old): return None
    M = _markings()
    try:
        with open(old, 'rb') as f: raw = f.read()
        v1 = M.validate(json.loads(raw.decode('utf-8'), parse_constant=_no_constant))
    except (OSError, ValueError, RecursionError) as e:
        raise IntentError('%s: %s' % (os.path.basename(old), e))
    return Intent(validate(from_markings(v1, os.path.basename(old), raw)), p)


def stale_markings(board_path):
    """Name of a markings file changed after its intent file was made from
    it (its edits have no effect), or None."""
    p, old = path_for(board_path), _naming.project_sidecar_path(board_path, MARKINGS_SUFFIX)
    if not (os.path.exists(p) and os.path.exists(old)): return None
    try:
        with open(p, encoding='utf-8') as f: want = (json.load(f).get('migrated_from') or {}).get('sha256')
        with open(old, 'rb') as f: raw = f.read()
        got = hashlib.sha256(raw).hexdigest()
        # a backend job carries markings made from the intent itself
        if want != got and json.loads(raw.decode('utf-8')).get('tool') == 'ai-router-intent': return None
    except (OSError, ValueError, AttributeError, RecursionError):
        return None
    return None if want == got else os.path.basename(old)


def save(path, data):
    out = validate(data)
    text = json.dumps(out, indent=2, ensure_ascii=False, allow_nan=False) + '\n'
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f: f.write(text)
    os.replace(tmp, path)
    return out
