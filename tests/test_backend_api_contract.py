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

"""Backend web UI upgrade, Phase 0: freeze the Docker backend's
HTTP contract exactly as it stands BEFORE the auth/UI work, so any
later regression is a test failure, not a field report. The server
runs in-process on an ephemeral port against a temp AIR_DATA_DIR
(no pcbnew, no TraceMaker, no workers -- submitted jobs stay
queued, which is itself part of the frozen surface).

Frozen here: /health open (host-guarded only), 401 unauthenticated
on every /api/* route, Bearer + legacy air_token cookie auth,
/api/config api_key masking (api_key_set, auth_token never
returned, empty api_key keeps, clear_api_key clears), submit ->
{job_id, duplicate}, result 404 before done, disallowed Host ->
403, tracemaker select of an uninstalled version -> 400, self-test
rows for the shipped fixture boards.

Amended for #310 (owner's fourth-review programme): the shared
bearer token is scoped to /api/runs* only, so the
config and TraceMaker scenarios below run on a seeded admin
session instead of the token. The routes' own contract -- shapes,
masking, status codes -- is unchanged; only the token's power
changed, and the bearer 403s are asserted where the vehicle moved.
Run: python3 tests/test_backend_api_contract.py"""
import base64, http.client, importlib.machinery, importlib.util, json, os
import tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'contract-token-0123456789abcdef0123456789abcdef01'
API_KEY = 'contract-secret-key'
_state = {}

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-contract-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_contract', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_contract', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    os.makedirs(os.path.join(data, 'config'), exist_ok=True)
    cfg = srv.default_config()
    cfg['auth_token'] = TOKEN
    cfg['llm']['api_key'] = API_KEY
    srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state['srv'] = srv; _state['port'] = httpd.server_address[1]
    return srv

def _admin():
    # (#310): the admin session vehicle for the config/TraceMaker
    # scenarios, seeded in-process (this harness loads the server
    # in-process, so the store is the handlers' own store).
    if 'admin' not in _state:
        srv = _srv()
        store = srv.auth_store()
        rec, err = store.create_user('contract-admin', 'contract admin password 1', 'admin')
        assert err is None, err
        sid, csrf = store.create_session('contract-admin', 'admin')
        _state['admin'] = ('air_session=' + sid, csrf)
    return _state['admin']

def _req(method, path, body=None, token=None, cookie=None, host=None, raw_headers=None, csrf=None):
    _srv()
    conn = http.client.HTTPConnection('127.0.0.1', _state['port'], timeout=60)
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body); headers['Content-Type'] = 'application/json'
    if token: headers['Authorization'] = 'Bearer ' + token
    if cookie: headers['Cookie'] = cookie
    if csrf: headers['X-AIR-CSRF'] = csrf
    if host: headers['Host'] = host
    if raw_headers: headers.update(raw_headers)
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse(); data = resp.read(); hdrs = dict(resp.getheaders())
    conn.close()
    try: parsed = json.loads(data)
    except Exception: parsed = None
    return resp.status, parsed, data, hdrs

def test_health_open_and_shaped():
    code, body, _raw, _h = _req('GET', '/health')
    assert code == 200, code
    assert body['ok'] is True and body['backend_version'] == _srv().BACKEND_VERSION
    assert body['schema_version'] == _srv().SCHEMA_VERSION
    for k in ('kicad_cli', 'tracemaker_versions', 'tracemaker_selected', 'queue_depth', 'jobs_running'):
        assert k in body, k

def test_disallowed_host_403():
    code, body, _r, _h = _req('GET', '/health', host='evil.example')
    assert code == 403 and body['error'] == 'host not allowed', (code, body)
    code, body, _r, _h = _req('GET', '/api/config', token=TOKEN, host='evil.example')
    assert code == 403, (code, body)
    code, body, _r, _h = _req('POST', '/login', {'token': TOKEN}, host='evil.example')
    assert code == 403, (code, body)

def test_unauthenticated_401_everywhere():
    for method, path in (('GET', '/api/config'), ('GET', '/api/tracemaker'),
                         ('GET', '/api/runs'), ('GET', '/api/selftest'),
                         ('GET', '/api/runs/whatever'), ('POST', '/api/config'),
                         ('POST', '/api/runs'), ('POST', '/api/tracemaker/select'),
                         ('POST', '/api/selftest/run'), ('POST', '/api/selftest/record')):
        code, body, _r, _h = _req(method, path, {} if method == 'POST' else None)
        assert code == 401, (method, path, code, body)
    code, body, _r, _h = _req('GET', '/api/config', token='wrong-token')
    assert code == 401, (code, body)

