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
"""#265: _cands_conflict must treat "one candidate's victim set
contains the other candidate's net" as a conflict. A candidate's
victims are nets whose copper its leg rips up; if net X's selected
leg rips net Y's copper while net Y's own selected leg also runs in
the same ilp_repair round, the legs sabotage each other by
construction, however far apart they are geometrically. Before the
fix the check covered shared victims and geometric proximity only,
so the issue's synthetic pair (X rips Y, legs 100 mm apart)
returned False and both legs were ILP-selectable together.

Run: python3 tests/test_cands_conflict_victim_net.py  (pure unit
test; loads worker.py, which needs pcbnew importable)"""
import importlib.machinery, importlib.util, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
try:
    import pcbnew
except ImportError:
    import pytest
    pcbnew = pytest.importorskip('pcbnew')
ld = importlib.machinery.SourceFileLoader('w', os.path.join(os.path.dirname(__file__), '..', 'ai_router', 'worker.py'))
sp = importlib.util.spec_from_loader('w', ld); w = importlib.util.module_from_spec(sp); sp.loader.exec_module(w)


def _cand(net, victims, x, y):
    return {'net': net, 'victims': tuple(victims),
            'segs': [(0, x, y, x + 5.0, y)], 'vias': [],
            'cost': 1.0, 'tw': 0.25, 'vr': 0.3}


def test_victim_net_conflict_far_apart():
    # The issue's repro, verbatim geometry: X's leg rips Y, the legs
    # are 100 mm apart, no shared victims, no proximity.
    c1 = {'net': 'X', 'victims': ('Y',), 'segs': [(0, 0.0, 0.0, 5.0, 0.0)], 'vias': [], 'cost': 1.0, 'tw': 0.25, 'vr': 0.3}
    c2 = {'net': 'Y', 'victims': (), 'segs': [(0, 100.0, 100.0, 105.0, 100.0)], 'vias': [], 'cost': 1.0, 'tw': 0.25, 'vr': 0.3}
    assert w._cands_conflict(c1, c2, 0.2) is True
    assert w._cands_conflict(c2, c1, 0.2) is True  # symmetric


def test_victim_net_conflict_reverse_direction():
    # Only the second candidate rips the first's net.
    c1 = _cand('A', (), 0.0, 0.0)
    c2 = _cand('B', ('A',), 100.0, 100.0)
    assert w._cands_conflict(c1, c2, 0.2) is True
    assert w._cands_conflict(c2, c1, 0.2) is True


def test_unrelated_candidates_still_do_not_conflict():
    # Control: a victim that is neither candidate's net, legs far
    # apart -- the new check must not over-fire.
    c1 = _cand('A', ('Z',), 0.0, 0.0)
    c2 = _cand('B', (), 100.0, 100.0)
    assert w._cands_conflict(c1, c2, 0.2) is False
    c3 = _cand('C', ('W',), 200.0, 200.0)
    assert w._cands_conflict(c1, c3, 0.2) is False


if __name__ == '__main__':
    test_victim_net_conflict_far_apart()
    test_victim_net_conflict_reverse_direction()
    test_unrelated_candidates_still_do_not_conflict()
    print('cands conflict victim-net OK')
