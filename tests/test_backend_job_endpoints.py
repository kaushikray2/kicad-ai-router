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

"""Backend web UI upgrade, Phase 3: the two additive job endpoints
-- GET /api/runs/<id>/log (chunked, seek-based streaming) and
GET /api/runs/<id>/preview.svg (kicad-cli render, cached in the job
dir) -- plus the masked-token view and the overrides-object check.
Runs against a live in-process server on a temp AIR_DATA_DIR, the
same harness as the Phase 0 contract tests. The preview renderer
is stubbed for the cache/header tests (invocations counted); one
test uses the real kicad-cli against a self-test fixture board
when kicad-cli is on PATH.
Run: python3 tests/test_backend_job_endpoints.py"""
import base64, http.client, importlib.machinery, importlib.util, json, os
import shutil, tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'jobep-token-0123456789abcdef0123456789abcdef0123'
_state = {}
FAKE_SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>'

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-jobep-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_jobep', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_jobep', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    os.makedirs(os.path.join(data, 'config'), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state.update(srv=srv, port=httpd.server_address[1], data=data, renders=[])
    return srv

def _req(method, path, body=None, token=None, cookie=None, csrf=None):
    _srv()
    conn = http.client.HTTPConnection('127.0.0.1', _state['port'], timeout=60)
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body); headers['Content-Type'] = 'application/json'
    if token: headers['Authorization'] = 'Bearer ' + token
    if cookie: headers['Cookie'] = cookie
    if csrf: headers['X-AIR-CSRF'] = csrf
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse(); data = resp.read(); hdrs = dict(resp.getheaders())
    conn.close()
    try: parsed = json.loads(data)
    except Exception: parsed = None
    return resp.status, parsed, data, hdrs

def _submit(board_bytes, name):
    code, body, _r, _h = _req('POST', '/api/runs', {'board_b64': base64.b64encode(board_bytes).decode(),
                                                    'board_name': name, 'overrides': {}}, token=TOKEN)
    assert code == 200 and body['job_id'], (code, body)
    return body['job_id']

def _log_text(nbytes):
    # deterministic ASCII content of exactly nbytes (last line clipped)
    out = []
    total = 0
    i = 0
    while total < nbytes:
        line = 'log line %06d %s\n' % (i, 'x' * 40)
        out.append(line); total += len(line); i += 1
    return ''.join(out)[:nbytes]

# ------------------------------------------------------------- log endpoint
def test_log_multichunk_reconstruction():
    srv = _srv()
    jid = _submit(b'log-board', 'log.kicad_pcb')
    text = _log_text(200000)
    with open(os.path.join(srv.job_dir(jid), 'job.log'), 'w', newline='\n') as f: f.write(text)
    got = []
    off = 0
    for _guard in range(20):
        code, body, _r, _h = _req('GET', '/api/runs/%s/log?offset=%d&limit=65536' % (jid, off), token=TOKEN)
        assert code == 200, (code, body)
        assert body['size'] == len(text), body
        got.append(body['data'])
        off = body['next_offset']
        if body['eof']: break
    else:
        raise AssertionError('log stream never reached eof')
    assert ''.join(got) == text, 'chunked reads must reconstruct the log exactly'
    assert off == len(text)

