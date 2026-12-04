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
exited -9 without a result'. Now _worker_loop raises the runner's
oom_score_adj (the whole job tree inherits it), pipeline._worker
names a SIGKILLed worker as out-of-memory, and the server's
_runner_exit_error names a SIGKILLed runner the same way.

Fail-before: on the pre-fix tree the two naming assertions fail
(the messages are the bare ones above) and _runner_exit_error
does not exist.
Run: python3 tests/test_worker_oom_error.py"""
import importlib.machinery, importlib.util, os, sys, tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'ai_router'))
import pipeline as pl

FAKE_WORKER = '''import os, signal, sys
if '--sigkill' in sys.argv: os.kill(os.getpid(), signal.SIGKILL)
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

def test_01_sigkilled_worker_names_out_of_memory():
    def run(d):
        pipe = _pipe(d)
        try:
            pipe._worker('summary', '--sigkill')
        except pl.PipelineError as e:
            assert 'out of memory' in str(e), str(e)
            assert 'SIGKILL' in str(e), str(e)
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

def test_04_engine_error_names_sigkill_as_oom():
    import engine_run
    assert 'out of memory' in engine_run.engine_error(-9)
    assert 'out of memory' in engine_run.engine_error(None, {'exit_code': -9})
    assert engine_run.engine_error(7) == 'TraceMaker exited with unexpected code 7'
    assert engine_run.engine_error(0) is None

def test_05_gate_drc_sigkill_names_out_of_memory():
    d = tempfile.mkdtemp(prefix='air-oom-gate-')
    fake = os.path.join(d, 'fake-kicad-cli')
    with open(fake, 'w') as f:
        f.write(chr(10).join(['#!/usr/bin/env python3', 'import os, signal', 'os.kill(os.getpid(), signal.SIGKILL)', '']))
    os.chmod(fake, 0o755)
    pipe = object.__new__(pl.Pipeline)
    pipe.workdir = d; pipe._gseq = 0; pipe.cfg = {'kicad_cli': fake}
    try:
        pipe._drc_measure(os.path.join(d, 'board.kicad_pcb'))
    except pl.PipelineError as e:
        assert 'out of memory' in str(e), str(e)
        assert 'kicad-cli DRC killed by SIGKILL' in str(e), str(e)
    else:
        raise AssertionError('expected PipelineError')

def test_03_runner_exit_error_names_sigkill_as_oom():
    data = tempfile.mkdtemp(prefix='air-oom-srv-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_oom', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_oom', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    import signal as _sig
    assert 'out of memory' in srv._runner_exit_error(-_sig.SIGKILL)
    assert srv._runner_exit_error(2) == 'runner exited 2 without a result'

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_worker_oom_error (%d tests)' % len(_fns))
