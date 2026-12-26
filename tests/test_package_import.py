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

"""Issue #76: importing the ai_router package (or a pure-Python
module through it) must work in a Python without pcbnew/wx --
__init__.py used to import the KiCad plugin unconditionally, so any
package-style import died with ModuleNotFoundError outside KiCad.
The plugin registration itself must still happen when pcbnew IS
available; that path is exercised by every pcbnew test in the suite.
Pure python (subprocess with pcbnew/wx blocked)."""
import os, shutil, subprocess, sys, tempfile

ROOT = os.path.join(os.path.dirname(__file__), '..')

def test_package_imports_without_pcbnew():
    d = tempfile.mkdtemp()
    for mod in ('pcbnew', 'wx'):
        with open(os.path.join(d, mod + '.py'), 'w') as f:
            f.write("raise ImportError('blocked for test')\n")
    code = ("import sys; sys.path.insert(0, %r); sys.path.insert(0, %r); "
            "import ai_router; import ai_router.config; "
            "print('import-ok', ai_router.config.DEFAULTS['mode'])" % (d, os.path.abspath(ROOT)))
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
    assert r.returncode == 0 and 'import-ok auto' in r.stdout, (r.returncode, r.stdout, r.stderr[-400:])



# #260: importing the package must also be safe in KiCad's
# standalone headless Python, where pcbnew/wx ARE importable
# (so the #76 ImportError path never fires) but no wx
# application is running: register() then hits KiCad's
# PgmOrNull() assert in register_action() -- stderr text on
# wxGTK, a modal dialog that hangs the process on wxMSW (this
# is what hung tests/test_via_on_pad_census.py on Windows; it
# imports the package, unlike the direct worker.py loads most
# tests use). Registration now happens only while a wx app is
# running. Both tests drive a child interpreter: the assert
# text and the registration side effect are import-time
# behaviour, invisible from an already-imported parent.
_ROOT_ABS = os.path.abspath(ROOT)

_BARE_CHILD = "from ai_router import worker\nprint('BARE IMPORT OK')\n"

_APP_CHILD = '''
import sys
import wx
try:
    _app = wx.App()
except Exception as e:
    print('NO_DISPLAY %r' % (e,))
    sys.exit(0)
import pcbnew
_calls = []
pcbnew.ActionPlugin.register = lambda self: _calls.append(self.name)
import ai_router  # noqa: F401
print('REGISTER_CALLS=%d' % len(_calls))
print('REGISTER_NAMES=%r' % (_calls,))
'''


def _require_pcbnew():
    try:
        import pcbnew  # noqa: F401
    except Exception:
        import pytest
        pytest.skip('pcbnew unavailable')


def _skip(reason):
    try:
        import pytest
        pytest.skip(reason)
    except ImportError:
        print('SKIP: %s' % reason)


def _run_child(code, use_xvfb=False):
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join(
        [_ROOT_ABS] + [os.path.abspath(p) for p in sys.path if p])
    cmd = [sys.executable, '-c', code]
    if use_xvfb:
        cmd = ['xvfb-run', '-a'] + cmd
    return subprocess.run(cmd, capture_output=True, text=True,
                          cwd=_ROOT_ABS, env=env, timeout=300)


def test_bare_import_is_assert_free():
    _require_pcbnew()
    cp = _run_child(_BARE_CHILD)
    assert cp.returncode == 0, cp.stderr[-2000:]
    assert 'BARE IMPORT OK' in cp.stdout, cp.stdout
    assert 'PgmOrNull' not in cp.stderr, cp.stderr[-2000:]
    assert 'register_action' not in cp.stderr, cp.stderr[-2000:]


def test_register_fires_with_an_app():
    # The other direction of the #260 guard: while a wx app is
    # running (the PCB Editor case), importing the package must
    # still register the plugin. A recorder stands in for the
    # real register(): KiCad's Pgm singleton exists only inside
    # KiCad's own application, so the real register_action()
    # cannot complete in a test interpreter (with a plain
    # wx.App it raises the same PgmOrNull assert, as an
    # exception, before registering anything).
    _require_pcbnew()
    # Display handling: creating wx.App needs a display on POSIX.
    # With a real display the child runs directly; with DISPLAY
    # unset it runs under xvfb-run when available; with neither,
    # skip -- in a headless CI image wx.App() does not raise, it
    # aborts the child outright ("Unable to access the X
    # Display"), so the child's NO_DISPLAY guard never runs there
    # (CI 46296351642 on the #260 merge: 1 failed / 268 passed).
    have_display = os.name == 'nt' or bool(os.environ.get('DISPLAY'))
    if not have_display and not shutil.which('xvfb-run'):
        _skip('no DISPLAY and no xvfb-run: cannot create wx.App headless')
        return
    cp = _run_child(_APP_CHILD, use_xvfb=not have_display)
    if 'NO_DISPLAY' in cp.stdout:
        _skip('wx.App could not be created (no display)')
        return
    assert cp.returncode == 0, cp.stderr[-2000:]
    assert 'REGISTER_CALLS=1' in cp.stdout, cp.stdout
    assert 'AI Router (LLM orchestrator)' in cp.stdout, cp.stdout


if __name__ == '__main__':
    test_package_imports_without_pcbnew()
    test_bare_import_is_assert_free()
    test_register_fires_with_an_app()
    print('package import OK')
