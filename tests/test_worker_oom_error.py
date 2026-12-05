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

"""refs #311: when a job exceeds the container memory limit, the
job must end marked error with an out-of-memory reason -- and the
OOM killer must take the job tree, not the server. Demonstrated
on a scratch backend before this fix: at a 384 MiB limit the
kernel killed the server itself (container OOMKilled, exit 137;
the job hung at 'running'), and a worker or runner dying by
SIGKILL surfaced only as 'produced no result line' / 'runner
exited -9 without a result'. _worker_loop raises the runner's
oom_score_adj (the whole job tree inherits it), and the naming
surfaces -- pipeline._worker, engine_run.engine_error, the
gate's kicad-cli DRC and the server's _runner_exit_error -- name
a SIGKILL death instead of a bare signal number.

Second review round: the naming is CONFIRMATION-GATED and
Windows-safe. This package sends SIGKILL itself (the worker's
timeout tree-kill, the race watchdog, subprocess timeouts), so a
bare -9 must not print the confirmed wording: a surface names
"out of memory: the job exceeded the container memory limit"
only when the cgroup v2 oom_kill counter (ai_router/oom_probe)
rose across the operation; otherwise the wording is "killed by
SIGKILL (likely out of memory)". No test here references
signal.SIGKILL -- a POSIX-only constant whose use in
pipeline._worker made every no-result worker failure raise
AttributeError on Windows: expected returncodes are the literal
-9, the fakes are Python run through an interpreter, and the
tests that need a real SIGKILL death skip on Windows with a
named reason.

Fail-before (against 257e213): test_03 and test_04 fail (the old
surfaces name OOM unconditionally and take no baseline) and
test_06 fails (a SIGKILL death under a flat oom_kill counter got
the confirmed wording). test_01/02/05/07 are guards and pass on
both trees.
Run: python3 tests/test_worker_oom_error.py"""
import importlib.machinery, importlib.util, os, sys, tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'ai_router'))
import pipeline as pl
import engine_run
import oom_probe

POSIX = os.name != 'nt'
CONFIRMED = 'out of memory: the job exceeded the container memory limit'
LIKELY = 'likely out of memory'


class _Skip(Exception):
    pass


def _skip(reason):
    try:
        import pytest
        pytest.skip(reason)
    except ImportError:
        raise _Skip(reason)


FAKE_WORKER = '''import os, sys
if '--sigkill' in sys.argv: os.kill(os.getpid(), 9)
sys.exit(3)
'''


def _pipe(workdir):
    pipe = object.__new__(pl.Pipeline)
    pipe.workdir = workdir
    pipe._deadline_remaining = lambda: None
    return pipe


def _with_fake_worker(fn):
    d = tempfile.mkdtemp(prefix='air-oom-')
    fake = os.path.join(d, 'fake_worker.py')
    with open(fake, 'w') as f: f.write(FAKE_WORKER)
    old = pl.WORKER
    pl.WORKER = fake
    try: fn(d)
    finally: pl.WORKER = old


