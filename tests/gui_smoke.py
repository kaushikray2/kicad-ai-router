# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs a window test script in its own process, on the current display
or a virtual one."""
import os, shutil, subprocess, sys, time


def run(path, timeout=240):
    import pytest
    pytest.importorskip('pcbnew')
    cmd = [sys.executable, os.path.abspath(path)]
    if not os.environ.get('DISPLAY'):
        if not shutil.which('xvfb-run'): pytest.skip('no DISPLAY and no xvfb-run')
        cmd = ['xvfb-run', '-a'] + cmd
    for _try in range(3):
        r = subprocess.run(cmd, capture_output=True, encoding='utf-8', errors='replace', timeout=timeout)
        if 'wxEntryStart failed' not in r.stderr: break     # wx could not open the virtual display: no test code has run
        time.sleep(2)
    assert r.returncode == 0, (r.stdout + r.stderr)[-1500:]
