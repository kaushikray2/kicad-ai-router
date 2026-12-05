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

"""refs #311: request bodies are capped per route, and the cap is
enforced from the headers before the body is read. Before this
change a single MAX_BODY of 200 MB governed every route, so an
unauthenticated client could make the server buffer up to 200 MB
per connection on /auth/login, /auth/setup and /login alone --
an unauthenticated memory-exhaustion surface. Now every JSON
route is capped at BODY_CAP_SMALL (64 KiB) and only
POST /api/runs -- which do_POST guards (auth + role) before it
reads a body -- gets BODY_CAP_RUNS (64 MiB). Transfer-Encoding
is refused outright (400, connection closed): chunked bodies
are not decoded at all, so Content-Length is the only body
framing and its declared size is always checkable up front.

Fail-before: on pristine main the 413 assertions fail -- the
declared-length cases hang the handler in rfile.read (the raw
probes below time out: the server is waiting for a body that is
never sent) and the actually-sent oversized body is read and
answered 500/401. Against the pre-review-round tip the chunked
login below still decoded and answered 200 -- no 400, no close.
(The chunked probes are raw-socket: http.client will not chunk
a body whose length it knows -- it sends Content-Length instead
-- so an http.client "chunked" probe would test nothing.)
Run: python3 tests/test_backend_body_caps.py"""
import base64, http.client, importlib.machinery, importlib.util, json, os
import socket, sys, tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'bodycap-token-0123456789abcdef0123456789abcdef01'
ADMIN_PW = 'bodycap admin password 1'
_state = {}

def _load(tag):
    if tag in _state: return _state[tag]
    data = tempfile.mkdtemp(prefix='air-bodycap-%s-' % tag)
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_bodycap_%s' % tag, os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_bodycap_%s' % tag, ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for _d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, _d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state[tag] = (srv, httpd.server_address[1])
    return _state[tag]

def _req(tag, method, path, body=None, cookie=None, csrf=None, token=None):
    _srv, port = _load(tag)
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=60)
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

def _raw_status(port, head, timeout=6):
    # Send ONLY a request head whose declared body is never sent.
    # A server that reads the body before refusing can only answer
    # after this socket times out; a prompt answer therefore
    # proves the refusal happened without the body being read.
    sk = socket.create_connection(('127.0.0.1', port), timeout=timeout)
    try:
        sk.sendall(head)
        buf = b''
        while b'\r\n' not in buf:
            chunk = sk.recv(4096)
            if not chunk: break
            buf += chunk
        return int(buf.split(b' ', 2)[1])
    finally:
        sk.close()

def _head(method, path, nbytes, extra=b''):
    return (b'%s %s HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n'
            b'Content-Length: %d\r\nConnection: close\r\n%s\r\n'
            % (method.encode(), path.encode(), nbytes, extra))

def _admin_session(tag):
    code, body, hdrs = _req(tag, 'POST', '/auth/login', {'username': 'root', 'password': ADMIN_PW})
    assert code == 200, (code, body)
    sid = hdrs['Set-Cookie'].split(';')[0].split('=', 1)[1]
    return 'air_session=' + sid, body['csrf']

def test_01_controls_normal_flows_still_work():
    # Server A: an admin account exists.
    code, body, _h = _req('a', 'POST', '/auth/setup', {'token': TOKEN, 'username': 'root', 'password': ADMIN_PW})
    assert code == 200 and body['role'] == 'admin', (code, body)
    cookie, csrf = _admin_session('a')
    # A board submit well over the small cap but under the runs
    # cap passes with the bearer token (the plugin's real flow).
    board_b64 = base64.b64encode(b'x' * 90000).decode('ascii')
    code, body, _h = _req('a', 'POST', '/api/runs', {'board_b64': board_b64, 'board_name': 'caps.kicad_pcb'}, token=TOKEN)
    assert code == 200 and body.get('job_id'), (code, body)
    # A small config post under the small cap passes.
    code, body, _h = _req('a', 'POST', '/api/config', {'routing': {'max_passes': 3}}, cookie=cookie, csrf=csrf)
    assert code == 200, (code, body)
    code, body, _h = _req('a', 'GET', '/health')
    assert code == 200 and body['ok'] is True, (code, body)
    # Server B: no accounts -- the legacy token door is live and a
    # normal small /login works.
    code, body, hdrs = _req('b', 'POST', '/login', {'token': TOKEN})
    assert code == 200 and 'air_token=' in hdrs.get('Set-Cookie', ''), (code, body, hdrs)

