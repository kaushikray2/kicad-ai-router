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

"""Backend web UI upgrade, Phase 4: keep-alive hygiene regression.

Found by the Playwright e2e: a request whose body the handler never
reads (an early role/CSRF rejection from _guard, /auth/logout) left
the body bytes in the stream; on a pooled HTTP/1.1 connection the
next request was then parsed starting mid-body and failed with a
bogus 400/501 from the HTTP layer (a viewer's second POST returned
501; a post-logout page reload intermittently never loaded).
Single-shot clients (urllib) never see it; browsers pool connections
and do. The server now closes the connection on any response to a
request whose declared body was never consumed, and this file pins
both halves of the contract: rejections stay clean JSON and normal
body-less traffic keeps pooling. Run:
python3 tests/test_backend_keepalive.py"""
import http.client, importlib.machinery, importlib.util, json, os
import socket, tempfile, threading, time
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'keepalive-token-0123456789abcdef0123456789ab'
_state = {}

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-keepalive-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_keepalive', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_keepalive', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for _d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, _d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state.update(srv=srv, port=httpd.server_address[1], data=data)
    return srv

def _conn():
    _srv()
    return http.client.HTTPConnection('127.0.0.1', _state['port'], timeout=60)

def _send(conn, method, path, body=None, cookie=None):
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body); headers['Content-Type'] = 'application/json'
    if cookie: headers['Cookie'] = cookie
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse(); raw = resp.read()
    return resp, raw

def _json(raw):
    return json.loads(raw.decode())

def test_01_setup_users_and_viewer_login():
    c = _conn()
    resp, raw = _send(c, 'POST', '/auth/setup', {'token': TOKEN, 'username': 'kroot', 'password': 'kroot password 1'})
    assert resp.status == 200, (resp.status, raw)
    kroot_cookie = resp.getheader('Set-Cookie').split(';')[0]
    kroot_csrf = _json(raw)['csrf']
    c.close()
    # create the viewer with the setup admin's session on its own
    # connection (#310: the Bearer token no longer administers)
    conn = _conn()
    headers = {'Content-Type': 'application/json', 'Cookie': kroot_cookie, 'X-AIR-CSRF': kroot_csrf}
    conn.request('POST', '/api/users', body=json.dumps({'username': 'kview', 'password': 'kview password 1', 'role': 'viewer'}), headers=headers)
    r = conn.getresponse(); assert r.status == 200, (r.status, r.read()); conn.close()
    # viewer login on the persistent connection used by the next tests
    conn = _conn()
    resp, raw = _send(conn, 'POST', '/auth/login', {'username': 'kview', 'password': 'kview password 1'})
    assert resp.status == 200, (resp.status, raw)
    cookie = resp.getheader('Set-Cookie').split(';')[0]
    _state['conn'] = conn; _state['cookie'] = cookie

def test_02_rejected_post_closes_instead_of_poisoning():
    conn, cookie = _state['conn'], _state['cookie']
    # role rejection: the handler responds without reading the body
    resp, raw = _send(conn, 'POST', '/api/config', {'config': {}}, cookie=cookie)
    assert resp.status == 403 and _json(raw).get('error', '').startswith('forbidden'), (resp.status, raw[:120])
    assert (resp.getheader('Connection') or '').lower() == 'close', resp.getheaders()
    conn.close()
    # the follow-up request (a fresh connection, as a browser would
    # open after the close) is a clean JSON 403 -- pre-fix, on the
    # pooled connection it came back as the HTTP layer's HTML 501
    conn2 = _conn()
    resp, raw = _send(conn2, 'POST', '/api/runs', {'board_b64': 'AAAA', 'board_name': 'x.kicad_pcb', 'overrides': {}}, cookie=cookie)
    assert resp.status == 403 and _json(raw).get('error', '').startswith('forbidden'), (resp.status, raw[:120])
    conn2.close()

def test_02b_rejection_is_readable_while_the_body_is_still_being_sent():
    # (#320): the body arrives after the answer. The old server had
    # closed by then, and the reset could wipe out the answer.
    srv = _srv(); linger = srv.REFUSED_LINGER_S
    srv.REFUSED_LINGER_S = 30  # a busy machine can take over a second to send all this
    for path, extra, want in (('/api/config', 'Content-Length: 40000', b' 40'), ('/api/config', 'Transfer-Encoding: chunked', b' 400 ')):
        sk = socket.create_connection(('127.0.0.1', _state['port']), timeout=10)
        try:
            sk.sendall(('POST %s HTTP/1.1\r\nHost: x\r\n%s\r\n\r\n' % (path, extra)).encode())
            time.sleep(0.3)  # answered by now
            sk.sendall(b'x' * 20000); time.sleep(0.05); sk.sendall(b'x' * 20000); time.sleep(0.05)
            buf = b''; t0 = time.monotonic()
            while True:
                chunk = sk.recv(4096)
                if not chunk: break
                buf += chunk
            assert want in buf.split(b'\r\n')[0] and b'"error"' in buf, (path, extra, buf[:200])
            assert time.monotonic() - t0 < 5
        finally: sk.close()
    srv.REFUSED_LINGER_S = linger

def test_03_logout_closes_and_normal_gets_stay_pooled():
    conn, cookie = _conn(), _state['cookie']
    resp, raw = _send(conn, 'POST', '/auth/logout', {}, cookie=cookie)
    assert resp.status == 200, (resp.status, raw)
    assert (resp.getheader('Connection') or '').lower() == 'close', resp.getheaders()
    conn.close()
    # body-less GETs on one connection: both succeed, no close header
    conn = _conn()
    for _ in range(2):
        resp, raw = _send(conn, 'GET', '/health')
        assert resp.status == 200 and _json(raw)['ok'] is True, (resp.status, raw[:120])
        assert (resp.getheader('Connection') or '').lower() != 'close', resp.getheaders()
    conn.close()

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_keepalive (%d tests)' % len(_fns))
