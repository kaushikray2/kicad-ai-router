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

"""Via-on-pad census (#253).

`_via_on_pad_census` read the via radius through the no-argument
`PCB_VIA::GetWidth()` overload. That overload is a trap in
KiCad 10: a via's width is per-layer, so the call asserts
"PCB_VIA::GetWidth called without a layer argument" -- a
printed warning on wxGTK, a MODAL dialog (i.e. a hang of
cmd_summary) on wxMSW. The census now passes the via's top
layer, like every other via-width read in the tree.

The test runs the census in a subprocess and asserts the
assert text never reaches stderr (on wxMSW the same call is
the hang; the Windows leg rests on the auditor's proof).

Run: python3 tests/test_via_on_pad_census.py"""
import json, os, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
try:
    import pcbnew  # noqa: F401
except ImportError:
    import pytest
    pcbnew = pytest.importorskip('pcbnew')

_WORKER = os.path.join(os.path.dirname(__file__), '..', 'ai_router', 'worker.py')

_CHILD = r'''
import importlib.machinery, importlib.util, json, sys
import pcbnew
ld = importlib.machinery.SourceFileLoader('w', sys.argv[1])
sp = importlib.util.spec_from_loader('w', ld); w = importlib.util.module_from_spec(sp); sp.loader.exec_module(w)
def NM(v): return int(round(v * 1e6))
b = pcbnew.BOARD()
ni = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(ni); code = ni.GetNetCode()
fp = pcbnew.FOOTPRINT(b); fp.SetReference('U1'); b.Add(fp)
p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2))); p.SetPosition(pcbnew.VECTOR2I(NM(10), NM(10)))
ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
p.SetNetCode(code); p.SetName('1'); fp.Add(p)
v = pcbnew.PCB_VIA(b)
v.SetPosition(pcbnew.VECTOR2I(NM(10), NM(10))); v.SetDrill(NM(0.3))
v.SetWidth(pcbnew.F_Cu, NM(0.6)); v.SetWidth(pcbnew.B_Cu, NM(0.6))
v.SetNetCode(code); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); b.Add(v)
out = w._via_on_pad_census(b, list(b.GetTracks()))
print('CENSUS ' + json.dumps(out))
'''


def test_census_reads_via_width_with_a_layer():
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join([p for p in sys.path if p])
    cp = subprocess.run([sys.executable, '-c', _CHILD, os.path.abspath(_WORKER)],
                        capture_output=True, text=True, env=env, timeout=300)
    assert cp.returncode == 0, cp.stderr[-2000:]
    assert 'called without a layer argument' not in cp.stderr, cp.stderr[-2000:]
    line = [l for l in cp.stdout.splitlines() if l.startswith('CENSUS ')]
    assert line, cp.stdout + cp.stderr[-2000:]
    out = json.loads(line[0][len('CENSUS '):])
    assert out['centre_same_net'] == 1, out
    assert out['centre_foreign_net'] == 0, out


if __name__ == '__main__':
    test_census_reads_via_width_with_a_layer()
    print('via on pad census OK')
