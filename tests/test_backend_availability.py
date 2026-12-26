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

Owner review round (refs #313): four follow-ups on the items
above. (1) docker exec defaults to root with no USER
directive, so the README recovery CLI rewrote users.json as
root:root 0600 and broke every account; the CLI now drops to
uid 1001 through the entrypoint's shared helper before
touching /data (test_402). (2) mkstemp made every
_atomic_write target 0600; non-secret files are 0644 again,
while config.json (and users.json, via auth.py's own writer)
stays 0600 (test_202). (3) The entrypoint chown walks only
the subtrees the server itself creates, logs anything else,
and refuses the filesystem root (test_403). (4) The preview
render wait is bounded: no slot within the timeout answers
503 instead of queueing behind 60 s renders (test_303).
test_201 and test_401 skip on Windows with named reasons --
the backend is Linux-only.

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
    if os.name == 'nt':
        _skip('concurrent os.replace onto one target is refused by Windows (PermissionError 13); the backend is Linux-only')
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


def test_202_atomic_write_modes_by_target_class():
    if os.name == 'nt':
        _skip('POSIX file modes: os.fchmod does not exist on Windows; the backend is Linux-only')
    srv, data = _load('modes')
    d = tempfile.mkdtemp(prefix='air-avail-modes-')
    # Default class (status.json, preview metadata, baselines):
    # 0644, as before #313 -- mkstemp's 0600 must not leak.
    t = os.path.join(d, 'status.json')
    srv._atomic_write(t, b'{}')
    assert (os.stat(t).st_mode & 0o777) == 0o644, oct(os.stat(t).st_mode)
    # The mode argument is honoured per call.
    t2 = os.path.join(d, 'secret.json')
    srv._atomic_write(t2, b'{}', 0o600)
    assert (os.stat(t2).st_mode & 0o777) == 0o600, oct(os.stat(t2).st_mode)
    # Secret class: config.json (auth token + LLM key) goes
    # through save_config and stays 0600.
    cfgp = srv.cfg_path()
    assert (os.stat(cfgp).st_mode & 0o777) == 0o600, oct(os.stat(cfgp).st_mode)
    # users.json does NOT flow through _atomic_write: auth.py's
    # _save_users has its own writer, which pins 0600 itself.
    rec, err = srv.auth_store().create_user('modeuser', 'mode password 1', 'viewer')
    assert not err, err
    upath = os.path.join(data, 'config', 'users.json')
    assert (os.stat(upath).st_mode & 0o777) == 0o600, oct(os.stat(upath).st_mode)


def test_301_preview_renders_are_bounded_globally():
    srv, _data = _load('pv')
    class _Probe:
        def __init__(self):
            self.cur = 0; self.peak = 0; self.calls = 0
            self.lock = threading.Lock(); self.two_inside = threading.Event()
        def __call__(self, src, out):
            with self.lock:
                self.cur += 1; self.calls += 1; self.peak = max(self.peak, self.cur)
                if self.cur >= 2: self.two_inside.set()
            self.two_inside.wait(timeout=10)
            with open(out, 'w') as f: f.write('<svg/>')
            with self.lock: self.cur -= 1
    probe = _Probe()
    old = srv._render_board_svg
    srv._render_board_svg = probe
    try:
        jds = []
        for i in range(6):
            jd = srv.job_dir('prev%d' % i); os.makedirs(jd)
            with open(os.path.join(jd, 'input.kicad_pcb'), 'wb') as f: f.write(b'(kicad_pcb %d)' % i)
            jds.append(jd)
        results = {}
        def _ask(k, jd): results[k] = srv._preview_svg_bytes(jd)
        threads = [threading.Thread(target=_ask, args=(i, jd)) for i, jd in enumerate(jds)]
        for t in threads: t.start()
        for t in threads: t.join(timeout=60)
        assert not any(t.is_alive() for t in threads), 'a preview request hung'
        for k, (svg, err) in results.items():
            assert err is None and svg == b'<svg/>', (k, err)
        assert probe.calls == 6, probe.calls
        assert probe.peak == 2, 'peak concurrent renders %d, expected the global bound 2' % probe.peak
        assert srv._PREVIEW_MAX_CONCURRENT_RENDERS == 2
    finally:
        srv._render_board_svg = old


def test_302_failed_preview_is_negatively_cached_for_a_short_ttl():
    srv, _data = _load('pn')
    jd = srv.job_dir('broken'); os.makedirs(jd)
    board = os.path.join(jd, 'input.kicad_pcb')
    with open(board, 'wb') as f: f.write(b'(kicad_pcb broken)')
    calls = {'n': 0}
    def _boom(src, out):
        calls['n'] += 1
        raise RuntimeError('render boom')
    old = srv._render_board_svg
    srv._render_board_svg = _boom
    try:
        svg, err = srv._preview_svg_bytes(jd)
        assert svg is None and err and err[0] == 500 and 'render boom' in err[1], err
        assert calls['n'] == 1
        svg, err2 = srv._preview_svg_bytes(jd)
        assert svg is None and err2 == err, err2
        assert calls['n'] == 1, 'failed render was re-attempted inside the negative-cache TTL'
        # Age the entry past its TTL: the retry must happen.
        ent = srv._preview_neg[jd]
        srv._preview_neg[jd] = (0.0,) + tuple(ent[1:])
        svg, err3 = srv._preview_svg_bytes(jd)
        assert svg is None and err3 and err3[0] == 500
        assert calls['n'] == 2, 'failed render was not retried after the TTL'
        # A changed source is a different cache key: the negative
        # entry must not suppress its render.
        with open(board, 'wb') as f: f.write(b'(kicad_pcb fixed and longer)')
        def _ok(src, out):
            calls['n'] += 1
            with open(out, 'w') as f: f.write('<svg>fixed</svg>')
        srv._render_board_svg = _ok
        svg, err4 = srv._preview_svg_bytes(jd)
        assert err4 is None and svg == b'<svg>fixed</svg>', err4
        assert calls['n'] == 3
        assert srv._PREVIEW_NEG_TTL_S == 30
    finally:
        srv._render_board_svg = old


def test_303_preview_render_wait_is_bounded():
    srv, _data = _load('pb')
    if not hasattr(srv, '_PREVIEW_ACQUIRE_TIMEOUT_S'):
        raise AssertionError('preview render wait is unbounded: no acquire timeout')
    jd = srv.job_dir('busy'); os.makedirs(jd)
    with open(os.path.join(jd, 'input.kicad_pcb'), 'wb') as f: f.write(b'(kicad_pcb busy)')
    calls = {'n': 0}
    def _ok(src, out):
        calls['n'] += 1
        with open(out, 'w') as f: f.write('<svg/>')
    old = srv._render_board_svg; old_to = srv._PREVIEW_ACQUIRE_TIMEOUT_S
    srv._render_board_svg = _ok; srv._PREVIEW_ACQUIRE_TIMEOUT_S = 0.3
    sem = srv._preview_render_sem
    assert sem.acquire(timeout=5) and sem.acquire(timeout=5)
    try:
        t0 = time.monotonic()
        svg, err = srv._preview_svg_bytes(jd)
        waited = time.monotonic() - t0
        assert svg is None and err and err[0] == 503, err
        assert calls['n'] == 0, 'the renderer ran without a slot'
        assert waited < 10, waited
        sem.release(); sem.release()
        # A busy answer is not a render failure: it must NOT
        # be negatively cached -- with a slot free, the same
        # board renders on the very next poll.
        svg, err = srv._preview_svg_bytes(jd)
        assert err is None and svg == b'<svg/>', err
        assert calls['n'] == 1
    finally:
        srv._render_board_svg = old; srv._PREVIEW_ACQUIRE_TIMEOUT_S = old_to


def _load_entrypoint():
    name = 'air_entrypoint_avail'
    ld = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, 'docker', 'entrypoint.py'))
    sp = importlib.util.spec_from_loader(name, ld)
    ep = importlib.util.module_from_spec(sp); ld.exec_module(ep)
    return ep


