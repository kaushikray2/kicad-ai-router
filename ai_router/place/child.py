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
"""Runs the programs a placement needs (placer, router, KiCad) and stops
the one that is running when the user stops the placement."""
import contextlib
import subprocess
import threading
import time

_here = threading.local()


class Cancelled(Exception):
    """The user stopped the placement."""


@contextlib.contextmanager
def stopping(cancelled):
    """Within it, run() of this thread asks `cancelled` while it waits."""
    old = getattr(_here, 'ask', None); _here.ask = cancelled
    try: yield
    finally: _here.ask = old


def run(cmd, timeout, env=None):
    """subprocess.run with the output captured as text."""
    ask = getattr(_here, 'ask', None); end = time.monotonic() + timeout
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8', errors='replace', env=env)
    try:
        while True:
            try: out, err = p.communicate(timeout=min(.3, max(.01, end - time.monotonic()))); return subprocess.CompletedProcess(cmd, p.returncode, out, err)
            except subprocess.TimeoutExpired:
                if ask and ask(): raise Cancelled('stopped')
                if time.monotonic() >= end: raise subprocess.TimeoutExpired(cmd, timeout)
    finally:
        if p.poll() is None: p.kill(); p.communicate()
