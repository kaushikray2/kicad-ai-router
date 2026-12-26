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

"""Wave 1 account security (fourth-review programme): one
section per item.

1. The login username is capped at 64 before it can reach the
   audit log or the throttle key space, and expired throttle
   keys are pruned so the store cannot grow without bound.
2. Login throttle attempts are reserved atomically under the
   throttle lock BEFORE the password verify runs.
3. The throttle keys on (username, IP) plus per-IP and answers
   with a progressive delay instead of a hard lock.
4. Changing llm.endpoint clears a stored llm.api_key (picked
   over making the endpoint admin-only: POST /api/config is
   operator-level in the role matrix).
5. A per-user session epoch in users.json, bumped by every
   password change and checked in get_session.
6. State-changing requests authenticated by the legacy cookie
   must be same-origin JSON (the pre-account window).

HTTP tests use two in-process servers: A never gets an account
(the pre-account window items 1 and 6 need); B is set up with
users (items 4 and 5). Tests are order-dependent by design and
carry numeric prefixes so pytest and the standalone runner
agree. Run: python3 tests/test_backend_account_security.py"""
import http.client, importlib.machinery, importlib.util, json, os
import subprocess, sys, tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN_A = 'acctsec-a-token-0123456789abcdef0123456789abcdef'
TOKEN_B = 'acctsec-b-token-0123456789abcdef0123456789abcdef'
_state = {}

def _load(name, rel):
    ld = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, rel))
    sp = importlib.util.spec_from_loader(name, ld)
    m = importlib.util.module_from_spec(sp); ld.exec_module(m)
    return m

def _auth_mod():
    if 'auth' not in _state: _state['auth'] = _load('air_auth_acctsec', os.path.join('docker', 'auth.py'))
    return _state['auth']

class _Clock:
    def __init__(self): self.t = 1000000.0
    def __call__(self): return self.t
    def advance(self, s): self.t += s

def _mk(clock=None):
    return _auth_mod().Auth(tempfile.mkdtemp(prefix='air-acctsec-'), clock=clock or _Clock())

def _server(which):
    key = 'srv' + which
    if key in _state: return _state[key]
    data = tempfile.mkdtemp(prefix='air-acctsec-%s-' % which.lower())
    os.environ['AIR_DATA_DIR'] = data
    srv = _load('air_server_acctsec_%s' % which.lower(), os.path.join('docker', 'server.py'))
    for _d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, _d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN_A if which == 'A' else TOKEN_B; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state[key] = srv; _state['port' + which] = httpd.server_address[1]; _state['data' + which] = data
    return srv

def _req(which, method, path, body=None, cookie=None, csrf=None, token=None, raw_headers=None, content_type='application/json'):
    _server(which)
    conn = http.client.HTTPConnection('127.0.0.1', _state['port' + which], timeout=60)
    headers = {}
    payload = None
    if body is not None:
        payload = body if isinstance(body, str) else json.dumps(body)
        headers['Content-Type'] = content_type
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

# ---------------------------------------------------------- item 1: username cap + throttle prune
def test_101_expired_throttle_keys_are_pruned():
    auth = _auth_mod(); clock = _Clock(); a = _mk(clock)
    for _ in range(auth.THROTTLE_LIMIT):
        a.record_failure('mallory', '10.9.9.9')
    a.record_failure('other', '10.9.9.8')
    assert a.lock_remaining('mallory', '10.9.9.9') > 0  # the delay engaged; state exists to prune
    clock.advance(auth.THROTTLE_WINDOW_S + auth.THROTTLE_LOCK_S + 1)
    a.lock_remaining('nobody', '10.0.0.0')  # any throttle op prunes first
    for store in (a._fail, a._inflight):
        assert ('uip', 'mallory', '10.9.9.9') not in store and ('ip', '10.9.9.9') not in store, store
        assert ('uip', 'other', '10.9.9.8') not in store and ('ip', '10.9.9.8') not in store, store