def test_401_data_dir_ownership_entrypoint():
    if os.name == 'nt':
        _skip('os.geteuid does not exist on Windows and the entrypoint drop is POSIX-only; the backend runs in the Linux container')
    # The fixed uid, and the places that must agree about it.
    ep = _load_entrypoint()
    assert ep.AIR_UID == 1001 and ep.AIR_GID == 1001
    dockerfile = open(os.path.join(ROOT, 'docker', 'Dockerfile')).read()
    assert '--uid 1001' in dockerfile, 'Dockerfile does not pin airuser to uid 1001'
    assert 'entrypoint.py' in dockerfile and 'ENTRYPOINT' in dockerfile, 'Dockerfile does not install the entrypoint'
    compose = open(os.path.join(ROOT, 'docker', 'docker-compose.yaml')).read()
    assert '1001' in compose, 'compose does not document the /data uid'
    # The ownership walk on a conforming tree changes nothing,
    # and a missing data dir is a no-op (the server creates it).
    d = tempfile.mkdtemp(prefix='air-avail-data-')
    os.makedirs(os.path.join(d, 'runs', 'job1'))
    with open(os.path.join(d, 'runs', 'job1', 'status.json'), 'w') as f: f.write('{}')
    assert ep._fix_ownership(d, uid=os.geteuid(), gid=os.getegid()) == 0
    assert ep._fix_ownership(os.path.join(d, 'not-there')) == 0
    if os.geteuid() == 0:
        # Root leg (also covered end-to-end by the fresh-volume
        # first-start demonstration in the #313 record): a
        # wrong-owned tree is re-owned to the fixed uid.
        victim = os.path.join(d, 'runs', 'job1', 'status.json')
        os.chown(victim, 0, 0)
        assert ep._fix_ownership(d) >= 1
        assert os.stat(victim).st_uid == 1001


