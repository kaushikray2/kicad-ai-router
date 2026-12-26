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
"""refs #319: local runs on a Windows or macOS desktop. KiCad's own
Python, kicad-cli and PCB editor are found in its install (nothing is
on PATH there), tool output is read as UTF-8, and an engine that isn't
set up is said plainly before any work starts.
Run: python3 tests/test_desktop_platform.py"""
import json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'ai_router'))
import config, kicad_tools as kt, pipeline

class _Env:
    # A pretend desktop: platform, interpreter, PATH answers.
    def __init__(self, platform, exe, prefix='/none', which=None):
        self.new = (platform, exe, prefix); self.which = which or {}; self.calls = []
    def __enter__(self):
        self.old = (sys.platform, sys.executable, sys.prefix, shutil.which, subprocess.Popen, sys.modules.get('pcbnew'))
        sys.platform, sys.executable, sys.prefix = self.new
        shutil.which = self.which.get; subprocess.Popen = lambda c, **k: self.calls.append(c)
        sys.modules.pop('pcbnew', None)
        return self
    def __exit__(self, *a):
        sys.platform, sys.executable, sys.prefix, shutil.which, subprocess.Popen, pcb = self.old
        if pcb is not None: sys.modules['pcbnew'] = pcb

def _touch(*parts):
    p = os.path.join(*parts); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'w').close(); return p

def _win(tmp):
    b = os.path.join(tmp, 'KiCad', '10.0', 'bin')
    for n in ('kicad-cli.exe', 'python.exe', 'pythonw.exe', 'pcbnew.exe'): _touch(b, n)
    return b

ALIAS = r'C:\Users\u\AppData\Local\Microsoft\WindowsApps\python3.EXE'

def test_01_windows_inside_pcbnew():
    # sys.executable is the PCB editor: running workers with it would
    # open KiCad windows.
    with tempfile.TemporaryDirectory() as tmp:
        b = _win(tmp)
        for exe, prefix in ((os.path.join(b, 'pcbnew.exe'), '/none'), (os.path.join(b, 'pythonw.exe'), '/none'), ('', b), (r'C:\x\pcbnew.exe', os.path.join(b, 'Lib', 'site-packages'))):
            with _Env('win32', exe, prefix, {'python3': ALIAS}) as e:
                assert kt.python_exe() == os.path.join(b, 'python.exe'), exe
                assert kt.kicad_cli() == kt.kicad_cli('kicad-cli') == os.path.join(b, 'kicad-cli.exe')
                assert kt.kicad_cli(r'D:\my\kicad-cli.exe') == r'D:\my\kicad-cli.exe'  # the user's choice wins
                kt.open_board('b.kicad_pcb'); assert e.calls == [[os.path.join(b, 'pcbnew.exe'), 'b.kicad_pcb']]

def test_02_windows_without_kicad_nearby():
    with _Env('win32', r'C:\py\python.exe'): assert kt.python_exe() == r'C:\py\python.exe'
    with _Env('win32', '', which={'python3': ALIAS, 'python': r'C:\py\python.exe'}):
        assert kt.python_exe() == r'C:\py\python.exe' and kt.kicad_cli() == 'kicad-cli'

def test_03_macos():
    with tempfile.TemporaryDirectory() as tmp:
        app = tmp.replace(os.sep, '/') + '/KiCad.app'
        _touch(app, 'Contents/MacOS/kicad-cli'); _touch(app, kt._MAC_PYTHON); os.makedirs(app + '/Contents/Applications/pcbnew.app')
        for exe in (app + '/Contents/MacOS/kicad', app + '/Contents/Applications/pcbnew.app/Contents/MacOS/pcbnew', app + '/' + kt._MAC_PYTHON):
            with _Env('darwin', exe) as e:
                assert kt.python_exe() == app + '/' + kt._MAC_PYTHON and kt.kicad_cli() == app + '/Contents/MacOS/kicad-cli', exe
                kt.open_board('b.kicad_pcb'); assert e.calls == [['open', '-a', app + '/Contents/Applications/pcbnew.app', 'b.kicad_pcb']]
        with _Env('darwin', '/usr/bin/python3') as e:
            kt.open_board('b.kicad_pcb'); assert e.calls == [['open', 'b.kicad_pcb']]

