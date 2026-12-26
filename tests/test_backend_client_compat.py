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

"""Backend web UI upgrade, Phase 0: the REAL ai_router/backend_client
(the plugin's HTTP client, unmodified) must work end to end against
the live backend server -- health, submit, poll, cancel, result and
sidecar download. The server runs in-process on an ephemeral port
against a temp AIR_DATA_DIR; a fake finished job is fabricated by
dropping a result file into the job dir, exactly where run_job.py
would leave one.
Run: python3 tests/test_backend_client_compat.py"""
import importlib.machinery, importlib.util, os, sys, tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'ai_router'))
TOKEN = 'compat-token-0123456789abcdef0123456789abcdef0123'
_state = {}

def _load(name, path):
    ld = importlib.machinery.SourceFileLoader(name, path)
    sp = importlib.util.spec_from_loader(name, ld)
    m = importlib.util.module_from_spec(sp); ld.exec_module(m)
    return m

def _setup():
    if 'url' in _state: return _state
    data = tempfile.mkdtemp(prefix='air-compat-')
    os.environ['AIR_DATA_DIR'] = data
    srv = _load('air_server_compat', os.path.join(ROOT, 'docker', 'server.py'))
    os.makedirs(os.path.join(data, 'config'), exist_ok=True)
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    client = _load('air_backend_client_compat', os.path.join(ROOT, 'ai_router', 'backend_client.py'))
    _state.update(srv=srv, client=client, url='http://127.0.0.1:%d' % httpd.server_address[1],
                  work=tempfile.mkdtemp(prefix='air-compat-work-'))
    return _state

def test_client_health():
    st = _setup()
    h = st['client'].health(st['url'])
    assert h['ok'] is True and h['backend_version'] == st['srv'].BACKEND_VERSION, h

def test_client_submit_poll_cancel():
    st = _setup()
    board = os.path.join(st['work'], 'compat.kicad_pcb')
    with open(board, 'wb') as f: f.write(b'compat-board-bytes')
    jid = st['client'].submit(st['url'], TOKEN, board, {})
    assert jid and len(jid) == 32, jid
    job = st['client'].get_job(st['url'], TOKEN, jid)
    assert job['status'] == 'queued' and job['board_name'] == 'compat.kicad_pcb', job
    st['client'].cancel(st['url'], TOKEN, jid)  # must not raise
    job = st['client'].get_job(st['url'], TOKEN, jid)
    assert job['status'] == 'cancelled', job

def test_client_download_result_and_sidecars():
    st = _setup()
    board = os.path.join(st['work'], 'dl.kicad_pcb')
    with open(board, 'wb') as f: f.write(b'dl-board-bytes')
    jid = st['client'].submit(st['url'], TOKEN, board, {})
    jd = st['srv'].job_dir(jid)
    with open(os.path.join(jd, 'result.kicad_pcb'), 'wb') as f: f.write(b'routed-result-bytes')
    with open(os.path.join(jd, 'result.kicad_pro'), 'wb') as f: f.write(b'pro-sidecar')
    dest = os.path.join(st['work'], 'out.kicad_pcb')
    out = st['client'].download_result(st['url'], TOKEN, jid, dest)
    assert out == dest and open(dest, 'rb').read() == b'routed-result-bytes'
    pdest = os.path.join(st['work'], 'out.kicad_pro')
    assert st['client'].download_sidecar(st['url'], TOKEN, jid, 'result.pro', pdest) is True
    assert open(pdest, 'rb').read() == b'pro-sidecar'
    ddest = os.path.join(st['work'], 'out.kicad_dru')
    assert st['client'].download_sidecar(st['url'], TOKEN, jid, 'result.dru', ddest) is False  # absent sidecar: False, no raise
    assert not os.path.exists(ddest)

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_client_compat (%d tests)' % len(_fns))
