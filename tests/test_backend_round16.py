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

"""Audit round 16 (external audit of PR #271): regression tests,
one function group per filed issue (#272-#290). HTTP tests run
against live in-process servers on temp AIR_DATA_DIRs, one per
tag, in the style of tests/test_backend_auth_api.py; unit tests
load docker/auth.py fresh per test. Run standalone or under
pytest: python3 tests/test_backend_round16.py"""
import http.client, importlib.machinery, importlib.util, json, os
import tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'round16-token-0123456789abcdef0123456789abcdef'
_servers = {}
_auth_n = [0]

def _srv(tag):
    if tag in _servers: return _servers[tag]
    data = tempfile.mkdtemp(prefix='air-r16-%s-' % tag)
    os.environ['AIR_DATA_DIR'] = data
    name = 'air_server_r16_%s' % tag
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
    _auth_n[0] += 1
    name = 'air_auth_r16_%d' % _auth_n[0]
    ld = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, 'docker', 'auth.py'))
    sp = importlib.util.spec_from_loader(name, ld)
    m = importlib.util.module_from_spec(sp); ld.exec_module(m)
    return m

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

def _login(tag, username, password, headers=None):
    code, body, hdrs = _req(tag, 'POST', '/auth/login', {'username': username, 'password': password}, headers=headers)
    sc = hdrs.get('Set-Cookie', '')
    sid = sc.split(';')[0].split('=', 1)[1] if sc.startswith('air_session=') else None
    return code, body, sid

def _setup_admin(tag, username='admin1', password='admin password 1'):
    code, body, hdrs = _req(tag, 'POST', '/auth/setup', {'token': TOKEN, 'username': username, 'password': password})
    assert code == 200, (code, body)
    sid = hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1]
    return 'air_session=' + sid, body['csrf']

