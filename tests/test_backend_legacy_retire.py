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

"""refs #310: legacy token sign-in is retired once user accounts
exist (owner's ruling on PR #330). The air_token cookie and
POST /login work only while no user accounts exist; once any
account exists, an explicit auth.legacy_token_login: true is
ignored -- /login refuses with 403 and the cookie no longer
authenticates. Before accounts exist nothing changes: the
legacy flow works, and the token can create the first admin
through /auth/setup. The Security settings surface the
retirement on /auth/me (legacy_token_login_retired + reason).

Fail-before: on the pre-ruling server test_03 fails --
/login with the token returns 200 and the cookie administers
once legacy_token_login is forced on over existing accounts.
Run: python3 tests/test_backend_legacy_retire.py"""
import http.client, importlib.machinery, importlib.util, json, os
import tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'retire-token-0123456789abcdef0123456789abcdef0123'
ADMIN_PW = 'retire admin password 1'
_state = {}

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-legacyretire-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_legacyretire', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_legacyretire', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for _d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, _d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state.update(srv=srv, port=httpd.server_address[1], data=data)
    return srv

def _req(method, path, body=None, cookie=None, csrf=None, token=None):
    _srv()
    conn = http.client.HTTPConnection('127.0.0.1', _state['port'], timeout=60)
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body); headers['Content-Type'] = 'application/json'
    if cookie: headers['Cookie'] = cookie
    if csrf: headers['X-AIR-CSRF'] = csrf
    if token: headers['Authorization'] = 'Bearer ' + token
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse(); data = resp.read(); hdrs = dict(resp.getheaders())
    conn.close()
    try: parsed = json.loads(data)
    except Exception: parsed = None
    return resp.status, parsed, hdrs

def _admin_session():
    code, body, hdrs = _req('POST', '/auth/login', {'username': 'root', 'password': ADMIN_PW})
    assert code == 200, (code, body)
    sid = hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1]
    return 'air_session=' + sid, body['csrf']

def test_01_legacy_flow_works_before_any_account():
    code, body, _h = _req('GET', '/auth/setup-status')
    assert code == 200 and body == {'needs_setup': True}, (code, body)
    code, body, hdrs = _req('POST', '/login', {'token': TOKEN})
    assert code == 200 and body == {'ok': True}, (code, body)
    assert hdrs.get('Set-Cookie', '').startswith('air_token=' + TOKEN), hdrs
    code, body, _h = _req('GET', '/api/config', cookie='air_token=' + TOKEN)
    assert code == 200, (code, body)

def test_02_token_creates_the_first_admin():
    code, body, hdrs = _req('POST', '/auth/setup', {'token': TOKEN, 'username': 'root', 'password': ADMIN_PW})
    assert code == 200 and body['role'] == 'admin', (code, body)
    code, body, _h = _req('GET', '/auth/setup-status')
    assert code == 200 and body == {'needs_setup': False}, (code, body)

def test_03_forced_on_is_ignored_once_accounts_exist():
    cookie, csrf = _admin_session()
    code, body, _h = _req('POST', '/api/config', {'auth': {'legacy_token_login': True}}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('POST', '/login', {'token': TOKEN})
    assert code == 403, (code, body)  # retired, even forced on
    code, body, _h = _req('GET', '/api/config', cookie='air_token=' + TOKEN)
    assert code == 401, (code, body)  # the cookie no longer authenticates
    code, body, _h = _req('GET', '/auth/me', cookie=cookie)
    assert code == 200 and body['legacy_token_login'] is False, (code, body)
    assert body['legacy_token_login_retired'] is True, body
    assert 'account' in body['legacy_token_login_reason'], body

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_legacy_retire (%d tests)' % len(_fns))
