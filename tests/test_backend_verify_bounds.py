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
Handler.timeout (30 s) keeps a stalled connection from holding
its thread forever. The global cap alone let ONE client hold
every slot (the timeout fires only on silence, so a slow client
keeps its slots), so connections are also capped per client IP
at MAX_CONNECTIONS_PER_IP (16), keyed on the socket peer
address.

Fail-before: on pristine main auth.SCRYPT_MAX_CONCURRENT and
srv.BackendHTTPServer do not exist and Handler.timeout is None;
the instrumented scrypt peak is the full thread count. Against
the pre-review-round tip the timeout is still 120 s and there
is no per-IP cap: a 17th connection from one IP is served, and
a silent connection outlives the 45 s polling deadline.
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
    assert srv.Handler.timeout == 30, srv.Handler.timeout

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

def _raw_status_from(src_ip, port, head, timeout=6):
    # Like _raw_status but bound to an explicit source address,
    # so the server sees the peer IP the test chooses (the whole
    # 127.0.0.0/8 block is loopback on Linux).
    sk = socket.socket()
    sk.settimeout(timeout)
    sk.bind((src_ip, 0))
    sk.connect(('127.0.0.1', port))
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

def test_04_per_ip_cap_refuses_17th_but_not_other_ip():
    srv = _srv()
    httpd = srv.BackendHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    head = b'GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n'
    held = []
    try:
        # One client (127.0.0.1) holds the per-IP cap of idle
        # connections: partial headers, so each handler thread
        # sits in the header read holding its slot.
        for _i in range(srv.MAX_CONNECTIONS_PER_IP):
            sk = socket.socket(); sk.settimeout(6)
            sk.bind(('127.0.0.1', 0)); sk.connect(('127.0.0.1', port))
            sk.sendall(b'GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n')
            held.append(sk)
        # The 17th connection from the same IP is refused 503
        # (bounded poll: slot accounting lands asynchronously).
        status = None
        deadline = time.time() + 10
        while time.time() < deadline:
            status = _raw_status_from('127.0.0.1', port, head)
            if status == 503: break
            time.sleep(0.1)
        assert status == 503, status
        # A second client IP is unaffected: /health answers 200.
        status2 = None
        deadline = time.time() + 10
        while time.time() < deadline:
            status2 = _raw_status_from('127.0.0.2', port, head)
            if status2 == 200: break
            time.sleep(0.1)
        assert status2 == 200, status2
    finally:
        for sk in held: sk.close()
    # Releasing the held connections frees the per-IP slots:
    # the first IP is served again (accounting is exact).
    status = None
    deadline = time.time() + 10
    while time.time() < deadline:
        status = _raw_status_from('127.0.0.1', port, head)
        if status == 200: break
        time.sleep(0.1)
    assert status == 200, status
    httpd.shutdown(); httpd.server_close()

def test_06_refused_client_always_reads_the_503():
    # (#320): the request arrives AFTER the refusal, the order that
    # used to reset the connection. Several at once, each with a body.
    srv = _srv()
    linger = srv.REFUSED_LINGER_S
    srv.REFUSED_LINGER_S = 30  # a busy machine can take over a second to send all this
    httpd = srv.BackendHTTPServer(('127.0.0.1', 0), srv.Handler)
    httpd._conn_slots = threading.BoundedSemaphore(1)
    httpd._conn_slots.acquire()  # every connection is refused
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    head = b'POST /api/runs HTTP/1.1\r\nHost: x\r\nContent-Length: 20000\r\n\r\n'
    conns = [socket.create_connection(('127.0.0.1', port), timeout=6) for _ in range(8)]
    try:
        time.sleep(0.3)  # refused and answered by now
        for sk in conns:
            sk.sendall(head); time.sleep(0.02); sk.sendall(b'x' * 20000); time.sleep(0.02)
        for sk in conns:
            buf = b''
            while True:
                chunk = sk.recv(4096)
                if not chunk: break
                buf += chunk
            assert buf.startswith(b'HTTP/1.1 503') and b'Retry-After: 1' in buf, buf[:200]
    finally:
        srv.REFUSED_LINGER_S = linger
        for sk in conns: sk.close()
    deadline = time.time() + 10
    while httpd._refused._running and time.time() < deadline: time.sleep(0.02)
    assert not httpd._refused._open and not httpd._refused._running  # nothing left behind
    httpd.shutdown(); httpd.server_close()

def test_07_refused_sockets_are_bounded():
    srv = _srv()
    linger = srv._RefusedLinger()
    pairs = [socket.socketpair() for _ in range(srv.REFUSED_LINGER_MAX + 1)]
    try:
        t0 = time.monotonic()
        taken = [linger.add(a) for a, _b in pairs]
        assert taken == [True] * srv.REFUSED_LINGER_MAX + [False], taken.count(True)
        # These clients never close: the deadline ends them.
        while linger._running and time.monotonic() - t0 < 20: time.sleep(0.02)
        assert not linger._open and time.monotonic() - t0 >= srv.REFUSED_LINGER_S * 0.9
        assert all(a.fileno() == -1 for a, _b in pairs[:-1])
    finally:
        for a, b in pairs: a.close(); b.close()

def test_05_silent_connection_is_closed_at_the_timeout():
    srv = _srv()
    httpd = srv.BackendHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    sk = socket.create_connection(('127.0.0.1', port), timeout=6)
    try:
        # Partial headers, then silence: the handler blocks in
        # the header read until the 30 s socket timeout closes
        # the connection. Poll for EOF with a deadline modestly
        # above the timeout -- no fixed sleep.
        sk.sendall(b'GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n')
        sk.settimeout(1.0)
        t0 = time.time()
        closed = False
        while time.time() - t0 < 50:
            try:
                chunk = sk.recv(4096)
            except socket.timeout:
                continue
            if chunk == b'':
                closed = True; break
        elapsed = time.time() - t0
        assert closed, 'server never closed the silent connection'
        # It lived roughly the timeout (not refused at once, not
        # held past the deadline): the close IS the timeout.
        assert elapsed >= 25, elapsed
    finally:
        sk.close()
    httpd.shutdown(); httpd.server_close()

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_verify_bounds (%d tests)' % len(_fns))