def test_102_overlong_username_never_becomes_a_throttle_key():
    auth = _auth_mod(); a = _mk()
    big = 'x' * 5000
    for _ in range(auth.THROTTLE_LIMIT):
        a.record_failure(big, '10.0.0.1')
    for store in (a._fail, a._inflight):
        for k in store:
            assert big not in str(k), k
    assert a.lock_remaining(big, '10.0.0.1') > 0  # still throttled, under a bounded key

def test_103_overlong_username_never_reaches_the_audit_log():
    big = 'z' * 5000
    code, body, _h = _req('A', 'POST', '/auth/login', {'username': big, 'password': 'whatever password 1'})
    assert code == 401, (code, body)  # a plain credential failure, no enumeration signal
    with open(os.path.join(_state['dataA'], 'logs', 'audit.jsonl')) as f:
        content = f.read()
    assert big[:200] not in content
    assert 'username_too_long' in content

# ---------------------------------------------------------- item 2: atomic reservation before verify
def test_201_concurrent_reservations_cannot_all_pass_the_check():
    auth = _auth_mod(); a = _mk()
    results = []
    barrier = threading.Barrier(20)
    def _one():
        barrier.wait(timeout=30)
        results.append(a.reserve_attempt('victim', '10.1.1.1'))
    threads = [threading.Thread(target=_one) for _ in range(20)]
    for t in threads: t.start()
    for t in threads: t.join(timeout=60)
    assert len(results) == 20
    # exactly THROTTLE_LIMIT attempts hold reservations; the rest
    # are refused BEFORE any verify ran or any failure landed --
    # the old check-then-verify sequence let all 20 through.
    assert results.count(0) == auth.THROTTLE_LIMIT, results
    assert all(r > 0 for r in results if r != 0)

def test_202_reservation_alone_engages_the_gate():
    auth = _auth_mod(); a = _mk()
    for _ in range(auth.THROTTLE_LIMIT):
        assert a.reserve_attempt('victim', '10.1.1.1') == 0
    assert a.reserve_attempt('victim', '10.1.1.1') > 0  # nothing recorded yet; reservations alone suffice
    a.record_success('victim', '10.1.1.1')  # one reservation resolves as a success
    assert a.reserve_attempt('victim', '10.1.1.1') == 0

def test_203_single_key_buckets_reserve_the_same_way():
    auth = _auth_mod(); a = _mk()
    key = ('setup', '10.2.2.2')
    for _ in range(auth.THROTTLE_LIMIT):
        assert a.reserve_attempt_key(key) == 0
    assert a.reserve_attempt_key(key) > 0
    a.record_failure_key(key)  # one reservation resolves into a recorded failure
    assert a.reserve_attempt_key(key) > 0  # 4 in flight + 1 recorded still fill the bucket
    a.record_success_key(key)
    assert a.reserve_attempt_key(key) == 0

# ---------------------------------------------------------- item 3: progressive delay, (username, IP) + IP keying
def test_301_delay_grows_with_consecutive_failures():
    auth = _auth_mod()
    assert auth._delay_for(auth.THROTTLE_LIMIT) == 15
    assert auth._delay_for(auth.THROTTLE_LIMIT + 1) == 30
    assert auth._delay_for(auth.THROTTLE_LIMIT + 2) == 60
    assert auth._delay_for(auth.THROTTLE_LIMIT + 20) == 900  # capped -- a delay, never a permanent lock
    clock = _Clock(); a = _mk(clock)
    for _ in range(auth.THROTTLE_LIMIT):
        a.record_failure('gina', '10.0.0.1')
    assert a.lock_remaining('gina', '10.0.0.1') == 15
    clock.advance(15)
    assert a.lock_remaining('gina', '10.0.0.1') == 0  # the delay lapses on its own; nothing to serve out
    a.record_failure('gina', '10.0.0.1')
    assert a.lock_remaining('gina', '10.0.0.1') == 30  # the next failure doubles it
    clock.advance(29)
    assert a.lock_remaining('gina', '10.0.0.1') == 1
    clock.advance(1)
    assert a.lock_remaining('gina', '10.0.0.1') == 0

