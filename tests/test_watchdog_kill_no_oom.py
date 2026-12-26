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

"""refs #311: a race-watchdog kill must never be labelled
out-of-memory.

The portfolio race watchdog (pipeline._race_heat, via
_kill_leg) kills a leg process group with SIGTERM, then SIGKILL
after a grace period -- the same signal the OOM surfaces name.
This test drives the real watchdog path end to end: a fake leg
runner (pl.RACE_LEG patched, the test_portfolio_racing pattern)
that spawns a sleeper child -- its "engine" -- and then sleeps
itself, never writing a result. With the watchdog stubbed to
2 s, the heat must resolve as a watchdog failure in the
watchdog's own words, "out of memory" must appear nowhere in
the outcome, and the leg's whole group, grandchild included,
must be dead.

Enumeration note (RESULTS-311C): the leg cannot write the OOM
wording itself -- it dies with its own group (no signal
handlers are installed anywhere in ai_router or docker), and
every outcome for a killed leg is synthesized by the parent
('out-raced', 'leg watchdog: no result within N s',
'leg runner exited N without a result'). This test pins that
property so a future change that lets a killed leg's -9 reach a
naming surface fails here first.

POSIX only: the group-kill semantics under test are POSIX
(Windows _kill_leg drives taskkill instead), so the test skips
there with that reason.
Run: python3 tests/test_watchdog_kill_no_oom.py"""
import json, os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
import pipeline as pl


class _Skip(Exception):
    pass


def _skip(reason):
    try:
        import pytest
        pytest.skip(reason)
    except ImportError:
        raise _Skip(reason)


FAKE_LEG = '''import json, os, subprocess, sys, time
job = json.load(open(sys.argv[1]))
wd = job['workdir']
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])
with open(os.path.join(wd, 'grandchild.pid'), 'w') as f: f.write(str(child.pid))
time.sleep(300)
'''


def _pid_dead(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    try:
        with open('/proc/%d/stat' % pid) as f:
            return f.read().rsplit(')', 1)[1].split()[0] == 'Z'
    except Exception:
        return False


def test_watchdog_kill_never_says_out_of_memory():
    if os.name == 'nt':
        _skip('the process-group watchdog kill is POSIX; the Windows _kill_leg drives taskkill instead')
    d = tempfile.mkdtemp(prefix='air-watchdog-')
    runner = os.path.join(d, 'fake_leg.py')
    with open(runner, 'w') as f: f.write(FAKE_LEG)
    pipe = object.__new__(pl.Pipeline)
    pipe.workdir = d
    pipe.base = os.path.join(d, 'input.kicad_pcb')
    with open(pipe.base, 'w') as f: f.write('input')
    pipe.cfg = {}
    pipe._base_starved = []; pipe._base_banned = []
    pipe._base_sha = None; pipe._copper_layers = []
    pipe.deadline_passed = lambda: False
    pipe._leg_watchdog_s = lambda: 2
    old = pl.RACE_LEG
    pl.RACE_LEG = runner
    try:
        t0 = time.time()
        outcomes = pipe._race_heat(['tm_relax'], 0)
        wall = time.time() - t0
    finally:
        pl.RACE_LEG = old
    assert wall < 30, wall  # the 300 s leg was reaped, not awaited
    assert len(outcomes) == 1, outcomes
    oc = outcomes[0]
    assert oc['status'] == 'failed', oc
    assert 'leg watchdog' in oc.get('error', ''), oc
    assert 'out of memory' not in str(oc), oc
    # The leg's child -- its stand-in engine, in the leg's own
    # process group -- died with the group. Bounded polling, no
    # fixed sleeps.
    pidfile = os.path.join(d, 'race-0-tm-relax', 'grandchild.pid')
    deadline = time.time() + 15
    pid = None
    while time.time() < deadline:
        if os.path.exists(pidfile):
            pid = int(open(pidfile).read())
            break
        time.sleep(0.1)
    assert pid is not None, 'the fake leg never started its child'
    while time.time() < deadline:
        if _pid_dead(pid):
            break
        time.sleep(0.1)
    assert _pid_dead(pid), 'grandchild %d survived the watchdog group kill' % pid


if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    _skipped = 0
    for _n, _f in _fns:
        try:
            _f(); print('ok', _n)
        except BaseException as e:
            if type(e).__name__ in ('Skipped', '_Skip'):
                _skipped += 1; print('skip', _n)
            else:
                raise
    print('PASS test_watchdog_kill_no_oom (%d tests, %d skipped)' % (len(_fns), _skipped))
