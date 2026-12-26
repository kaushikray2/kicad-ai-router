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

"""Audit round 17 (post-pivot review of PR #271 + #269): regression
tests, one group per filed issue (#291, #292, #295-#300). HTTP
tests run against live in-process servers on temp AIR_DATA_DIRs in
the style of tests/test_backend_round16.py; unit tests load
docker/auth.py fresh. Run standalone or under pytest:
python3 tests/test_backend_round17.py"""
import http.client, importlib.machinery, importlib.util, json, os
import socket, tempfile, threading, time, types
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'round17-token-0123456789abcdef0123456789abcdef'
_servers = {}

def _srv(tag):
    if tag in _servers: return _servers[tag]
    data = tempfile.mkdtemp(prefix='air-r17-%s-' % tag)
    os.environ['AIR_DATA_DIR'] = data
    name = 'air_server_r17_%s' % tag
    ld = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader(name, ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _servers[tag] = (srv, httpd.server_address[1], data)
    return _servers[tag]

def _auth_mod():
    ld = importlib.machinery.SourceFileLoader('air_auth_r17', os.path.join(ROOT, 'docker', 'auth.py'))
    sp = importlib.util.spec_from_loader('air_auth_r17', ld)
    m = importlib.util.module_from_spec(sp); ld.exec_module(m)
    return m

auth = _auth_mod()

class _Clock:
    def __init__(self): self.t = 1000000.0
    def __call__(self): return self.t
    def advance(self, s): self.t += s

def _req(tag, method, path, body=None, cookie=None, csrf=None, token=None, headers=None, raw=None):
    _srv_mod, port, _data = _srv(tag)
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=60)
    h = {}
    payload = raw
    if body is not None:
        payload = json.dumps(body); h['Content-Type'] = 'application/json'
    if cookie: h['Cookie'] = cookie
    if csrf: h['X-AIR-CSRF'] = csrf
    if token: h['Authorization'] = 'Bearer ' + token
    if headers: h.update(headers)
    conn.request(method, path, body=payload, headers=h)
    resp = conn.getresponse(); data = resp.read(); hdrs = dict(resp.getheaders())
    conn.close()
    try: parsed = json.loads(data)
    except Exception: parsed = None
    return resp.status, parsed, hdrs

def _set_cookies(tag, method, path, body=None, cookie=None, headers=None):
    _srv_mod, port, _data = _srv(tag)
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=60)
    h = {}
    if cookie: h['Cookie'] = cookie
    if headers: h.update(headers)
    payload = json.dumps(body) if body is not None else None
    if payload is not None: h['Content-Type'] = 'application/json'
    conn.request(method, path, body=payload, headers=h)
    resp = conn.getresponse(); resp.read()
    out = [v for k, v in resp.getheaders() if k.lower() == 'set-cookie']
    conn.close()
    return resp.status, out

# ------------------------------------------------------------ #291
def test_291_cli_changes_take_effect_on_running_server():
    d = tempfile.mkdtemp(prefix='air-r17-291-')
    server = auth.Auth(d)   # the running backend process
    cli = auth.Auth(d)      # the recovery CLI: a separate process, same data dir
    rec, err = server.create_user('admin1', 'admin password 1', 'admin')
    assert err is None, err
    rec, err = server.create_user('mallory', 'mallory password 1', 'operator')
    assert err is None, err
    sid, _csrf = server.create_session('mallory', 'operator')
    assert server.get_session(sid) is not None
    rec, err = cli.update_user('mallory', disabled=True)
    assert err is None, err
    # the running server must honour the CLI disable: the live
    # session dies (record re-check) and login is refused
    assert server.get_session(sid) is None
    rec2, _rh = server.verify_login('mallory', 'mallory password 1')
    assert rec2 is None
    # a server-side save (admin1's login stamps last_login) must
    # not revert the CLI change on disk
    rec3, _rh = server.verify_login('admin1', 'admin password 1')
    assert rec3 is not None
    onfile = json.load(open(server.users_path()))
    assert onfile['mallory']['disabled'] is True, onfile['mallory']
    # and a CLI password change is accepted by the running server
    assert cli.set_password('admin1', 'admin password 2') is None
    rec4, _rh = server.verify_login('admin1', 'admin password 2')
    assert rec4 is not None and rec4['username'] == 'admin1'

