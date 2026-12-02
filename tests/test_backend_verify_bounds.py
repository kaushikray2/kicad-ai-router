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

"""refs #311: the backend's other two unbounded surfaces are
bounded. (1) Password verification: scrypt is deliberately
expensive (~16 MB and tens of ms per derivation), so concurrent
logins were an unbounded memory/CPU amplifier; auth.py now runs
at most SCRYPT_MAX_CONCURRENT (3) derivations at once, the
semaphore wrapping only the derivation. (2) Connections:
ThreadingHTTPServer spawned a thread per connection with no
ceiling; BackendHTTPServer caps concurrent connections at
MAX_CONNECTIONS (64) and answers 503 past the cap, and
Handler.timeout (120 s) keeps a stalled connection from holding
its thread forever.

Fail-before: on pristine main auth.SCRYPT_MAX_CONCURRENT and
srv.BackendHTTPServer do not exist and Handler.timeout is None;
the instrumented scrypt peak is the full thread count.
Run: python3 tests/test_backend_verify_bounds.py"""
import hashlib, importlib.machinery, importlib.util, os, socket
import tempfile, threading, time
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'bounds-token-0123456789abcdef0123456789abcdef012'
_state = {}

def _auth():
    if 'auth' in _state: return _state['auth']
    ld = importlib.machinery.SourceFileLoader('air_auth_bounds', os.path.join(ROOT, 'docker', 'auth.py'))
    sp = importlib.util.spec_from_loader('air_auth_bounds', ld)
    m = importlib.util.module_from_spec(sp); ld.exec_module(m)
    _state['auth'] = m
    return m

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-bounds-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_bounds', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_bounds', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    for _d in ('config', 'selftest', 'runs', 'tracemaker'):
        os.makedirs(os.path.join(data, _d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    _state['srv'] = srv
    return srv

def _raw_status(port, head, timeout=6):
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

def test_01_scrypt_verifies_are_bounded():
    auth = _auth()
    stored = auth.hash_password('a long correct passphrase')
    real = hashlib.scrypt
    state = {'cur': 0, 'peak': 0}
    lock = threading.Lock()
    def counting(*a, **kw):
        with lock:
            state['cur'] += 1; state['peak'] = max(state['peak'], state['cur'])
        try:
            time.sleep(0.1)  # hold the slot so the overlap is real
            return real(*a, **kw)
        finally:
            with lock: state['cur'] -= 1
    hashlib.scrypt = counting
    try:
        barrier = threading.Barrier(12)
        results = []
        def work():
            barrier.wait()
            results.append(auth.verify_password('a long correct passphrase', stored))
        threads = [threading.Thread(target=work) for _ in range(12)]
        for t in threads: t.start()
        for t in threads: t.join()
    finally:
        hashlib.scrypt = real
    assert len(results) == 12 and all(ok for ok, _rh in results), results
    assert state['peak'] <= auth.SCRYPT_MAX_CONCURRENT, state
    assert state['peak'] >= 2, state  # the test really overlapped derivations

def test_02_handler_timeout_is_set():
    srv = _srv()
    assert srv.Handler.timeout == 120, srv.Handler.timeout

def test_03_connection_cap_refuses_with_503():
    srv = _srv()
    httpd = srv.BackendHTTPServer(('127.0.0.1', 0), srv.Handler)
    httpd._conn_slots = threading.BoundedSemaphore(2)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    head = b'GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n'
    held = []
    try:
        for _i in range(2):
            sk = socket.create_connection(('127.0.0.1', port), timeout=6)
            # No terminating blank line: the handler thread stays
            # in the header read, holding its connection slot.
            sk.sendall(b'GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n')
            held.append(sk)
        status = None
        deadline = time.time() + 10
        while time.time() < deadline:
            status = _raw_status(port, head)
            if status == 503: break
            time.sleep(0.1)
        assert status == 503, status
    finally:
        for sk in held: sk.close()
    # Once the held connections die their slots free up and the
    # server answers normally again (bounded poll, no fixed wait).
    status = None
    deadline = time.time() + 10
    while time.time() < deadline:
        status = _raw_status(port, head)
        if status == 200: break
        time.sleep(0.1)
    assert status == 200, status
    httpd.shutdown(); httpd.server_close()

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_verify_bounds (%d tests)' % len(_fns))