def _load_server():
    data = tempfile.mkdtemp(prefix='air-oom-srv-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_oom', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_oom', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    return srv


def test_01_sigkilled_worker_names_out_of_memory():
    if not POSIX:
        _skip('SIGKILL does not exist on Windows; a worker cannot die by it there')
    def run(d):
        pipe = _pipe(d)
        try:
            pipe._worker('summary', '--sigkill')
        except pl.PipelineError as e:
            # either the confirmed or the "likely" wording is
            # correct here (a self-kill is not an OOM kill, so an
            # honest run in a cgroup says "likely"); both name
            # SIGKILL and out-of-memory.
            assert 'killed by SIGKILL' in str(e), str(e)
            assert 'out of memory' in str(e), str(e)
        else:
            raise AssertionError('expected PipelineError')
    _with_fake_worker(run)


def test_02_plain_worker_failure_keeps_the_old_message():
    def run(d):
        pipe = _pipe(d)
        try:
            pipe._worker('summary')
        except pl.PipelineError as e:
            assert 'produced no result line' in str(e), str(e)
            assert 'out of memory' not in str(e), str(e)
        else:
            raise AssertionError('expected PipelineError')
    _with_fake_worker(run)


def test_03_runner_exit_error_names_sigkill_with_confirmation():
    srv = _load_server()
    # No baseline: nothing can be confirmed, on any platform --
    # the wording is the "likely" one. (On Windows the probe has
    # no cgroup to read either, so this passes there by
    # construction; the literal -9 needs no signal module.)
    msg = srv._runner_exit_error(-9)
    assert 'runner killed by SIGKILL' in msg, msg
    assert LIKELY in msg, msg
    assert srv._runner_exit_error(2) == 'runner exited 2 without a result'
    # A risen oom_kill counter across the job confirms the kill:
    old = srv._oom_kill_count
    srv._oom_kill_count = lambda: 4
    try:
        msg = srv._runner_exit_error(-9, oom_baseline=3)
    finally:
        srv._oom_kill_count = old
    assert CONFIRMED in msg, msg
    assert 'likely' not in msg, msg


def test_04_engine_error_names_sigkill_with_confirmation():
    # Unconfirmed (no baseline): the "likely" wording, on every
    # platform -- engine_error is a pure function of the code and
    # the probe verdict, and no probe rise is in play here.
    msg = engine_run.engine_error(-9)
    assert 'TraceMaker killed by SIGKILL' in msg, msg
    assert LIKELY in msg, msg
    msg = engine_run.engine_error(None, {'exit_code': -9})
    assert LIKELY in msg, msg
    # Confirmed: the counter rose between the baseline capture
    # and the death.
    old = oom_probe.oom_kill_count
    oom_probe.oom_kill_count = lambda: 7
    try:
        msg = engine_run.engine_error(-9, oom_baseline=6)
    finally:
        oom_probe.oom_kill_count = old
    assert CONFIRMED in msg, msg
    assert 'likely' not in msg, msg
    assert engine_run.engine_error(7) == 'TraceMaker exited with unexpected code 7'
    assert engine_run.engine_error(0) is None


def test_05_gate_drc_sigkill_names_out_of_memory():
    if not POSIX:
        _skip('the fake kicad-cli is a POSIX shebang executable, and SIGKILL does not exist on Windows')
    d = tempfile.mkdtemp(prefix='air-oom-gate-')
    fake = os.path.join(d, 'fake-kicad-cli')
    with open(fake, 'w') as f:
        f.write(chr(10).join(['#!/usr/bin/env python3', 'import os', 'os.kill(os.getpid(), 9)', '']))
    os.chmod(fake, 0o755)
    pipe = object.__new__(pl.Pipeline)
    pipe.workdir = d; pipe._gseq = 0; pipe.cfg = {'kicad_cli': fake}
    try:
        pipe._drc_measure(os.path.join(d, 'board.kicad_pcb'))
    except pl.PipelineError as e:
        assert 'kicad-cli DRC killed by SIGKILL' in str(e), str(e)
        assert 'out of memory' in str(e), str(e)
    else:
        raise AssertionError('expected PipelineError')


def test_06_unconfirmed_sigkill_says_likely_at_the_worker_surface():
    if not POSIX:
        _skip('SIGKILL does not exist on Windows; a worker cannot die by it there')
    # The counter is flat across the call: this SIGKILL was not
    # the OOM killer's (it is the fake's own hand), so the
    # confirmed wording must NOT appear.
    old = oom_probe.oom_kill_count
    oom_probe.oom_kill_count = lambda: 11
    try:
        def run(d):
            pipe = _pipe(d)
            try:
                pipe._worker('summary', '--sigkill')
            except pl.PipelineError as e:
                assert LIKELY in str(e), str(e)
                assert CONFIRMED not in str(e), str(e)
            else:
                raise AssertionError('expected PipelineError')
        _with_fake_worker(run)
    finally:
        oom_probe.oom_kill_count = old


def test_07_confirmed_sigkill_names_oom_at_the_worker_surface():
    if not POSIX:
        _skip('SIGKILL does not exist on Windows; a worker cannot die by it there')
    # The counter rises between the baseline capture (first call)
    # and the death (second call): the kernel confirms the kill.
    calls = {'n': 0}
    def rising():
        calls['n'] += 1
        return 20 + (1 if calls['n'] > 1 else 0)
    old = oom_probe.oom_kill_count
    oom_probe.oom_kill_count = rising
    try:
        def run(d):
            pipe = _pipe(d)
            try:
                pipe._worker('summary', '--sigkill')
            except pl.PipelineError as e:
                assert CONFIRMED in str(e), str(e)
                assert 'likely' not in str(e), str(e)
            else:
                raise AssertionError('expected PipelineError')
        _with_fake_worker(run)
    finally:
        oom_probe.oom_kill_count = old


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
    print('PASS test_worker_oom_error (%d tests, %d skipped)' % (len(_fns), _skipped))