def test_291_cli_add_visible_to_server_with_no_users():
    d = tempfile.mkdtemp(prefix='air-r17-291b-')
    server = auth.Auth(d)
    cli = auth.Auth(d)
    assert not server.users_exist()
    rec, err = cli.create_user('rescue', 'rescue password 1', 'admin')
    assert err is None, err
    assert server.users_exist()  # setup must close on the running server

# ------------------------------------------------------------ #292
def test_292_broken_users_file_moved_aside_never_destroyed():
    d = tempfile.mkdtemp(prefix='air-r17-292-')
    a = auth.Auth(d)
    a.create_user('alice', 'alice password 1', 'admin')
    a.create_user('bob', 'bob password 1', 'viewer')
    p = a.users_path()
    with open(p, 'a') as f: f.write('}')  # one stray byte: unparseable
    cli = auth.Auth(d)  # the recovery path the #285 warning recommends
    assert cli.users_exist()  # fail-closed: accounts count as configured
    rec, err = cli.create_user('rescue', 'rescue password 1', 'admin')
    assert err is None and rec, err
    asides = [f for f in os.listdir(os.path.dirname(p)) if f.startswith('users.json.broken-')]
    assert asides, 'unparseable users.json was overwritten with no backup'
    aside_raw = open(os.path.join(os.path.dirname(p), asides[0])).read()
    assert 'alice' in aside_raw and 'bob' in aside_raw  # recoverable
    now = json.load(open(p))
    assert list(now) == ['rescue'], now

# ------------------------------------------------------------ #295
def test_295_update_user_rejects_nonboolean_disabled():
    d = tempfile.mkdtemp(prefix='air-r17-295-')
    a = auth.Auth(d)
    a.create_user('admin1', 'admin password 1', 'admin')
    a.create_user('victim', 'victim password 1', 'viewer')
    for bad in ('false', 'true', 1, 0):
        rec, err = a.update_user('victim', disabled=bad)
        assert rec is None and err == 'disabled must be a boolean', (bad, rec, err)
        assert a.get_user('victim')['disabled'] is False
    rec, err = a.update_user('victim', disabled=True)
    assert err is None and rec['disabled'] is True
    rec, err = a.update_user('victim', disabled=False)
    assert err is None and rec['disabled'] is False