def test_04_linux_is_unchanged():
    with _Env('linux', '/usr/bin/python3', which={'pcbnew': '/usr/bin/pcbnew'}) as e:
        assert kt.python_exe() == '/usr/bin/python3' and kt.kicad_cli() == 'kicad-cli'
        kt.open_board('b.kicad_pcb'); assert e.calls == [['/usr/bin/pcbnew', 'b.kicad_pcb']]
    with _Env('linux', '/usr/bin/pcbnew', which={'python3': '/usr/bin/python3'}): assert kt.python_exe() == '/usr/bin/python3'
    with _Env('linux', '/usr/bin/python3') as e:
        try: kt.open_board('b.kicad_pcb')
        except OSError as x: assert 'xdg-open' in str(x) and not e.calls
        else: raise AssertionError('no error')

def test_05_engine_not_set_is_said_before_any_work():
    assert config.DEFAULTS['tracemaker_path'] == ''
    with tempfile.TemporaryDirectory() as tmp:
        board = _touch(tmp, 'b.kicad_pcb')
        try: pipeline.Pipeline(dict(config.DEFAULTS), board, lambda m: None)
        except pipeline.PipelineError as e: assert 'TraceMaker is not configured' in str(e)
        else: raise AssertionError('no error')
        assert os.listdir(tmp) == ['b.kicad_pcb'], os.listdir(tmp)

def test_06_old_default_path_is_dropped_from_saved_configs():
    saved = config.CONFIG_PATH, config._OLD_TM
    with tempfile.TemporaryDirectory() as tmp:
        try:
            config.CONFIG_PATH = os.path.join(tmp, 'c.json')
            for old, there, want in ((os.path.join(tmp, 'gone'), False, ''), (os.path.join(tmp, 'tm'), True, None)):
                config._OLD_TM = old
                if there: _touch(old)
                with open(config.CONFIG_PATH, 'w') as f: json.dump({'tracemaker_path': old}, f)
                assert config.load()['tracemaker_path'] == (old if want is None else want)
            with open(config.CONFIG_PATH, 'w') as f: json.dump({'tracemaker_path': '/my/tm'}, f)
            assert config.load()['tracemaker_path'] == '/my/tm'
        finally: config.CONFIG_PATH, config._OLD_TM = saved

def test_07_worker_text_is_utf8_whatever_the_code_page():
    # With cp1252, byte 0x81 can't be decoded and the reader dies.
    p = pipeline.Pipeline.__new__(pipeline.Pipeline); p.cfg = {}; p.log = lambda m: None; p._deadline_remaining = lambda: None
    saved = pipeline.WORKER
    with tempfile.TemporaryDirectory() as tmp:
        p.workdir = tmp; pipeline.WORKER = os.path.join(tmp, 'w.py')
        with open(pipeline.WORKER, 'w', encoding='utf-8') as f:
            f.write("import sys, json\nsys.stderr.buffer.write(b'\\x81 raw')\n"
                    "open(sys.argv[-1] + '.t', 'w').write('\\u2126')\n"
                    "print('AIR_RESULT ' + json.dumps({'net': '\\u2126\\u0141 5\\u00b5', 'utf8': sys.flags.utf8_mode}, ensure_ascii=False))\n")
        try: r = p._worker('summary')
        finally: pipeline.WORKER = saved
        assert r == {'net': '\u2126\u0141 5\u00b5', 'utf8': 1}, r

def test_08_no_locale_decoding_left():
    # Tool output read with the system code page is the bug, so no
    # bare text=True in the plugin.
    d = os.path.join(HERE, '..', 'ai_router')
    bad = [f for f in sorted(os.listdir(d)) if f.endswith('.py') and 'text=True' in open(os.path.join(d, f), encoding='utf-8').read()]
    assert not bad, bad

def test_09_the_real_tools_answer():
    # Where KiCad is installed: the Python found has pcbnew, and the
    # kicad-cli found runs.
    if subprocess.run([kt.python_exe(), '-c', 'import pcbnew'], capture_output=True).returncode:
        if 'pytest' in sys.modules: sys.modules['pytest'].skip('no KiCad Python here')
        print('SKIP no KiCad Python here'); return
    out = subprocess.run([kt.kicad_cli(), '--version'], capture_output=True, encoding='utf-8', errors='replace').stdout
    assert out[:1].isdigit(), out

if __name__ == '__main__':
    _fs = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    for _n, _f in _fs: _f(); print('ok', _n)
    print('PASS test_desktop_platform (%d tests)' % len(_fs))
