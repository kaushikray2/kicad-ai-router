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
"""Issue #306 (refs #262 P-D): a timed-out finish_attempt orphaned its
finish_attempt_once grandchild, which later overwrote the leg's
output board. Reproduction through the REAL call chain
(cmd_finish_leg -> finish_attempt -> finish_attempt_once) with two
test doubles that change no production behaviour:

- a stub COPY of worker.py whose rung (finish_attempt_once) is
env-gated: victim V1's rung sleeps 6 s and then writes
ORPHAN-RUNG-BOARD to its --out; victim V2's rung writes
ATTEMPT-2-BOARD at once. The copy's finish_leg attempt timeout is
scaled 300 -> 3 s so the outer timeout fires in test time (the
scale patch accepts both the pre-fix subprocess.run shape and the
post-fix _run_group shape).
- _plan_attempts monkeypatched in the driver to offer [V1, V2]
(planning is not what is under test).

Pre-fix: finish_leg's plain subprocess.run(timeout) kills only the
coordinator; the V1 rung lives on and at 6 s overwrites the shared
out_path that attempt 2 already routed into. Post-fix: the attempt
runs in its own session and the group kill takes the rung with it;
the rung's output is private to the coordinator in any case.
Scenario 2 drives cmd_finish_attempt directly with a 2 s budget:
the rung timeout must surface as timeout_hit (the #269 channel,
previously unreachable on this path), out_path must stay untouched,
and no rung process may survive.
Run: python3 tests/test_finish_attempt_orphan.py  (needs pcbnew)
Under pytest the checks are one collected test and nothing executes
at import (refs #320). The timing behaviour of the scenarios is
unchanged."""
import importlib.machinery, importlib.util, os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
try:
    import pcbnew
except ImportError:
    import pytest
    pcbnew = pytest.importorskip('pcbnew')

REAL_WORKER = os.path.join(os.path.dirname(__file__), '..', 'ai_router', 'worker.py')

fails = []
def check(name, cond):
    print(('PASS ' if cond else 'FAIL ') + name)
    if not cond: fails.append(name)

def build_stub(tmpdir):
    src = open(REAL_WORKER, encoding='utf-8').read()
    # Scale the finish_leg attempt timeout 300 -> 3 (first
    # 'finish_attempt' cmdline in the file is cmd_finish_leg's).
    anchor = "[sys.executable, os.path.abspath(__file__), 'finish_attempt',"
    i = src.index(anchor)
    window = src[i:i + 1500]
    if 'timeout=300' in window:
        src = src[:i] + window.replace('timeout=300', 'timeout=3', 1) + src[i + 1500:]
    elif '_run_group(cmdline, 300)' in window:
        src = src[:i] + window.replace('_run_group(cmdline, 300)', '_run_group(cmdline, 3)', 1) + src[i + 1500:]
    else:
        raise AssertionError('attempt timeout anchor not found')
    # Env-gated rung stub, inserted at the top of
    # cmd_finish_attempt_once (production code never sets the var).
    defline = 'def cmd_finish_attempt_once(board_path, out_path, net, victims, bump=0.0):'
    assert src.count(defline) == 1
    stub = defline + '''
    if os.environ.get('AIR306_RUNG_STUB'):
        if 'V1' in victims:
            import time as _t306; _t306.sleep(6)
            with open(out_path, 'w') as _f306: _f306.write('ORPHAN-RUNG-BOARD')
            return {'ladder': 'routed', 'result': {'status': 'routed', 'net': net}}
        if 'V2' in victims:
            with open(out_path, 'w') as _f306: _f306.write('ATTEMPT-2-BOARD')
            return {'ladder': 'routed', 'result': {'status': 'routed', 'net': net}}
'''
    src = src.replace(defline, stub, 1)
    # The stub must resolve worker.py's sibling imports (dsn_law,
    # astar_kernel): symlink the real package files beside it.
    real_dir = os.path.dirname(os.path.abspath(REAL_WORKER))
    for name in os.listdir(real_dir):
        if name != 'worker.py':
            try: os.symlink(os.path.join(real_dir, name), os.path.join(tmpdir, name))
            except Exception: pass
    stub_path = os.path.join(tmpdir, 'worker.py')
    with open(stub_path, 'w', encoding='utf-8') as f: f.write(src)
    return stub_path