def test_403_entrypoint_chown_is_scoped_to_server_subtrees():
    if os.name == 'nt':
        _skip('the entrypoint ownership walk is POSIX-only (chown/lstat semantics); the backend runs in the Linux container')
    ep = _load_entrypoint()
    # The complete list of subtrees the server itself creates
    # under the data dir (server.py main + auth.py): config
    # (config.json, users.json), runs (job dirs), logs
    # (audit.jsonl), tracemaker (engine installs), selftest
    # (baselines). Nothing else may be walked.
    assert ep._OWNED_SUBTREES == ('config', 'runs', 'logs', 'tracemaker', 'selftest'), ep._OWNED_SUBTREES
    d = tempfile.mkdtemp(prefix='air-avail-scope-')
    for sub in ep._OWNED_SUBTREES:
        os.makedirs(os.path.join(d, sub))
        with open(os.path.join(d, sub, 'f.txt'), 'w') as f: f.write('x')
    os.makedirs(os.path.join(d, 'home-backup'))
    with open(os.path.join(d, 'home-backup', 'precious.txt'), 'w') as f: f.write('x')
    real_chown = os.chown
    def _recorder(calls):
        def _rec(path, uid, gid, follow_symlinks=True):
            calls.append(path)
            if len(calls) > 1000: raise RuntimeError('ownership walk escaped its scope')
        return _rec
    # A recording chown (never delegated: the test is not
    # root) -- with uid 0 as the target every entry appears
    # wrong-owned, so the recorder sees every path the walk
    # WOULD touch.
    calls = []
    try:
        os.chown = _recorder(calls)
        n = ep._fix_ownership(d, uid=0, gid=0)
    finally:
        os.chown = real_chown
    assert n == len(calls) and n > 0, (n, calls)
    assert not any('home-backup' in p for p in calls), calls
    assert any(p.endswith(os.sep + 'runs') for p in calls), calls
    assert any(p.endswith(os.sep + 'config') for p in calls), calls
    # The filesystem root is refused outright: nothing chowned.
    calls2 = []
    try:
        os.chown = _recorder(calls2)
        assert ep._fix_ownership('/', uid=0, gid=0) == -1
    finally:
        os.chown = real_chown
    assert calls2 == [], calls2[:5]


