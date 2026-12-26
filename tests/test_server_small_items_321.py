# SPDX-License-Identifier: GPL-3.0-or-later
"""#321, server area: small faults from the fourth review. Each test
names the old behaviour. Run: python3 tests/test_server_small_items_321.py"""
import http.client, importlib.machinery, importlib.util, json, os, re, signal, socket, subprocess, sys, tempfile, threading, time
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOKEN = 'small-items-token-0123456789abcdef0123456789'
_n = [0]


def _load(path, name):
    ld = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, *path))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, ld)); ld.exec_module(m)
    return m


def _srv(token=TOKEN):
    _n[0] += 1
    data = tempfile.mkdtemp(prefix='air-321-'); os.environ['AIR_DATA_DIR'] = data
    srv = _load(('docker', 'server.py'), 'air_server_321_%d' % _n[0])
    for d in ('config', 'selftest', 'runs', 'tracemaker'): os.makedirs(os.path.join(data, d), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = token; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return srv, httpd.server_address[1], data


def _req(port, method, path, body=None, **headers):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
    raw = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    h = {k.replace('_', '-'): v for k, v in headers.items()}
    if raw is not None: h.setdefault('Content-Type', 'application/json')
    c.request(method, path, body=raw, headers=h)
    r = c.getresponse(); data = r.read(); c.close()
    return r.status, json.loads(data or b'{}'), r


def _admin(port):
    st, j, r = _req(port, 'POST', '/auth/setup', {'token': TOKEN, 'username': 'root1', 'password': 'root1 password 1'})
    assert st == 200, j
    return {'Cookie': r.getheader('Set-Cookie').split(';')[0], 'X_AIR_CSRF': j['csrf']}


def test_auth_store_is_one_instance():
    srv, _p, _d = _srv()
    real = srv._auth_mod.Auth
    def slow(*a): time.sleep(0.1); return real(*a)
    srv._auth = None; srv._auth_mod.Auth = slow; got = []
    try:
        ts = [threading.Thread(target=lambda: got.append(srv.auth_store())) for _ in range(6)]
        for t in ts: t.start()
        for t in ts: t.join()
    finally: srv._auth_mod.Auth = real
    assert len(got) == 6 and len({id(x) for x in got}) == 1


def test_empty_token_does_not_open_setup():
    _s, port, _d = _srv(token='')
    for tok in ('', None):
        st, j, _r = _req(port, 'POST', '/auth/setup', {'token': tok, 'username': 'eve1', 'password': 'eve password 11'})
        assert st == 401, (st, j)


def test_content_length_is_one_plain_number():
    _s, port, _d = _srv()
    def raw(lines):
        sk = socket.create_connection(('127.0.0.1', port), timeout=10)
        sk.sendall(('POST /auth/login HTTP/1.1\r\nHost: 127.0.0.1\r\n%s\r\n\r\n' % lines).encode() + b'{}' + b' ' * 30)
        buf = b''
        while True:
            x = sk.recv(4096)
            if not x: break
            buf += x
        sk.close(); return buf
    for bad in ('Content-Length: 1_9', 'Content-Length: +2', 'Content-Length: -2', 'Content-Length: 2\r\nContent-Length: 32', 'Content-Length: 2\r\nContent-Length: 2'):
        out = raw(bad)
        assert out.startswith(b'HTTP/1.1 400') and b'invalid Content-Length' in out, (bad, out[:200])
    assert raw('Content-Length: 2\r\nConnection: close').startswith(b'HTTP/1.1 401')


def test_bad_json_is_400_on_every_route():
    _s, port, _d = _srv()
    for body in (b'{nope', b'[1]', b'\xff\xfe', b'[' * 5000):
        for p in ('/login', '/auth/login'):
            st, j, _r = _req(port, 'POST', p, body); assert st == 400, (p, body[:9], st, j)
    st, j, _r = _req(port, 'POST', '/auth/setup', b'{nope'); assert st == 400, j
    h = _admin(port)
    for m, p in (('POST', '/auth/password'), ('POST', '/api/users'), ('POST', '/api/users/root1/reset-password'), ('PATCH', '/api/users/root1'),
                 ('POST', '/api/config'), ('POST', '/api/tracemaker/select'), ('POST', '/api/tracemaker/update'), ('POST', '/api/runs')):
        for body in (b'{nope', b'[1]'):
            st, j, _r = _req(port, m, p, body, **h); assert st == 400, (p, body, st, j)


def test_forwarded_address_must_be_an_address():
    srv, _p, _d = _srv()
    h = object.__new__(srv.Handler); h.client_address = ('10.9.9.9', 1); h._auth_cfg = lambda: {'trust_proxy': True}
    for given, want in (('10.0.0.5', '10.0.0.5'), ('6.6.6.6, 10.0.0.5', '10.0.0.5'), ('::1', '::1'), ('nonsense', '10.9.9.9'), ('10.0.0.5, x' * 40, '10.9.9.9'), ('', '10.9.9.9')):
        h.headers = {'X-Forwarded-For': given}
        assert h._client_ip() == want, (given[:30], h._client_ip())


def test_password_change_needs_a_new_password():
    _s, port, _d = _srv(); h = _admin(port)
    st, j, _r = _req(port, 'POST', '/api/users', {'username': 'bob', 'password': 'bob password 1', 'role': 'viewer'}, **h); assert st == 200, j
    st, j, r = _req(port, 'POST', '/auth/login', {'username': 'bob', 'password': 'bob password 1'}); assert st == 200 and j['must_change_pw'], j
    b = {'Cookie': r.getheader('Set-Cookie').split(';')[0], 'X_AIR_CSRF': j['csrf']}
    st, j, _r = _req(port, 'POST', '/auth/password', {'current': 'bob password 1', 'new': 'bob password 1'}, **b)
    assert st == 400 and 'different' in j['error'], j
    st, j, _r = _req(port, 'GET', '/auth/me', None, **b); assert j['must_change_pw'] is True, j  # still forced
    st, j, _r = _req(port, 'POST', '/auth/password', {'current': 'bob password 1', 'new': 'bob password 2'}, **b); assert st == 200, j


def test_another_site_cannot_sign_you_out():
    _s, port, _d = _srv(); h = _admin(port); ck = {'Cookie': h['Cookie']}
    for bad in ({'Origin': 'http://127.0.0.1:1'}, {'Sec_Fetch_Site': 'same-site'}, {'Sec_Fetch_Site': 'cross-site'}):
        st, j, _r = _req(port, 'POST', '/auth/logout', {}, **ck, **bad); assert st == 403, (bad, j)
    st, j, _r = _req(port, 'GET', '/auth/me', None, **ck); assert st == 200, j
    st, j, _r = _req(port, 'POST', '/auth/logout', {}, Origin='http://127.0.0.1:%d' % port, Sec_Fetch_Site='same-origin', **ck); assert st == 200, j
    st, j, _r = _req(port, 'GET', '/auth/me', None, **ck); assert st == 401, j


def test_config_files_become_private():
    srv, _p, data = _srv()
    if os.name == 'nt':
        import pytest
        pytest.skip('POSIX file modes; the backend runs in the Linux container')
    p = os.path.join(data, 'config', 'config.json'); old = p + '.bak-20260101-000000'
    with open(old, 'w') as f: f.write('{}')
    os.chmod(p, 0o644); os.chmod(old, 0o644)
    srv._private_config_files()
    assert [os.stat(x).st_mode & 0o777 for x in (p, old)] == [0o600, 0o600]


def test_text_false_is_off():
    srv, _p, _d = _srv()
    for k in ('attempt_select', 'advice_regions'):
        assert srv._validate_config_update({'routing': {k: 'false'}})[0] == 'routing.' + k
        assert srv._validate_config_update({'routing': {k: False}}) is None
    rj = _load(('docker', 'run_job.py'), 'air_run_job_321')
    for v, want in (('false', False), ('False', False), ('true', True), (False, False), (True, True), ('', False)):
        cfg = rj.build_cfg({'attempt_select': v, 'advice_regions': v, 'strip_existing': v}, {}, '/bin/true')
        assert [cfg[k] for k in ('attempt_select', 'advice_regions', 'strip_existing')] == [want] * 3, (v, cfg)


def test_page_shows_real_statuses():
    with open(os.path.join(ROOT, 'docker', 'web', 'app.js'), encoding='utf-8') as f: js = f.read()
    with open(os.path.join(ROOT, 'docker', 'web', 'index.html'), encoding='utf-8') as f: html = f.read()
    badge = re.search(r'statusBadge\(s\) \{ return \{(.*?)\}', js).group(1)
    menu = re.search(r'id="job_status".*?</select>', html, re.S).group(0)
    for s in ('done', 'running', 'queued', 'error', 'cancelled', 'interrupted'):
        assert "'%s'" % s in badge and '<option>%s</option>' % s in menu, s
    assert 'failed' not in badge and 'failed' not in menu
    for k in ('attempt_select', 'advice_regions'): assert re.search(r"key: '%s'[^}]*type: 'bool'" % k, js), k


def test_https_profile_is_pinned_and_sends_hsts():
    with open(os.path.join(ROOT, 'docker', 'docker-compose.https.yaml'), encoding='utf-8') as f: y = f.read()
    with open(os.path.join(ROOT, 'docker', 'Caddyfile'), encoding='utf-8') as f: c = f.read()
    assert re.search(r'image: caddy:\d+\.\d+\.\d+\b', y) and 'Strict-Transport-Security' in c


def test_cancel_leaves_another_jobs_group_alone():
    if not sys.platform.startswith('linux'):
        import pytest
        pytest.skip('reads /proc; the backend runner is Linux-only')
    sys.path.insert(0, os.path.join(ROOT, 'ai_router'))
    import child_registry as cr
    d = tempfile.mkdtemp(prefix='air-321-reg-'); mine, other = os.path.join(d, 'a.jsonl'), os.path.join(d, 'b.jsonl')
    def spawn(path): return subprocess.Popen(['sleep', '60'], start_new_session=True, env=dict(os.environ, **{cr.REGISTRY_ENV: path}))
    a, b = spawn(mine), spawn(other)
    try:
        time.sleep(0.2)
        # b's number is in a's file, as if a's old group had ended and b got its number
        with open(mine, 'w') as f:
            for p in (a, b): f.write(json.dumps({'pgid': p.pid, 'pid': 1, 'label': 'x'}) + '\n')
        assert cr.kill_registered(grace_s=2, path=mine) == [a.pid]
        assert a.wait(5) == -signal.SIGTERM and b.poll() is None
    finally:
        for p in (a, b):
            if p.poll() is None: p.kill()


if __name__ == '__main__':
    for _k, _f in sorted(globals().items()):
        if _k.startswith('test_'): _f(); print('ok', _k)
    print('PASS test_server_small_items_321')
