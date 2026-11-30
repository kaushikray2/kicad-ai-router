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
"""#304 (#296 follow-up): an invalid Content-Length gets a 400, but
the connection must not stay keep-alive.

The #296 fix made _body() raise _BodyError for a negative or
non-integer Content-Length -- but _body() had already set
_body_taken = True, so _send()'s unread-body guard never fired,
and the guard's own length parse mapped the invalid value to 0
anyway. With no valid framing the server cannot know where the
bad request ends, yet it went on to parse trailing bytes as the
next request on the connection: one write carrying a bad login
request followed by GET /health drew TWO responses (400, then
200) and no Connection: close.

Expected: exactly one response (the 400), a Connection: close
header, and the server closes the socket.

Run: python3 tests/test_bad_content_length_close.py"""
import importlib.machinery, importlib.util, json, os, socket, tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'bad-cl-token-0123456789abcdef0123456789abcd'


def _srv():
    data = tempfile.mkdtemp(prefix='air-bcl-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_bcl', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_bcl', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd.server_address[1]


def _pipelined(port, bad_length):
    payload = (b'POST /auth/login HTTP/1.1\r\nHost: 127.0.0.1\r\n'
               b'Content-Type: application/json\r\n'
               b'Content-Length: ' + bad_length + b'\r\n\r\n'
               b'GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
    s = socket.create_connection(('127.0.0.1', port), timeout=5)
    s.settimeout(5)
    s.sendall(payload)
    data = b''; eof = False
    try:
        while True:
            chunk = s.recv(65536)
            if not chunk:
                eof = True; break
            data += chunk
            if data.count(b'HTTP/1.1 ') >= 2: break  # second response already proves it
    except socket.timeout:
        pass
    s.close()
    return data, eof


def test_bad_content_length_closes_connection():
    port = _srv()
    for bad in (b'-5', b'abc'):
        data, eof = _pipelined(port, bad)
        assert data.startswith(b'HTTP/1.1 400'), (bad, data[:120])
        assert data.count(b'HTTP/1.1 ') == 1, (bad, data)  # the pipelined GET was NOT answered
        assert b'connection: close' in data.lower(), (bad, data[:200])
        assert eof, (bad, 'server left the connection open')


def test_wellformed_login_still_answered():
    port = _srv()
    body = json.dumps({'username': 'nobody', 'password': 'nobody password 1'}).encode()
    s = socket.create_connection(('127.0.0.1', port), timeout=5)
    s.settimeout(5)
    s.sendall(b'POST /auth/login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body)
    data = s.recv(65536)
    s.close()
    assert data.startswith(b'HTTP/1.1 401'), data[:120]


if __name__ == '__main__':
    test_bad_content_length_closes_connection()
    test_wellformed_login_still_answered()
    print('bad content-length close OK')
