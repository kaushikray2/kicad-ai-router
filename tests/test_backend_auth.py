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

"""Backend web UI upgrade, Phase 1: unit tests for docker/auth.py --
scrypt hash/verify/rehash, the password policy, user persistence
(0600 users.json, no hash in public records), the last-admin guards,
server-side sessions with an injected clock (idle + absolute
expiry, revocation), the login throttle, the audit log, and the
env bootstrap.
Run: python3 tests/test_backend_auth.py"""
import base64, hashlib, importlib.machinery, importlib.util, json, os
import stat, tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

def _load_auth():
    ld = importlib.machinery.SourceFileLoader('air_auth_uut', os.path.join(ROOT, 'docker', 'auth.py'))
    sp = importlib.util.spec_from_loader('air_auth_uut', ld)
    m = importlib.util.module_from_spec(sp); ld.exec_module(m)
    return m

auth = _load_auth()

class _Clock:
    def __init__(self): self.t = 1000000.0
    def __call__(self): return self.t
    def advance(self, s): self.t += s

def _mk(clock=None):
    return auth.Auth(tempfile.mkdtemp(prefix='air-auth-'), clock=clock or _Clock())

def test_hash_verify_roundtrip_and_format():
    h = auth.hash_password('correct horse battery')
    kind, n, r, p, salt_b64, hash_b64 = h.split('$')
    assert (kind, int(n), int(r), int(p)) == ('scrypt', 2 ** 14, 8, 1)
    assert len(base64.b64decode(salt_b64)) == 16 and len(base64.b64decode(hash_b64)) == 64
    assert auth.verify_password('correct horse battery', h) == (True, False)
    assert auth.verify_password('wrong password here', h) == (False, False)
    assert auth.verify_password('correct horse battery', 'garbage') == (False, False)
    assert auth.verify_password('correct horse battery', '') == (False, False)
    assert auth.hash_password('correct horse battery') != h  # fresh salt each time

def test_verify_reports_stale_params_for_rehash():
    salt = os.urandom(16)
    dk = hashlib.scrypt(b'legacy password 1', salt=salt, n=2 ** 12, r=8, p=1, dklen=64)
    stored = 'scrypt$%d$8$1$%s$%s' % (2 ** 12, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())
    assert auth.verify_password('legacy password 1', stored) == (True, True)

def test_password_policy():
    assert auth.validate_password('short') is not None
    assert auth.validate_password('x' * 257) is not None
    assert auth.validate_password('alicealice', 'AliceAlice') is not None  # == username
    assert auth.validate_password('a fine password') is None
    assert auth.validate_password(12345678901) is not None

def test_user_crud_persistence_and_perms():
    a = _mk()
    assert not a.users_exist()
    rec, err = a.create_user('alice', 'alice password 1', 'admin')
    assert err is None and rec['role'] == 'admin' and 'pw_hash' not in rec, (rec, err)
    rec2, err = a.create_user('alice', 'alice password 1', 'viewer')
    assert rec2 is None and 'already exists' in err
    rec, err = a.create_user('bad name!', 'alice password 1', 'viewer')
    assert rec is None and err
    rec, err = a.create_user('bob', 'short', 'viewer')
    assert rec is None and err
    p = a.users_path()
    if os.name != 'nt':  # (#290): POSIX mode bits have no Windows equivalent
        assert stat.S_IMODE(os.stat(p).st_mode) == 0o600, oct(stat.S_IMODE(os.stat(p).st_mode))
    stored = json.load(open(p))
    assert stored['alice']['pw_hash'].startswith('scrypt$')
    # a fresh Auth over the same dir sees the users (persistence)
    b = auth.Auth(a.data_dir, clock=_Clock())
    assert b.users_exist() and b.get_user('alice')['role'] == 'admin'
    assert b.get_user('nobody') is None
    assert all('pw_hash' not in u for u in b.list_users())

def test_verify_login_paths():
    a = _mk()
    a.create_user('carol', 'carol password 1', 'operator')
    rec, _rh = a.verify_login('carol', 'carol password 1')
    assert rec and rec['username'] == 'carol' and rec['last_login'] is not None
    assert a.verify_login('carol', 'wrong password 1') == (None, False)
    assert a.verify_login('ghost', 'carol password 1') == (None, False)  # unknown user, dummy verify
    a.update_user('carol', disabled=True)
    assert a.verify_login('carol', 'carol password 1') == (None, False)  # disabled

def test_last_admin_guards():
    a = _mk()
    a.create_user('root1', 'root password 1', 'admin')
    rec, err = a.update_user('root1', disabled=True)
    assert rec is None and 'last enabled admin' in err
    rec, err = a.update_user('root1', role='viewer')
    assert rec is None and 'last enabled admin' in err
    assert a.delete_user('root1') is not None
    a.create_user('root2', 'root password 2', 'admin')
    rec, err = a.update_user('root1', disabled=True)
    assert err is None and rec['disabled'] is True
    assert a.delete_user('root1') is None
    assert a.delete_user('root1') == 'no such user'

