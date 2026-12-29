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

"""Finds KiCad's own programs on the desktop (refs #319).

A standard Windows or macOS install puts nothing on PATH, and inside
KiCad sys.executable can be pcbnew itself, not a Python. So look in the
install this code is running in. On Linux everything is on PATH and
the behaviour is unchanged.
"""
import importlib.util, os, shutil, subprocess, sys

_MAC_PYTHON = 'Contents/Frameworks/Python.framework/Versions/Current/bin/python3'


RUNNING_CLI = None   # kicad-cli of the KiCad that started us, set by the KiCad 11 plugin


def has_pcbnew():
    """Can this Python load pcbnew? Not in KiCad 11, so no local runs there."""
    if 'pcbnew' in sys.modules: return sys.modules['pcbnew'] is not None
    return importlib.util.find_spec('pcbnew') is not None


def _hints():
    # base_prefix: KiCad 11 runs a plugin in a virtual environment.
    return [h for h in (RUNNING_CLI, sys.executable, sys.prefix, sys.base_prefix, getattr(sys.modules.get('pcbnew'), '__file__', None)) if h]


def _windows_bin():
    # The nearest folder at or above a hint that holds kicad-cli.exe.
    for h in _hints():
        d = os.path.abspath(h)
        for _ in range(6):
            if os.path.isfile(os.path.join(d, 'kicad-cli.exe')): return d
            d = os.path.dirname(d)
    return None


def _mac_bundle():
    # The outermost .app: pcbnew.app sits inside KiCad.app.
    for h in _hints():
        i = h.find('.app/Contents')
        if i > 0 and os.path.isfile(h[:i + 4] + '/Contents/MacOS/kicad-cli'): return h[:i + 4]
    return None


def _is_python(exe):
    return os.path.basename(exe or '').lower().startswith('python')


def python_exe():
    """The Python to run worker children with: one that has pcbnew."""
    cand = None
    if sys.platform == 'win32':
        b = _windows_bin(); cand = b and os.path.join(b, 'python.exe')
    elif sys.platform == 'darwin':
        b = _mac_bundle(); cand = b and b + '/' + _MAC_PYTHON
    if cand and os.path.isfile(cand): return cand
    if _is_python(sys.executable): return sys.executable
    # The Microsoft Store alias answers to "python3" but isn't one.
    for name in ('python3', 'python'):
        p = shutil.which(name)
        if p and 'windowsapps' not in p.lower(): return p
    return sys.executable


def kicad_cli(configured=None):
    """The configured kicad-cli. Left at its default on Windows or
    macOS, the one in the running KiCad's install, else PATH."""
    name = configured or 'kicad-cli'
    if name != 'kicad-cli': return name
    if RUNNING_CLI: return RUNNING_CLI
    if sys.platform == 'win32':
        b = _windows_bin()
        if b: return os.path.join(b, 'kicad-cli.exe')
    elif sys.platform == 'darwin':
        b = _mac_bundle()
        if b: return b + '/Contents/MacOS/kicad-cli'
    return name


def child_env():
    """Environment for our own Python children: UTF-8 for their files
    and pipes, whatever the system code page is."""
    return dict(os.environ, PYTHONUTF8='1')


def open_board(path):
    """Open a board in the PCB editor. Raises OSError if nothing can."""
    if sys.platform == 'win32':
        # The same KiCad version, not whichever one owns the file type.
        b = _windows_bin(); exe = b and os.path.join(b, 'pcbnew.exe')
        if exe and os.path.isfile(exe): subprocess.Popen([exe, path])
        else: os.startfile(path)
    elif sys.platform == 'darwin':
        b = _mac_bundle(); app = b and b + '/Contents/Applications/pcbnew.app'
        subprocess.Popen(['open', '-a', app, path] if app and os.path.isdir(app) else ['open', path])
    else:
        exe = shutil.which('pcbnew') or shutil.which('xdg-open')
        if not exe: raise OSError('neither pcbnew nor xdg-open was found')
        subprocess.Popen([exe, path])