def test_bearer_config_masking():
    # (#310): the bearer token is scoped to the plugin API and
    # gets 403 on /api/config; the masking contract below is
    # unchanged and is read back on an admin session.
    code, body, _r, _h = _req('GET', '/api/config', token=TOKEN)
    assert code == 403, (code, body)
    cookie, _csrf = _admin()
    code, body, _r, _h = _req('GET', '/api/config', cookie=cookie)
    assert code == 200, (code, body)
    assert 'auth_token' not in body, 'auth_token leaked in /api/config'
    assert body['llm']['api_key'] == '' and body['llm']['api_key_set'] is True
    assert API_KEY not in json.dumps(body), 'api_key value leaked in /api/config'
    for k in ('routing', 'allowed_hosts', 'retention', 'tracemaker'):
        assert k in body, k

def test_legacy_login_and_cookie():
    # (#310) owner ruling: once any user account exists (this
    # file's session tests create the admin), legacy token
    # sign-in is retired. Pinning legacy_token_login on is
    # ignored: /login refuses 403 ahead of any credential check
    # and the air_token cookie no longer authenticates. The
    # pre-account legacy flow (login 200, cookie administers,
    # Set-Cookie shape) is covered by
    # tests/test_backend_legacy_retire.py.
    srv = _srv()
    cfg = srv.load_config(); cfg.setdefault('auth', {})['legacy_token_login'] = True; srv.save_config(cfg)
    code, body, _r, hdrs = _req('POST', '/login', {'token': 'nope'})
    assert code == 403, (code, body)
    code, body, _r, hdrs = _req('POST', '/login', {'token': TOKEN})
    assert code == 403, (code, body)
    assert 'air_token=' not in hdrs.get('Set-Cookie', ''), hdrs
    code, body, _r, _h = _req('GET', '/api/config', cookie='air_token=' + TOKEN)
    assert code == 401, (code, body)
    code, body, _r, _h = _req('GET', '/api/config', cookie='air_token=wrong')
    assert code == 401, (code, body)

def test_config_post_roundtrip_and_key_semantics():
    cookie, csrf = _admin()  # (#310): config writes are session work now
    code, body, _r, _h = _req('POST', '/api/config', {'llm': {'model': 'm2'}, 'routing': {'max_passes': 3}}, cookie=cookie, csrf=csrf)
    assert code == 200 and body == {'ok': True}, (code, body)
    code, body, _r, _h = _req('GET', '/api/config', cookie=cookie)
    assert body['llm']['model'] == 'm2' and body['routing']['max_passes'] == 3
    assert body['llm']['api_key_set'] is True  # untouched by an llm post without api_key
    code, _b, _r, _h = _req('POST', '/api/config', {'llm': {'api_key': ''}}, cookie=cookie, csrf=csrf)
    assert code == 200
    code, body, _r, _h = _req('GET', '/api/config', cookie=cookie)
    assert body['llm']['api_key_set'] is True, 'empty api_key must keep the saved key'
    code, _b, _r, _h = _req('POST', '/api/config', {'llm': {'clear_api_key': True}}, cookie=cookie, csrf=csrf)
    assert code == 200
    code, body, _r, _h = _req('GET', '/api/config', cookie=cookie)
    assert body['llm']['api_key_set'] is False, 'clear_api_key must clear the saved key'
    code, _b, _r, _h = _req('POST', '/api/config', {'llm': {'api_key': API_KEY}}, cookie=cookie, csrf=csrf)
    assert code == 200
    code, body, _r, _h = _req('GET', '/api/config', cookie=cookie)
    assert body['llm']['api_key_set'] is True
    _req('POST', '/api/config', {'llm': {'model': 'local-model'}, 'routing': {'max_passes': 4}}, cookie=cookie, csrf=csrf)

def _submit(board_bytes, name):
    return _req('POST', '/api/runs', {'board_b64': base64.b64encode(board_bytes).decode(),
                                      'board_name': name, 'overrides': {}}, token=TOKEN)

