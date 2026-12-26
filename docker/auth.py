#!/usr/bin/env python3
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

"""User accounts, sessions, login throttling and the audit log for
the AI Router Docker backend (web UI upgrade, Phase 1). Standard
library only, like server.py.

- Passwords: hashlib.scrypt (n=2^14, r=8, p=5, dklen 64, 16-byte
  salt), stored as scrypt$n$r$p$salt_b64$hash_b64. Verify is
  constant-time and reports stale parameters so the caller can
  rehash on login. Policy: at least 10 characters, at most 256,
  no composition rules (NIST 800-63B), never the username itself.
- Users persist in <data>/config/users.json (0600, atomic writes
  under a lock) -- deliberately separate from config.json, so
  /api/config can never leak them.
- Sessions are server-side and IN MEMORY ONLY: a backend restart
  signs everyone out (accepted, documented). Idle timeout 12 h,
  absolute lifetime 7 d. The clock is injectable for tests.
- Login throttling (#312): attempts key on (username, IP)
  plus per-IP; from the 5th attempt spoken for in 15 minutes
  the next one waits out a progressive delay (15 s, doubling,
  capped at 15 minutes) instead of a hard lock.
- AuditLog appends JSON lines to <data>/logs/audit.jsonl (rotate
  at 10 MB, keep 5). Callers must never pass secrets to it.
"""
import base64, hashlib, hmac, json, os, re, secrets, sys, threading, time

# (#321): p=5 at N=2^14 is one of OWASP's equal minimum settings. The
# better-known N=2^17, p=1 needs 128 MB per login instead of 16 MB,
# too much next to a routing job. Stored hashes move over at sign-in.
SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN, SALT_LEN = 2 ** 14, 8, 5, 64, 16
ROLES = ('viewer', 'operator', 'admin')
ROLE_RANK = {r: i for i, r in enumerate(ROLES)}
SESSION_IDLE_S = 12 * 3600
SESSION_ABS_S = 7 * 24 * 3600
THROTTLE_LIMIT = 5
THROTTLE_WINDOW_S = 15 * 60
# (#312): the hard 15-minute lock is replaced by a progressive
# delay (see _delay_for). THROTTLE_LOCK_S survives as the name
# for the delay CAP -- the longest wait a key can ever be given.
THROTTLE_DELAY_BASE_S = 15
THROTTLE_DELAY_MAX_S = 15 * 60
THROTTLE_LOCK_S = THROTTLE_DELAY_MAX_S

def _delay_for(count):
    """Seconds the next attempt on a key must wait when `count`
    attempts are spoken for (recorded failures + reservations in
    flight). Zero below THROTTLE_LIMIT; doubles with every
    further attempt, capped at THROTTLE_DELAY_MAX_S. A delay,
    never a lock: it lapses on its own, and nothing can extend
    it but another failed attempt."""
    if count < THROTTLE_LIMIT: return 0
    return min(THROTTLE_DELAY_MAX_S, THROTTLE_DELAY_BASE_S * 2 ** (count - THROTTLE_LIMIT))
AUDIT_MAX_BYTES = 10 * 1024 * 1024
AUDIT_KEEP = 5
USERNAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')
# (#312): the longest username that can ever be an account --
# validate_username enforces it at creation. A longer string can
# only be attacker-supplied (login is the one ingress that never
# validated), and it must never reach the audit log or become a
# throttle key verbatim: _keys maps it to a fixed sentinel that
# sits outside the username alphabet, so it cannot collide with
# a real account's key.
MAX_USERNAME_LEN = 64
_OVERLONG_KEY = '<over-long username>'

# (#311): scrypt is the deliberately expensive primitive on the
# unauthenticated surface (login, setup, password change): each
# derivation holds ~16 MB and tens of ms of CPU, so an unbounded
# burst of concurrent verifies is a memory/CPU amplifier. At most
# SCRYPT_MAX_CONCURRENT derivations run at once. The semaphore
# wraps ONLY the derivation -- never request handling, and never
# the store lock (verify_login deliberately runs scrypt unlocked).
SCRYPT_MAX_CONCURRENT = 3
_scrypt_slots = threading.BoundedSemaphore(SCRYPT_MAX_CONCURRENT)

