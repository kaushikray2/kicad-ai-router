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

"""refs #311: cgroup OOM-kill confirmation for SIGKILL naming.

A returncode of -9 says a process died by SIGKILL; it does not
say who sent it. This package sends SIGKILL itself -- the
worker's timeout tree-kill (worker._kill_group), the race
watchdog (pipeline._kill_leg), subprocess.run timeouts -- so a
SIGKILL death may be named "out of memory" only when the
kernel's own accounting confirms an OOM kill: the oom_kill
counter of this process's cgroup (cgroup v2 memory.events)
must have risen between a baseline captured before the
operation and the death. Where the counter is unavailable
(Windows, the desktop, cgroup v1, an unreadable cgroupfs) or
did not rise, the honest wording is "likely out of memory".

The counter is scoped to the whole cgroup (in the backend, the
job container), not to one process: at max_concurrent_jobs 1 a
rise can only be this job's kill; with concurrency raised, a
rise confirms an OOM kill happened in the container during the
operation, not which process it took. The naming surfaces
accept that scope -- the alternative, a bare -9, carries no
information at all.

docker/server.py carries the same probe for the runner surface
(it cannot import this module: the server runs standalone from
docker/, before the plugin tree is located)."""
import os


def oom_kill_count():
    """The oom_kill count of this process's own cgroup, or None.

    Resolves the process's cgroup v2 path from /proc/self/cgroup
    (inside the backend container's cgroup namespace that is
    '/', making the file /sys/fs/cgroup/memory.events) and reads
    the oom_kill line of its memory.events. None wherever any
    step is unavailable -- non-Linux, cgroup v1, masked files.
    """
    try:
        own = None
        with open('/proc/self/cgroup') as f:
            for line in f:
                parts = line.strip().split(':', 2)
                if len(parts) == 3 and parts[0] == '0':
                    own = parts[2]
                    break
        if own is None:
            return None
        path = '/sys/fs/cgroup' + ('' if own == '/' else own) + '/memory.events'
        with open(path) as f:
            for line in f:
                kv = line.split()
                if len(kv) == 2 and kv[0] == 'oom_kill':
                    return int(kv[1])
    except Exception:
        return None
    return None


def oom_confirmed(baseline):
    """True only when the oom_kill counter rose since baseline."""
    if baseline is None:
        return False
    now = oom_kill_count()
    return now is not None and now > baseline


def sigkill_reason(baseline):
    """The parenthetical for a SIGKILL death, confirmation-gated."""
    if oom_confirmed(baseline):
        return 'out of memory: the job exceeded the container memory limit'
    return 'likely out of memory'


def killed_by_sigkill_text(subject, baseline):
    """'<subject> killed by SIGKILL (<reason>)' for a -9 death."""
    return '%s killed by SIGKILL (%s)' % (subject, sigkill_reason(baseline))
