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

"""Backend web UI upgrade, Phase 1: HTTP-level tests for the auth
system against a live in-process server (temp AIR_DATA_DIR):
first-run setup (token-gated, once only), the legacy token login's
auto shutoff once a user exists, session login + fixation,
CSRF enforcement for cookie sessions, the table-driven role
matrix for every route class, per-section roles on POST
/api/config, password change/reset, admin session revocation,
the legacy toggle, token rotation, logout, security headers, the
no-secrets sweep, generic login errors and the login lockout.
Tests are order-dependent by design (a small stateful system) and
carry numeric prefixes so pytest and the standalone runner agree.
Run: python3 tests/test_backend_auth_api.py"""
import http.client, importlib.machinery, importlib.util, json, os
import tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'authapi-token-0123456789abcdef0123456789abcdef01'
ADMIN_PW = 'admin password 1'
_state = {}

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-authapi-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_authapi', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_authapi', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for _d in ('config', 'selftest', 'runs', 'tracemaker'):  # the dirs main() creates at startup
        os.makedirs(os.path.join(data, _d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state.update(srv=srv, port=httpd.server_address[1], data=data, sessions={})
    return srv

def _req(method, path, body=None, cookie=None, csrf=None, token=None, raw_headers=None):
    _srv()
    conn = http.client.HTTPConnection('127.0.0.1', _state['port'], timeout=60)
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body); headers['Content-Type'] = 'application/json'
    if cookie: headers['Cookie'] = cookie
    if csrf: headers['X-AIR-CSRF'] = csrf
    if token: headers['Authorization'] = 'Bearer ' + token
    if raw_headers: headers.update(raw_headers)
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse(); data = resp.read(); hdrs = dict(resp.getheaders())
    conn.close()
    try: parsed = json.loads(data)
    except Exception: parsed = None
    return resp.status, parsed, hdrs

def _login(username, password, cookie=None):
    code, body, hdrs = _req('POST', '/auth/login', {'username': username, 'password': password}, cookie=cookie)
    sc = hdrs.get('Set-Cookie', '')
    sid = sc.split(';')[0].split('=', 1)[1] if sc.startswith('air_session=') else None
    return code, body, sid

def _sess(name):
    s = _state['sessions'][name]
    return 'air_session=' + s['sid'], s['csrf']

def _save_session(name, sid, csrf):
    _state['sessions'][name] = {'sid': sid, 'csrf': csrf}

def test_01_first_run_setup_flow():
    code, body, _h = _req('GET', '/auth/setup-status')
    assert code == 200 and body == {'needs_setup': True}, (code, body)
    code, body, _h = _req('POST', '/auth/setup', {'token': 'wrong', 'username': 'root', 'password': ADMIN_PW})
    assert code == 401, (code, body)  # setup is gated on the auth_token
    code, body, _h = _req('POST', '/auth/setup', {'token': TOKEN, 'username': 'root', 'password': 'short'})
    assert code == 400, (code, body)  # password policy applies at setup too
    code, body, hdrs = _req('POST', '/auth/setup', {'token': TOKEN, 'username': 'root', 'password': ADMIN_PW})
    assert code == 200 and body['role'] == 'admin' and body['csrf'], (code, body)
    sc = hdrs.get('Set-Cookie', '')
    assert sc.startswith('air_session=') and 'HttpOnly' in sc and 'SameSite=Strict' in sc, sc
    _save_session('root', sc.split(';')[0].split('=', 1)[1], body['csrf'])
    code, body, _h = _req('GET', '/auth/setup-status')
    assert body == {'needs_setup': False}, body
    code, body, _h = _req('POST', '/auth/setup', {'token': TOKEN, 'username': 'second', 'password': 'second password 1'})
    assert code == 403, (code, body)  # setup only once
    # /auth/me over the fresh session
    cookie, _csrf = _sess('root')
    code, body, _h = _req('GET', '/auth/me', cookie=cookie)
    assert code == 200 and body['username'] == 'root' and body['role'] == 'admin' and body['kind'] == 'session', (code, body)
    assert body['must_change_pw'] is False and body['legacy_token_login'] is False, body

def test_02_legacy_auto_off_once_users_exist():
    code, body, _h = _req('POST', '/login', {'token': TOKEN})
    assert code == 401, (code, body)  # legacy token login auto-disabled
    code, body, _h = _req('GET', '/api/config', cookie='air_token=' + TOKEN)
    assert code == 401, (code, body)  # legacy cookie too
    code, body, _h = _req('GET', '/api/runs', token=TOKEN)
    assert code == 200, (code, body)  # Bearer (the plugin path) unaffected on its own routes
    # (#310): off the plugin routes the token is scoped out --
    # config and /auth/me are session territory now.
    code, body, _h = _req('GET', '/api/config', token=TOKEN)
    assert code == 403, (code, body)
    code, body, _h = _req('GET', '/auth/me', token=TOKEN)
    assert code == 403, (code, body)

def test_03_admin_creates_users():
    cookie, csrf = _sess('root')
    code, body, _h = _req('POST', '/api/users', {'username': 'op1', 'password': 'operator password 1', 'role': 'operator'}, cookie=cookie)
    assert code == 403, (code, body)  # session POST without CSRF
    code, body, _h = _req('POST', '/api/users', {'username': 'op1', 'password': 'operator password 1', 'role': 'operator'}, cookie=cookie, csrf=csrf)
    assert code == 200 and body['user']['role'] == 'operator' and body['user']['must_change_pw'] is True, (code, body)
    assert 'pw_hash' not in json.dumps(body), body
    code, body, _h = _req('POST', '/api/users', {'username': 'view1', 'password': 'viewer password 1', 'role': 'viewer'}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('POST', '/api/users', {'username': 'op1', 'password': 'operator password 1', 'role': 'viewer'}, cookie=cookie, csrf=csrf)
    assert code == 400, (code, body)  # duplicate
    code, body, _h = _req('POST', '/api/users', {'username': 'x1', 'password': 'whatever password 1', 'role': 'superuser'}, cookie=cookie, csrf=csrf)
    assert code == 400, (code, body)  # unknown role
    code, body, _h = _req('GET', '/api/users', cookie=cookie)
    assert code == 200 and {u['username'] for u in body['users']} == {'root', 'op1', 'view1'}, (code, body)
    assert 'scrypt$' not in json.dumps(body), 'password hash leaked via /api/users'

def test_04_login_and_fixation():
    code, body, sid = _login('view1', 'viewer password 1')
    assert code == 200 and sid and body['role'] == 'viewer', (code, body)
    _save_session('view1', sid, body['csrf'])
    # logging in again with the first session's cookie rotates the id
    code, body, sid2 = _login('view1', 'viewer password 1', cookie='air_session=' + sid)
    assert code == 200 and sid2 and sid2 != sid, (code, body)
    csrf2 = body['csrf']
    code, body, _h = _req('GET', '/auth/me', cookie='air_session=' + sid)
    assert code == 401, (code, body)  # the old id was revoked at login
    _save_session('view1', sid2, csrf2)
    code, body, sid3 = _login('op1', 'operator password 1')
    assert code == 200 and body['must_change_pw'] is True, (code, body)  # admin-created users must change
    _save_session('op1', sid3, body['csrf'])
    # (#274): the API now enforces must_change_pw server-side, so
    # both admin-created users complete the forced change here --
    # the flow every real first sign-in takes -- before later tests
    # use their sessions. Passwords: view1 -> 'viewer password 2',
    # op1 -> 'operator password 2'.
    for uname, cur, new in (('view1', 'viewer password 1', 'viewer password 2'),
                            ('op1', 'operator password 1', 'operator password 2')):
        cku, csrfu = _sess(uname)
        code, body, hdrs = _req('POST', '/auth/password', {'current': cur, 'new': new}, cookie=cku, csrf=csrfu)
        assert code == 200, (uname, code, body)
        sc = hdrs.get('Set-Cookie', '')
        if sc.startswith('air_session='):  # (#279): the change rotates the session
            _save_session(uname, sc.split(';')[0].split('=', 1)[1], body.get('csrf', csrfu))

def test_05_csrf_enforced_for_session_posts():
    import base64 as _b64
    cookie, csrf = _sess('op1')
    payload = {'board_b64': _b64.b64encode(b'csrf-board').decode(), 'board_name': 'c.kicad_pcb', 'overrides': {}}
    code, body, _h = _req('POST', '/api/runs', payload, cookie=cookie)
    assert code == 403 and 'CSRF' in body['error'], (code, body)
    code, body, _h = _req('POST', '/api/runs', payload, cookie=cookie, csrf='bogus')
    assert code == 403, (code, body)
    code, body, _h = _req('POST', '/api/runs', payload, cookie=cookie, csrf=csrf)
    assert code == 200 and body['job_id'], (code, body)
    _state['csrf_job'] = body['job_id']
    # Bearer is CSRF-exempt (the plugin path)
    code, body, _h = _req('POST', '/api/runs', payload, token=TOKEN)
    assert code == 200, (code, body)

def test_06_role_matrix():
    import base64 as _b64
    payload = {'board_b64': _b64.b64encode(b'matrix-board').decode(), 'board_name': 'm.kicad_pcb', 'overrides': {}}
    def as_(who, method, path, body=None):
        if who is None: return _req(method, path, body)[0]
        if who == 'bearer': return _req(method, path, body, token=TOKEN)[0]
        cookie, csrf = _sess(who)
        return _req(method, path, body, cookie=cookie, csrf=csrf)[0]
    M = [
        # (method, path, body, {who: expected status})
        ('GET', '/api/config', None, {None: 401, 'view1': 200, 'op1': 200, 'root': 200, 'bearer': 403}),
        ('POST', '/api/config', {'routing': {'max_passes': 2}}, {None: 401, 'view1': 403, 'op1': 200, 'root': 200, 'bearer': 403}),
        ('GET', '/api/tracemaker', None, {None: 401, 'view1': 200, 'op1': 200, 'bearer': 403}),
        ('POST', '/api/tracemaker/select', {'version': '9.9.9'}, {None: 401, 'view1': 403, 'op1': 403, 'root': 400, 'bearer': 403}),
        ('GET', '/api/runs', None, {None: 401, 'view1': 200, 'op1': 200, 'bearer': 200}),
        ('POST', '/api/runs', payload, {None: 401, 'view1': 403, 'op1': 200, 'bearer': 200}),
        # (#310, owner's review): the self-test surface left the
        # token scope -- bearer is 403 on all three self-test
        # routes; the session roles are unchanged.
        ('GET', '/api/selftest', None, {None: 401, 'view1': 200, 'op1': 200, 'bearer': 403}),
        ('POST', '/api/selftest/run', {}, {None: 401, 'view1': 403, 'op1': 200, 'bearer': 403}),
        ('POST', '/api/selftest/record', {}, {None: 401, 'view1': 403, 'op1': 403, 'root': 200, 'bearer': 403}),
        ('GET', '/api/users', None, {None: 401, 'view1': 403, 'op1': 403, 'root': 200, 'bearer': 403}),
        ('GET', '/api/sessions', None, {None: 401, 'view1': 403, 'op1': 403, 'root': 200}),
        ('GET', '/api/audit', None, {None: 401, 'view1': 403, 'op1': 403, 'root': 200}),
        ('GET', '/api/system', None, {None: 401, 'view1': 200, 'op1': 200, 'bearer': 403}),
        ('POST', '/api/token/rotate', {}, {None: 401, 'view1': 403, 'op1': 403}),
    ]
    for method, path, body, expect in M:
        for who, want in expect.items():
            got = as_(who, method, path, body)
            assert got == want, (method, path, who, got, want)
    # cancel: viewer cannot, operator can (job from test_05)
    jid = _state['csrf_job']
    assert as_('view1', 'POST', '/api/runs/%s/cancel' % jid, {}) == 403
    assert as_('op1', 'POST', '/api/runs/%s/cancel' % jid, {}) == 200
    # job read + result routes are viewer-class
    assert as_('view1', 'GET', '/api/runs/' + jid) == 200
    assert as_('view1', 'GET', '/api/runs/%s/result' % jid) == 404  # no result yet, but role passed
    assert as_(None, 'GET', '/api/runs/' + jid) == 401

def test_07_config_section_roles():
    cookie, csrf = _sess('op1')
    for sec in ({'allowed_hosts': []}, {'retention': {'keep_runs': 5}}, {'auth': {'cookie_secure': True}}):
        code, body, _h = _req('POST', '/api/config', sec, cookie=cookie, csrf=csrf)
        assert code == 403, (sec, code, body)  # admin-only sections
    rcookie, rcsrf = _sess('root')
    code, body, _h = _req('POST', '/api/config', {'retention': {'keep_runs': 200}}, cookie=rcookie, csrf=rcsrf)
    assert code == 200, (code, body)
    code, body, _h = _req('POST', '/api/config', {'llm': {'model': 'op-model'}}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)  # operator may edit llm + routing

def test_08_password_change():
    cookie, csrf = _sess('view1')
    code, body, _h = _req('POST', '/auth/password', {'current': 'wrong password 1', 'new': 'viewer password 3'}, cookie=cookie, csrf=csrf)
    assert code == 401, (code, body)
    code, body, _h = _req('POST', '/auth/password', {'current': 'viewer password 2', 'new': 'short'}, cookie=cookie, csrf=csrf)
    assert code == 400, (code, body)
    code, body, hdrs = _req('POST', '/auth/password', {'current': 'viewer password 2', 'new': 'viewer password 3'}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    # (#279): a successful change ROTATES the session -- the old id
    # is dead; the response carries the new cookie + csrf.
    code, body2, _h = _req('GET', '/auth/me', cookie=cookie)
    assert code == 401, (code, body2)
    _sc = hdrs.get('Set-Cookie', '')
    assert _sc.startswith('air_session='), hdrs
    _save_session('view1', _sc.split(';')[0].split('=', 1)[1], body.get('csrf'))
    cookie, csrf = _sess('view1')
    code, body, _h = _req('GET', '/auth/me', cookie=cookie)
    assert code == 200, (code, body)  # the rotated session works
    code, body, sid = _login('view1', 'viewer password 3')
    assert code == 200, (code, body)
    _save_session('view1', sid, body['csrf'])
    # (#310): the token is scoped out of /auth/* entirely -- the
    # guard answers 403 before the handler's session check (which
    # is what used to produce the 400 here).
    code, body, _h = _req('POST', '/auth/password', {'current': 'x', 'new': 'y'}, token=TOKEN)
    assert code == 403, (code, body)

def test_09_admin_reset_password_revokes_sessions():
    cookie, _csrf = _sess('view1')
    rcookie, rcsrf = _sess('root')
    code, body, _h = _req('POST', '/api/users/view1/reset-password', {'password': 'viewer password 4'}, cookie=rcookie, csrf=rcsrf)
    assert code == 200, (code, body)
    code, body, _h = _req('GET', '/auth/me', cookie=cookie)
    assert code == 401, (code, body)  # old session revoked by the reset
    code, body, sid = _login('view1', 'viewer password 4')
    assert code == 200 and body['must_change_pw'] is True, (code, body)
    _save_session('view1', sid, body['csrf'])
    code, body, _h = _req('POST', '/api/users/ghost/reset-password', {'password': 'ghost password 1'}, cookie=rcookie, csrf=rcsrf)
    assert code == 404, (code, body)

def test_10_admin_session_management():
    rcookie, rcsrf = _sess('root')
    code, body, _h = _req('GET', '/api/sessions', cookie=rcookie)
    assert code == 200 and any(s['username'] == 'view1' for s in body['sessions']), (code, body)
    vcookie, _vc = _sess('view1')
    code, body, _h = _req('DELETE', '/api/sessions/user/view1', cookie=rcookie, csrf=rcsrf)
    assert code == 200, (code, body)
    code, body, _h = _req('GET', '/auth/me', cookie=vcookie)
    assert code == 401, (code, body)
    code, body, sid = _login('view1', 'viewer password 4')
    assert code == 200
    _save_session('view1', sid, body['csrf'])

def test_11_legacy_toggle():
    # (#310, owner's ruling): the toggle governs only the
    # pre-account window. This server has accounts (root et al),
    # so legacy sign-in is retired in every position: forcing it
    # on is ignored (/login refuses 403, the cookie no longer
    # authenticates); off and auto stay at the plain 401. The
    # pre-account behaviour is covered by
    # tests/test_backend_legacy_retire.py.
    rcookie, rcsrf = _sess('root')
    code, body, _h = _req('POST', '/api/config', {'auth': {'legacy_token_login': True}}, cookie=rcookie, csrf=rcsrf)
    assert code == 200, (code, body)
    code, body, hdrs = _req('POST', '/login', {'token': TOKEN})
    assert code == 403, (code, body)  # forced on is ignored once accounts exist
    code, body, _h = _req('GET', '/api/config', cookie='air_token=' + TOKEN)
    assert code == 401, (code, body)  # the cookie no longer authenticates
    code, body, _h = _req('POST', '/api/config', {'auth': {'legacy_token_login': False}}, cookie=rcookie, csrf=rcsrf)
    assert code == 200
    code, body, _h = _req('POST', '/login', {'token': TOKEN})
    assert code == 401, (code, body)  # explicit off beats "users exist"
    code, body, _h = _req('POST', '/api/config', {'auth': {'legacy_token_login': None}}, cookie=rcookie, csrf=rcsrf)
    assert code == 200
    code, body, _h = _req('POST', '/login', {'token': TOKEN})
    assert code == 401, (code, body)  # back to auto: users exist -> off

def test_12_token_rotate():
    rcookie, rcsrf = _sess('root')
    code, body, _h = _req('POST', '/api/token/rotate', {}, cookie=rcookie, csrf=rcsrf)
    assert code == 200 and body['auth_token'] and body['auth_token'] != TOKEN, (code, body)
    new_tok = body['auth_token']
    code, body, _h = _req('GET', '/api/runs', token=TOKEN)
    assert code == 401, (code, body)  # old token dead
    code, body, _h = _req('GET', '/api/runs', token=new_tok)
    assert code == 200, (code, body)  # the new token works on the plugin routes
    code, body, _h = _req('GET', '/api/config', cookie=rcookie)
    assert 'auth_token' not in body, 'rotated token must not leak via /api/config'
    _state['token'] = new_tok

def test_13_logout():
    code, body, sid = _login('op1', 'operator password 2')  # (#274): op1 changed it in test_04
    assert code == 200 and sid
    code, body, _h = _req('POST', '/auth/logout', {}, cookie='air_session=' + sid)
    assert code == 200, (code, body)
    code, body, _h = _req('GET', '/auth/me', cookie='air_session=' + sid)
    assert code == 401, (code, body)

def test_14_security_headers_and_no_secrets():
    tok = _state.get('token', TOKEN)
    code, body, hdrs = _req('GET', '/api/runs', token=tok)
    assert code == 200
    assert hdrs.get('X-Content-Type-Options') == 'nosniff', hdrs
    assert hdrs.get('X-Frame-Options') == 'DENY', hdrs
    assert hdrs.get('Cache-Control') == 'no-store', hdrs
    assert "default-src 'self'" in hdrs.get('Content-Security-Policy', ''), hdrs
    code, body, hdrs = _req('GET', '/health')
    assert hdrs.get('X-Frame-Options') == 'DENY', hdrs
    # the audit trail records actions + key names, never secret values
    rcookie, _rc = _sess('root')
    code, body, _h = _req('GET', '/api/audit', cookie=rcookie)
    assert code == 200 and body['entries'], (code, body)
    actions = {e['action'] for e in body['entries']}
    assert {'login', 'user_add', 'config_save', 'setup'} <= actions, actions
    cs = [e for e in body['entries'] if e['action'] == 'config_save']
    assert any('routing.max_passes' in e['target'] for e in cs), cs
    raw = open(os.path.join(_state['data'], 'logs', 'audit.jsonl')).read()
    for secret in (TOKEN, _state.get('token', ''), ADMIN_PW, 'operator password 1', 'viewer password 3', 'scrypt$'):
        assert not secret or secret not in raw, 'secret in audit log: %r' % secret[:12]

def test_15_generic_login_errors():
    code, body, _sid = _login('view1', 'not the password')
    assert code == 401 and body['error'] == 'invalid username or password', (code, body)
    code, body2, _sid = _login('no-such-user', 'not the password')
    assert code == 401 and body2['error'] == body['error'], (code, body2)  # identical, no enumeration

def test_16_login_lockout():
    rcookie, rcsrf = _sess('root')
    code, body, _h = _req('POST', '/api/users', {'username': 'lockme', 'password': 'lockme password 1', 'role': 'viewer'}, cookie=rcookie, csrf=rcsrf)
    assert code == 200, (code, body)
    saw_401 = saw_429 = False
    for _i in range(9):
        code, body, hdrs = _req('POST', '/auth/login', {'username': 'lockme', 'password': 'wrong password x'})
        if code == 401: saw_401 = True
        if code == 429:
            saw_429 = True
            assert int(hdrs.get('Retry-After', '0')) > 0, hdrs
            break
    assert saw_401 and saw_429, (saw_401, saw_429)
    code, body, _h = _req('POST', '/auth/login', {'username': 'lockme', 'password': 'lockme password 1'})
    assert code == 429, (code, body)  # even the right password is locked out


def test_17_phase3_endpoints_roles():
    # Phase 3: the log stream and the board preview are viewer-class
    # reads; the masked token view is admin-only. The job is the one
    # submitted in test_05 (cancelled in test_06; the record and its
    # input board persist in the temp data dir).
    srv = _srv()
    jid = _state['csrf_job']
    # (#274): view1 carries must_change_pw again after the test_09
    # reset and the API enforces it -- complete the forced change
    # (password 4 -> 5) before exercising the viewer-class reads.
    _vck, _vcsrf = _sess('view1')
    code, body, hdrs = _req('POST', '/auth/password', {'current': 'viewer password 4', 'new': 'viewer password 5'}, cookie=_vck, csrf=_vcsrf)
    assert code == 200, (code, body)
    _sc = hdrs.get('Set-Cookie', '')
    if _sc.startswith('air_session='):  # (#279): the change rotates the session
        _save_session('view1', _sc.split(';')[0].split('=', 1)[1], body.get('csrf', _vcsrf))
    orig = srv._render_board_svg
    def fake(board_path, out_path):
        with open(out_path, 'wb') as f: f.write(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    srv._render_board_svg = fake
    try:
        def as_(who, method, path, body=None):
            if who is None: return _req(method, path, body)[0]
            if who == 'bearer': return _req(method, path, body, token=_state.get('token', TOKEN))[0]
            cookie, csrf = _sess(who)
            return _req(method, path, body, cookie=cookie, csrf=csrf)[0]
        for path in ('/api/runs/%s/log' % jid, '/api/runs/%s/preview.svg' % jid):
            assert as_(None, 'GET', path) == 401, path
            assert as_('view1', 'GET', path) == 200, path
            assert as_('op1', 'GET', path) == 200, path
            assert as_('root', 'GET', path) == 200, path
            assert as_('bearer', 'GET', path) == 200, path
        # the log of a never-run job streams as an empty, eof chunk
        cookie, _c = _sess('view1')
        code, body, _h = _req('GET', '/api/runs/%s/log' % jid, cookie=cookie)
        assert code == 200 and body == {'data': '', 'next_offset': 0, 'size': 0, 'eof': True}, (code, body)
        # masked token: admin-class only, and never the full token
        assert as_(None, 'GET', '/api/token') == 401
        assert as_('view1', 'GET', '/api/token') == 403
        assert as_('op1', 'GET', '/api/token') == 403
        assert as_('root', 'GET', '/api/token') == 200
        assert as_('bearer', 'GET', '/api/token') == 403  # (#310): admin-session only
        code, body, _h = _req('GET', '/api/token', cookie=_sess('root')[0])
        cur = _state.get('token', TOKEN)
        assert body['masked'].endswith(cur[-4:]) and cur not in json.dumps(body), body
        # overrides must be a JSON object (Phase 3 hardening of the
        # submit path; the frozen contract for dict overrides stands)
        import base64 as _b64
        bad = {'board_b64': _b64.b64encode(b'p3-board').decode(), 'board_name': 'p3.kicad_pcb', 'overrides': 'nope'}
        assert as_('bearer', 'POST', '/api/runs', bad) == 400
        assert as_('view1', 'POST', '/api/runs', bad) == 403  # role check precedes body validation
    finally:
        srv._render_board_svg = orig

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_auth_api (%d tests)' % len(_fns))
