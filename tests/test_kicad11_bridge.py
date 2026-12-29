# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 7: boards of KiCad 11 reach the KiCad 10 backend converted, and
the plugin for KiCad 11 is complete. KiCad 11 itself is played by a small
script here; the real one was run by hand (docs/kicad11-readiness.md)."""
import base64, json, os, shutil, stat, subprocess, sys, zipfile
import pytest
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'); sys.path.insert(0, ROOT)
from ai_router import backend_client, kicad11, kicad_tools

OLD, NEW = '(kicad_pcb\n\t(version 20260206)\n\t(x))\n', '(kicad_pcb\n\t(version 20261031)\n\t(x))\n'


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """A kicad-cli that does what the test puts into `does`."""
    py = tmp_path / 'fake.py'
    if sys.platform == 'win32':
        exe = tmp_path / 'fake.bat'; exe.write_text('@"%s" "%s" %%*\n' % (sys.executable, py))
    else:
        exe = tmp_path / 'fake'; exe.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, py)); exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(kicad_tools, 'RUNNING_CLI', str(exe))
    return lambda does: py.write_text('import sys\na = sys.argv[1:]\nout, src = a[a.index("--output") + 1], a[-1]\nassert a[:4] == ["pcb", "downgrade", "--target", "10.0"]\n' + does)


def board(tmp_path, text):
    p = tmp_path / 'my board.kicad_pcb'; p.write_text(text, newline='\n'); return str(p)


CONVERT = 'open(out, "w", newline="\\n").write(open(src).read().replace("20261031", "20260206"))\n'


def test_a_kicad10_board_is_sent_as_it_is(tmp_path, cli):
    cli('sys.exit("must not run")\n')
    assert kicad11.board_bytes(board(tmp_path, OLD)) == OLD.encode()


def test_a_kicad11_board_is_sent_converted(tmp_path, cli):
    cli(CONVERT); p = board(tmp_path, NEW); before = sorted(os.listdir(tmp_path))
    sent = backend_client.build_payload(p, {})
    assert base64.b64decode(sent['board_b64']) == OLD.encode() and sent['board_name'] == 'my board.kicad_pcb'
    assert open(p).read() == NEW and sorted(os.listdir(tmp_path)) == before


@pytest.mark.parametrize('does, says', [
    ('print("  [approximate] Ellipse graphics (1): Approximated by a polygon.\\nExport would lose data."); sys.exit(2)\n', 'Ellipse graphics (1): Approximated by a polygon.'),
    ('print("Unknown argument: downgrade"); sys.exit(1)\n', 'could not convert the board for the router (Unknown argument: downgrade)'),
    ('pass\n', 'no message'),                                      # says yes, writes nothing
    ('open(out, "w").write(open(src).read())\n', 'could not convert'),   # says yes, converts nothing
])
def test_a_board_that_would_lose_something_is_not_sent(tmp_path, cli, does, says):
    cli(does)
    with pytest.raises(kicad11.CannotConvert) as e: backend_client.build_payload(board(tmp_path, NEW), {})
    assert says in str(e.value)


def test_no_kicad_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(kicad_tools, 'RUNNING_CLI', str(tmp_path / 'gone'))
    with pytest.raises(kicad11.CannotConvert, match='was not found'): kicad11.board_bytes(board(tmp_path, NEW))


@pytest.mark.parametrize('head, version', [(b'(kicad_pcb (version 20261031) (generator x))', 20261031), (b'\n(kicad_pcb\r\n  (version "20240108")', 20240108),
                                           (b'PCBNEW-BOARD Version 1', 0), (b'', 0)])
def test_file_version(head, version): assert kicad11.file_version(head) == version


def test_kicad10_writes_the_version_we_take_for_its_newest(tmp_path):
    exe = shutil.which(kicad_tools.kicad_cli())
    if not exe: pytest.skip('kicad-cli not on this machine')
    if not subprocess.run([exe, 'version'], capture_output=True, text=True).stdout.startswith('10.'): pytest.skip('not KiCad 10')
    p = str(tmp_path / 'b.kicad_pcb'); shutil.copy(os.path.join(ROOT, 'tests', 'eng_gui_fixture', 'fixture.kicad_pcb'), p)
    r = subprocess.run([exe, 'pcb', 'upgrade', '--force', p], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    with open(p, 'rb') as f: assert kicad11.file_version(f.read(4096)) == kicad11.KICAD10_FILE


def test_package_for_kicad11(tmp_path):
    import build_package
    with zipfile.ZipFile(build_package.build_kicad11(str(tmp_path))) as z:
        names = set(z.namelist()); meta = json.loads(z.read('metadata.json')); plug = json.loads(z.read('plugins/plugin.json'))
        assert 'plugins/__init__.py' not in names   # KiCad 10 would load that one as well
        v = meta['versions'][0]; assert (v['kicad_version'], v['runtime']) == ('11.0', 'ipc')
        for a in plug['actions']:
            for f in [a['entrypoint']] + a['icons-light'] + a['icons-dark']: assert 'plugins/' + f in names, f
        assert {'plugins/ai_router/' + f for f in os.listdir(os.path.join(ROOT, 'ai_router')) if f.endswith('.py')} <= names
        z.extractall(tmp_path / 'x')
    # KiCad takes built packages only, and PyPI has wxPython for newer x86 Linux alone.
    from packaging.requirements import Requirement
    wx = next(Requirement(l.strip()) for l in open(os.path.join(ROOT, 'ipc', 'requirements.txt')) if l.startswith('wxPython'))
    asks = lambda s, v, m: wx.marker.evaluate({'sys_platform': s, 'python_version': v, 'platform_machine': m})
    assert asks('win32', '3.14', 'AMD64') and asks('darwin', '3.14', 'arm64') and asks('linux', '3.13', 'x86_64')
    assert not asks('linux', '3.10', 'x86_64') and not asks('linux', '3.13', 'aarch64')
    # The packaged files load in a Python without pcbnew, and quietly: KiCad shows what a plugin prints as a warning.
    code = 'import sys; sys.modules["pcbnew"] = None; sys.path.insert(0, "."); import main, ai_router.backend_client as b, ai_router.kicad_tools as t; assert not t.has_pcbnew(); assert b.kicad11'
    r = subprocess.run([sys.executable, '-c', code], cwd=tmp_path / 'x' / 'plugins', capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=''))
    assert (r.returncode, r.stdout) == (0, ''), r.stderr[-600:]


def test_kicad_without_its_api_server(monkeypatch):
    """KiCad 11.0.0-rc1 on its first start: the API is ticked, no server runs, and the address it passes on is empty."""
    import importlib.util, types
    monkeypatch.setenv('AIR_IPC', '1')   # main.py sets it; this puts it back afterwards
    spec = importlib.util.spec_from_file_location('k11_main', os.path.join(ROOT, 'ipc', 'main.py')); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    shown = []; wx = types.SimpleNamespace(App=lambda _r: None, MessageBox=lambda text, *a: shown.append(text), OK=1, ICON_ERROR=2)
    kipy, errors = types.ModuleType('kipy'), types.ModuleType('kipy.errors'); errors.ApiError = type('ApiError', (Exception,), {})
    kipy.KiCad = lambda **k: pytest.fail('nothing to connect to')
    for n, mod in (('wx', wx), ('kipy', kipy), ('kipy.errors', errors)): monkeypatch.setitem(sys.modules, n, mod)
    monkeypatch.setenv('KICAD_API_SOCKET', '')
    assert m.main() == 1 and len(shown) == 1 and 'Click OK' in shown[0] and 'not running' in shown[0]


def test_the_backend_refuses_a_kicad11_board():
    import test_backend_api_contract as c
    srv = c._srv(); assert srv.KICAD10_FILE == kicad11.KICAD10_FILE
    for head in (OLD.encode(), NEW.encode(), b'', b'(kicad_pcb (version "20240108")'): assert srv._board_file_version(head) == kicad11.file_version(head)
    code, body, _r, _h = c._req('POST', '/api/runs', {'board_b64': base64.b64encode(NEW.encode()).decode()}, token=c.TOKEN)
    assert code == 400 and 'pcb downgrade' in body['error'], (code, body)