# ------------------------------------------------------------ #272
def test_272_demote_then_disable_kills_live_session():
    ck1, csrf1 = _setup_admin('s272')
    code, body, _h = _req('s272', 'POST', '/api/users', {'username': 'admin2', 'password': 'admin2 password 1', 'role': 'admin'}, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    code, body, sid2 = _login('s272', 'admin2', 'admin2 password 1')
    assert code == 200, (code, body)
    ck2, csrf2 = 'air_session=' + sid2, body['csrf']
    code, body, _h = _req('s272', 'POST', '/auth/password', {'current': 'admin2 password 1', 'new': 'admin2 password 2'}, cookie=ck2, csrf=csrf2)
    assert code == 200, (code, body)
    sc = _h.get('Set-Cookie', '')
    if sc.startswith('air_session='):  # session rotation (#279) may re-issue
        ck2 = 'air_session=' + sc.split(';')[0].split('=', 1)[1]
        if body.get('csrf'): csrf2 = body['csrf']
    code, body, _h = _req('s272', 'GET', '/api/users', cookie=ck2)
    assert code == 200, (code, body)  # sanity: admin2 is a working admin
    code, body, _h = _req('s272', 'PATCH', '/api/users/admin2', {'role': 'viewer'}, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    code, body, _h = _req('s272', 'GET', '/api/users', cookie=ck2)
    assert code == 401, (code, body)  # demotion revoked the admin session
    code, body, sid2 = _login('s272', 'admin2', 'admin2 password 2')
    assert code == 200 and body['role'] == 'viewer', (code, body)
    ck2 = 'air_session=' + sid2
    code, body, _h = _req('s272', 'PATCH', '/api/users/admin2', {'disabled': True}, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    code, body, _h = _req('s272', 'GET', '/auth/me', cookie=ck2)
    assert code == 401, (code, body)  # disable revoked the viewer session

def test_272_get_session_follows_the_user_record():
    auth = _auth_mod()
    store = auth.Auth(tempfile.mkdtemp(prefix='air-r16-u272-'))
    store.create_user('u1', 'u1 password 123', 'operator')
    sid, _csrf = store.create_session('u1', 'operator')
    store._users['u1']['role'] = 'viewer'  # out-of-band change (CLI / file repair)
    s = store.get_session(sid)
    assert s is not None and s['role'] == 'viewer', s  # not the login-time cache
    store._users['u1']['disabled'] = True
    assert store.get_session(sid) is None  # disabled user's session is dead

# ------------------------------------------------------------ #273
def test_273_sessions_list_uses_public_ids_only():
    ck1, csrf1 = _setup_admin('s273')
    code, body, _h = _req('s273', 'POST', '/api/users', {'username': 'u2', 'password': 'u2 password 123', 'role': 'viewer'}, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    code, body, sid2 = _login('s273', 'u2', 'u2 password 123')
    assert code == 200, (code, body)
    ck2 = 'air_session=' + sid2
    code, body, _h = _req('s273', 'GET', '/api/sessions', cookie=ck1)
    assert code == 200, (code, body)
    rows = {s['username']: s for s in body['sessions']}
    assert sid2 not in [s['id'] for s in body['sessions']], body  # raw cookie token must never be listed
    pub = rows['u2']['id']
    assert pub and pub != sid2, rows['u2']
    # revoking by the RAW sid must not work
    code, body, _h = _req('s273', 'DELETE', '/api/sessions/' + sid2, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    code, body, _h = _req('s273', 'GET', '/auth/me', cookie=ck2)
    assert code == 200, (code, body)
    # revoking by the public id works
    code, body, _h = _req('s273', 'DELETE', '/api/sessions/' + pub, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    code, body, _h = _req('s273', 'GET', '/auth/me', cookie=ck2)
    assert code == 401, (code, body)


# ------------------------------------------------------------ #274
def test_274_must_change_pw_enforced_server_side():
    ck1, csrf1 = _setup_admin('s274')
    code, body, _h = _req('s274', 'POST', '/api/users', {'username': 'admin2', 'password': 'admin2 password 1', 'role': 'admin'}, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    code, body, sid2 = _login('s274', 'admin2', 'admin2 password 1')
    assert code == 200 and body['must_change_pw'] is True, (code, body)
    ck2, csrf2 = 'air_session=' + sid2, body['csrf']
    code, body, _h = _req('s274', 'GET', '/api/users', cookie=ck2)
    assert code == 403 and body.get('must_change_pw') is True, (code, body)
    code, body, _h = _req('s274', 'GET', '/api/system', cookie=ck2)
    assert code == 403, (code, body)  # reads are gated too, not just writes
    code, body, _h = _req('s274', 'GET', '/auth/me', cookie=ck2)
    assert code == 200 and body['must_change_pw'] is True, (code, body)  # me stays open
    code, body, _h = _req('s274', 'GET', '/api/users', token=TOKEN)
    # (#310): the Bearer token is scoped out of /api/users entirely;
    # what answers is the scope 403, NOT the session pw gate -- the
    # token is not a user session and carries no must_change_pw.
    assert code == 403 and body.get('must_change_pw') is not True, (code, body)
    code, body, _h = _req('s274', 'POST', '/auth/password', {'current': 'admin2 password 1', 'new': 'admin2 password 2'}, cookie=ck2, csrf=csrf2)
    assert code == 200, (code, body)  # the change itself stays open
    sc = _h.get('Set-Cookie', '')
    if sc.startswith('air_session='):
        ck2 = 'air_session=' + sc.split(';')[0].split('=', 1)[1]
    code, body, _h = _req('s274', 'GET', '/api/users', cookie=ck2)
    assert code == 200, (code, body)  # flag cleared: full access restored


# ------------------------------------------------------------ #275
def test_275_trust_proxy_uses_forwarded_for():
    ck1, csrf1 = _setup_admin('s275a')
    code, body, _h = _req('s275a', 'POST', '/api/config', {'auth': {'trust_proxy': True}}, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    for i in range(5):
        code, body, _sid = _login('s275a', 'ghost', 'nope password', headers={'X-Forwarded-For': '10.0.0.99'})
        assert code == 401, (code, body)
    code, body, sid = _login('s275a', 'admin1', 'admin password 1', headers={'X-Forwarded-For': '10.0.0.5'})
    assert code == 200 and sid, (code, body)  # a different proxied client is NOT locked out
    _s, _p, data = _srv('s275a')
    audit = open(os.path.join(data, 'logs', 'audit.jsonl')).read()
    assert '"ip": "10.0.0.99"' in audit, audit  # audit records the real client, not the proxy

def test_275_forwarded_for_ignored_without_trust_proxy():
    _setup_admin('s275b')
    for i in range(5):
        code, body, _sid = _login('s275b', 'ghost', 'nope password', headers={'X-Forwarded-For': '10.0.0.99'})
        assert code == 401, (code, body)
    code, body, _sid = _login('s275b', 'admin1', 'admin password 1')
    assert code == 429, (code, body)  # trust off: header ignored, the shared socket IP is locked (unchanged behaviour)

# ------------------------------------------------------------ #276
def test_276_ipv6_literal_host_accepted():
    _s, port, _d = _srv('s276')
    def raw_host(host):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        conn.putrequest('GET', '/health', skip_host=True)
        conn.putheader('Host', host)
        conn.endheaders()
        r = conn.getresponse(); r.read(); conn.close()
        return r.status
    assert raw_host('[::1]:%d' % port) == 200  # IPv6 literal with port
    assert raw_host('[::1]') == 200            # IPv6 literal without port
    assert raw_host('127.0.0.1:%d' % port) == 200  # IPv4 control
    assert raw_host('evil.example.com') == 403     # unknown host still refused


# ------------------------------------------------------------ #277
def test_277_verify_login_lock_and_dummy_hash():
    auth = _auth_mod()
    store = auth.Auth(tempfile.mkdtemp(prefix='air-r16-u277-'))
    store.create_user('alice', 'alice password 1', 'admin')
    store.create_user('bob', 'bob password 123', 'viewer')
    store.update_user('bob', disabled=True)
    calls = [0]
    real_scrypt = auth.hashlib.scrypt
    def counting(*a, **k):
        calls[0] += 1; return real_scrypt(*a, **k)
    auth.hashlib.scrypt = counting
    try:
        calls[0] = 0; store.verify_login('nosuchuser', 'x password 123'); unknown_calls = calls[0]
        calls[0] = 0; store.verify_login('bob', 'bob password 123'); disabled_calls = calls[0]
    finally:
        auth.hashlib.scrypt = real_scrypt
    assert unknown_calls >= 1, unknown_calls
    assert disabled_calls >= 1, disabled_calls  # disabled users get the dummy hash too (no timing oracle)
    held = {}
    real_verify = auth.verify_password
    def spy(pw, stored):
        res = {}
        def probe():
            got = store._lock.acquire(timeout=5)
            res['acquired'] = got
            if got: store._lock.release()
        t = threading.Thread(target=probe); t.start()
        out = real_verify(pw, stored)
        t.join(); held.update(res)
        return out
    auth.verify_password = spy
    try:
        rec, _rh = store.verify_login('alice', 'alice password 1')
    finally:
        auth.verify_password = real_verify
    assert rec is not None and held.get('acquired') is True, held  # scrypt runs WITHOUT Auth._lock held
    assert store.verify_login('alice', 'wrong password') == (None, False)
    rec, _rh = store.verify_login('alice', 'alice password 1')
    assert rec is not None and rec['last_login'] is not None


# ------------------------------------------------------------ #278
def test_278_user_session_routes_require_exact_segments():
    ck1, csrf1 = _setup_admin('s278')
    code, body, _h = _req('s278', 'POST', '/api/users', {'username': 'a.b-c_d', 'password': 'ab password 123', 'role': 'viewer'}, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)
    def _u():
        c, b, _h = _req('s278', 'GET', '/api/users', cookie=ck1)
        return [u for u in b['users'] if u['username'] == 'a.b-c_d'][0]
    code, body, _h = _req('s278', 'PATCH', '/api/users/a.b-c_d/extra/junk', {'disabled': True}, cookie=ck1, csrf=csrf1)
    assert code == 404 and _u()['disabled'] is False, (code, body)  # junk segments: no match, no effect
    code, body, _h = _req('s278', 'POST', '/api/users/a.b-c_d/extra/reset-password', {'password': 'new password 123'}, cookie=ck1, csrf=csrf1)
    assert code == 404, (code, body)
    code, body, _h = _req('s278', 'DELETE', '/api/users/a.b-c_d/extra', cookie=ck1, csrf=csrf1)
    assert code == 404 and _u(), (code, body)
    code, body, sid = _login('s278', 'a.b-c_d', 'ab password 123')
    assert code == 200, (code, body)  # password untouched by the junk reset attempt
    code, body, _h = _req('s278', 'GET', '/api/sessions', cookie=ck1)
    pub = [s for s in body['sessions'] if s['username'] == 'a.b-c_d'][0]['id']
    code, body, _h = _req('s278', 'DELETE', '/api/sessions/%s/junk' % pub, cookie=ck1, csrf=csrf1)
    assert code == 404, (code, body)
    code, body, _h = _req('s278', 'GET', '/auth/me', cookie='air_session=' + sid)
    assert code == 200, (code, body)  # session survived the junk delete
    # the exact shapes still work, and segments are unquoted (%2E = '.')
    code, body, _h = _req('s278', 'PATCH', '/api/users/a%2Eb-c_d', {'role': 'operator'}, cookie=ck1, csrf=csrf1)
    assert code == 200 and _u()['role'] == 'operator', (code, body)
    code, body, _h = _req('s278', 'POST', '/api/users/a.b-c_d/reset-password', {'password': 'ab password 456'}, cookie=ck1, csrf=csrf1)
    assert code == 200, (code, body)


# ------------------------------------------------------------ #279
def test_279_legacy_login_throttled():
    codes = []
    for i in range(5):
        code, body, hdrs = _req('s279a', 'POST', '/login', {'token': 'wrong-%d' % i})
        codes.append(code)
    assert codes == [401] * 5, codes
    code, body, hdrs = _req('s279a', 'POST', '/login', {'token': 'wrong-6'})
    assert code == 429 and hdrs.get('Retry-After'), (code, body, hdrs)
    code, body, hdrs = _req('s279a', 'POST', '/login', {'token': TOKEN})
    assert code == 429, (code, body)  # even the right token waits out the lock

def test_279_setup_throttled_and_failures_audited():
    for i in range(5):
        code, body, _h = _req('s279b', 'POST', '/auth/setup', {'token': 'wrong-%d' % i, 'username': 'x', 'password': 'x password 123'})
        assert code == 401, (code, body)
    code, body, hdrs = _req('s279b', 'POST', '/auth/setup', {'token': TOKEN, 'username': 'root', 'password': 'root password 1'})
    assert code == 429 and hdrs.get('Retry-After'), (code, body, hdrs)  # locked: even a valid setup waits
    _s, _p, data = _srv('s279b')
    audit = open(os.path.join(data, 'logs', 'audit.jsonl')).read()
    assert audit.count('setup_failed') >= 5, audit  # failed setup attempts are audited

def test_279_password_throttle_rotation_and_setup_revoke():
    srv, _p, _d = _srv('s279c')
    ck1, csrf1 = _setup_admin('s279c')
    for uname in ('user2', 'user3'):
        code, body, _h = _req('s279c', 'POST', '/api/users', {'username': uname, 'password': uname + ' password 1', 'role': 'viewer'}, cookie=ck1, csrf=csrf1)
        assert code == 200, (code, body)
    # wrong-current guesses are throttled (own bucket: logins unaffected)
    code, body, sid2 = _login('s279c', 'user2', 'user2 password 1')
    assert code == 200, (code, body)
    ck2, csrf2 = 'air_session=' + sid2, body['csrf']
    code, body, _h = _req('s279c', 'POST', '/auth/password', {'current': 'user2 password 1', 'new': 'user2 password 2'}, cookie=ck2, csrf=csrf2)
    assert code == 200, (code, body)  # clear the must_change flag first
    sc = _h.get('Set-Cookie', '')
    if sc.startswith('air_session='):
        ck2 = 'air_session=' + sc.split(';')[0].split('=', 1)[1]
        if body.get('csrf'): csrf2 = body['csrf']
    for i in range(5):
        code, body, _h = _req('s279c', 'POST', '/auth/password', {'current': 'wrong %d' % i, 'new': 'user2 password 9'}, cookie=ck2, csrf=csrf2)
        assert code == 401, (code, body)
    code, body, hdrs = _req('s279c', 'POST', '/auth/password', {'current': 'user2 password 2', 'new': 'user2 password 9'}, cookie=ck2, csrf=csrf2)
    assert code == 429 and hdrs.get('Retry-After'), (code, body, hdrs)  # locked even with the right current
    code, body, sid2b = _login('s279c', 'user2', 'user2 password 2')
    assert code == 200, (code, body)  # the pwchange bucket does not lock real logins
    # a successful change rotates the caller's session and revokes the user's others
    code, body, sidA = _login('s279c', 'user3', 'user3 password 1')
    ckA, csrfA = 'air_session=' + sidA, body['csrf']
    code, body, _h = _req('s279c', 'POST', '/auth/password', {'current': 'user3 password 1', 'new': 'user3 password 2'}, cookie=ckA, csrf=csrfA)
    assert code == 200, (code, body)  # clear must_change
    sc = _h.get('Set-Cookie', '')
    if sc.startswith('air_session='):
        ckA = 'air_session=' + sc.split(';')[0].split('=', 1)[1]
        if body.get('csrf'): csrfA = body['csrf']
    code, body, sidB = _login('s279c', 'user3', 'user3 password 2')
    assert code == 200, (code, body)
    ckB = 'air_session=' + sidB
    code, body, hdrs = _req('s279c', 'POST', '/auth/password', {'current': 'user3 password 2', 'new': 'user3 password 3'}, cookie=ckA, csrf=csrfA)
    assert code == 200, (code, body)
    sc = hdrs.get('Set-Cookie', '')
    assert sc.startswith('air_session='), hdrs  # rotation issues a new cookie
    sidNew = sc.split(';')[0].split('=', 1)[1]
    assert sidNew != sidA, sc
    code, body, _h = _req('s279c', 'GET', '/auth/me', cookie=ckA)
    assert code == 401, (code, body)  # the pre-change session id is dead
    code, body, _h = _req('s279c', 'GET', '/auth/me', cookie=ckB)
    assert code == 401, (code, body)  # the user's OTHER sessions were revoked too
    code, body, _h = _req('s279c', 'GET', '/auth/me', cookie='air_session=' + sidNew)
    assert code == 200 and body['csrf'] == body.get('csrf'), (code, body)
    # a successful setup revokes any pre-existing session presented with it
    store = srv.auth_store()
    store._users.clear()  # simulate the repaired/emptied accounts file state
    code, body, hdrs = _req('s279c', 'POST', '/auth/setup', {'token': TOKEN, 'username': 'root2', 'password': 'root2 password 1'}, cookie='air_session=' + sidNew)
    assert code == 200, (code, body)
    code, body, _h = _req('s279c', 'GET', '/auth/me', cookie='air_session=' + sidNew)
    assert code == 401, (code, body)  # the presented session was revoked by setup


# ------------------------------------------------------------ #284
def test_284_runs_rejects_bad_input_with_400():
    _srv('s284')
    def raw(payload):
        return _req('s284', 'POST', '/api/runs', token=TOKEN, raw=payload, headers={'Content-Type': 'application/json'})[0]
    assert raw('{bad json') == 400            # malformed JSON
    assert raw('[1,2]') == 400                # valid JSON, not an object
    assert raw('"just a string"') == 400
    code, body, _h = _req('s284', 'POST', '/api/runs', {'board_b64': 'abc'}, token=TOKEN)
    assert code == 400, (code, body)          # invalid base64 padding
    code, body, _h = _req('s284', 'POST', '/api/runs', {'board_b64': 42}, token=TOKEN)
    assert code == 400, (code, body)          # non-string board_b64
    code, body, _h = _req('s284', 'POST', '/api/runs', {'board_b64': ''}, token=TOKEN)
    assert code == 400, (code, body)          # empty board: the pre-existing 400 stands
    import base64 as _b64
    good = {'board_b64': _b64.b64encode(b'badinput-board').decode(), 'board_name': 'b.kicad_pcb', 'overrides': {}}
    code, body, _h = _req('s284', 'POST', '/api/runs', good, token=TOKEN)
    assert code == 200 and body['job_id'], (code, body)  # valid submissions unchanged
    bad_ov = dict(good); bad_ov['overrides'] = 'nope'
    code, body, _h = _req('s284', 'POST', '/api/runs', bad_ov, token=TOKEN)
    assert code == 400, (code, body)          # the Phase 3 overrides 400 stands


# ------------------------------------------------------------ #285
def test_285_corrupt_users_file_fails_closed():
    import contextlib, io as _io
    auth = _auth_mod()
    d = tempfile.mkdtemp(prefix='air-r16-u285-')
    os.makedirs(os.path.join(d, 'config'))
    with open(os.path.join(d, 'config', 'users.json'), 'w') as f: f.write('{corrupt json')
    store = auth.Auth(d)
    err = _io.StringIO()
    with contextlib.redirect_stderr(err):
        assert store.users_exist() is True  # fail CLOSED: accounts count as configured
    assert 'cannot be parsed' in err.getvalue(), err.getvalue()  # ... and it is LOUD
    d2 = tempfile.mkdtemp(prefix='air-r16-u285b-')
    os.makedirs(os.path.join(d2, 'config'))
    with open(os.path.join(d2, 'config', 'users.json'), 'w') as f: f.write('[1,2]')
    with contextlib.redirect_stderr(_io.StringIO()):
        assert auth.Auth(d2).users_exist() is True  # a non-object file is corrupt too
    d3 = tempfile.mkdtemp(prefix='air-r16-u285c-')
    with contextlib.redirect_stderr(_io.StringIO()):
        assert auth.Auth(d3).users_exist() is False  # no file at all: genuinely unconfigured

def test_285_corrupt_users_file_keeps_setup_and_legacy_closed():
    data = tempfile.mkdtemp(prefix='air-r16-s285-')
    os.makedirs(os.path.join(data, 'config'))
    with open(os.path.join(data, 'config', 'users.json'), 'w') as f: f.write('{corrupt json')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_r16_s285', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_r16_s285', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for dd in ('selftest', 'runs', 'tracemaker'): os.makedirs(os.path.join(data, dd), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    def rq(method, path, body=None):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        payload = json.dumps(body) if body is not None else None
        conn.request(method, path, body=payload, headers={'Content-Type': 'application/json'} if payload else {})
        r = conn.getresponse(); raw = r.read(); conn.close()
        try: parsed = json.loads(raw)
        except Exception: parsed = None
        return r.status, parsed
    code, body = rq('GET', '/auth/setup-status')
    assert (code, body) == (200, {'needs_setup': False}), (code, body)
    code, body = rq('POST', '/auth/setup', {'token': TOKEN, 'username': 'newadmin', 'password': 'newadmin password 1'})
    assert code == 403, (code, body)  # setup does NOT re-open over a corrupt file
    code, body = rq('POST', '/login', {'token': TOKEN})
    assert code == 401, (code, body)  # legacy sign-in does NOT auto-enable
    httpd.shutdown()


# ------------------------------------------------------------ #286
def test_286_cfg_cache_never_tears():
    srv, _p, _d = _srv('s286')
    cfgA = srv.load_config()
    cfgB = json.loads(json.dumps(cfgA)); cfgB['llm']['model'] = 'model-B'
    srv._atomic_write(srv.cfg_path(), json.dumps(cfgB, indent=1).encode())  # file is B; cache still holds A
    seen = {}
    real_loads = json.loads
    def hooked(s, *a, **k):
        if 'done' not in seen:
            seen['done'] = True
            seen['model'] = srv.load_config()['llm']['model']  # a reader interleaved into _cache_store(B)
        return real_loads(s, *a, **k)
    json.loads = hooked
    try: srv._cache_store(cfgB)
    finally: json.loads = real_loads
    assert seen['model'] == 'model-B', seen  # never the stale A served under B's key
    assert srv.load_config()['llm']['model'] == 'model-B'

def test_286_config_rmw_does_not_clobber_token_rotation():
    srv, _p, _d = _srv('s286')
    # (#310): config saves and token rotation are admin-session
    # work now; the race is between the same two RMW writers,
    # driven through the session the web UI would use.
    ck, csrf = _setup_admin('s286')
    entered = threading.Event(); release = threading.Event(); state = {'blocked': False}
    orig_write = srv._atomic_write
    def blocking_write(path, data, *a, **k):
        # (refs #313 review): _atomic_write grew a mode
        # argument (save_config passes 0o600 for config.json);
        # the wrapper forwards it untouched.
        if not state['blocked'] and path == srv.cfg_path():
            state['blocked'] = True
            entered.set()
            release.wait(30)
        return orig_write(path, data, *a, **k)
    srv._atomic_write = blocking_write
    results = {}
    def do_config():
        results['config'] = _req('s286', 'POST', '/api/config', {'llm': {'model': 'rmw-model'}}, cookie=ck, csrf=csrf)
    def do_rotate():
        results['rotate'] = _req('s286', 'POST', '/api/token/rotate', {}, cookie=ck, csrf=csrf)
    try:
        ta = threading.Thread(target=do_config); ta.start()
        assert entered.wait(30)
        tb = threading.Thread(target=do_rotate); tb.start()
        tb.join(3)  # without the RMW lock the rotation completes (and is then clobbered); with it, it waits
        release.set()
        ta.join(30); tb.join(30)
    finally:
        srv._atomic_write = orig_write
    code, body, _h = results['rotate']
    assert code == 200, results
    new_tok = body['auth_token']
    code, body, _h = _req('s286', 'GET', '/api/token', cookie=ck)
    assert code == 200 and body['masked'].endswith(new_tok[-4:]), (code, body)  # the rotation survived the concurrent config save
    code, body, _h = _req('s286', 'GET', '/api/config', cookie=ck)
    assert body['llm']['model'] == 'rmw-model', body  # and the config save survived too


# ------------------------------------------------------------ #287
def test_287_audit_paging_uses_sequence_not_timestamps():
    import time as _time
    auth = _auth_mod()
    d = tempfile.mkdtemp(prefix='air-r16-a287-')
    log = auth.AuditLog(os.path.join(d, 'audit.jsonl'))
    real_strftime = _time.strftime
    _time.strftime = lambda fmt, *a: '2026-11-29T20:00:00-0500'  # every entry shares ONE timestamp
    try:
        for i in range(150): log.write('u', '127.0.0.1', 'act%03d' % i, '', True)
    finally:
        _time.strftime = real_strftime
    page1 = log.read(limit=100)
    assert len(page1) == 100 and page1[0]['action'] == 'act149', page1[:1]
    page2 = log.read(limit=100, before=page1[-1].get('seq'))
    assert len(page2) == 50 and page2[-1]['action'] == 'act000', (len(page2), page2[-1:])
    seen = [e['action'] for e in page1 + page2]
    assert len(set(seen)) == 150  # nothing dropped at the boundary, nothing repeated
    # legacy lines without seq get positional sequences; new appends continue after them
    d2 = tempfile.mkdtemp(prefix='air-r16-a287b-')
    p2 = os.path.join(d2, 'audit.jsonl')
    with open(p2, 'w') as f:
        for i in range(3): f.write(json.dumps({'ts': '2026-01-01T00:00:00-0500', 'actor': 'x', 'ip': '', 'action': 'old%d' % i, 'target': '', 'ok': True}) + '\n')
    log2 = auth.AuditLog(p2)
    log2.write('u', '127.0.0.1', 'new0', '', True)
    rows = log2.read()
    assert [r['action'] for r in rows] == ['new0', 'old2', 'old1', 'old0'], rows
    assert rows[0]['seq'] == 4 and rows[-1]['seq'] == 1, rows
    assert log2.read(before='9999') and log2.read(before='0000') == []  # pre-seq string bounds still behave


# ------------------------------------------------------------ #288
def test_288_preview_locks_are_per_job():
    srv, _p, data = _srv('s288')
    def mkjob(name):
        jd = os.path.join(data, 'runs', name); os.makedirs(jd)
        with open(os.path.join(jd, 'input.kicad_pcb'), 'wb') as f: f.write(b'(kicad_pcb stub)')
        return jd
    jdA, jdB = mkjob('jobA'), mkjob('jobB')
    entered = threading.Event(); release = threading.Event()
    orig = srv._render_board_svg
    def blocking_render(src, out):
        if 'jobA' in src:
            entered.set(); release.wait(30)
        with open(out, 'wb') as f: f.write(b'<svg/>')
    srv._render_board_svg = blocking_render
    res = {}
    def call(tag, jd): res[tag] = srv._preview_svg_bytes(jd)
    try:
        ta = threading.Thread(target=call, args=('A', jdA)); ta.start()
        assert entered.wait(30)
        tb = threading.Thread(target=call, args=('B', jdB)); tb.start()
        tb.join(10)
        assert not tb.is_alive(), 'job B preview blocked behind job A render (one global lock)'
        assert res['B'][0] == b'<svg/>', res['B']
        release.set(); ta.join(30)
        assert res['A'][0] == b'<svg/>', res['A']
    finally:
        srv._render_board_svg = orig
        release.set()


# ------------------------------------------------------------ #290
def test_290_windows_portability_fixtures():
    # job.log fixtures must be written with newline='\\n': in text
    # mode on Windows, '\\n' becomes CRLF while the server reads
    # the log in binary -- offsets and chunk assertions then fail.
    for rel, want in (('tests/test_backend_api_contract.py', 1),
                      ('tests/test_backend_job_endpoints.py', 3),
                      ('tests/test_backend_server_fixes.py', 1)):
        src = open(os.path.join(ROOT, rel)).read()
        assert src.count("job.log'), 'w', newline='\\n'") == want, rel
        assert "job.log'), 'w')" not in src, rel
    auth_src = open(os.path.join(ROOT, 'tests', 'test_backend_auth.py')).read()
    assert "os.name != 'nt'" in auth_src  # the 0o600 assertion is POSIX-only
    ga = open(os.path.join(ROOT, '.gitattributes')).read()
    assert 'docker/web/vendor/** -text' in ga  # autocrlf must not rewrite hashed vendored files

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_round16 (%d tests)' % len(_fns))
