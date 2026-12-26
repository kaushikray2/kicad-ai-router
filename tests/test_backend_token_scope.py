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

"""refs #310: the shared bearer token is the plugin credential, not
an admin. It used to carry role admin in _identity, so every plugin
install could administer the server (users, sessions, token rotate,
audit, config, TraceMaker select/update). The token is now scoped
in _guard to the routes the plugin actually calls -- /api/runs*
(/health is public) -- and gets 403 on every other route;
administration requires a user session with the role the route
matrix demands. The bearer identity's role is 'operator', the
most the plugin needs (submit and cancel), so the role matrix
caps it inside its allowlist too. The first #310 cut also scoped
in /api/selftest*; the owner's review removed it -- the plugin
calls no self-test route, and POST /api/selftest/record writes
the baselines, which is an admin session's work.

Fail-before: on pristine main every assertion in
test_03_bearer_403_on_each_admin_route fails (the token reaches
those routes today: 200 / 400 / 500, never 403).
Run: python3 tests/test_backend_token_scope.py"""
import http.client, importlib.machinery, importlib.util, json, os
import sys, tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'scope-token-0123456789abcdef0123456789abcdef01234'
ADMIN_PW = 'scope admin password 1'
_state = {}

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-tokenscope-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_tokenscope', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_tokenscope', ld)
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
    # A fresh login per call: several tests revoke sessions on
    # purpose (and on pristine main the bearer can too).
    code, body, hdrs = _req('POST', '/auth/login', {'username': 'root', 'password': ADMIN_PW})
    assert code == 200, (code, body)
    sid = hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1]
    return 'air_session=' + sid, body['csrf']

def test_01_setup_and_admin_session_controls():
    code, body, hdrs = _req('POST', '/auth/setup', {'token': TOKEN, 'username': 'root', 'password': ADMIN_PW})
    assert code == 200 and body['role'] == 'admin', (code, body)
    cookie, csrf = _admin_session()
    for method, path in (('GET', '/api/users'), ('GET', '/api/config'), ('GET', '/api/tracemaker'),
                         ('GET', '/api/system'), ('GET', '/api/audit'), ('GET', '/api/token')):
        code, body, _h = _req(method, path, cookie=cookie)
        assert code == 200, (method, path, code, body)  # control: an admin session administers

def test_02_plugin_flows_with_bearer_pass():
    # The plugin itself (ai_router/backend_client.py, loaded the way
    # test_backend_client_compat loads it) against this server: the
    # calls it makes must keep working with the token.
    sys.path.insert(0, os.path.join(ROOT, 'ai_router'))
    ld = importlib.machinery.SourceFileLoader('air_backend_client_scope', os.path.join(ROOT, 'ai_router', 'backend_client.py'))
    sp = importlib.util.spec_from_loader('air_backend_client_scope', ld)
    client = importlib.util.module_from_spec(sp); ld.exec_module(client)
    url = 'http://127.0.0.1:%d' % _state['port']
    h = client.health(url)
    assert h['ok'] is True, h
    work = tempfile.mkdtemp(prefix='air-scope-work-')
    board = os.path.join(work, 'scope.kicad_pcb')
    with open(board, 'wb') as f: f.write(b'scope-board-bytes')
    jid = client.submit(url, TOKEN, board, {})
    assert jid, jid
    job = client.get_job(url, TOKEN, jid)
    assert job['status'] == 'queued' and job['board_name'] == 'scope.kicad_pcb', job
    client.cancel(url, TOKEN, jid)  # must not raise
    job = client.get_job(url, TOKEN, jid)
    assert job['status'] == 'cancelled', job
    dest = os.path.join(work, 'out.kicad_pro')
    assert client.download_sidecar(url, TOKEN, jid, 'result.pro', dest) is False  # no sidecar yet: False, no raise
    # the plugin calls no self-test route: the whole self-test
    # surface sits outside the token scope (403 matrix, test_03)
    code, body, _h = _req('GET', '/api/runs', token=TOKEN)
    assert code == 200 and any(r['id'] == jid for r in body), (code, body)

# Every route class the owner named for #310, plus the rest of the
# non-plugin /api and /auth surface. The rotate attempt is LAST:
# on pristine main it succeeds and kills TOKEN for anything after.
ADMIN_ROUTES = [
    ('GET', '/api/users', None),
    ('POST', '/api/users', {'username': 'scopevictim', 'password': 'victim password 1', 'role': 'viewer'}),
    ('PATCH', '/api/users/scopevictim', {'disabled': True}),
    ('POST', '/api/users/scopevictim/reset-password', {'password': 'victim password 2'}),
    ('DELETE', '/api/users/scopevictim', None),
    ('GET', '/api/sessions', None),
    ('DELETE', '/api/sessions/user/scopevictim', None),
    ('DELETE', '/api/sessions/all', None),
    ('GET', '/api/token', None),
    ('GET', '/api/audit', None),
    ('GET', '/api/tracemaker', None),
    ('POST', '/api/tracemaker/select', {'version': '9.9.9'}),
    ('POST', '/api/tracemaker/update', {}),
    ('GET', '/api/config', None),
    ('POST', '/api/config', {'routing': {'max_passes': 2}}),
    ('POST', '/api/config', {'auth': {'cookie_secure': True}}),
    ('GET', '/api/system', None),
    ('GET', '/auth/me', None),
    ('POST', '/auth/password', {'current': 'x', 'new': 'y'}),
    ('GET', '/api/selftest', None),
    ('POST', '/api/selftest/run', {}),
    ('POST', '/api/selftest/record', {}),
    ('POST', '/api/token/rotate', {}),
]

def test_03_bearer_403_on_each_admin_route():
    for method, path, body in ADMIN_ROUTES:
        code, resp, _h = _req(method, path, body, token=TOKEN)
        assert code == 403, (method, path, code, resp)
        assert 'forbidden' in (resp or {}).get('error', ''), (method, path, resp)

def test_03b_bearer_record_leaves_baselines_untouched():
    # POST /api/selftest/record writes selftest/baselines.json.
    # Refused for the token, the file must stay byte-identical
    # (or still absent): a baseline the token recorded would be
    # an admin action taken with the plugin credential.
    _srv()
    p = os.path.join(_state['data'], 'selftest', 'baselines.json')
    before = open(p, 'rb').read() if os.path.exists(p) else None
    code, body, _h = _req('POST', '/api/selftest/record', {}, token=TOKEN)
    assert code == 403, (code, body)
    after = open(p, 'rb').read() if os.path.exists(p) else None
    assert after == before, (before, after)

def test_04_admin_session_still_administers():
    cookie, csrf = _admin_session()
    code, body, _h = _req('POST', '/api/users', {'username': 'scopeop', 'password': 'scopeop password 1', 'role': 'operator'}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('POST', '/api/token/rotate', {}, cookie=cookie, csrf=csrf)
    assert code == 200 and body['auth_token'] and body['auth_token'] != TOKEN, (code, body)
    code, body, _h = _req('GET', '/api/runs', token=TOKEN)
    assert code == 401, (code, body)  # the rotated-away token is dead everywhere

def test_05_unauthenticated_and_wrong_token_401():
    code, body, _h = _req('GET', '/api/users')
    assert code == 401, (code, body)
    code, body, _h = _req('GET', '/api/users', token='wrong-token')
    assert code == 401, (code, body)
    code, body, _h = _req('GET', '/api/runs', token='wrong-token')
    assert code == 401, (code, body)

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_token_scope (%d tests)' % len(_fns))
