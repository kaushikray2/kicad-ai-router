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

"""The one privilege drop (refs #313): root -> airuser, uid/gid
1001, shared by the container entrypoint and the server.

The image pins airuser to uid/gid 1001 (Dockerfile). Two
processes start as root and must become airuser before they
touch /data:

- the entrypoint (docker/entrypoint.py), which fixes /data
  ownership and then execs the server;
- the recovery CLI (`server.py user ...`) run by hand through
  `docker exec`, which defaults to root now that the image
  has no USER directive. A root-run CLI rewrote users.json as
  root:root 0600; the server (uid 1001) could not read it,
  #285 failed every login closed, and the next server-side
  account write set the unreadable file aside and lost every
  other account. The CLI therefore drops through this same
  helper before it touches /data.
"""
import os

AIR_UID = 1001
AIR_GID = 1001


def drop_privileges(uid=AIR_UID, gid=AIR_GID):
    """Drop root privileges to uid:gid -- groups first, then
    gid, then uid (uid last: it is the irreversible step).
    Returns True when a drop happened, False when the caller
    is not root (nothing to drop). Platforms without getuid
    have no root to drop from."""
    if not hasattr(os, 'getuid') or os.getuid() != 0:
        return False
    os.setgroups([gid])
    os.setgid(gid)
    os.setuid(uid)
    return True
