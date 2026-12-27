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
"""Netclasses in a .kicad_pro, read and written the way both KiCad and the
engine resolve them.  Shared by the pipeline and the KiCad writer."""
import functools, json, os, re

# KiCad's built-in Default netclass values (what LoadBoard synthesises
# when a board has no .kicad_pro); used as the clone source for an
# engineered-net class when there is no project class to clone.
_ENG_DEFAULT_CLASS = {'bus_width': 12, 'clearance': 0.2, 'diff_pair_gap': 0.2,
                      'diff_pair_via_gap': 0.25, 'diff_pair_width': 0.25,
                      'line_style': 0, 'microvia_diameter': 0.3,
                      'microvia_drill': 0.1, 'name': 'Default',
                      'pcb_color': 'rgba(0, 0, 0, 0.000)', 'priority': 2147483647,
                      'schematic_color': 'rgba(0, 0, 0, 0.000)',
                      'track_width': 0.2, 'tuning_profile': '',
                      'via_diameter': 0.8, 'via_drill': 0.4, 'wire_width': 6}


# ---- engineered netclasses (#325)
# Two readers resolve a net's class differently.  KiCad 10 merges every
# matching class field by field, LOWEST priority number first (Default is
# INT_MAX).  The pinned engine takes the first match only, assignments
# before patterns, and fills gaps from Default.  An engineered class
# therefore carries every value the net already had, takes a priority
# below all others, and is listed first.
def _nc_priority(c):
    p = c.get('priority')
    return p if isinstance(p, int) else -1  # absent: assume it could outrank 0


def _nc_open(pro_path, prefix):
    """(project data, its net_settings) of a project file, or of one already
    loaded, ready for `prefix` classes: a
    Default is present and this step's earlier classes are gone."""
    data = pro_path if isinstance(pro_path, dict) else None
    if data is None and os.path.exists(pro_path):
        try:
            with open(pro_path, encoding='utf-8') as fh:
                data = json.load(fh)
        except Exception:
            data = None
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get('net_settings'), dict):
        data['net_settings'] = {}
    ns = data['net_settings']
    mine = lambda n: prefix is not None and str(n or '').startswith(prefix)
    ns['classes'] = [c for c in ns.get('classes') or [] if isinstance(c, dict) and not mine(c.get('name'))]
    ns['netclass_patterns'] = [q for q in ns.get('netclass_patterns') or []
                               if isinstance(q, dict) and not mine(q.get('netclass'))]
    if isinstance(ns.get('netclass_assignments'), dict):
        for net, v in ns['netclass_assignments'].items():
            if isinstance(v, list): ns['netclass_assignments'][net] = [n for n in v if not mine(n)]
    if not any(c.get('name') == 'Default' for c in ns['classes']):
        ns['classes'].insert(0, dict(_ENG_DEFAULT_CLASS))
    return data, ns


@functools.lru_cache(maxsize=200000)
def _nc_match(pattern, net):
    # KiCad's matcher: a wildcard match, or a regular expression for the whole name
    wild = ''.join('.*' if ch == '*' else '.' if ch == '?' else re.escape(ch) for ch in pattern)
    if re.fullmatch(wild, net, re.S): return True
    try: return re.fullmatch(pattern, net) is not None
    except re.error: return False


def _nc_effective(ns, net):
    """The class values a net has now, merged the way KiCad does."""
    got = (ns.get('netclass_assignments') or {}).get(net) or []
    names = set([got] if isinstance(got, str) else got)
    names |= {q.get('netclass') for q in ns['netclass_patterns'] if _nc_match(str(q.get('pattern') or ''), net)}
    found = sorted((c for c in ns['classes'] if c.get('name') in names and c.get('name') != 'Default'),
                   key=lambda c: (_nc_priority(c), str(c.get('name'))))
    out = dict(_ENG_DEFAULT_CLASS)
    for c in [c for c in ns['classes'] if c.get('name') == 'Default'] + found[::-1]:
        out.update({k: v for k, v in c.items()
                    if v not in (None, '', 'rgba(0, 0, 0, 0.000)') and k not in ('name', 'priority')})
    return out


def _nc_add(ns, base_name, values, nets):
    """Add one engineered class for `nets`; returns its name."""
    used = {c.get('name') for c in ns['classes']}
    name, k = base_name, 2
    while name in used:
        name = '%s_%d' % (base_name, k)
        k += 1
    low = min([0] + [_nc_priority(c) for c in ns['classes']])
    ns['classes'].append(dict(values, name=name, priority=low - 1))
    ns['netclass_patterns'][:0] = [{'netclass': name, 'pattern': n} for n in nets]
    asg = ns.get('netclass_assignments')
    for n in nets:
        if isinstance(asg, dict) and asg.get(n):
            asg[n] = [name] + ([asg[n]] if isinstance(asg[n], str) else list(asg[n]))
    return name


def _nc_profiles(pro_path, prefix):
    """{net: tuning profile} of a project's `prefix` classes: what a step
    that makes those classes anew has to carry over."""
    try:
        with open(pro_path, encoding='utf-8') as fh: ns = json.load(fh).get('net_settings') or {}
        named = {c.get('name'): c.get('tuning_profile') for c in ns.get('classes') or [] if str(c.get('name') or '').startswith(prefix) and c.get('tuning_profile')}
        return {q.get('pattern'): named[q.get('netclass')] for q in ns.get('netclass_patterns') or [] if q.get('netclass') in named}
    except (OSError, ValueError, AttributeError): return {}


def _nc_label(prefix, text, fallback):
    return prefix + (re.sub(r'[^A-Za-z0-9]+', '_', text).strip('_') or fallback)


def _nc_save(pro_path, data):
    with open(pro_path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=1)