def test_sessions_idle_and_absolute_expiry():
    clock = _Clock()
    a = _mk(clock)
    a.create_user('dave', 'dave password 1', 'operator')  # (#272): sessions belong to real users now
    sid, csrf = a.create_session('dave', 'operator')
    s = a.get_session(sid)
    assert s and s['username'] == 'dave' and s['csrf'] == csrf
    clock.advance(auth.SESSION_IDLE_S - 10)
    assert a.get_session(sid) is not None  # touch keeps it alive
    clock.advance(auth.SESSION_IDLE_S + 1)
    assert a.get_session(sid) is None  # idle expiry
    sid2, _c = a.create_session('dave', 'operator')
    for _ in range(20):  # stay active but age past the absolute cap
        clock.advance(auth.SESSION_ABS_S // 10)
        if a.get_session(sid2) is None: break
    assert a.get_session(sid2) is None
    assert a.get_session('') is None and a.get_session('nope') is None

def test_session_revocation():
    a = _mk()
    a.create_user('erin', 'erin password 1', 'viewer')  # (#272): sessions belong to real users now
    a.create_user('fred', 'fred password 1', 'viewer')
    s1, _ = a.create_session('erin', 'viewer')
    s2, _ = a.create_session('erin', 'viewer')
    s3, _ = a.create_session('fred', 'viewer')
    a.revoke_session(s1)
    assert a.get_session(s1) is None and a.get_session(s2) is not None
    a.revoke_user('erin')
    assert a.get_session(s2) is None and a.get_session(s3) is not None
    rows = a.list_sessions()
    # (#273): the listed id is the session's public id, never the raw sid
    assert len(rows) == 1 and rows[0]['username'] == 'fred' and rows[0]['id'] == a._sessions[s3]['public_id'] and rows[0]['id'] != s3
    a.revoke_all()
    assert a.list_sessions() == []

def test_login_throttle_delays_and_expires():
    clock = _Clock()
    a = _mk(clock)
    for _ in range(auth.THROTTLE_LIMIT - 1):
        a.record_failure('gina', '10.0.0.1')
        assert a.lock_remaining('gina', '10.0.0.1') == 0
    a.record_failure('gina', '10.0.0.1')
    rem = a.lock_remaining('gina', '10.0.0.1')
    assert 0 < rem <= auth.THROTTLE_LOCK_S, rem
    assert a.lock_remaining('gina', '10.0.0.2') == 0     # (#312): no account-global key -- the delay follows the pair + the IP
    assert a.lock_remaining('hank', '10.0.0.1') > 0      # IP key delays across usernames
    assert a.lock_remaining('hank', '10.0.0.2') == 0
    clock.advance(auth.THROTTLE_LOCK_S + 1)
    assert a.lock_remaining('gina', '10.0.0.1') == 0
    a.record_failure('gina', '10.0.0.1')
    a.record_success('gina', '10.0.0.1')
    # (#299): success resets the USERNAME counter -- LIMIT-1 fresh
    # failures from a new IP do not lock gina ...
    for _ in range(auth.THROTTLE_LIMIT - 1):
        a.record_failure('gina', '10.0.0.2')
    assert a.lock_remaining('gina', '10.0.0.2') == 0
    # ... but it no longer resets the IP counter: the pre-success
    # failure from 10.0.0.1 still counts, and LIMIT-1 more from
    # that IP (against any username) engage the per-IP delay --
    # that reset was the password-spraying hole #299 closed.
    for _ in range(auth.THROTTLE_LIMIT - 1):
        a.record_failure('hank', '10.0.0.1')
    assert a.lock_remaining('hank', '10.0.0.1') > 0

def test_audit_log_write_read_and_no_crash_on_bad_lines():
    a = _mk()
    a.audit.write('alice', '10.0.0.1', 'login', '', True)
    a.audit.write('alice', '10.0.0.1', 'config_save', 'routing.max_passes', True)
    with open(a.audit.path, 'a') as f: f.write('not json\n')
    rows = a.audit.read()
    assert len(rows) == 2 and rows[0]['action'] == 'config_save' and rows[1]['action'] == 'login'
    assert rows[0]['target'] == 'routing.max_passes' and rows[0]['ok'] is True
    assert a.audit.read(limit=1)[0]['action'] == 'config_save'
    later = a.audit.read(before='9999')
    assert len(later) == 2
    assert a.audit.read(before='0000') == []

def test_bootstrap_from_env():
    d = tempfile.mkdtemp(prefix='air-auth-boot-')
    a = auth.Auth(d, clock=_Clock())
    name, err = a.bootstrap_from_env({})
    assert (name, err) == (None, None) and not a.users_exist()
    pwf = os.path.join(d, 'pw.txt')
    with open(pwf, 'w') as f: f.write('boot password 1\n')
    name, err = a.bootstrap_from_env({'AIR_ADMIN_USER': 'admin', 'AIR_ADMIN_PASSWORD_FILE': pwf})
    assert err is None and name == 'admin', (name, err)
    rec, _rh = a.verify_login('admin', 'boot password 1')
    assert rec and rec['role'] == 'admin' and rec['must_change_pw'] is False
    name, err = a.bootstrap_from_env({'AIR_ADMIN_USER': 'x', 'AIR_ADMIN_PASSWORD_FILE': pwf})
    assert (name, err) == (None, None)  # no-op once users exist
    b = auth.Auth(tempfile.mkdtemp(prefix='air-auth-boot2-'), clock=_Clock())
    name, err = b.bootstrap_from_env({'AIR_ADMIN_USER': 'admin', 'AIR_ADMIN_PASSWORD_FILE': os.path.join(d, 'missing')})
    assert name is None and 'cannot read' in err

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_auth (%d tests)' % len(_fns))