def test_501_pending_queue_cap_returns_429_with_retry_after():
    srv, _data = _load('qc')
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN
    cfg['max_queued_per_worker'] = 2
    srv.save_config(cfg)
    srv._WORKERS = 1
    assert srv._pending_cap() == 2
    httpd = srv.BackendHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    def _post(i):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        body = json.dumps({'board_b64': base64.b64encode(b'(kicad_pcb job %d)' % i).decode(),
                           'board_name': 'job%d.kicad_pcb' % i})
        conn.request('POST', '/api/runs', body=body,
                     headers={'Authorization': 'Bearer ' + TOKEN, 'Content-Type': 'application/json'})
        r = conn.getresponse(); data = r.read(); conn.close()
        return r.status, dict(r.getheaders()), data
    try:
        st, _h, b = _post(1); assert st == 200, (st, b)
        st, _h, b = _post(2); assert st == 200, (st, b)
        st, hdrs, body = _post(3)
        assert st == 429, (st, body)
        ra = hdrs.get('Retry-After')
        assert ra is not None and int(ra) > 0, hdrs
        assert 'queue' in body.decode().lower(), body
        assert len(os.listdir(srv.runs_root())) == 2, 'a refused submission left a job dir behind'
        # Drain one pending job the way a worker would; the next
        # submission is accepted again.
        _jid = srv._job_queue.get(); srv._job_queue.task_done()
        st, _h, b = _post(4); assert st == 200, (st, b)
        # The shipped default: 32 pending per worker.
        cfg['max_queued_per_worker'] = 32; srv.save_config(cfg)
        assert srv._pending_cap() == 32
        assert srv.default_config()['max_queued_per_worker'] == 32
    finally:
        httpd.shutdown()



def test_402_user_cli_drops_privileges_before_touching_data():
    if os.name == 'nt':
        _skip('the privilege drop is POSIX-only (no getuid/setuid on Windows); the recovery CLI runs in the Linux container')
    srv, data = _load('cli')
    pd = srv._privdrop
    # (a) The shared drop itself: as root it drops groups ->
    # gid -> uid, in that order, to the pinned ids; as a
    # non-root caller it is a no-op.
    calls = []
    real = (os.getuid, os.setgroups, os.setgid, os.setuid)
    try:
        os.getuid = lambda: 0
        os.setgroups = lambda g: calls.append(('groups', tuple(g)))
        os.setgid = lambda g: calls.append(('gid', g))
        os.setuid = lambda u: calls.append(('uid', u))
        assert pd.drop_privileges() is True
    finally:
        os.getuid, os.setgroups, os.setgid, os.setuid = real
    assert calls == [('groups', (1001,)), ('gid', 1001), ('uid', 1001)], calls
    assert pd.AIR_UID == 1001 and pd.AIR_GID == 1001
    if os.geteuid() != 0:
        assert pd.drop_privileges() is False, 'a non-root caller must not be dropped'
    # (b) The CLI path drops BEFORE the first account write,
    # and the users.json it writes is owned by the current
    # (dropped-to) uid at mode 0600 -- readable by the server.
    import getpass
    events = []
    real_drop = pd.drop_privileges
    real_save = srv._auth_mod.Auth._save_users
    real_getpass = getpass.getpass
    def _drop_rec(*a, **kw):
        events.append('drop'); return real_drop(*a, **kw)
    def _save_rec(self):
        events.append('save'); return real_save(self)
    try:
        pd.drop_privileges = _drop_rec
        srv._auth_mod.Auth._save_users = _save_rec
        getpass.getpass = lambda prompt: 'cli password 1'
        try:
            srv._user_cli(['add', 'cliuser', '--role', 'viewer'])
            raise AssertionError('user add did not exit')
        except SystemExit as e:
            assert e.code == 0, e.code
    finally:
        pd.drop_privileges = real_drop
        srv._auth_mod.Auth._save_users = real_save
        getpass.getpass = real_getpass
    assert events and events[0] == 'drop' and 'save' in events, events
    st = os.stat(os.path.join(data, 'config', 'users.json'))
    assert st.st_uid == os.geteuid(), (st.st_uid, os.geteuid())
    assert (st.st_mode & 0o777) == 0o600, oct(st.st_mode)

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