def test_02_oversized_login_bodies_413_without_being_read():
    _srv_a, port_a = _load('a')
    _srv_b, port_b = _load('b')
    # Declared 10 MiB, nothing sent: only a cap enforced from the
    # headers can answer at all.
    st = _raw_status(port_a, _head('POST', '/auth/login', 10 * 1024 * 1024))
    assert st == 413, st
    st = _raw_status(port_b, _head('POST', '/login', 10 * 1024 * 1024))
    assert st == 413, st
    st = _raw_status(port_b, _head('POST', '/auth/setup', 10 * 1024 * 1024))
    assert st == 413, st
    # An actually-sent body one byte over the small cap is a 413
    # (not a credential answer), and the response names the cap.
    conn = http.client.HTTPConnection('127.0.0.1', port_a, timeout=60)
    conn.request('POST', '/auth/login', body=b'x' * 65537, headers={'Content-Type': 'application/json'})
    resp = conn.getresponse(); data = resp.read(); conn.close()
    assert resp.status == 413, (resp.status, data[:200])
    assert json.loads(data).get('limit_bytes') == 65536, data[:200]

def test_03_runs_auth_before_body_and_route_caps():
    _srv_a, port_a = _load('a')
    # Unauthenticated: the guard refuses before any body read --
    # a declared 100 MiB with nothing sent still gets a prompt 401.
    st = _raw_status(port_a, _head('POST', '/api/runs', 100 * 1024 * 1024))
    assert st == 401, st
    # Authenticated but over the runs cap: 413, again with nothing
    # sent, so the refusal cannot have read the body.
    st = _raw_status(port_a, _head('POST', '/api/runs', 64 * 1024 * 1024 + 1,
                                   b'Authorization: Bearer ' + TOKEN.encode() + b'\r\n'))
    assert st == 413, st
    # An authenticated small-cap route (config) with a declared
    # body one byte over the small cap: 413 without a read.
    cookie, csrf = _admin_session('a')
    extra = (b'Cookie: ' + cookie.encode() + b'\r\nX-AIR-CSRF: ' + csrf.encode() + b'\r\n')
    st = _raw_status(port_a, _head('POST', '/api/config', 65537, extra))
    assert st == 413, st

def _raw_te_probe(port, payload):
    # Send one raw request and read to EOF (bounded by the socket
    # timeout): returns (status, eof). If the server keeps the
    # connection open, recv times out instead of returning b''
    # and eof comes back False.
    sk = socket.create_connection(('127.0.0.1', port), timeout=6)
    try:
        sk.sendall(payload)
        buf = b''
        eof = False
        while True:
            try: chunk = sk.recv(4096)
            except socket.timeout: break
            if not chunk:
                eof = True; break
            buf += chunk
        return int(buf.split(b' ', 2)[1]), eof
    finally:
        sk.close()

def test_04_transfer_encoding_is_refused():
    _srv_a, port_a = _load('a')
    # Control: the same login over a Content-Length body works.
    code, body, _h = _req('a', 'POST', '/auth/login', {'username': 'root', 'password': ADMIN_PW})
    assert code == 200, (code, body)
    # A genuinely chunked login with VALID credentials: the
    # pre-round server decoded it and answered 200; now any
    # request with a Transfer-Encoding header is refused 400
    # and the connection is closed (EOF right after the
    # response).
    payload = json.dumps({'username': 'root', 'password': ADMIN_PW}).encode()
    chunked = (b'POST /auth/login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n'
               b'Transfer-Encoding: chunked\r\n\r\n'
               + ('%x\r\n' % len(payload)).encode() + payload + b'\r\n0\r\n\r\n')
    st, eof = _raw_te_probe(port_a, chunked)
    assert st == 400, st
    assert eof, 'connection stayed open after the TE refusal'
    # "Any request" means any: even a GET /health carrying a TE
    # header is a 400 followed by EOF.
    st, eof = _raw_te_probe(port_a, b'GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\n\r\n')
    assert st == 400, st
    assert eof, 'connection stayed open after the TE refusal'

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_body_caps (%d tests)' % len(_fns))