def test_295_patch_users_string_false_is_a_400():
    code, body, hdrs = _req('s295', 'POST', '/auth/setup', {'token': TOKEN, 'username': 'admin1', 'password': 'admin password 1'})
    assert code == 200, (code, body)
    # (#310): user administration runs on the admin session the
    # setup just created -- the shared token is scoped to the
    # plugin API and gets 403 on these routes.
    ck, csrf = 'air_session=' + hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1], body['csrf']
    code, body, _h = _req('s295', 'POST', '/api/users', {'username': 'victim', 'password': 'victim password 1', 'role': 'viewer'}, cookie=ck, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('s295', 'PATCH', '/api/users/victim', {'disabled': 'false'}, cookie=ck, csrf=csrf)
    assert code == 400 and body.get('error') == 'disabled must be a boolean', (code, body)
    code, body, _h = _req('s295', 'GET', '/api/users', cookie=ck)
    victim = [u for u in body['users'] if u['username'] == 'victim'][0]
    assert victim['disabled'] is False, victim

# ------------------------------------------------------------ #296
def _raw(port, payload, timeout=5):
    s = socket.create_connection(('127.0.0.1', port), timeout=timeout)
    s.settimeout(timeout)
    s.sendall(payload)
    try: data = s.recv(65536)
    except socket.timeout: data = b''
    s.close()
    return data

def test_296_negative_and_noninteger_content_length_rejected():
    _m, port, _d = _srv('s296')
    # negative Content-Length: the socket stays OPEN, so a handler
    # that reads to EOF hangs; the bounded recv proves it either way
    resp = _raw(port, b'POST /auth/login HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: application/json\r\nContent-Length: -1\r\n\r\n{}' % port)
    assert resp.startswith(b'HTTP/1.1 400'), resp[:120]
    resp = _raw(port, b'POST /auth/login HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: application/json\r\nContent-Length: abc\r\n\r\n{}' % port)
    assert resp.startswith(b'HTTP/1.1 400'), resp[:120]
    # control: a well-formed body is still read and answered
    code, body, _h = _req('s296', 'POST', '/auth/login', {'username': 'nobody', 'password': 'nobody password 1'})
    assert code == 401, (code, body)

# ------------------------------------------------------------ #297
def test_297_cancel_during_popen_registration_is_not_lost():
    srv, _port, _data = _srv('s297')
    entered = threading.Event(); release = threading.Event()
    class FakePopen:
        def __init__(self, cmd, **kw):
            self.pid = 424242
            self.returncode = None
            self._jd = cmd[cmd.index('--job-dir') + 1]
            entered.set()
            release.wait(30)  # the cancel lands inside this window
        def wait(self):
            with open(os.path.join(self._jd, 'status.json'), 'w') as f:
                json.dump({'status': 'done', 'id': os.path.basename(self._jd)}, f)
            self.returncode = 0
            return 0
    real_subprocess = srv.subprocess
    # Only this server module sees the fake (#320): patching the
    # real module hands it to every other thread that calls Popen.
    srv.subprocess = types.SimpleNamespace(**dict(vars(real_subprocess), Popen=FakePopen))
    threading.Thread(target=srv._worker_loop, daemon=True).start()
    try:
        jid, dup = srv.submit_job(b'board-bytes', None, 'b.kicad_pcb', {})
        assert not dup
        assert entered.wait(30), 'worker never reached Popen'
        # status is 'running' but _procs has no entry yet: cancel now
        code, body, _h = _req('s297', 'POST', '/api/runs/%s/cancel' % jid, {}, token=TOKEN)
        assert code == 200, (code, body)
        release.set()
        deadline = time.time() + 30
        rec = {}
        while time.time() < deadline:
            rec = srv._jobs.get(jid) or {}
            if rec.get('finished'): break
            time.sleep(0.05)
        assert rec.get('finished'), rec
        assert rec['status'] == 'cancelled', rec  # not 'done': the cancel was not lost
    finally:
        release.set()
        srv.subprocess = real_subprocess

# ------------------------------------------------------------ #298
def test_298_create_first_admin_refuses_a_second():
    d = tempfile.mkdtemp(prefix='air-r17-298-')
    a = auth.Auth(d)
    rec, err = a.create_first_admin('admin1', 'admin password 1')
    assert err is None and rec['role'] == 'admin', (rec, err)
    rec2, err2 = a.create_first_admin('admin2', 'admin password 2')
    assert rec2 is None and err2 == 'setup is not available', (rec2, err2)
    assert [u['username'] for u in a.list_users()] == ['admin1']

def test_298_concurrent_setup_creates_exactly_one_admin():
    # the pre-fix race is probabilistic (measured 1 double-admin in
    # 8 rounds on this bench), so run several rounds on fresh
    # servers; post-fix every round is deterministic: the atomic
    # create_first_admin admits exactly one.
    for rnd in range(8):
        tag = 's298r%d' % rnd
        _srv(tag)
        barrier = threading.Barrier(2)
        results = []
        def go(name):
            barrier.wait(10)
            results.append(_req(tag, 'POST', '/auth/setup', {'token': TOKEN, 'username': name, 'password': 'setup password 1'}))
        ts = [threading.Thread(target=go, args=(n,)) for n in ('admina', 'adminb')]
        for t in ts: t.start()
        for t in ts: t.join(60)
        codes = sorted(r[0] for r in results)
        assert codes == [200, 403], (rnd, results)
        # (#310): the census runs on the winning setup's session --
        # the shared token gets 403 on /api/users now.
        win = [r for r in results if r[0] == 200][0]
        ck = 'air_session=' + win[2]['Set-Cookie'].split(';')[0].split('=', 1)[1]
        code, body, _h = _req(tag, 'GET', '/api/users', cookie=ck)
        assert code == 200 and len(body['users']) == 1, (rnd, code, body)
        assert body['users'][0]['role'] == 'admin'

# ------------------------------------------------------------ #299
def test_299_success_clears_username_bucket_only():
    a = auth.Auth(tempfile.mkdtemp(prefix='air-r17-299-'), clock=_Clock())
    ip = '10.0.0.9'
    for _ in range(auth.THROTTLE_LIMIT - 1): a.record_failure('victim-a', ip)
    a.record_success('self', ip)  # one valid account must not reset the IP bucket
    a.record_failure('victim-b', ip)  # 5th failure from this IP inside the window
    assert a.lock_remaining('victim-b', ip) > 0  # per-IP lock engaged: spraying stopped
    # username behaviour unchanged: a success clears the username
    # key. Post-success failures come from a FRESH IP so only the
    # username bucket is exercised: 4 + 4 failures would lock the
    # username at the 5th cumulative failure if the success had
    # not cleared it.
    b = auth.Auth(tempfile.mkdtemp(prefix='air-r17-299b-'), clock=_Clock())
    for _ in range(auth.THROTTLE_LIMIT - 1): b.record_failure('solo', '10.0.0.10')
    b.record_success('solo', '10.0.0.10')
    assert b.lock_remaining('solo', '10.0.0.10') == 0
    for _ in range(auth.THROTTLE_LIMIT - 1): b.record_failure('solo', '10.0.0.11')
    assert b.lock_remaining('solo', '10.0.0.11') == 0

# ------------------------------------------------------------ #300
def _set_auth_cfg(tag, **kw):
    srv, _port, _data = _srv(tag)
    cfg = srv.load_config()
    cfg.setdefault('auth', {}).update(kw)
    srv.save_config(cfg)

def test_300_legacy_cookie_gets_secure_under_the_session_rule():
    _set_auth_cfg('s300', legacy_token_login=True, cookie_secure=True)
    code, body, hdrs = _req('s300', 'POST', '/login', {'token': TOKEN})
    assert code == 200, (code, body)
    sc = hdrs.get('Set-Cookie', '')
    assert sc.startswith('air_token=') and '; Secure' in sc, sc
    # the logout clear carries it too
    _code, clears = _set_cookies('s300', 'POST', '/auth/logout', cookie='air_token=' + TOKEN)
    tok_clear = [c for c in clears if c.startswith('air_token=;')]
    assert tok_clear and '; Secure' in tok_clear[0], clears

def test_300_legacy_cookie_secure_via_trusted_proxy_https():
    _set_auth_cfg('s300p', legacy_token_login=True, trust_proxy=True)
    code, body, hdrs = _req('s300p', 'POST', '/login', {'token': TOKEN}, headers={'X-Forwarded-Proto': 'https'})
    assert code == 200, (code, body)
    sc = hdrs.get('Set-Cookie', '')
    assert sc.startswith('air_token=') and '; Secure' in sc, sc

def test_300_legacy_cookie_unchanged_without_secure_rule():
    _set_auth_cfg('s300c', legacy_token_login=True)
    code, body, hdrs = _req('s300c', 'POST', '/login', {'token': TOKEN})
    assert code == 200, (code, body)
    sc = hdrs.get('Set-Cookie', '')
    assert sc.startswith('air_token=') and '; Secure' not in sc, sc

if __name__ == '__main__':
    test_291_cli_changes_take_effect_on_running_server()
    test_291_cli_add_visible_to_server_with_no_users()
    test_292_broken_users_file_moved_aside_never_destroyed()
    test_295_update_user_rejects_nonboolean_disabled()
    test_295_patch_users_string_false_is_a_400()
    test_296_negative_and_noninteger_content_length_rejected()
    test_297_cancel_during_popen_registration_is_not_lost()
    test_298_create_first_admin_refuses_a_second()
    test_298_concurrent_setup_creates_exactly_one_admin()
    test_299_success_clears_username_bucket_only()
    test_300_legacy_cookie_gets_secure_under_the_session_rule()
    test_300_legacy_cookie_secure_via_trusted_proxy_https()
    test_300_legacy_cookie_unchanged_without_secure_rule()
    print('backend round17 OK')
