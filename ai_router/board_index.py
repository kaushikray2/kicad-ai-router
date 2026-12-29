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

"""Board index for the markings editor: the board's nets,
footprints (reference, value, pad -> net, AIRule* properties) and
copper layer names, read from the board FILE as text -- no pcbnew,
which KiCad 11 no longer has (Phase 7).

Guarded exactly like board_facts.load_facts: returns None on ANY
failure, never raises -- the editor then opens with an empty index and
says so, rather than failing.
"""
try:
    from . import kicad_text
except ImportError:
    import kicad_text

RULE_PROPERTIES = ('AIRuleDecapMm', 'AIRuleEdgeClearanceMm', 'AIRuleClass')


def load_index(board_path):
    # -> {'nets': [names], 'footprints': [{'ref', 'value',
    #     'pads': {pad: net}, 'properties': {name: text}}],
    #     'layers': [canonical copper names]}  or None.
    try:
        b = kicad_text.load(board_path)
        if b is None or not b.copper: return None
        fps = [{'ref': f['ref'], 'value': f['value'], 'pads': {p['num']: p['net'] for p in f['pads']},
                'properties': {k: f['rules'][k] for k in RULE_PROPERTIES if f['rules'].get(k)}} for f in b.footprints]
        nets = b.nets() | b.track_nets() | {z['net'] for z in b.zones() if z['net']}
        return {'nets': sorted(nets), 'footprints': sorted(fps, key=lambda f: f['ref']), 'layers': kicad_text.canon_layers(len(b.copper))}
    except Exception:
        return None
