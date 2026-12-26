#!/usr/bin/env python3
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

"""KiCad's DRC report limit (#334). stdlib only; shared by pipeline.py
and worker.py.

kicad-cli stops listing a violation type at 199 items, 499 for
clearance and unconnected_items (measured in kaushikray2/TraceMaker
PR 103; no count above either in 9,594 saved gate records). A count at
the limit is therefore a minimum, not a count."""

LIMIT = 199
LIMITS = {'clearance': 499, 'unconnected_items': 499}

# Types whose real count follows from each via's or hole's own size
# against the board's minimum, so the worker can count them itself
# (cmd_size_census) when KiCad stops listing.
COUNTABLE = ('via_diameter', 'drill_out_of_range')

def at_limit(kind, count):
    return int(count or 0) >= LIMITS.get(kind, LIMIT)

def capped_types(classes):
    return sorted(k for k, n in (classes or {}).items() if at_limit(k, n))

def use_exact(classes, exact):
    """The classes with each capped, countable type replaced by its exact
    count, and the counts used. A count below what KiCad listed is not
    believed: that type stays capped."""
    used = {k: int(exact[k]) for k in capped_types(classes)
            if k in COUNTABLE and int((exact or {}).get(k) or 0) >= classes[k]}
    return dict(classes, **used), used
