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

"""Container entrypoint (refs #313): fix /data ownership, drop
privileges, exec the command.

The server runs as airuser, a FIXED uid 1001 (pinned in the
Dockerfile; the production data tree is owned by it). /data is
a host bind mount that typically arrives owned by root or by
the host user, so a fresh deployment's server -- already
dropped to uid 1001 by the old USER directive -- could not
write its own data directory. The container therefore starts
as root: this entrypoint chowns the /data subtrees the server
owns that are not already owned by uid 1001, then drops to
uid 1001 and
execs the server. The server itself never runs as root, and a
fresh data directory works on first start with no host-side
chown. Started as a non-root user (a pinned --user), the
entrypoint skips the fix and execs directly."""
import os, sys

# The privilege drop is shared with the server (the recovery
# CLI drops through the same helper -- docker/privdrop.py);
# load it as a sibling, with the path-based fallback
# server.py uses for auth.py (test loaders exec this file
# with docker/ off sys.path).
try:
    import privdrop as _privdrop
except ImportError:
    import importlib.machinery as _ilm, importlib.util as _ilu
    _ld = _ilm.SourceFileLoader('air_privdrop', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'privdrop.py'))
    _sp = _ilu.spec_from_loader('air_privdrop', _ld)
    _privdrop = _ilu.module_from_spec(_sp); _ld.exec_module(_privdrop)

AIR_UID = _privdrop.AIR_UID
AIR_GID = _privdrop.AIR_GID
drop_privileges = _privdrop.drop_privileges


# (refs #313 review): the only top-level subtrees the server
# itself creates under the data dir -- config (config.json,
# users.json), runs (job dirs), logs (audit.jsonl),
# tracemaker (engine installs), selftest (baselines). The
# ownership fix walks ONLY these: the data dir is a host bind
# mount, and a mis-mounted host path (a home directory, say)
# must never be recursively reassigned to uid 1001 -- that
# cannot be undone.
_OWNED_SUBTREES = ('config', 'runs', 'logs', 'tracemaker', 'selftest')


def _fix_ownership(data_dir, uid=AIR_UID, gid=AIR_GID):
    """Chown the data dir itself and, inside the subtrees the
    server owns (_OWNED_SUBTREES), every entry that is not
    already owned by uid:gid; return how many entries
    changed, or -1 when the fix is REFUSED (the resolved
    path is the filesystem root). Any other top-level entry
    is logged and left untouched. Only what is wrong is
    touched, so a production tree already owned by the uid
    costs one stat walk and no chowns. Symlinks are chowned
    themselves, never followed out of the tree. A missing
    data dir is a no-op (the server creates what it needs at
    startup)."""
    changed = 0
    resolved = os.path.realpath(data_dir)
    if resolved == os.path.abspath(os.sep):
        sys.stderr.write('entrypoint: REFUSING to fix ownership of %r: it resolves to the filesystem root\n' % (data_dir,))
        return -1
    if not os.path.isdir(resolved):
        return 0
    def _one(path):
        nonlocal changed
        st = os.lstat(path)
        if (st.st_uid, st.st_gid) != (uid, gid):
            os.chown(path, uid, gid, follow_symlinks=False)
            changed += 1
    _one(resolved)
    for name in sorted(os.listdir(resolved)):
        path = os.path.join(resolved, name)
        if name not in _OWNED_SUBTREES:
            sys.stderr.write('entrypoint: leaving %s untouched (not a server-owned subtree)\n' % (path,))
            continue
        _one(path)
        if os.path.isdir(path) and not os.path.islink(path):
            for root, dirs, files in os.walk(path):
                for entry in dirs + files:
                    _one(os.path.join(root, entry))
    return changed


def main(argv):
    if len(argv) < 2:
        sys.stderr.write('usage: entrypoint.py CMD [ARGS...]\n')
        return 2
    if os.getuid() == 0:
        if _fix_ownership(os.environ.get('AIR_DATA_DIR', '/data')) < 0:
            return 2  # refused (see _fix_ownership): do not start
        os.environ['HOME'] = '/home/airuser'
        drop_privileges()
    os.execvp(argv[1], argv[1:])
    return 0  # unreachable: execvp replaces the process


if __name__ == '__main__':
    sys.exit(main(sys.argv))
