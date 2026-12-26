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
"""Issue #165 (Option B): per-fault snapshot/rollback in
cmd_fix_violations. The masking case from the issue, reproduced
geometrically: a batch of 4 faults -- three dangling stubs (clean
rip-only fixes, -1 each) and one tracks_crossing whose only
re-close is a two-via layer hop. The board's netclass vias have a
0.04 mm annulus against a 0.10 mm DRC minimum, so the hop's two
vias are two NEW annular_width faults the bridge's exact checker
does not model. Pre-fix the batch reported all 4 fixed and the
gate count netted 4 -> 2 (a pass) while the +2 regression shipped
inside the "successful" repair. Post-fix the crossing fault's
attempts are recounted (4 -> 5) and rolled back, the stubs still
fix, and fault_outcomes records every attempt's before/after
counts for the ledger.
Run: python3 tests/test_fix_violations_snapshot.py  (needs pcbnew + kicad-cli)
Under pytest the checks are one collected test and nothing executes
at import (refs #320)."""
import importlib.machinery, importlib.util, json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
try:
    import pcbnew
except ImportError:
    import pytest
    pcbnew = pytest.importorskip('pcbnew')
ld = importlib.machinery.SourceFileLoader('w', os.path.join(os.path.dirname(__file__), '..', 'ai_router', 'worker.py'))
sp = importlib.util.spec_from_loader('w', ld); w = importlib.util.module_from_spec(sp); sp.loader.exec_module(w)
import pipeline

def NM(v): return int(v * 1e6)
_refseq = [0]
def mk_pad(b, code, x, y):
    fp = pcbnew.FOOTPRINT(b)
    _refseq[0] += 1
    fp.SetReference('U%d' % _refseq[0])
    p = pcbnew.PAD(fp)
    p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y))); p.SetSize(pcbnew.VECTOR2I(NM(1.0), NM(1.0)))
    p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
    p.SetNumber('1'); p.SetNetCode(code); fp.Add(p); b.Add(fp)
    return p

def mk_track(b, code, x1, y1, x2, y2, layer=pcbnew.F_Cu):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(NM(x1), NM(y1))); t.SetEnd(pcbnew.VECTOR2I(NM(x2), NM(y2)))
    t.SetWidth(NM(0.25)); t.SetLayer(layer); t.SetNetCode(code); b.Add(t)
    return t

def drc_faults(path):
    jp = path + '.drc.json'
    p = subprocess.run(['kicad-cli', 'pcb', 'drc', '--refill-zones', '--format', 'json', '--output', jp, path],
                       capture_output=True, text=True, timeout=900)
    assert p.returncode == 0 and os.path.exists(jp), p.stderr
    doc = json.load(open(jp))
    return [v['type'] for v in (doc.get('violations') or []) if (v.get('type') or '') in pipeline.FAULT_CLASSES and (v.get('items') or [])]

fails = []
def check(name, cond):
    print(('PASS ' if cond else 'FAIL ') + name)
    if not cond: fails.append(name)

def _run_checks():
    b = pcbnew.BOARD()
    na = pcbnew.NETINFO_ITEM(b, 'A'); b.Add(na); ac = na.GetNetCode()
    nb = pcbnew.NETINFO_ITEM(b, 'B'); b.Add(nb); bc = nb.GetNetCode()
    nc_ = pcbnew.NETINFO_ITEM(b, 'C'); b.Add(nc_); cc = nc_.GetNetCode()
    # thin-annulus vias: dia 0.70 / drill 0.62 -> 0.04 mm annulus vs the
    # 0.10 mm DRC minimum, so every via a bridge draws is an
    # annular_width fault (the class _new_items_clean does not check).
    ds = b.GetDesignSettings(); ds.m_ViasMinAnnularWidth = NM(0.10)
    dc = ds.m_NetSettings.GetDefaultNetclass(); dc.SetViaDiameter(NM(0.70)); dc.SetViaDrill(NM(0.62))
    # A: a board-wide wall; B: crossing it (planner window cannot reach
    # A's ends, so B's re-close must hop layers); C: three stubs.
    mk_pad(b, ac, 5, 20); mk_pad(b, ac, 75, 20); mk_track(b, ac, 5, 20, 75, 20)
    mk_pad(b, bc, 40, 6); mk_pad(b, bc, 40, 34); mk_track(b, bc, 40, 6, 40, 34)
    mk_pad(b, cc, 10, 40); mk_pad(b, cc, 30, 40); mk_track(b, cc, 10, 40, 30, 40)
    mk_track(b, cc, 14, 40, 14, 44); mk_track(b, cc, 20, 40, 20, 44); mk_track(b, cc, 26, 40, 26, 44)
    tmp = tempfile.mkdtemp(); p_in = os.path.join(tmp, 'in.kicad_pcb'); pcbnew.SaveBoard(p_in, b)
    before = drc_faults(p_in)
    check('fixture: 4 faults before (1 crossing + 3 dangling)', len(before) == 4 and before.count('track_dangling') == 3, )
    # pipeline order (FAULT_FIX_ORDER): the crossing works first
    faults = [{'type': 'tracks_crossing', 'x': 40, 'y': 20, 'nets': ['B', 'A']},
              {'type': 'track_dangling', 'x': 14, 'y': 44, 'nets': ['C']},
              {'type': 'track_dangling', 'x': 20, 'y': 44, 'nets': ['C']},
              {'type': 'track_dangling', 'x': 26, 'y': 44, 'nets': ['C']}]
    p_out = os.path.join(tmp, 'out.kicad_pcb')
    r = w.cmd_fix_violations(p_in, p_out, faults)
    check('result carries fault_outcomes, one per fault', len(r.get('fault_outcomes') or []) == 4)
    oc = {o['type']: o for o in r['fault_outcomes']}
    xo = oc['tracks_crossing']
    check('crossing: first attempt is net B', xo['attempts'][0]['net'] == 'B')
    check('crossing: B attempt rolled back on a 4 -> 5 recount', xo['attempts'][0]['outcome'] == 'rolled_back'
          and xo['attempts'][0]['faults_before'] == 4 and xo['attempts'][0]['faults_after'] == 5)
    check('stubs: all three fixed', len([f for f in r['fixed'] if f['type'] == 'track_dangling']) == 3)
    after = drc_faults(p_out)
    check('no annular_width regression shipped', 'annular_width' not in after)
    check('no dangling stubs left', 'track_dangling' not in after)
    check('at most the original crossing remains', len(after) <= 1)
    b2 = pcbnew.LoadBoard(p_out)
    check('no bridge vias in the output', not [t for t in b2.GetTracks() if t.Type() == pcbnew.PCB_VIA_T])
    return fails

def test_fix_violations_snapshot_rollback():
    assert not _run_checks()

if __name__ == '__main__':
    if _run_checks():
        print('FAILED:', fails); sys.exit(1)
    print('fix_violations snapshot/rollback OK')