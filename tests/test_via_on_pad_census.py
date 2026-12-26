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

"""#72 item 1: the via-on-pad census behind the gate's reported
metric.  Same-net centre-in-pad, foreign-net centre-in-pad and
annulus-overlap are counted separately; a clear via counts
nowhere.  (Tested on the in-memory board: pcbnew's save/load
renumbers programmatically-created nets, which is outside the
unit under test; cmd_summary forwards the helper's dict.)"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))


def _require_pcbnew():
    try:
        import pcbnew  # noqa: F401
    except Exception:
        import pytest
        pytest.skip('pcbnew unavailable')


def _nm(x):
    return int(round(x * 1e6))


def test_via_on_pad_census():
    _require_pcbnew()
    import pcbnew
    from ai_router import worker
    b = pcbnew.BOARD(); b.SetCopperLayerCount(2)
    nets = {}
    for name in ('A', 'B', 'C'):
        nets[name] = pcbnew.NETINFO_ITEM(b, name); b.Add(nets[name])
    fp = pcbnew.FOOTPRINT(b)
    pad = pcbnew.PAD(fp)
    pad.SetSize(pcbnew.VECTOR2I(_nm(1.0), _nm(1.0)))
    pad.SetPosition(pcbnew.VECTOR2I(_nm(20), _nm(20)))
    _ls = pcbnew.LSET(); _ls.AddLayer(pcbnew.F_Cu)
    pad.SetLayerSet(_ls)
    pad.SetNetCode(nets['A'].GetNetCode())
    fp.Add(pad); b.Add(fp)
    for net, x, y in (('A', 20, 20), ('B', 20, 20),
                      ('C', 20.7, 20), ('C', 30, 30)):
        v = pcbnew.PCB_VIA(b)
        v.SetPosition(pcbnew.VECTOR2I(_nm(x), _nm(y)))
        v.SetWidth(_nm(0.6)); v.SetDrill(_nm(0.3))
        v.SetNetCode(nets[net].GetNetCode()); b.Add(v)
    got = worker._via_on_pad_census(b, list(b.GetTracks()))
    assert got == {'centre_same_net': 1, 'centre_foreign_net': 1,
                   'annulus_overlap': 1}, got


# --- #253: the census must read via width WITH a layer ---------
# The no-argument PCB_VIA::GetWidth() overload asserts "called
# without a layer argument" -- a printed warning on wxGTK, a
# MODAL dialog (a hang of cmd_summary) on wxMSW. The census runs
# in a subprocess here so the assert text on stderr is caught.
import json, subprocess  # noqa: E402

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
    _require_pcbnew()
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
    test_via_on_pad_census()
    test_census_reads_via_width_with_a_layer()
    print('via on pad census OK')
