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

"""Backend web UI upgrade, Phase 0: regression tests for the five
small server bugs fixed alongside the contract freeze.
  S1 cancel on a finished job overwrote its status with 'cancelled'
     -> now 409 unless the job is queued or running.
  S2 GET /api/runs/<id> read the whole job.log for log_tail
     -> now seeks to the tail; content is still the last 2000 chars.
  S3 POST /api/config stored values unvalidated -> now 400 {error,
     field} for the plan-named keys, and a rejected post persists
     nothing.
  S4 /login compared tokens as str -> a non-ASCII token raised
     TypeError (500); now a bytes compare and a clean 401.
  S5 _host_ok/_authed re-read config.json per request -> mtime/size
     cache; external writes are still picked up, and callers cannot
     corrupt the cache by mutating a returned config.
Run: python3 tests/test_backend_server_fixes.py"""
import http.client, importlib.machinery, importlib.util, json, os
import tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'fixes-token-0123456789abcdef0123456789abcdef012345'
_state = {}

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-fixes-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_fixes', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_fixes', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    os.makedirs(os.path.join(data, 'config'), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state.update(srv=srv, port=httpd.server_address[1], data=data)
    return srv

def _admin():
    # (#310): the shared token is scoped to the plugin API and no
    # longer administers, so the config scenarios run as the first
    # admin's session (created once via /auth/setup), the same
    # vehicle the web UI uses. token=None still means "no auth".
    if 'admin' not in _state:
        _srv()
        conn = http.client.HTTPConnection('127.0.0.1', _state['port'], timeout=60)
        conn.request('POST', '/auth/setup', body=json.dumps({'token': TOKEN, 'username': 'fixadmin', 'password': 'fixadmin password 1'}), headers={'Content-Type': 'application/json'})
        resp = conn.getresponse(); body = json.loads(resp.read()); sc = resp.getheader('Set-Cookie', ''); conn.close()
        assert resp.status == 200, (resp.status, body)
        _state['admin'] = (sc.split(';')[0], body['csrf'])
    return _state['admin']

def _req(method, path, body=None, token='session', raw_headers=None):
    _srv()
    conn = http.client.HTTPConnection('127.0.0.1', _state['port'], timeout=60)
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body); headers['Content-Type'] = 'application/json'
    if token == 'session':
        cookie, csrf = _admin(); headers['Cookie'] = cookie
        if method != 'GET': headers['X-AIR-CSRF'] = csrf
    elif token: headers['Authorization'] = 'Bearer ' + token
    if raw_headers: headers.update(raw_headers)
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse(); data = resp.read(); conn.close()
    try: parsed = json.loads(data)
    except Exception: parsed = None
    return resp.status, parsed

def _mkjob(status):
    srv = _srv()
    jid, _dup = srv.submit_job(('board-%s' % status).encode(), None, 'f.kicad_pcb', {})
    srv._jobs[jid]['status'] = status
    return jid

def test_s1_cancel_finished_job_409():
    for status in ('done', 'error', 'interrupted'):
        jid = _mkjob(status)
        code, body = _req('POST', '/api/runs/%s/cancel' % jid, {})
        assert code == 409, (status, code, body)
        code, body = _req('GET', '/api/runs/' + jid)
        assert body['status'] == status, (status, body)  # unchanged

def test_s1_cancel_queued_and_running_ok():
    for status in ('queued', 'running'):
        jid = _mkjob(status)
        code, body = _req('POST', '/api/runs/%s/cancel' % jid, {})
        assert code == 200 and body == {'ok': True}, (status, code, body)
        code, body = _req('GET', '/api/runs/' + jid)
        assert body['status'] == 'cancelled', body

def test_s2_log_tail_is_tail_not_whole_file():
    srv = _srv()
    jid = _mkjob('done')
    text = ''.join('line %05d xxxxxxxxxxxxxxxxxxxx\n' % i for i in range(5000))
    with open(os.path.join(srv.job_dir(jid), 'job.log'), 'w', newline='\n') as f: f.write(text)
    code, body = _req('GET', '/api/runs/' + jid)
    assert code == 200, (code, body)
    assert body['log_tail'] == text[-2000:], (len(body['log_tail']), body['log_tail'][:40])