def _scrypt(password_bytes, salt, n, r, p, dklen):
    with _scrypt_slots:
        return hashlib.scrypt(password_bytes, salt=salt, n=n, r=r, p=p, dklen=dklen)

def _b64e(b): return base64.b64encode(b).decode('ascii')

def _b64d(s): return base64.b64decode(s.encode('ascii'))

def hash_password(password):
    salt = os.urandom(SALT_LEN)
    dk = _scrypt(password.encode('utf-8'), salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN)
    return 'scrypt$%d$%d$%d$%s$%s' % (SCRYPT_N, SCRYPT_R, SCRYPT_P, _b64e(salt), _b64e(dk))

def verify_password(password, stored):
    """-> (ok, needs_rehash). Any malformed stored value is (False, False)."""
    try:
        kind, n, r, p, salt_b64, hash_b64 = stored.split('$')
        if kind != 'scrypt': return (False, False)
        salt = _b64d(salt_b64); expected = _b64d(hash_b64)
        dk = _scrypt(password.encode('utf-8'), salt, int(n), int(r), int(p), len(expected))
    except Exception:
        return (False, False)
    ok = hmac.compare_digest(dk, expected)
    stale = (int(n), int(r), int(p), len(expected)) != (SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN)
    return (ok, bool(ok and stale))

def validate_password(password, username=''):
    """-> error string, or None when the password is acceptable."""
    if not isinstance(password, str): return 'password must be a string'
    if len(password) < 10: return 'password must be at least 10 characters'
    if len(password) > 256: return 'password must be at most 256 characters'
    if username and password.lower() == username.lower(): return 'password must not be the username'
    return None

def validate_username(username):
    if not isinstance(username, str) or not USERNAME_RE.match(username):
        return 'username must be 1-64 chars of [A-Za-z0-9._-] and start alphanumeric'
    return None

_DUMMY_HASH = None
def _dummy_hash():
    global _DUMMY_HASH
    if _DUMMY_HASH is None: _DUMMY_HASH = hash_password(secrets.token_hex(16))
    return _DUMMY_HASH

class AuditLog:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._seq = None  # (#287): last assigned sequence; seeded lazily from the file

    def _seed_seq(self):
        # Caller holds the lock. Lines already in the file occupy
        # sequences by position (and may carry stored seqs from a
        # previous run); new entries continue after both.
        n = 0; mx = 0
        try:
            with open(self.path, errors='replace') as f:
                for line in f:
                    if not line.strip(): continue
                    n += 1
                    try: s = json.loads(line).get('seq')
                    except Exception: s = None
                    if isinstance(s, int) and s > mx: mx = s
        except OSError:
            pass
        self._seq = max(n, mx)

    def write(self, actor, ip, action, target, ok):
        with self._lock:
            if self._seq is None: self._seed_seq()
            self._seq += 1
            entry = {'seq': self._seq, 'ts': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'actor': actor or '',
                     'ip': ip or '', 'action': action, 'target': target or '', 'ok': bool(ok)}
            line = json.dumps(entry) + '\n'
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                if os.path.exists(self.path) and os.path.getsize(self.path) + len(line) > AUDIT_MAX_BYTES:
                    self._rotate()
                with open(self.path, 'a') as f: f.write(line)
            except OSError:
                pass  # auditing must never take the service down

    def _rotate(self):
        for i in range(AUDIT_KEEP - 1, 0, -1):
            src = '%s.%d' % (self.path, i)
            if os.path.exists(src): os.replace(src, '%s.%d' % (self.path, i + 1))
        if os.path.exists(self.path): os.replace(self.path, self.path + '.1')

    def read(self, limit=100, before=None):
        """Newest-first entries; `before` is an exclusive SEQUENCE
        upper bound (#287) -- paging on the second-granularity ts
        dropped every entry sharing the boundary second. Entries
        written before sequences existed are numbered by their
        1-based line position, so old files page correctly too.
        A numeric string is accepted for `before` (the HTTP layer
        passes query strings through); other strings are ignored."""
        if isinstance(before, str):
            try: before = int(before)
            except ValueError: before = None
        if not os.path.exists(self.path): return []
        out = []
        pos = 0
        with open(self.path, errors='replace') as f:
            for line in f:
                if not line.strip(): continue
                pos += 1
                try: e = json.loads(line)
                except Exception: continue
                s = e.get('seq')
                if not isinstance(s, int): s = pos
                e['seq'] = s
                if before is not None and not (s < before): continue
                out.append(e)
        if limit: out = out[-int(limit):]
        return out[::-1]

