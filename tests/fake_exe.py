# SPDX-License-Identifier: GPL-3.0-or-later
"""A fake engine the tests can run on any platform: a Python script
that is executable on POSIX, and a .cmd launcher beside it on Windows,
which can't run a script with a #! line (#305)."""
import os, sys


def write_fake_exe(path, body):
    """Write `body` (a Python script) and return the path to run."""
    with open(path, 'w', encoding='utf-8') as f: f.write(body)
    if os.name != 'nt':
        os.chmod(path, 0o755); return path
    with open(path + '.cmd', 'w', encoding='utf-8') as f:
        f.write('@"%s" "%s" %%*\n' % (sys.executable, path))
    return path + '.cmd'
