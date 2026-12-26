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
"""#297 residual (owner verification, 2026-11-30): the queue-window
cancel race the first #297 fix (5fc07a2) did not close.

_worker_loop read rec['status'] OUTSIDE _jobs_lock, then took the
lock and set status='running' WITHOUT re-checking. A cancel landing
between the check and the lock flipped the job to 'cancelled' (the
handler found no process to kill and returned 200), the worker then
overwrote 'cancelled' with 'running', the post-Popen pending-cancel
re-check saw 'running' and killed nothing, and the finished run's
'done' was adopted -- the original lost-cancel symptom, for a job
cancelled the instant it leaves the queue.

The seam: a trap lock stands in for _jobs_lock; on the worker's
first acquisition after arming it writes exactly what the cancel
handler's critical section leaves behind (status='cancelled')
BEFORE the worker's critical section runs. Pre-fix the worker
spawns the job and it finishes 'done'; post-fix the in-lock
re-check sees 'cancelled' and the job never spawns.

Run: python3 tests/test_cancel_queue_window.py"""
import importlib.machinery, importlib.util, json, os, tempfile, threading, time, types
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'queue-window-token-0123456789abcdef0123456'


def _srv():
    data = tempfile.mkdtemp(prefix='air-qw-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_qw', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_qw', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return srv


class _TrapLock:
    """Wraps the real _jobs_lock; when armed, the next acquisition
    first records the cancel handler's flip (status='cancelled')
    and only then enters the real critical section -- the cancel
    lands in the queue window deterministically."""
    def __init__(self, real):
        self._real = real; self.armed = False; self.fired = False; self.rec = None
    def __enter__(self):
        if self.armed and not self.fired:
            self.fired = True
            self.rec['status'] = 'cancelled'
        return self._real.__enter__()
    def __exit__(self, *a):
        return self._real.__exit__(*a)
    def acquire(self, *a, **k):
        if self.armed and not self.fired:
            self.fired = True
            self.rec['status'] = 'cancelled'
        return self._real.acquire(*a, **k)
    def release(self):
        return self._real.release()


def test_cancel_in_queue_window_is_not_lost():
    srv = _srv()
    spawned = []
    class FakePopen:
        def __init__(self, cmd, **kw):
            self.pid = 424243
            self.returncode = None
            self._jd = cmd[cmd.index('--job-dir') + 1]
            spawned.append(self)
        def wait(self):
            with open(os.path.join(self._jd, 'status.json'), 'w') as f:
                json.dump({'status': 'done', 'id': os.path.basename(self._jd)}, f)
            self.returncode = 0
            return 0
    real_subprocess = srv.subprocess
    real_lock = srv._jobs_lock
    trap = _TrapLock(real_lock)
    # Only this server module sees the fake (#320): patching the
    # real module hands it to every other thread that calls Popen.
    srv.subprocess = types.SimpleNamespace(**dict(vars(real_subprocess), Popen=FakePopen))
    srv._jobs_lock = trap
    try:
        jid, dup = srv.submit_job(b'board-bytes', None, 'b.kicad_pcb', {})
        assert not dup
        trap.rec = srv._jobs[jid]
        trap.armed = True
        threading.Thread(target=srv._worker_loop, daemon=True).start()
        deadline = time.time() + 15
        rec = {}
        while time.time() < deadline:
            rec = srv._jobs.get(jid) or {}
            if rec.get('finished') or (trap.fired and not spawned and rec.get('status') == 'cancelled'):
                break
            time.sleep(0.05)
        assert trap.fired, 'worker never took the jobs lock'
        assert not spawned, 'a job cancelled in the queue window was spawned anyway'
        assert rec.get('status') == 'cancelled', rec  # not overwritten to 'running'/'done'
    finally:
        srv.subprocess = real_subprocess
        srv._jobs_lock = real_lock


if __name__ == '__main__':
    test_cancel_in_queue_window_is_not_lost()
    print('cancel queue window OK')
