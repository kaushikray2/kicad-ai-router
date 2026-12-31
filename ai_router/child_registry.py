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
# along with this program. If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""refs #314: the backend job runner's child-process registry.

A cancel reaches the runner (docker/run_job.py) as a SIGTERM to
its own process group (docker/server.py kills the runner's
group). Everything the job spawned in that group dies with it,
but the tree's heavy children deliberately root their OWN
sessions -- race legs (pipeline._spawn_leg), worker coordinators
(worker._worker_child) and the KRT / Freerouting engine groups
(worker._run_group) -- so a group TERM used to leave them
running as orphans in the container.

Two mechanisms close the hole, and this module is the shared
half of both:

- Registration: run_job.py points REGISTRY_ENV at a per-job
  file (<job-dir>/child_groups.jsonl); the path travels by
  environment to every descendant (worker subprocesses, race
  legs and their pipelines). Each detached spawn site appends
  one JSON line naming the process group it created.
  run_job.py's SIGTERM handler calls kill_registered() and the
  whole tree goes down before the runner exits. Registration
  is a no-op when the env var is unset (the desktop plugin
  path), and every function here swallows its own errors -- a
  registry failure must never fail a routing run.
- PR_SET_PDEATHSIG: when the registry is configured,
  spawn_kwargs() hands every spawn site a preexec_fn (Linux
  only) that arms the kernel death signal on the child, so a
  child whose parent dies -- runner, worker or leg -- is
  SIGKILLed by the kernel even if the registry path never
  runs. The signal is SIGKILL on purpose: it cannot be caught
  or ignored, and a pdeathsig death is the kernel's, not the
  OOM killer's, so the #311 naming surfaces never see a
  confirmed out-of-memory in it (the cgroup oom_kill counter
  does not move for it).

  Arming is gated on the registry because the death signal
  is tied to the spawning THREAD, not the process: the
  kernel delivers it when the thread that created the child
  exits. Every spawn site here spawns from the thread that
  waits on the child, and the backend runner's processes
  are single-purpose and short-lived per job, so those are
  the semantics wanted there -- keep the spawn sites that
  way. In a multi-threaded host process the semantics turn
  hostile: the desktop plugin runs inside KiCad's process,
  whose worker threads come and go while the process lives,
  so an armed child could be killed by its spawning thread's
  exit. Python also documents preexec_fn itself as unsafe in
  multi-threaded processes (and it disables the
  vfork/posix_spawn fast path on every spawn). So with no
  registry configured, spawn_kwargs() returns {} and the
  desktop path spawns exactly as it did before this module
  existed -- it gains nothing from arming anyway, since no
  registry means no cancel cleanup through this module.