def load_stub(stub_path):
    ld = importlib.machinery.SourceFileLoader('w306', stub_path)
    sp = importlib.util.spec_from_loader('w306', ld)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    return m

def mk_board(path):
    b = pcbnew.BOARD()
    nn = pcbnew.NETINFO_ITEM(b, 'N'); b.Add(nn); code = nn.GetNetCode()
    for x in (20, 60):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference('U%d' % x)
        p = pcbnew.PAD(fp)
        p.SetPosition(pcbnew.VECTOR2I(int(x * 1e6), int(20 * 1e6)))
        p.SetSize(pcbnew.VECTOR2I(int(1e6), int(1e6)))
        p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNumber('1'); p.SetNetCode(code); fp.Add(p); b.Add(fp)
    pcbnew.SaveBoard(path, b)

def live_rungs(tmpdir):
    # PIDs of finish_attempt_once processes belonging to the stub
    # copy (Linux /proc; empty list where /proc does not exist).
    out = []
    if not os.path.isdir('/proc'): return out
    for pid in os.listdir('/proc'):
        if not pid.isdigit(): continue
        try:
            args = open('/proc/%s/cmdline' % pid, 'rb').read().split(b'\0')
        except Exception: continue
        if b'finish_attempt_once' in args and any(tmpdir.encode() in a for a in args):
            out.append(int(pid))
    return out

def _run_checks():
    tmp = tempfile.mkdtemp(prefix='air306-')
    stub_path = build_stub(tmp)
    w = load_stub(stub_path)
    board = os.path.join(tmp, 'in.kicad_pcb'); mk_board(board)
    out = os.path.join(tmp, 'out.kicad_pcb')

    plan_calls = [0]
    def fake_plan(board_in, net):
        plan_calls[0] += 1
        if plan_calls[0] > 1: return None
        return (('U20.1',), ('U60.1',), [['V1'], ['V2']])
    w._plan_attempts = fake_plan
    w._TABU = None  # in-process tabu state starts empty

    os.environ['AIR306_RUNG_STUB'] = '1'
    try:
        # --- scenario 1: the finish_leg outer timeout -------------------
        t0 = time.time()
        res = w.cmd_finish_leg(board, out, 'N')
        check('leg routed via attempt 2', res.get('status') == 'routed')
        check('out holds attempt 2 board at return',
              os.path.exists(out) and open(out).read() == 'ATTEMPT-2-BOARD')
        check('no live rung grandchild after the outer timeout', live_rungs(tmp) == [])
        while time.time() - t0 < 8.5: time.sleep(0.25)  # the V1 rung would write at ~6 s
        check('out unchanged after the rung would have finished',
              open(out).read() == 'ATTEMPT-2-BOARD')
        check('no live rung grandchild at the end', live_rungs(tmp) == [])
        # --- scenario 2: coordinator budget -> timeout_hit --------------
        out2 = os.path.join(tmp, 'out2.kicad_pcb')
        with open(out2, 'w') as f: f.write('SENTINEL')
        try:
            res2 = w.cmd_finish_attempt(board, out2, 'N', ['V1'], budget=2)
            check('rung timeout surfaces as timeout_hit', res2.get('timeout_hit') is True and res2.get('reason') == 'timeout')
        except TypeError:
            check('rung timeout surfaces as timeout_hit (no budget parameter pre-fix)', False)
        check('coordinator left out_path untouched', open(out2).read() == 'SENTINEL')
        check('no live rung after the coordinator timeout', live_rungs(tmp) == [])
    finally:
        os.environ.pop('AIR306_RUNG_STUB', None)
    return fails

def test_finish_attempt_orphan():
    assert not _run_checks()

if __name__ == '__main__':
    if _run_checks():
        print('FAILED:', fails); sys.exit(1)
    print('all #306 orphan checks passed')