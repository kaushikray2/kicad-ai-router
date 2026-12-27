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
"""Fab limits and stackups shipped with the plugin (fab_profiles.json).

Each entry names the page it was read from and the day.  A value the fab
does not publish is left out, never guessed."""
import json, os, re

_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fab_profiles.json')
# the names KiCad uses in the project file's design rules
RULES = ('min_track_width', 'min_clearance', 'min_via_diameter', 'min_through_hole_diameter',
         'min_via_annular_width', 'min_hole_clearance', 'min_hole_to_hole', 'min_copper_edge_clearance')
# limits KiCad only takes as custom rules
PAD_RULES = ('pad_annular', 'pad_hole_clearance', 'pad_hole_to_hole')
# what KiCad 10 uses for a value the project file does not give
KICAD_MIN = {'min_track_width': .2, 'min_clearance': 0.0, 'min_via_diameter': .5, 'min_through_hole_diameter': .3,
             'min_via_annular_width': .1, 'min_hole_clearance': .25, 'min_hole_to_hole': .25, 'min_copper_edge_clearance': .5}
# the board value KiCad holds pads to while there is no rule for them
PAD_BASE = {'pad_annular': 'min_via_annular_width', 'pad_hole_clearance': 'min_hole_clearance', 'pad_hole_to_hole': 'min_hole_to_hole'}


def _load():
    with open(_FILE, encoding='utf-8') as f: return json.load(f)


def board_min(rules, key):
    """The minimum a board has now (mm); rules: the project's values."""
    v = (rules or {}).get(PAD_BASE.get(key, key))
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else KICAD_MIN[PAD_BASE.get(key, key)]


def profiles(): return _load()['profiles']


def stackups(copper_layers=None):
    return [s for s in _load()['stackups'] if copper_layers is None or n_copper(s) == copper_layers]


def n_copper(stack): return sum(l['type'] == 'copper' for l in stack['layers'])


def profile(pid): return next((p for p in profiles() if p['id'] == pid), None)


def stackup(sid): return next((s for s in stackups() if s['id'] == sid), None)


def limits(prof, copper_layers):
    """The profile's limits for a board with this many copper layers."""
    for key, v in (prof.get('layers') or {}).items():
        m = re.fullmatch(r'(\d+)(?:-(\d+)|(\+))?', key)
        lo = int(m.group(1)); hi = int(m.group(2)) if m.group(2) else 99 if m.group(3) else lo
        if lo <= copper_layers <= hi or (lo == 4 and copper_layers == 3): return dict(v)
    return {}


def with_overrides(fab, copper_layers):
    """Limits for an intent's fab_profile section: the shipped profile (or
    none for id "custom") with the user's own values on top."""
    p = profile(fab.get('id')) or {}
    out = limits(p, copper_layers)
    out.update({k: float(v) for k, v in (fab.get('overrides') or {}).items() if k in RULES + PAD_RULES and v})
    return out