def test_302_throttle_keys_on_pair_and_ip_not_the_account_globally():
    auth = _auth_mod(); a = _mk()
    for _ in range(auth.THROTTLE_LIMIT):
        a.record_failure('gina', '10.0.0.1')
    assert a.lock_remaining('gina', '10.0.0.1') > 0   # the (username, IP) pair
    assert a.lock_remaining('hank', '10.0.0.1') > 0   # the IP, across usernames
    assert a.lock_remaining('gina', '10.0.0.2') == 0  # NOT account-global: a stranger cannot delay gina from a fresh IP
    assert a.lock_remaining('hank', '10.0.0.2') == 0

def test_303_success_clears_the_pair_but_not_the_ip_failures():
    auth = _auth_mod(); a = _mk()
    for _ in range(auth.THROTTLE_LIMIT - 1):
        a.record_failure('alice', '10.0.0.1')
    a.record_success('alice', '10.0.0.1')
    assert ('uip', 'alice', '10.0.0.1') not in a._fail  # the pair history is gone
    assert len(a._fail[('ip', '10.0.0.1')]) == auth.THROTTLE_LIMIT - 1  # (#299): the IP failures stay
    a.record_failure('bob', '10.0.0.1')  # one more failure from that IP, any user, reaches the limit
    assert a.lock_remaining('carol', '10.0.0.1') == 15  # the progressive delay, not the old 900 s lock
    assert a.lock_remaining('carol', '10.0.0.2') == 0

# ---------------------------------------------------------- item 4: llm key cleared when the endpoint changes
def _setup_b():
    # Idempotent: the first caller performs first-run setup on
    # server B and creates an operator; later callers reuse the
    # stored sessions.
    if 'rootB' in _state: return
    code, body, hdrs = _req('B', 'POST', '/auth/setup', {'token': TOKEN_B, 'username': 'root', 'password': 'root password 1'})
    assert code == 200, (code, body)
    _state['rootB'] = ('air_session=' + hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1], body['csrf'])
    cookie, csrf = _state['rootB']
    code, body, _h = _req('B', 'POST', '/api/users', {'username': 'op', 'password': 'op password 1', 'role': 'operator'}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, hdrs = _req('B', 'POST', '/auth/login', {'username': 'op', 'password': 'op password 1'})
    assert code == 200, (code, body)
    osid = hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1]
    # an admin-created user must change password before the
    # session can do anything else (#274 guard)
    code, body, hdrs = _req('B', 'POST', '/auth/password', {'current': 'op password 1', 'new': 'op password 2'}, cookie='air_session=' + osid, csrf=body['csrf'])
    assert code == 200, (code, body)
    _state['opB'] = ('air_session=' + hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1], body['csrf'])