Windows: process groups, killpg and PR_SET_PDEATHSIG are POSIX
concepts; spawn_kwargs() returns {} and kill_registered() is a
no-op there. The backend runner is Linux-only (the container);
the desktop paths that share these spawn sites are unaffected.
"""
import contextlib, json, os, signal, subprocess, sys, threading, time

REGISTRY_ENV = 'AIR_CHILD_REGISTRY'

_PR_SET_PDEATHSIG = 1
_SIGKILL = 9


def registry_path():
    return os.environ.get(REGISTRY_ENV) or None


def register_group(pgid, label=''):
    # Append one line naming a detached process group this job
    # created. Called by the spawn sites right after Popen, in
    # whichever process spawned the child (runner, worker, leg).
    path = registry_path()
    if not path:
        return
    try:
        pgid = int(pgid)
    except Exception:
        return
    if pgid <= 0:
        return
    try:
        with open(path, 'a') as f:
            f.write(json.dumps({'pgid': pgid, 'pid': os.getpid(),
                                'label': str(label)}) + '\n')
    except Exception:
        pass


def registered_groups(path=None):
    # The unique registered pgids, in first-seen order. A torn
    # last line (a writer killed mid-append) is skipped, never
    # fatal: the reader is usually the cancel path itself.
    path = path or registry_path()
    out = []
    if not path:
        return out
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except Exception:
        return out
    for line in lines:
        try:
            pgid = int(json.loads(line)['pgid'])
        except Exception:
            continue
        if pgid > 0 and pgid not in out:
            out.append(pgid)
    return out


_prctl = None


def spawn_kwargs():
    # Popen/subprocess.run kwargs arming PR_SET_PDEATHSIG, or {}
    # off Linux -- and {} whenever no job registry is
    # configured (arming is a backend-only behaviour; the
    # module docstring gives the thread semantics behind the
    # gate). The libc handle is resolved HERE, in the parent,
    # so the preexec does no loading work after the fork -- it
    # makes exactly one prctl syscall. The preexec also closes
    # the spawn race: it captures the spawner's pid (this process,
    # before the fork) and, after arming the signal, takes the
    # same signal at once if the child has already been
    # reparented -- a changed ppid means the parent died before
    # the prctl landed and the armed signal would never fire.
    # (Comparing against the expected pid, not ppid 1: a spawner
    # that legitimately IS pid 1 -- a container's main process --
    # must not have its children kill themselves.)
    global _prctl
    if registry_path() is None:
        return {}
    if sys.platform != 'linux':
        return {}
    if _prctl is None:
        try:
            import ctypes
            fn = ctypes.CDLL('libc.so.6', use_errno=True).prctl
            fn.restype = ctypes.c_int
            fn.argtypes = [ctypes.c_ulong] * 5
            _prctl = fn
        except Exception:
            _prctl = False
    if not _prctl:
        return {}
    parent = os.getpid()

    def _preexec():
        try:
            _prctl(_PR_SET_PDEATHSIG, _SIGKILL, 0, 0, 0)
            if os.getppid() != parent:
                os.kill(os.getpid(), _SIGKILL)
        except Exception:
            pass

    return {'preexec_fn': _preexec}


def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False
    return True


def _group_is_ours(pgid, path):
    # (#321): a group that ended normally stays in the file, and with
    # several jobs at once its number can belong to another job by the
    # time this one is cancelled. Every process a job starts carries
    # the job's own registry path in its environment, so look for it.
    # Where /proc can't be read there is nothing to check: assume ours.
    if not path or not os.path.isdir('/proc/self'): return True
    want = ('%s=%s' % (REGISTRY_ENV, path)).encode()
    for pid in os.listdir('/proc'):
        if not pid.isdigit(): continue
        try:
            if os.getpgid(int(pid)) != pgid: continue
            with open('/proc/%s/environ' % pid, 'rb') as f:
                if want in f.read().split(b'\0'): return True
        except Exception:
            continue  # gone meanwhile, or another user's process
    return False


def kill_registered(grace_s=5.0, poll_s=0.05, path=None):
    # SIGTERM every registered group, wait (bounded polling) for
    # the groups to empty, then SIGKILL the survivors. The
    # caller's own group is never signalled: the runner shares
    # its group with its synchronous children, which its exit
    # (and their pdeathsig) already covers. TERM first, so a
    # cancel is a SIGTERM death at every surface -- the #311 OOM
    # naming keys on SIGKILL, and the escalation only reaches
    # groups that ignored the TERM. Returns the pgids signalled.
    if os.name == 'nt':
        return []
    import signal as _signal
    own = os.getpgrp()
    path = path or registry_path()
    targets = [g for g in registered_groups(path) if g != own and _group_is_ours(g, path)]
    live = []
    for g in targets:
        try:
            os.killpg(g, _signal.SIGTERM)
            live.append(g)
        except Exception:
            pass
    deadline = time.time() + grace_s
    while live and time.time() < deadline:
        live = [g for g in live if _group_alive(g)]
        if live:
            time.sleep(poll_s)
    for g in live:
        if not _group_is_ours(g, path): continue  # ended, and the number was reused, during the wait
        try:
            os.killpg(g, _signal.SIGKILL)
        except Exception:
            pass
    return targets


# ------------------------------------------ the user stops a placement
_here = threading.local()


class Cancelled(BaseException):
    """The user stopped the work.  Not an Exception: AUTO goes on after most
    errors, and after this one it must not."""


@contextlib.contextmanager
def stopping(cancelled):
    """Within it, run() of this thread asks `cancelled` while it waits."""
    old = getattr(_here, 'ask', None); _here.ask = cancelled
    try: yield
    finally: _here.ask = old


def stoppable(): return getattr(_here, 'ask', None) is not None


def check():
    """Raises Cancelled when the user has stopped the work."""
    ask = getattr(_here, 'ask', None)
    if ask and ask(): raise Cancelled('stopped')


def _descendants(pid):
    """The processes a program has started, and theirs (not on Windows)."""
    try: rows = [l.split() for l in subprocess.run(['ps', '-A', '-o', 'pid=,ppid='], capture_output=True, encoding='ascii', errors='replace', timeout=10).stdout.splitlines()]
    except (OSError, subprocess.SubprocessError): return []
    kids = {}; out = []; todo = [pid]
    for r in rows:
        if len(r) == 2 and r[0].isdigit() and r[1].isdigit(): kids.setdefault(int(r[1]), []).append(int(r[0]))
    while todo:
        new = [k for k in kids.get(todo.pop(), []) if k not in out]; out += new; todo += new
    return out


def _end(p):
    """End a program and what it has started: a worker runs routers itself.
    First it is halted, or it would start the next one between two kills."""
    if os.name == 'nt':
        try: subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError): pass
    else:
        held = []; new = [p.pid]
        while new:                                          # until nobody is left who could start one more
            for k in new:
                try: os.kill(k, signal.SIGSTOP)
                except OSError: pass
            held += new; new = [k for k in _descendants(p.pid) if k not in held]
        for k in held[1:]:
            try: os.kill(k, signal.SIGKILL)
            except OSError: pass
    if p.poll() is None: p.kill()


def run(cmd, timeout=None, capture_output=False, **kw):
    """subprocess.run, but ended within a moment of the user's stop."""
    if capture_output: kw.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    end = None if timeout is None else time.monotonic() + timeout; p = subprocess.Popen(cmd, **kw)
    try:
        while True:
            try: out, err = p.communicate(timeout=.3 if end is None else min(.3, max(.01, end - time.monotonic()))); return subprocess.CompletedProcess(cmd, p.returncode, out, err)
            except subprocess.TimeoutExpired:
                check()
                if end is not None and time.monotonic() >= end: raise subprocess.TimeoutExpired(cmd, timeout)
    finally:
        if p.poll() is None: _end(p); p.communicate()