class Auth:
    """Users + sessions + login throttle over one data dir."""

    def __init__(self, data_dir, clock=time.time):
        self.data_dir = data_dir
        self.clock = clock
        self._lock = threading.RLock()
        self._users = None          # username -> record (incl. pw_hash)
        self._users_file_stamp = None  # (mtime_ns, size) of users.json as loaded (#291)
        self._users_broken = False  # (#285): users.json exists but does not parse
        self._sessions = {}         # sid -> {username, role, csrf, created, last_seen}
        self._fail = {}             # key -> [failure epochs]; keys: ('uip', user, ip), ('ip', ip), (#279) buckets
        self._inflight = {}         # key -> [reserve epochs] (#312): attempts reserved, not yet resolved
        self.audit = AuditLog(os.path.join(data_dir, 'logs', 'audit.jsonl'))

    # ---------------------------------------------------------- users
    def users_path(self): return os.path.join(self.data_dir, 'config', 'users.json')

    def _file_stamp(self):
        try:
            st = os.stat(self.users_path())
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _load_users(self):
        # (#291): the recovery CLI (server.py user ...) is a
        # SEPARATE process writing this same file. Reload whenever
        # the file's stamp changes, so a CLI add/passwd/disable
        # takes effect on the running server immediately -- and a
        # later _save_users() here can never write a stale cached
        # copy back over the CLI's change. All callers hold _lock,
        # and every mutation saves before releasing it, so a reload
        # never drops an unsaved in-memory change.
        stamp = self._file_stamp()
        if self._users is None or stamp != self._users_file_stamp:
            self._users = {}
            self._users_broken = False
            p = self.users_path()
            if stamp is not None:
                try:
                    raw = json.load(open(p))
                    if not isinstance(raw, dict): raise ValueError('top level is not a JSON object')
                    self._users = raw
                except Exception as e:
                    # (#285): fail CLOSED. A users.json that exists
                    # but cannot be parsed must not read as "no
                    # users": that silently re-opened first-run
                    # setup and legacy token sign-in (and a setup
                    # would overwrite the file). Log loudly and
                    # count accounts as configured; the recovery
                    # CLI is the repair path.
                    self._users_broken = True
                    print('ai-router: WARNING: %s exists but cannot be parsed (%s); treating accounts as configured -- setup and legacy sign-in stay closed. Repair or replace the file (recovery CLI: server.py user ...).' % (p, e), file=sys.stderr)
            self._users_file_stamp = stamp
        return self._users

    def _save_users(self):
        p = self.users_path()
        if self._users_broken and os.path.exists(p):
            # (#292): while the on-disk file is unparseable, never
            # overwrite it in place -- `server.py user add` on a
            # corrupt users.json replaced every account with the
            # one new user, no backup. Move the broken original
            # aside first (recoverable) and say so; if the move
            # itself fails, refuse the write rather than destroy
            # the only copy of the account records.
            aside = '%s.broken-%s-%d' % (p, time.strftime('%Y%m%d-%H%M%S'), os.getpid())
            os.replace(p, aside)
            print('ai-router: WARNING: unparseable %s moved aside to %s before writing accounts; repair it by hand to recover the old accounts' % (p, aside), file=sys.stderr)
            self._users_broken = False
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + '.tmp-%d' % os.getpid()
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f: json.dump(self._users, f, indent=1)
        os.replace(tmp, p)
        try: os.chmod(p, 0o600)
        except OSError: pass
        self._users_file_stamp = self._file_stamp()  # (#291): our own write is not a foreign change

    @staticmethod
    def _public(rec):
        return {'username': rec['username'], 'role': rec['role'], 'disabled': bool(rec.get('disabled')),
                'created': rec.get('created'), 'last_login': rec.get('last_login'),
                'must_change_pw': bool(rec.get('must_change_pw'))}

    def users_exist(self):
        with self._lock: return bool(self._load_users()) or self._users_broken

    def list_users(self):
        with self._lock: return [self._public(r) for r in self._load_users().values()]

    def get_user(self, username):
        with self._lock:
            rec = self._load_users().get(username)
            return self._public(rec) if rec else None

    def enabled_admin_count(self):
        with self._lock:
            return sum(1 for r in self._load_users().values() if r['role'] == 'admin' and not r.get('disabled'))

    def create_user(self, username, password, role, must_change_pw=False):
        """-> (public record, error)."""
        err = validate_username(username) or (None if role in ROLES else 'unknown role %r' % (role,))
        if err: return (None, err)
        err = validate_password(password, username)
        if err: return (None, err)
        with self._lock:
            users = self._load_users()
            if username in users: return (None, 'user already exists')
            rec = {'username': username, 'role': role, 'pw_hash': hash_password(password),
                   'disabled': False, 'created': self.clock(), 'last_login': None,
                   'must_change_pw': bool(must_change_pw), 'pw_epoch': 0}
            users[username] = rec
            self._save_users()
            return (self._public(rec), None)

    def create_first_admin(self, username, password):
        """-> (public record, error). Atomically create the first
        user (role admin) only if no users exist (#298): the
        no-users check and the insert happen under one _lock
        acquisition. /auth/setup used to check users_exist() and
        call create_user() under separate acquisitions, so two
        concurrent setup requests with different usernames could
        both pass the check and mint two admins."""
        err = validate_username(username) or validate_password(password, username)
        if err: return (None, err)
        with self._lock:
            users = self._load_users()
            if users or self._users_broken: return (None, 'setup is not available')
            rec = {'username': username, 'role': 'admin', 'pw_hash': hash_password(password),
                   'disabled': False, 'created': self.clock(), 'last_login': None,
                   'must_change_pw': False, 'pw_epoch': 0}
            users[username] = rec
            self._save_users()
            return (self._public(rec), None)

    def verify_login(self, username, password):
        """-> (public record, needs_rehash) or (None, False). Runs a
        dummy scrypt for unknown AND disabled users so timing does
        not enumerate (#277). The scrypt itself runs WITHOUT the
        lock -- holding Auth._lock across it stalled every
        concurrent get_session() on each login; the lock is taken
        only to snapshot the record and, on success, to save the
        bookkeeping."""
        with self._lock:
            rec = self._load_users().get(username)
            snap = dict(rec) if rec is not None else None
        if snap is None or snap.get('disabled'):
            verify_password(password or '', _dummy_hash())
            return (None, False)
        ok, rehash = verify_password(password or '', snap['pw_hash'])
        if not ok: return (None, False)
        new_hash = hash_password(password) if rehash else None
        with self._lock:
            rec = self._load_users().get(username)
            if rec is None or rec.get('disabled'): return (None, False)
            rec['last_login'] = self.clock()
            # a password set between snapshot and save wins over a
            # stale-parameter rehash of the old one
            if new_hash is not None and rec['pw_hash'] == snap['pw_hash']:
                rec['pw_hash'] = new_hash
            self._save_users()
            return (self._public(rec), rehash)

    def set_password(self, username, password, must_change_pw=False):
        """-> error or None. (#312): every password CHANGE passes
        through here -- the web change (/auth/password), the
        admin reset (/api/users/<name>/reset-password) and the
        recovery CLI (server.py user passwd) -- so the session
        epoch bump lives here and covers all three. (Creation
        paths mint epoch 0; verify_login's rehash replaces the
        hash of the SAME password and deliberately does NOT
        bump.) Because the epoch persists in users.json, a CLI
        change in a separate process reaches the running server's
        in-memory sessions via the #291 reload + the get_session
        check."""
        err = validate_password(password, username)
        if err: return err
        with self._lock:
            rec = self._load_users().get(username)
            if rec is None: return 'no such user'
            rec['pw_hash'] = hash_password(password)
            rec['pw_epoch'] = int(rec.get('pw_epoch') or 0) + 1
            rec['must_change_pw'] = bool(must_change_pw)
            self._save_users()
            return None

    def update_user(self, username, role=None, disabled=None):
        """-> (public record, error). Refuses to disable or demote
        the last enabled admin."""
        with self._lock:
            rec = self._load_users().get(username)
            if rec is None: return (None, 'no such user')
            if role is not None and role not in ROLES: return (None, 'unknown role %r' % (role,))
            # (#295): 'disabled' must be a real boolean -- the
            # string "false" is truthy, so bool() coercion here
            # disabled (and signed out) exactly the account an
            # admin meant to re-enable. Same style as the config
            # validation: reject, never coerce.
            if disabled is not None and not isinstance(disabled, bool):
                return (None, 'disabled must be a boolean')
            old_role = rec['role']
            last_admin = rec['role'] == 'admin' and not rec.get('disabled') and self.enabled_admin_count() <= 1
            if last_admin and (disabled is True or (role is not None and role != 'admin')):
                return (None, 'cannot disable or demote the last enabled admin')
            if role is not None: rec['role'] = role
            if disabled is not None: rec['disabled'] = bool(disabled)
            self._save_users()
            # (#272): a user who ends up disabled, or whose role
            # changed, must not keep sessions minted under the old
            # state -- delete_user already revokes; update_user
            # must too.
            if rec['disabled'] or (role is not None and role != old_role):
                self.revoke_user(username)
            return (self._public(rec), None)

    def delete_user(self, username):
        """-> error or None. Refuses to delete the last enabled admin."""
        with self._lock:
            rec = self._load_users().get(username)
            if rec is None: return 'no such user'
            if rec['role'] == 'admin' and not rec.get('disabled') and self.enabled_admin_count() <= 1:
                return 'cannot delete the last enabled admin'
            del self._users[username]
            self._save_users()
            self.revoke_user(username)
            return None

    # ---------------------------------------------------------- sessions
    def create_session(self, username, role):
        sid = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        now = self.clock()
        with self._lock:
            # (#273): every session also gets a NON-secret public id;
            # it is the only identifier the API ever exposes (the sid
            # itself is the HttpOnly cookie's bearer value).
            # (#312): the session also snapshots the user's session
            # epoch; get_session refuses it once the record's epoch
            # has moved (a password change anywhere, CLI included).
            rec = self._load_users().get(username)
            epoch = int(rec.get('pw_epoch') or 0) if rec else 0
            self._sessions[sid] = {'username': username, 'role': role, 'csrf': csrf,
                                   'created': now, 'last_seen': now,
                                   'public_id': secrets.token_hex(8), 'pw_epoch': epoch}
        return (sid, csrf)

    def get_session(self, sid):
        """-> session dict (a copy) or None; enforces idle + absolute
        expiry and touches last_seen on success."""
        if not sid: return None
        now = self.clock()
        with self._lock:
            s = self._sessions.get(sid)
            if s is None: return None
            if now - s['created'] > SESSION_ABS_S or now - s['last_seen'] > SESSION_IDLE_S:
                del self._sessions[sid]
                return None
            # (#272, defense in depth): the session follows the
            # CURRENT user record -- a user deleted or disabled
            # out-of-band loses the session, and the role is the
            # record's role, not the login-time cache.
            rec = self._load_users().get(s['username'])
            if rec is None or rec.get('disabled'):
                del self._sessions[sid]
                return None
            # (#312): a password change since this session was
            # minted ends it -- including a change made by the
            # recovery CLI in another process, which cannot reach
            # this in-memory dict to revoke it directly.
            if int(rec.get('pw_epoch') or 0) != int(s.get('pw_epoch') or 0):
                del self._sessions[sid]
                return None
            s['role'] = rec['role']
            s['last_seen'] = now
            return dict(s)

    def revoke_session(self, sid):
        with self._lock: self._sessions.pop(sid, None)

    def revoke_session_public(self, public_id):
        """Revoke by the session's public id (#273) -> True when a
        session matched. A raw sid never matches."""
        with self._lock:
            for sid, s in list(self._sessions.items()):
                if s.get('public_id') and s['public_id'] == public_id:
                    del self._sessions[sid]
                    return True
            return False

    def revoke_other_sessions(self, username, keep_sid):
        with self._lock:
            for sid in [k for k, v in self._sessions.items() if v['username'] == username and k != keep_sid]:
                del self._sessions[sid]

    def revoke_user(self, username):
        with self._lock:
            for sid in [k for k, v in self._sessions.items() if v['username'] == username]:
                del self._sessions[sid]

    def revoke_all(self):
        with self._lock: self._sessions.clear()

    def list_sessions(self):
        now = self.clock()
        with self._lock:
            return [{'id': s.get('public_id', ''), 'username': s['username'], 'role': s['role'],
                     'created': s['created'], 'last_seen': s['last_seen'],
                     'idle_s': max(0, int(now - s['last_seen']))} for sid, s in self._sessions.items()]

    # ---------------------------------------------------------- throttle
    def _keys(self, username, ip):
        u = username or ''
        if len(u) > MAX_USERNAME_LEN: u = _OVERLONG_KEY
        # (#312): the pair key and the IP key. There is no
        # account-global ('u', username) key any more: it let any
        # stranger impose the throttle on a victim account from
        # anywhere. The pair key ties the delay to the
        # (username, IP) actually failing, and the IP key still
        # catches one source spraying many accounts.
        return [('uip', u, ip or ''), ('ip', ip or '')]

    def _prune(self, now):
        # (#312): drop throttle state that can no longer bite --
        # failure lists whose stamps all aged out of the window
        # and reservations that never resolved.
        # Callers hold _lock. Without this, every distinct
        # username/IP an attacker ever tried left a permanent
        # dict entry and the store grew without bound.
        for k in list(self._fail):
            lst = [t for t in self._fail[k] if now - t < THROTTLE_WINDOW_S]
            if lst: self._fail[k] = lst
            else: del self._fail[k]
        for k in list(self._inflight):
            lst = [t for t in self._inflight[k] if now - t < THROTTLE_WINDOW_S]
            if lst: self._inflight[k] = lst
            else: del self._inflight[k]

    def _wait_for(self, key, now):
        # (#312): attempts spoken for on this key = failures
        # recorded in the window + reservations still in flight
        # (the in-flight term is what closes the check-then-verify
        # race: a concurrent burst cannot all pass the gate
        # before any failure lands). The wait runs from the most
        # recent attempt on the key.
        stamps = self._fail.get(key, [])
        inflight = self._inflight.get(key, [])
        delay = _delay_for(len(stamps) + len(inflight))
        if delay == 0: return 0
        return max(0, int(max(stamps + inflight) + delay - now))

    def _gate_wait(self, keys, now):
        return max([self._wait_for(k, now) for k in keys] + [0])

    def reserve_attempt(self, username, ip):
        """-> wait seconds (0 = attempt reserved; the caller may
        verify). The reservation is taken under the lock BEFORE
        the caller's scrypt verify runs; the caller resolves it
        with record_failure / record_success."""
        now = self.clock()
        with self._lock:
            self._prune(now)
            keys = self._keys(username, ip)
            wait = self._gate_wait(keys, now)
            if wait > 0: return wait
            for k in keys: self._inflight.setdefault(k, []).append(now)
            return 0

    def reserve_attempt_key(self, key):
        """Single-key variant (the #279 buckets)."""
        now = self.clock()
        with self._lock:
            self._prune(now)
            wait = self._gate_wait([key], now)
            if wait > 0: return wait
            self._inflight.setdefault(key, []).append(now)
            return 0

    def _resolve_inflight(self, key):
        # Caller holds _lock. A resolved attempt gives its slot
        # back; record_failure additionally leaves a failure stamp.
        lst = self._inflight.get(key)
        if lst:
            lst.pop(0)
            if not lst: del self._inflight[key]

    def lock_remaining(self, username, ip):
        """Seconds the next attempt for this pair/IP must wait
        (0 = no wait). Read-only: reserving is reserve_attempt."""
        now = self.clock()
        with self._lock:
            self._prune(now)
            return self._gate_wait(self._keys(username, ip), now)

    def record_failure(self, username, ip):
        now = self.clock()
        with self._lock:
            self._prune(now)
            for k in self._keys(username, ip):
                self._resolve_inflight(k)
                lst = [t for t in self._fail.get(k, []) if now - t < THROTTLE_WINDOW_S]
                lst.append(now)
                self._fail[k] = lst

    def record_success(self, username, ip):
        # (#299, keying updated by #312): clear ONLY the pair
        # key. Clearing the IP key too let anyone holding one
        # valid account reset their IP's failure count at will --
        # spray 4 guesses at user A, log in as yourself, spray
        # user B, and the per-IP delay never engages. IP failures
        # decay with the window instead.
        with self._lock:
            self._prune(self.clock())
            for kk in self._keys(username, ip): self._resolve_inflight(kk)
            self._fail.pop(self._keys(username, ip)[0], None)

    # (#279): single-key throttle for callers without a login
    # username -- the legacy token endpoint and first-run setup
    # (keyed by client IP) and the password-change bucket (keyed
    # by user; kept separate so wrong-current guesses cannot lock
    # the account's real logins).
    def lock_remaining_key(self, key):
        with self._lock:
            self._prune(self.clock())
            return self._wait_for(key, self.clock())

    def record_failure_key(self, key):
        now = self.clock()
        with self._lock:
            self._prune(now)
            self._resolve_inflight(key)
            lst = [t for t in self._fail.get(key, []) if now - t < THROTTLE_WINDOW_S]
            lst.append(now)
            self._fail[key] = lst

    def record_success_key(self, key):
        with self._lock:
            self._prune(self.clock())
            self._resolve_inflight(key)
            self._fail.pop(key, None)

    # ---------------------------------------------------------- bootstrap
    def bootstrap_from_env(self, environ=None):
        """Create the env-configured admin when no users exist.
        -> (username, error); (None, None) when not configured."""
        environ = os.environ if environ is None else environ
        if self.users_exist(): return (None, None)
        name = (environ.get('AIR_ADMIN_USER') or '').strip()
        pwfile = (environ.get('AIR_ADMIN_PASSWORD_FILE') or '').strip()
        if not name or not pwfile: return (None, None)
        try:
            with open(pwfile) as f: pw = f.read().rstrip('\r\n')
        except OSError as e:
            return (None, 'cannot read AIR_ADMIN_PASSWORD_FILE: %s' % e)
        rec, err = self.create_user(name, pw, 'admin', must_change_pw=False)
        return (name, None) if rec else (None, err)