def test_s3_config_validation_rejects_bad_values():
    bad = [
        ({'routing': {'max_passes': 'abc'}}, 'routing.max_passes'),
        ({'routing': {'max_passes': 99}}, 'routing.max_passes'),
        ({'routing': {'max_passes': 0}}, 'routing.max_passes'),
        ({'routing': {'max_passes': True}}, 'routing.max_passes'),
        ({'routing': {'work': 0}}, 'routing.work'),
        ({'routing': {'work': 'lots'}}, 'routing.work'),
        ({'routing': {'time_limit_s': -1}}, 'routing.time_limit_s'),
        ({'routing': {'mode': 'bogus'}}, 'routing.mode'),
        ({'routing': {'strip_existing': 'yes'}}, 'routing.strip_existing'),
        ({'routing': {'deterministic': 1}}, 'routing.deterministic'),
        ({'routing': {'layer_cost': 'In1.Cu=0'}}, 'routing.layer_cost'),
        ({'routing': {'layer_cost': 'not-a-spec'}}, 'routing.layer_cost'),
        ({'routing': {'layer_cost': 5}}, 'routing.layer_cost'),
        ({'allowed_hosts': 'not-a-list'}, 'allowed_hosts'),
        ({'allowed_hosts': ['bad host!']}, 'allowed_hosts'),
        ({'allowed_hosts': [42]}, 'allowed_hosts'),
        ({'retention': {'keep_runs': 0}}, 'retention.keep_runs'),
        ({'retention': {'keep_runs': 'many'}}, 'retention.keep_runs'),
        ({'llm': {'endpoint': 42}}, 'llm.endpoint'),
        ({'llm': {'clear_api_key': 'yes'}}, 'llm.clear_api_key'),
    ]
    for upd, field in bad:
        code, body = _req('POST', '/api/config', upd)
        assert code == 400, (upd, code, body)
        assert body['field'] == field and 'error' in body, (upd, body)

def test_s3_rejected_post_persists_nothing_and_valid_posts_pass():
    code, body = _req('GET', '/api/config')
    before = body['routing']['max_passes']
    code, _b = _req('POST', '/api/config', {'routing': {'max_passes': 'abc'}})
    assert code == 400
    code, body = _req('GET', '/api/config')
    assert body['routing']['max_passes'] == before, body['routing']
    good = [
        {'routing': {'max_passes': 8, 'work': 1, 'time_limit_s': 0, 'mode': 'llm', 'allow_llm_jobs': True,
                     'strip_existing': False, 'deterministic': True, 'route_open_only': False,
                     'layer_cost': 'In1.Cu=10,In2.Cu=1.25', 'no_tracks_on': 'In1.Cu'}},
        {'routing': {'layer_cost': ''}},
        {'allowed_hosts': ['host-1.example', '10.0.0.7', '::1']},
        {'retention': {'keep_runs': 1}},
        {'llm': {'endpoint': 'http://127.0.0.1:9/v1', 'model': 'm', 'clear_api_key': False}},
    ]
    for upd in good:
        code, body = _req('POST', '/api/config', upd)
        assert code == 200, (upd, code, body)
    _req('POST', '/api/config', {'routing': {'mode': 'auto'}, 'allowed_hosts': [], 'retention': {'keep_runs': 200}})

def test_s4_non_ascii_token_is_401_not_500():
    code, body = _req('POST', '/login', {'token': 'tökén-wrong'}, token=None)
    assert code == 401, (code, body)
    code, body = _req('GET', '/api/config', token=None, raw_headers={'Authorization': 'Bearer tökén'})
    assert code == 401, (code, body)
    code, body = _req('POST', '/login', {'token': 12345}, token=None)
    assert code == 401, (code, body)  # non-string token: 401, not 500

def test_s5_config_cache_and_external_write_pickup():
    srv = _srv()
    cfg = srv.load_config()
    assert cfg['auth_token'] == TOKEN
    cfg['routing']['max_passes'] = 7
    srv.save_config(cfg)
    assert srv.load_config()['routing']['max_passes'] == 7
    # mutating a returned config must not corrupt the cached one
    got = srv.load_config(); got['routing']['max_passes'] = 99
    assert srv.load_config()['routing']['max_passes'] == 7
    # an external write (different size) is picked up on the next call
    p = os.path.join(_state['data'], 'config', 'config.json')
    ext = json.load(open(p)); ext['llm']['model'] = 'external-model-xx'
    with open(p, 'w') as f: json.dump(ext, f)
    assert srv.load_config()['llm']['model'] == 'external-model-xx'

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_server_fixes (%d tests)' % len(_fns))
