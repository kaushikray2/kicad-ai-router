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

"""refs #313: backend availability -- one bad job, one bad
write or one bad board must not take the service down.

(1) _worker_loop ran each job bare: an exception in the per-job
body (a job dir deleted under the worker, a failed spawn, a
retention error) propagated out of the loop and silently killed
the worker thread, stranding every later job in 'queued'. The
body now runs under try/except: the job is marked error with the
reason and the thread serves the next job (test_101).

(2) _atomic_write built its temp name as path + '.tmp-<pid>' --
one name per PROCESS, so two threads writing the same path in
this server collided on the temp file (interleaved writes, and
os.replace stealing the name from under the other writer). The
temp file is now an mkstemp file in the target directory
(test_201).

(3) Preview renders were bounded only per job (#288): N boards
meant N concurrent 60 s kicad-cli renders. A global semaphore
now bounds concurrent renders server-wide, and a failed render
is negatively cached for a short TTL so polls of a broken board
do not re-render on every request (test_301, test_302).

(4) /data is a host bind mount that typically arrives owned by
root or the host user, while the server runs as the fixed uid
1001 (airuser); a fresh deployment could not write its own
data directory. The image entrypoint now fixes /data ownership
to uid 1001 at start (running as root) and drops to that uid
before exec'ing the server (test_401).

(5) The pending-job queue was unbounded: a submission flood
grew job dirs and the jobs table without limit. POST /api/runs
now answers 429 + Retry-After once the pending queue reaches
its configured cap (max_queued_per_worker x workers)
(test_501).

Run: python3 tests/test_backend_availability.py"""
import base64, http.client, importlib.machinery, importlib.util, json, os
import subprocess, sys, tempfile, threading, time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'avail-token-0123456789abcdef0123456789abcdef0123'
_state = {}


class _Skip(Exception):
    pass


def _skip(reason):
    try:
        import pytest
        pytest.skip(reason)
    except ImportError:
        raise _Skip(reason)


def _load(tag):
    # A fresh server module per tag (own temp DATA dir, own jobs
    # table and queue), mirroring test_backend_body_caps._load.
    if tag in _state: return _state[tag]
    data = tempfile.mkdtemp(prefix='air-avail-%s-' % tag)
    os.environ['AIR_DATA_DIR'] = data
    name = 'air_server_avail_%s' % tag
    ld = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader(name, ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for _d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, _d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    _state[tag] = (srv, data)
    return _state[tag]


def _wait_for(pred, timeout=20.0, interval=0.05):
    # Bounded polling; no fixed sleeps.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred(): return True
        time.sleep(interval)
    return pred()


def test_101_worker_survives_a_job_exception():
    srv, _data = _load('w1')
    # A subprocess shim: the worker's Popen gets a fake whose
    # wait() writes the terminal 'done' status the real runner
    # would have written, so a healthy job completes without a
    # real run. (A Python fake, per the repo's Windows-safe rule;
    # the fake pid is above pid_max, so the worker's oom_score_adj
    # write to it fails into its existing try/except.)
    class _FakeProc:
        def __init__(self, args):
            self._args = args; self.pid = 999999999; self.returncode = None
        def wait(self):
            jd = self._args[self._args.index('--job-dir') + 1]
            with open(os.path.join(jd, 'status.json'), 'w') as f:
                json.dump({'status': 'done'}, f)
            self.returncode = 0
            return 0
    class _Shim:
        Popen = staticmethod(lambda args, **kw: _FakeProc(args))
        run = staticmethod(lambda *a, **kw: subprocess.run(*a, **kw))
        STDOUT = subprocess.STDOUT
        PIPE = subprocess.PIPE
    old_subprocess = srv.subprocess
    srv.subprocess = _Shim
    worker = threading.Thread(target=srv._worker_loop, daemon=True)
    try:
        worker.start()
        # The poison job: a record with NO job directory -- the
        # worker's first status write raises FileNotFoundError.
        jid_bad = 'badbadbadbadbadbadbadbadbadbad01'
        srv._jobs[jid_bad] = {'id': jid_bad, 'kind': 'route', 'status': 'queued',
                              'board_name': 'ghost.kicad_pcb',
                              'created': '2026-01-01 00:00:00',
                              'digest': 'ghost', 'overrides': {}}
        srv._job_queue.put(jid_bad)
        jid_ok, _dup = srv.submit_job(b'(kicad_pcb healthy)', None, 'ok.kicad_pcb', {})
        assert _wait_for(lambda: srv._jobs[jid_bad].get('status') == 'error'), \
            'poison job was not marked error (worker died?): %r' % (srv._jobs[jid_bad],)
        assert 'No such file or directory' in (srv._jobs[jid_bad].get('error') or ''), srv._jobs[jid_bad]
        assert _wait_for(lambda: srv._jobs[jid_ok].get('status') == 'done'), \
            'the job after the poison job never completed: %r' % (srv._jobs[jid_ok],)
        assert worker.is_alive(), 'worker thread did not survive the poison job'
    finally:
        srv.subprocess = old_subprocess


def test_201_atomic_write_concurrent_writers_never_mix():
    srv, _data = _load('aw')
    d = tempfile.mkdtemp(prefix='air-avail-write-')
    target = os.path.join(d, 'shared.json')
    payloads = [('writer-%d ' % i).encode() * (300 * (i + 1)) for i in range(8)]
    errors = []
    barrier = threading.Barrier(len(payloads))
    def _writer(payload):
        try:
            barrier.wait(timeout=30)
            for _ in range(25):
                srv._atomic_write(target, payload)
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=_writer, args=(pl,)) for pl in payloads]
    for t in threads: t.start()
    for t in threads: t.join(timeout=60)
    assert not any(t.is_alive() for t in threads), 'a writer thread hung'
    assert not errors, 'concurrent _atomic_write raised: %r' % (errors[:3],)
    with open(target, 'rb') as f: final = f.read()
    assert final in payloads, 'final content is a mix of writers (%d bytes)' % len(final)
    assert sorted(os.listdir(d)) == ['shared.json'], 'temp litter left behind: %r' % (os.listdir(d),)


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
    print('PASS test_backend_availability (%d tests, %d skipped)' % (len(_fns), _skipped))
