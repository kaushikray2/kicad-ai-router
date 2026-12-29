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

"""Board facts for the dialog (v1.12, #168): the open board's
stackup and zone map, read from the board FILE -- the same data the
worker's board_summary computes at run start (copper_layers /
layer_aliases / pour_layers), surfaced at dialog open time instead.

Read as text: no pcbnew, which KiCad 11 no longer has (Phase 7).
load_facts returns None on ANY failure: detection is an aid, never a
gate (proposal 4.4 fallback -- the dialog then keeps the saved config
exactly as before). Never raises.
"""
try:
    from . import kicad_text
except ImportError:
    import kicad_text


def load_facts(board_path):
    # -> {'layers': [{'canonical':..., 'name':...}, ...],
    #     'zones_by_layer': {canonical: [net, ...]},
    #     'copper_count': int, 'zone_count': int}  or None.
    try:
        b = kicad_text.load(board_path)
        if b is None or not b.copper: return None
        names = dict(b.copper); canon = kicad_text.canon_layers(len(names)); by = {c: [] for c in canon}
        zones = [z for z in b.zones() if not z['rule_area']]   # (#181): rule areas are not pours
        for z in zones:
            for c in z['layers']:
                if z['net'] and c in by: by[c].append(z['net'])
        return {'layers': [{'canonical': c, 'name': names.get(c, c)} for c in canon], 'zones_by_layer': by,
                'copper_count': len(canon), 'zone_count': len(zones)}
    except Exception:
        return None