def test_log_offset_past_eof_and_negative():
    srv = _srv()
    jid = _submit(b'log-board-2', 'log2.kicad_pcb')
    text = _log_text(5000)
    with open(os.path.join(srv.job_dir(jid), 'job.log'), 'w', newline='\n') as f: f.write(text)
    code, body, _r, _h = _req('GET', '/api/runs/%s/log?offset=999999' % jid, token=TOKEN)
    assert code == 200 and body['data'] == '' and body['eof'] is True and body['next_offset'] == len(text), (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/%s/log?offset=-50&limit=100' % jid, token=TOKEN)
    assert code == 200 and body['data'] == text[:100] and body['next_offset'] == 100, (code, body)

def test_log_limit_clamped():
    srv = _srv()
    jid = _submit(b'log-board-3', 'log3.kicad_pcb')
    text = _log_text(300000)
    with open(os.path.join(srv.job_dir(jid), 'job.log'), 'w', newline='\n') as f: f.write(text)
    code, body, _r, _h = _req('GET', '/api/runs/%s/log?offset=0&limit=999999999' % jid, token=TOKEN)
    assert code == 200 and len(body['data']) == 262144 and body['next_offset'] == 262144 and body['eof'] is False, (code, body and len(body['data']))
    code, body, _r, _h = _req('GET', '/api/runs/%s/log?offset=0&limit=0' % jid, token=TOKEN)
    assert code == 200 and len(body['data']) == 1, (code, body)  # limit clamps to >= 1

def test_log_missing_file_and_unknown_job():
    jid = _submit(b'log-board-4', 'log4.kicad_pcb')  # queued, worker never ran: no job.log
    code, body, _r, _h = _req('GET', '/api/runs/%s/log' % jid, token=TOKEN)
    assert code == 200 and body == {'data': '', 'next_offset': 0, 'size': 0, 'eof': True}, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/no-such-id/log', token=TOKEN)
    assert code == 404, (code, body)
    code, body, _r, _h = _req('GET', '/api/runs/%s/log' % jid)
    assert code == 401, (code, body)

# ------------------------------------------------------------- preview endpoint
def _stub_renderer(srv, fail=False):
    orig = srv._render_board_svg
    def fake(board_path, out_path):
        _state['renders'].append(board_path)
        if fail: raise RuntimeError('stub render boom')
        with open(out_path, 'wb') as f: f.write(FAKE_SVG)
    srv._render_board_svg = fake
    return orig

def test_preview_cache_headers_and_invalidation():
    srv = _srv()
    orig = _stub_renderer(srv)
    try:
        jid = _submit(b'preview-input-board', 'pv.kicad_pcb')
        code, _b, raw, hdrs = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 200 and raw == FAKE_SVG, (code, raw[:60])
        assert hdrs.get('Content-Type') == 'image/svg+xml', hdrs
        assert hdrs.get('Content-Security-Policy') == "default-src 'none'; style-src 'unsafe-inline'", hdrs
        assert len(_state['renders']) == 1 and _state['renders'][0].endswith('input.kicad_pcb'), _state['renders']
        code, _b, raw, _h = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 200 and raw == FAKE_SVG
        assert len(_state['renders']) == 1, 'second fetch must be a cache hit (no re-render)'
        # a result board appears -> it becomes the source, cache invalidates
        with open(os.path.join(srv.job_dir(jid), 'result.kicad_pcb'), 'wb') as f: f.write(b'result-board-bytes')
        code, _b, raw, _h = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 200 and len(_state['renders']) == 2 and _state['renders'][1].endswith('result.kicad_pcb'), _state['renders']
        # the result board changes (size + mtime) -> re-render
        with open(os.path.join(srv.job_dir(jid), 'result.kicad_pcb'), 'ab') as f: f.write(b'-more')
        code, _b, raw, _h = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 200 and len(_state['renders']) == 3, _state['renders']
        # no board at all -> 404
        os.unlink(os.path.join(srv.job_dir(jid), 'result.kicad_pcb'))
        os.unlink(os.path.join(srv.job_dir(jid), 'input.kicad_pcb'))
        code, body, _r, _h = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 404, (code, body)
        code, body, _r, _h = _req('GET', '/api/runs/no-such-id/preview.svg', token=TOKEN)
        assert code == 404, (code, body)
        code, body, _r, _h = _req('GET', '/api/runs/%s/preview.svg' % jid)
        assert code == 401, (code, body)
    finally:
        srv._render_board_svg = orig

def test_preview_render_failure_not_cached():
    srv = _srv()
    orig = _stub_renderer(srv, fail=True)
    try:
        jid = _submit(b'preview-fail-board', 'pvf.kicad_pcb')
        code, body, _r, _h = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 500 and 'preview render failed' in body['error'], (code, body)
        assert not os.path.exists(os.path.join(srv.job_dir(jid), 'preview.svg')), 'a failed render must not be cached'
        code, body, _r, _h = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
        assert code == 500 and len(_state['renders']) >= 1, (code, body)  # retried, not served from a cache
    finally:
        srv._render_board_svg = orig

def test_preview_real_kicad_render():
    if not shutil.which('kicad-cli'):
        print('skip test_preview_real_kicad_render (no kicad-cli on PATH)'); return
    srv = _srv()  # the real _render_board_svg (no stub installed here)
    jid = _submit(b'preview-real-board', 'pvr.kicad_pcb')
    fixture = os.path.join(ROOT, 'docker', 'selftest', 'mapone.kicad_pcb')
    shutil.copyfile(fixture, os.path.join(srv.job_dir(jid), 'result.kicad_pcb'))
    code, _b, raw, hdrs = _req('GET', '/api/runs/%s/preview.svg' % jid, token=TOKEN)
    assert code == 200 and raw.startswith(b'<?xml') and b'<svg' in raw[:600], (code, raw[:120])
    assert hdrs.get('Content-Type') == 'image/svg+xml', hdrs

# ------------------------------------------------------------- token view + overrides check
def test_token_masked_view():
    # (#310): the masked view is admin territory -- the shared
    # token itself gets 403 there; an admin session reads it.
    code, body, _r, _h = _req('GET', '/api/token', token=TOKEN)
    assert code == 403, (code, body)
    code, body, _r, hdrs = _req('POST', '/auth/setup', {'token': TOKEN, 'username': 'jobadmin', 'password': 'jobadmin password 1'})
    assert code == 200, (code, body)
    cookie = hdrs['Set-Cookie'].split(';')[0]
    code, body, raw, _h = _req('GET', '/api/token', cookie=cookie)
    assert code == 200 and body['masked'].endswith(TOKEN[-4:]), (code, body)
    assert TOKEN not in raw.decode(), 'the full token must never be served'
    assert len(body['masked']) == 12, body  # 8 mask chars + last 4
    code, body, _r, _h = _req('GET', '/api/token')
    assert code == 401, (code, body)

def test_overrides_must_be_object():
    code, body, _r, _h = _req('POST', '/api/runs', {'board_b64': base64.b64encode(b'ov-board').decode(),
                                                    'board_name': 'ov.kicad_pcb', 'overrides': [1, 2]}, token=TOKEN)
    assert code == 400 and 'overrides' in body['error'], (code, body)
    code, body, _r, _h = _req('POST', '/api/runs', {'board_b64': base64.b64encode(b'ov-board').decode(),
                                                    'board_name': 'ov.kicad_pcb', 'overrides': {'max_passes': 2}}, token=TOKEN)
    assert code == 200 and body['job_id'], (code, body)

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_job_endpoints (%d tests)' % len(_fns))