def test_401_endpoint_change_clears_the_stored_llm_key():
    _setup_b()
    cookie, csrf = _state['opB']  # an OPERATOR session: POST /api/config is operator-level in the matrix
    code, body, _h = _req('B', 'POST', '/api/config', {'llm': {'endpoint': 'http://a.example/v1', 'api_key': 'secret-key-1'}}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('B', 'GET', '/api/config', cookie=cookie)
    assert body['llm']['api_key_set'] is True and body['llm']['endpoint'] == 'http://a.example/v1', body
    # the endpoint moves and the update carries no replacement
    # key: the stored key was entered for a.example and must not
    # silently start flowing to b.example
    code, body, _h = _req('B', 'POST', '/api/config', {'llm': {'endpoint': 'http://b.example/v1'}}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('B', 'GET', '/api/config', cookie=cookie)
    assert body['llm']['endpoint'] == 'http://b.example/v1' and body['llm']['api_key_set'] is False, body
    cfg = json.load(open(os.path.join(_state['dataB'], 'config', 'config.json')))
    assert cfg['llm']['api_key'] == '', cfg['llm']  # cleared in the stored config, not just masked in the view
    # control: an unrelated llm edit does not clear a key
    code, body, _h = _req('B', 'POST', '/api/config', {'llm': {'endpoint': 'http://b.example/v1', 'api_key': 'secret-key-2'}}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('B', 'POST', '/api/config', {'llm': {'model': 'other-model'}}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('B', 'GET', '/api/config', cookie=cookie)
    assert body['llm']['api_key_set'] is True, body
    # and a key supplied WITH the endpoint change was entered
    # for the new endpoint: it is kept
    code, body, _h = _req('B', 'POST', '/api/config', {'llm': {'endpoint': 'http://c.example/v1', 'api_key': 'secret-key-3'}}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('B', 'GET', '/api/config', cookie=cookie)
    assert body['llm']['api_key_set'] is True and body['llm']['endpoint'] == 'http://c.example/v1', body

# ---------------------------------------------------------- item 5: per-user session epoch
class _Skip(Exception):
    pass

def _skip(reason):
    try:
        import pytest
        pytest.skip(reason)
    except ImportError:
        raise _Skip(reason)

def test_501_password_change_bumps_epoch_and_kills_sessions():
    a = _mk()
    a.create_user('alice', 'alice password 1', 'viewer')
    a.create_user('bob', 'bob password 1', 'viewer')
    sa, _ = a.create_session('alice', 'viewer')
    sb, _ = a.create_session('bob', 'viewer')
    assert a.get_session(sa) is not None and a.get_session(sb) is not None
    assert a.set_password('alice', 'alice password 2') is None
    assert a.get_session(sa) is None      # minted before the change: dead
    assert a.get_session(sb) is not None  # other users are unaffected
    users = json.load(open(a.users_path()))
    assert users['alice']['pw_epoch'] == 1 and users['bob'].get('pw_epoch', 0) == 0
    sa2, _ = a.create_session('alice', 'viewer')
    assert a.get_session(sa2) is not None  # new sessions carry the new epoch
    assert a.set_password('alice', 'alice password 3') is None
    assert a.get_session(sa2) is None
    assert json.load(open(a.users_path()))['alice']['pw_epoch'] == 2

def test_502_rehash_on_login_is_not_a_password_change():
    import base64 as _b64, hashlib as _hl
    auth = _auth_mod(); a = _mk()
    a.create_user('carol', 'carol password 1', 'viewer')
    # hand the record a stale-parameter hash of the SAME password
    salt = os.urandom(auth.SALT_LEN)
    dk = _hl.scrypt(b'carol password 1', salt=salt, n=2 ** 13, r=auth.SCRYPT_R, p=auth.SCRYPT_P, dklen=auth.SCRYPT_DKLEN)
    rec = a._load_users()['carol']
    rec['pw_hash'] = 'scrypt$%d$%d$%d$%s$%s' % (2 ** 13, auth.SCRYPT_R, auth.SCRYPT_P, _b64.b64encode(salt).decode(), _b64.b64encode(dk).decode())
    a._save_users()
    s, _ = a.create_session('carol', 'viewer')
    out, rehash = a.verify_login('carol', 'carol password 1')
    assert out is not None and rehash is True
    # the rehash replaced the hash, not the password: no bump,
    # and the session minted before it survives
    assert json.load(open(a.users_path()))['carol'].get('pw_epoch', 0) == 0
    assert a.get_session(s) is not None

def test_503_cli_password_change_kills_live_sessions():
    if os.name == 'nt':
        _skip('the recovery CLI reads passwords via getpass, which needs a console on Windows')
    _setup_b()
    rcookie, rcsrf = _state['rootB']
    code, body, _h = _req('B', 'POST', '/api/users', {'username': 'alice', 'password': 'alice password 1', 'role': 'viewer'}, cookie=rcookie, csrf=rcsrf)
    assert code == 200, (code, body)
    code, body, hdrs = _req('B', 'POST', '/auth/login', {'username': 'alice', 'password': 'alice password 1'})
    assert code == 200, (code, body)
    alice_cookie = 'air_session=' + hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1]
    code, body, _h = _req('B', 'GET', '/auth/me', cookie=alice_cookie)
    assert code == 200, (code, body)
    # the recovery CLI is a SEPARATE process: it cannot revoke
    # the running server's in-memory sessions. The epoch in
    # users.json is what makes its password change reach them
    # (the server reloads the file on its stamp change, #291).
    env = dict(os.environ); env['AIR_DATA_DIR'] = _state['dataB']
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'docker', 'server.py'), 'user', 'passwd', 'alice'],
                       input='alice password 9\nalice password 9\n', capture_output=True, text=True, timeout=120, env=env, start_new_session=True)
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    code, body, _h = _req('B', 'GET', '/auth/me', cookie=alice_cookie)
    assert code == 401, (code, body)  # the pre-change session is dead
    code, body, _h = _req('B', 'POST', '/auth/login', {'username': 'alice', 'password': 'alice password 9'})
    assert code == 200, (code, body)  # and the new password works

# ---------------------------------------------------------- item 6: legacy-cookie request checks (pre-account window)
def _legacy_cookie_a():
    if 'legacyA' in _state: return _state['legacyA']
    code, body, hdrs = _req('A', 'POST', '/login', {'token': TOKEN_A})
    assert code == 200, (code, body)
    _state['legacyA'] = hdrs['Set-Cookie'].split(';')[0]
    return _state['legacyA']

def test_601_legacy_cookie_state_changes_check_origin_fetch_and_json():
    # Server A has NO user accounts: the legacy cookie is the
    # only credential, and it is admin-equivalent. Its only CSRF
    # defence today is SameSite=Strict; these checks are the
    # defence in depth for the pre-account window.
    cookie = _legacy_cookie_a()
    host = '127.0.0.1:%d' % _state['portA']
    # control: a plain same-origin JSON POST (what the shipped
    # page sends) passes
    code, body, _h = _req('A', 'POST', '/api/config', {'llm': {'model': 'm-601'}}, cookie=cookie)
    assert code == 200, (code, body)
    # a cross-site Origin is refused
    code, body, _h = _req('A', 'POST', '/api/config', {'llm': {'model': 'evil'}}, cookie=cookie, raw_headers={'Origin': 'http://evil.invalid'})
    assert code == 403, (code, body)
    # a cross-site fetch is refused even with no Origin games
    code, body, _h = _req('A', 'POST', '/api/config', {'llm': {'model': 'evil'}}, cookie=cookie, raw_headers={'Sec-Fetch-Site': 'cross-site'})
    assert code == 403, (code, body)
    # a non-JSON content type (a cross-site form post shape) is refused
    code, body, _h = _req('A', 'POST', '/api/config', {'llm': {'model': 'evil'}}, cookie=cookie, content_type='text/plain')
    assert code == 403, (code, body)
    # an Origin that matches the Host is fine, as is an explicit
    # same-origin fetch marker
    code, body, _h = _req('A', 'POST', '/api/config', {'llm': {'model': 'm-601'}}, cookie=cookie, raw_headers={'Origin': 'http://' + host})
    assert code == 200, (code, body)
    code, body, _h = _req('A', 'POST', '/api/config', {'llm': {'model': 'm-601'}}, cookie=cookie, raw_headers={'Sec-Fetch-Site': 'same-origin'})
    assert code == 200, (code, body)
    # reads are not state changes: an odd Origin does not block them
    code, body, _h = _req('A', 'GET', '/api/config', cookie=cookie, raw_headers={'Origin': 'http://evil.invalid'})
    assert code == 200, (code, body)

def test_602_legacy_retirement_after_first_account_is_untouched():
    # Runs LAST against server A: creating its first account must
    # retire the legacy identity exactly as #310 left it -- the
    # item-6 checks apply only while the legacy cookie is
    # accepted at all.
    cookie = _legacy_cookie_a()
    code, body, _h = _req('A', 'POST', '/auth/setup', {'token': TOKEN_A, 'username': 'root', 'password': 'root password 1'})
    assert code == 200, (code, body)
    code, body, _h = _req('A', 'POST', '/api/config', {'llm': {'model': 'x'}}, cookie=cookie)
    assert code == 401, (code, body)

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
    print('PASS test_backend_account_security (%d tests, %d skipped)' % (len(_fns), _skipped))