def test_runs_submit_duplicate_and_result_404():
    code, body, _r, _h = _submit(b'contract-board-one', 'one.kicad_pcb')
    assert code == 200 and body['duplicate'] is False and body['job_id'], (code, body)
    jid = body['job_id']
    code, body, _r, _h = _submit(b'contract-board-one', 'one.kicad_pcb')
    assert code == 200 and body['duplicate'] is True and body['job_id'] == jid, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/' + jid, token=TOKEN)
    assert code == 200 and body['status'] == 'queued' and body['board_name'] == 'one.kicad_pcb', (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/' + jid + '/result', token=TOKEN)
    assert code == 404, (code, body)  # no result before done
    code, body, _r, _h = _req('GET', '/api/runs/' + jid + '/result.pro', token=TOKEN)
    assert code == 404, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/no-such-id', token=TOKEN)
    assert code == 404, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs', token=TOKEN)
    assert code == 200 and any(r['id'] == jid for r in body), (code, body)
    row = [r for r in body if r['id'] == jid][0]
    for k in ('kind', 'status', 'board_name', 'created', 'gate'):
        assert k in row, k

def test_runs_submit_requires_board():
    code, body, _r, _h = _req('POST', '/api/runs', {'board_name': 'x.kicad_pcb'}, token=TOKEN)
    assert code == 400, (code, body)

def test_cancel_queued_job():
    code, body, _r, _h = _submit(b'contract-board-two', 'two.kicad_pcb')
    jid = body['job_id']
    code, body, _r, _h = _req('POST', '/api/runs/' + jid + '/cancel', {}, token=TOKEN)
    assert code == 200 and body == {'ok': True}, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/' + jid, token=TOKEN)
    assert body['status'] == 'cancelled', body
    code, body, _r, _h = _req('POST', '/api/runs/no-such-id/cancel', {}, token=TOKEN)
    assert code == 404, (code, body)

def test_tracemaker_get_and_select_uninstalled():
    cookie, csrf = _admin()  # (#310): TraceMaker admin is session work now
    code, body, _r, _h = _req('GET', '/api/tracemaker', cookie=cookie)
    assert code == 200, (code, body)
    assert isinstance(body['installed'], list) and 'pinned_sha256' in body and 'url' in body
    code, body, _r, _h = _req('POST', '/api/tracemaker/select', {'version': '9.9.9'}, cookie=cookie, csrf=csrf)
    assert code == 400, (code, body)
    # (#310): the same select with the shared token is a 403.
    code, body, _r, _h = _req('POST', '/api/tracemaker/select', {'version': '9.9.9'}, token=TOKEN)
    assert code == 403, (code, body)

def test_selftest_rows_for_fixture_boards():
    # (#310, owner's review): the self-test surface is outside
    # the token scope -- the bearer gets 403 on the same route,
    # and the rows are read on an admin session instead.
    code, body, _r, _h = _req('GET', '/api/selftest', token=TOKEN)
    assert code == 403, (code, body)
    cookie, _csrf = _admin()
    code, body, _r, _h = _req('GET', '/api/selftest', cookie=cookie)
    assert code == 200 and isinstance(body, list), (code, body)
    names = {r['board'] for r in body}
    assert 'hbridge-driver.kicad_pcb' in names and 'mapone.kicad_pcb' in names, names
    for r in body:
        assert r['baseline'] is None and r['last'] is None and r['verdict'] == 'NO BASELINE', r

def test_root_page_served():
    code, _b, raw, hdrs = _req('GET', '/')
    assert code == 200 and b'AI Router' in raw, (code, raw[:100])
    code, _b, _r, _h = _req('GET', '/', host='evil.example')
    assert code == 403, code


# ------------------------------------------------- Phase 3 additive endpoints
# The Phase 0 contract above is frozen; the two Phase 3 endpoints
# are purely additive and are frozen here the same way.

def test_job_log_endpoint_shape():
    srv = _srv()
    code, body, _r, _h = _submit(b'contract-log-board', 'cl.kicad_pcb')
    jid = body['job_id']
    with open(os.path.join(srv.job_dir(jid), 'job.log'), 'w', newline='\n') as f: f.write('alpha\nbeta\ngamma\n')
    code, body, _r, _h = _req('GET', '/api/runs/%s/log?offset=0&limit=6' % jid, token=TOKEN)
    assert code == 200 and body == {'data': 'alpha\n', 'next_offset': 6, 'size': 17, 'eof': False}, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/%s/log?offset=6' % jid, token=TOKEN)
    assert code == 200 and body['data'] == 'beta\ngamma\n' and body['eof'] is True, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/no-such-id/log', token=TOKEN)
    assert code == 404, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/%s/log' % jid)
    assert code == 401, (code, body)

def test_job_preview_endpoint_shape():
    srv = _srv()
    orig = srv._render_board_svg
    calls = []
    def fake(board_path, out_path):
        calls.append(board_path)
        with open(out_path, 'wb') as f: f.write(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    srv._render_board_svg = fake
    try:
        code, body, _r, _h = _submit(b'contract-preview-board', 'cp.kicad_pcb')
        jid = body['job_id']
        code, _b, raw, hdrs = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 200 and raw.startswith(b'<svg'), (code, raw[:40])
        assert hdrs.get('Content-Type') == 'image/svg+xml', hdrs
        assert hdrs.get('Content-Security-Policy') == "default-src 'none'; style-src 'unsafe-inline'", hdrs
        code, _b, raw, _h = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 200 and len(calls) == 1, 'second fetch must hit the cache'
        code, body, _r, _h = _req('GET', '/api/runs/no-such-id/preview.svg', token=TOKEN)
        assert code == 404, (code, body)
        code, body, _r, _h = _req('GET', '/api/runs/%s/preview.svg' % jid)
        assert code == 401, (code, body)
    finally:
        srv._render_board_svg = orig

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_api_contract (%d tests)' % len(_fns))
