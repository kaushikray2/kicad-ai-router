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
# along with this program. If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""refs #314: a cancel must take the job's whole process tree down.

Before the fix, server.py's cancel killed only the runner's own
process group. The tree's heavy children root their own sessions
-- race legs (pipeline._spawn_leg), worker coordinators
(worker._worker_child) and the KRT / Freerouting engine groups
(worker._run_group) -- so they survived every cancel as orphans
in the container. The fix: every detached spawn registers its
process group in the per-job registry (ai_router/
child_registry.py, path via AIR_CHILD_REGISTRY), the runner's
SIGTERM handler kills every registered group before exiting,
and every registry-configured spawn arms PR_SET_PDEATHSIG on
Linux so a child whose parent dies is taken by the kernel even
if the registry path never runs (with no registry configured,
spawn_kwargs() returns {} and the spawn is exactly the
pre-#314 spawn -- the desktop plugin path).

The acceptance test drives the REAL spawn sites end to end: a
driver subprocess standing in for run_job.py (its real SIGTERM
handler installed) spawns a race leg through the real
_spawn_leg, a coordinator through the real _worker_child and an
engine group through the real _run_group, each with sleeper
descendants; the test then SIGTERMs the driver and asserts,
with bounded polling only, that nothing in the tree survives
and the driver exited 143 (the handler's plain exit code).

Regression pins: #306 -- _worker_child's tree-kill discipline is
untouched (detached children register; new_session=False rungs
still share the caller's group and register nothing). #311 -- a
cancel's SIGTERM is never named out of memory: kill_registered
sends SIGTERM first, a SIGTERM death (-15) reaches no OOM
wording at the engine/worker surfaces, and the runner exits
143, not by a signal.

POSIX-only tests skip on Windows with their reason (process
groups / PR_SET_PDEATHSIG; the backend runner is Linux-only).
Worker-site tests skip where pcbnew is unavailable (worker.py
imports it at module level).
Run: python3 tests/test_cancel_process_trees.py"""
import importlib.util, json, os, signal, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
import child_registry as cr
import engine_run
import oom_probe
import pipeline as pl

_HERE = os.path.dirname(os.path.abspath(__file__))
AI_DIR = os.path.join(_HERE, '..', 'ai_router')
DOCKER_DIR = os.path.join(_HERE, '..', 'docker')


class _Skip(Exception):
    pass


def _skip(reason):
    try:
        import pytest
        pytest.skip(reason)
    except ImportError:
        raise _Skip(reason)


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


def _wait_for(pred, timeout_s, what):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if pred():
            return
        time.sleep(0.1)
    raise AssertionError('timed out (%.0fs) waiting for %s' % (timeout_s, what))


def _with_registry(path):
    old = os.environ.get(cr.REGISTRY_ENV)
    os.environ[cr.REGISTRY_ENV] = path
    return old


def _restore_registry(old):
    if old is None:
        os.environ.pop(cr.REGISTRY_ENV, None)
    else:
        os.environ[cr.REGISTRY_ENV] = old


SLEEPER = '''import os, subprocess, sys, time
own, grand = sys.argv[1], sys.argv[2]
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])
with open(own, 'w') as f: f.write(str(os.getpid()))
with open(grand, 'w') as f: f.write(str(child.pid))
time.sleep(300)
'''

FAKE_LEG = '''import json, os, subprocess, sys, time
job = json.load(open(sys.argv[1]))
wd = job['workdir']
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])
with open(os.path.join(wd, 'grandchild.pid'), 'w') as f: f.write(str(child.pid))
time.sleep(300)
'''


def test_registry_read_write_roundtrip():
    d = tempfile.mkdtemp(prefix='air314-reg-')
    path = os.path.join(d, 'child_groups.jsonl')
    old = _with_registry(path)
    try:
        cr.register_group(4242, 'race-leg:tm_relax')
        cr.register_group(4243, 'worker-child')
        cr.register_group(4242, 'race-leg:tm_relax')  # duplicate collapses
        cr.register_group(-5, 'bogus')                # non-positive ignored
        cr.register_group('not-a-number', 'bogus')    # unparsable ignored
        with open(path, 'a') as f:
            f.write(json.dumps({'pgid': 4244, 'pid': 1, 'label': 'engine-group'}) + '\n')
            f.write('{"pgid": 4245, "pid": ')  # torn tail (writer killed mid-append) tolerated
        assert cr.registered_groups() == [4242, 4243, 4244], cr.registered_groups()
        assert cr.registered_groups(os.path.join(d, 'absent.jsonl')) == []
    finally:
        _restore_registry(old)
    # with no registry configured, registration is a silent no-op
    old = os.environ.pop(cr.REGISTRY_ENV, None)
    try:
        cr.register_group(4242, 'nowhere')
    finally:
        if old is not None:
            os.environ[cr.REGISTRY_ENV] = old


def test_kill_registered_term_then_kill():
    if os.name == 'nt':
        _skip('process-group kill semantics are POSIX; the backend runner is Linux-only')
    d = tempfile.mkdtemp(prefix='air314-kill-')
    path = os.path.join(d, 'child_groups.jsonl')
    own = os.getpgrp()
    with open(path, 'w') as f:
        for g in (991111, 992222, own):
            f.write(json.dumps({'pgid': g, 'pid': 1, 'label': 'fake'}) + '\n')
    calls = []
    real_killpg = os.killpg
    real_alive = cr._group_alive
    def fake_killpg(pgid, sig):
        calls.append((pgid, sig))
    def fake_alive(pgid):
        return pgid == 992222  # 991111 dies on TERM; 992222 ignores it
    os.killpg = fake_killpg
    cr._group_alive = fake_alive
    real_ours = cr._group_is_ours
    cr._group_is_ours = lambda g, p: True  # these groups don't exist; ownership has its own test
    try:
        killed = cr.kill_registered(grace_s=0.4, poll_s=0.02, path=path)
    finally:
        os.killpg = real_killpg
        cr._group_alive = real_alive
        cr._group_is_ours = real_ours
    assert killed == [991111, 992222], killed
    terms = [g for (g, s) in calls if s == signal.SIGTERM]
    kills = [g for (g, s) in calls if s == signal.SIGKILL]
    assert terms == [991111, 992222], calls          # TERM first, both groups
    assert kills == [992222], calls                  # KILL only the survivor
    assert all(g != own for (g, s) in calls), calls  # own group never signalled


def test_spawn_kwargs_no_registry_spawns_as_before():
    # Owner review (PR #352): with no job registry configured --
    # the desktop plugin path -- spawn_kwargs() returns {} on
    # every platform, Linux included, so those spawns are exactly
    # the pre-#314 spawns: no preexec_fn, no PR_SET_PDEATHSIG.
    # Arming is a backend-only behaviour (run_job sets the
    # registry for its jobs).
    old = os.environ.pop(cr.REGISTRY_ENV, None)
    try:
        assert cr.registry_path() is None
        kw = cr.spawn_kwargs()
        assert kw == {}, kw
    finally:
        if old is not None:
            os.environ[cr.REGISTRY_ENV] = old


def test_spawn_kwargs_registry_arms_pdeathsig():
    # With a registry configured, Linux spawns get the preexec_fn
    # that arms PR_SET_PDEATHSIG; off Linux nothing is armed (no
    # POSIX-only kwarg is ever passed there). Registration into
    # the configured file still records the group.
    d = tempfile.mkdtemp(prefix='air314-kwargs-')
    path = os.path.join(d, 'child_groups.jsonl')
    old = _with_registry(path)
    try:
        kw = cr.spawn_kwargs()
        if sys.platform == 'linux':
            assert callable(kw.get('preexec_fn')), kw
        else:
            assert kw == {}, kw
        cr.register_group(4321, 'kwargs-check')
        assert cr.registered_groups() == [4321], cr.registered_groups()
    finally:
        _restore_registry(old)


def test_pdeathsig_child_dies_with_parent():
    if sys.platform != 'linux':
        _skip('PR_SET_PDEATHSIG is Linux-only')
    d = tempfile.mkdtemp(prefix='air314-pdeath-')
    pidfile = os.path.join(d, 'child.pid')
    driver = os.path.join(d, 'driver.py')
    with open(driver, 'w') as f:
        f.write('''import subprocess, sys, time
sys.path.insert(0, %r)
import child_registry as cr
p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'], **cr.spawn_kwargs())
with open(%r, 'w') as fh: fh.write(str(p.pid))
time.sleep(300)
''' % (os.path.abspath(AI_DIR), pidfile))
    # the driver stands in for a backend spawn site, so it runs
    # with the registry configured, exactly as run_job configures
    # it; with no registry, spawn_kwargs() returns {} by design
    # and there is nothing armed for this test to observe
    old = _with_registry(os.path.join(d, 'child_groups.jsonl'))
    proc = subprocess.Popen([sys.executable, driver], start_new_session=True)
    _restore_registry(old)
    child = None
    try:
        _wait_for(lambda: os.path.exists(pidfile), 20, 'the driver to spawn its child')
        child = int(open(pidfile).read())
        os.kill(proc.pid, signal.SIGKILL)  # parent death: no handler runs anywhere
        proc.wait(timeout=10)
        _wait_for(lambda: _pid_dead(child), 10, 'the pdeathsig child to die with its parent')
    finally:
        if child is not None and not _pid_dead(child):
            try: os.kill(child, signal.SIGKILL)
            except Exception: pass
        if proc.poll() is None:
            proc.kill()


def _bare_pipeline(workdir):
    pipe = object.__new__(pl.Pipeline)
    pipe.workdir = workdir
    pipe.base = os.path.join(workdir, 'input.kicad_pcb')
    with open(pipe.base, 'w') as f:
        f.write('input')
    pipe.cfg = {}
    pipe._base_starved = []; pipe._base_banned = []
    pipe._base_sha = None; pipe._copper_layers = []
    return pipe


def test_spawn_leg_registers_its_group():
    if os.name == 'nt':
        _skip('the leg process-group semantics under test are POSIX; Windows _kill_leg drives taskkill instead')
    d = tempfile.mkdtemp(prefix='air314-leg-')
    reg = os.path.join(d, 'child_groups.jsonl')
    old = _with_registry(reg)
    runner = os.path.join(d, 'fake_leg.py')
    with open(runner, 'w') as f:
        f.write(FAKE_LEG)
    pipe = _bare_pipeline(d)
    saved = pl.RACE_LEG
    pl.RACE_LEG = runner
    try:
        h = pipe._spawn_leg(0, 'tm_relax')
        try:
            assert h['proc'].poll() is None, 'the leg died at spawn (pdeathsig false positive?)'
            assert cr.registered_groups() == [h['proc'].pid], cr.registered_groups()
            with open(reg) as f:
                assert 'race-leg:tm_relax' in f.read()
        finally:
            pipe._kill_leg(h)
    finally:
        pl.RACE_LEG = saved
        _restore_registry(old)


def _import_worker():
    try:
        import worker as wk
        return wk
    except Exception:
        _skip('worker.py needs pcbnew (imported at module level); not importable in this environment')


def test_worker_sites_register():
    if os.name == 'nt':
        _skip('the worker process-group semantics under test are POSIX; Windows kills drive taskkill instead')
    wk = _import_worker()
    d = tempfile.mkdtemp(prefix='air314-worker-')
    reg = os.path.join(d, 'child_groups.jsonl')
    old = _with_registry(reg)
    sleeper = os.path.join(d, 'sleeper.py')
    with open(sleeper, 'w') as f:
        f.write(SLEEPER)
    try:
        # detached coordinator child (the _worker_child default)
        child_pid_f = os.path.join(d, 'child.pid'); child_grand_f = os.path.join(d, 'child-grand.pid')
        t1 = threading.Thread(target=lambda: wk._worker_child(
            [sys.executable, sleeper, child_pid_f, child_grand_f],
            os.path.join(d, 'child-result.json'), 300), daemon=True)
        t1.start()
        _wait_for(lambda: len(cr.registered_groups()) >= 1, 20, 'the coordinator child to register')
        # engine group (the KRT / Freerouting shape)
        eng_pid_f = os.path.join(d, 'engine.pid'); eng_grand_f = os.path.join(d, 'engine-grand.pid')
        def _group():
            try: wk._run_group([sys.executable, sleeper, eng_pid_f, eng_grand_f], 300)
            except Exception: pass
        t2 = threading.Thread(target=_group, daemon=True)
        t2.start()
        _wait_for(lambda: len(cr.registered_groups()) >= 2, 20, 'the engine group to register')
        groups = cr.registered_groups()
        assert len(groups) == 2, groups
        # both children are actually running (a pdeathsig false
        # positive at spawn would leave no pid files at all)
        for pf in (child_pid_f, child_grand_f, eng_pid_f, eng_grand_f):
            _wait_for(lambda pf=pf: os.path.exists(pf), 20, 'pid file %s' % pf)
        # a rung (new_session=False) shares the caller's group and
        # registers nothing -- the #306 discipline is unchanged
        rpath = os.path.join(d, 'rung-result.json')
        res, err = wk._worker_child(
            [sys.executable, '-c', 'import json, sys; json.dump({"ok": True}, open(sys.argv[1], "w"))', rpath],
            rpath, 30, new_session=False)
        assert res == {'ok': True}, (res, err)
        assert cr.registered_groups() == groups, cr.registered_groups()
        # the registry kill takes both detached trees down
        cr.kill_registered(grace_s=5)
        t1.join(timeout=15); t2.join(timeout=15)
        assert not t1.is_alive() and not t2.is_alive()
        for pf in (child_pid_f, child_grand_f, eng_pid_f, eng_grand_f):
            pid = int(open(pf).read())
            assert _pid_dead(pid), 'pid %d from %s survived kill_registered' % (pid, pf)
    finally:
        _restore_registry(old)


def _load_run_job():
    spec = importlib.util.spec_from_file_location(
        'run_job_314', os.path.join(os.path.abspath(DOCKER_DIR), 'run_job.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_run_job_sigterm_handler_exits_143():
    rj = _load_run_job()
    calls = []
    real_kill = cr.kill_registered
    cr.kill_registered = lambda *a, **k: calls.append(1)
    rj._cancel_seen = False
    try:
        try:
            rj._sigterm_handler(signal.SIGTERM, None)
            raise AssertionError('the handler returned without exiting')
        except SystemExit as e:
            assert e.code == 143, e.code  # a plain exit code, never a signal death
        assert calls == [1], calls
        # a second SIGTERM during cleanup exits at once, without
        # re-running the kill
        class _ExitCalled(Exception):
            pass
        def fake_exit(code):
            raise _ExitCalled(code)
        real_exit = os._exit
        os._exit = fake_exit
        try:
            try:
                rj._sigterm_handler(signal.SIGTERM, None)
                raise AssertionError('the second SIGTERM did not exit at once')
            except _ExitCalled as e:
                assert e.args[0] == 143, e.args
        finally:
            os._exit = real_exit
        assert calls == [1], calls
    finally:
        cr.kill_registered = real_kill
        rj._cancel_seen = False


def test_sigterm_death_is_never_named_out_of_memory():
    # the engine surface: -15 is a plain unexpected exit, no OOM text
    text = engine_run.engine_error(-15)
    assert text is not None and 'out of memory' not in text, text
    # the #311 SIGKILL wording stays confirmation-gated: with no
    # cgroup oom_kill rise across the call, a -9 says "likely",
    # never the confirmed wording
    base = oom_probe.oom_kill_count()
    text9 = engine_run.engine_error(-9, oom_baseline=base)
    assert 'likely out of memory' in text9, text9
    assert '(out of memory:' not in text9, text9
    # the worker surface: a SIGTERM-killed worker (-15) raises the
    # plain no-result error, never the OOM text
    d = tempfile.mkdtemp(prefix='air314-worker-')
    pipe = _bare_pipeline(d)
    pipe.log = lambda m: None
    pipe._deadline_remaining = lambda: None
    class _P(object):
        def __init__(self, rc):
            self.returncode = rc; self.stdout = ''; self.stderr = 'boom'
    real_run = subprocess.run
    try:
        for rc, needle in ((-15, None), (-9, 'likely out of memory')):
            pl.subprocess.run = lambda *a, **k: _P(rc)
            try:
                pipe._worker('summary', '--board', pipe.base)
                raise AssertionError('_worker returned for rc %d' % rc)
            except pl.PipelineError as e:
                if needle is None:
                    assert 'out of memory' not in str(e), str(e)
                else:
                    assert needle in str(e), str(e)
    finally:
        pl.subprocess.run = real_run


DRIVER = '''import importlib.util, json, os, sys, threading, time
AI, DOCKER, TMP = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, AI); sys.path.insert(0, DOCKER)
os.environ['AIR_CHILD_REGISTRY'] = os.path.join(TMP, 'child_groups.jsonl')
handler = False
try:
    spec = importlib.util.spec_from_file_location('run_job', os.path.join(DOCKER, 'run_job.py'))
    rj = importlib.util.module_from_spec(spec); spec.loader.exec_module(rj)
    rj._install_cancel_handler(); handler = True
except Exception:
    pass
import pipeline as pl
import worker as wk
pl.RACE_LEG = os.path.join(TMP, 'fake_leg.py')
pipe = object.__new__(pl.Pipeline)
pipe.workdir = TMP; pipe.base = os.path.join(TMP, 'input.kicad_pcb'); pipe.cfg = {}
pipe._base_starved = []; pipe._base_banned = []; pipe._base_sha = None; pipe._copper_layers = []
h = pipe._spawn_leg(0, 'tm_relax')
sleeper = os.path.join(TMP, 'sleeper.py')
def run_child():
    wk._worker_child([sys.executable, sleeper, os.path.join(TMP, 'child.pid'), os.path.join(TMP, 'child-grand.pid')], os.path.join(TMP, 'child-result.json'), 300)
threading.Thread(target=run_child, daemon=True).start()
def run_group():
    try: wk._run_group([sys.executable, sleeper, os.path.join(TMP, 'engine.pid'), os.path.join(TMP, 'engine-grand.pid')], 300)
    except Exception: pass
threading.Thread(target=run_group, daemon=True).start()
with open(os.path.join(TMP, 'ready.json'), 'w') as f: json.dump({'leg': h['proc'].pid, 'handler': handler}, f)
time.sleep(300)
'''


def test_cancel_raced_job_leaves_no_survivors():
    if os.name == 'nt':
        _skip('process groups and PR_SET_PDEATHSIG are POSIX; the backend runner is Linux-only')
    if importlib.util.find_spec('pcbnew') is None:
        _skip('worker.py needs pcbnew (imported at module level); the worker spawn sites cannot load here')
    d = tempfile.mkdtemp(prefix='air314-cancel-')
    for name, body in (('sleeper.py', SLEEPER), ('fake_leg.py', FAKE_LEG), ('driver.py', DRIVER)):
        with open(os.path.join(d, name), 'w') as f:
            f.write(body)
    logf = open(os.path.join(d, 'driver.log'), 'wb')
    proc = subprocess.Popen([sys.executable, os.path.join(d, 'driver.py'),
                             os.path.abspath(AI_DIR), os.path.abspath(DOCKER_DIR), d],
                            stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
    pidfiles = {'leg-grand': os.path.join(d, 'race-0-tm-relax', 'grandchild.pid'),
                'child': os.path.join(d, 'child.pid'), 'child-grand': os.path.join(d, 'child-grand.pid'),
                'engine': os.path.join(d, 'engine.pid'), 'engine-grand': os.path.join(d, 'engine-grand.pid')}
    pids = {}
    try:
        _wait_for(lambda: os.path.exists(os.path.join(d, 'ready.json')) and
                  all(os.path.exists(p) for p in pidfiles.values()),
                  60, 'the raced tree to come up (leg, coordinator, engine group)')
        ready = json.load(open(os.path.join(d, 'ready.json')))
        assert ready.get('handler'), 'the driver could not install the run_job SIGTERM handler'
        pids['leg'] = ready['leg']
        for k, p in pidfiles.items():
            pids[k] = int(open(p).read())
        assert all(not _pid_dead(p) for p in pids.values()), pids
        os.kill(proc.pid, signal.SIGTERM)  # the cancel
        _wait_for(lambda: proc.poll() is not None, 30, 'the runner to exit after the cancel')
        assert proc.returncode == 143, proc.returncode  # the handler's plain exit, not a signal death
        for k, p in pids.items():
            _wait_for(lambda p=p: _pid_dead(p), 30, '%s (pid %d) to die' % (k, p))
        logf.flush()
        with open(os.path.join(d, 'driver.log')) as f:
            assert 'out of memory' not in f.read()
    finally:
        logf.close()
        if proc.poll() is None:
            proc.kill()
        for p in pids.values():
            if not _pid_dead(p):
                try: os.kill(p, signal.SIGKILL)
                except Exception: pass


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
    print('PASS test_cancel_process_trees (%d tests, %d skipped)' % (len(_fns), _skipped))
