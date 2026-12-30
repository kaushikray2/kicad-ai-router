# SPDX-License-Identifier: GPL-3.0-or-later
"""The backend's placement jobs: POST /api/place, their options, who may
send one, and the runner's result files."""
import base64, json, os, sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, os.path.join(ROOT, 'docker'), HERE]
import test_backend_api_contract as api
from fake_exe import write_fake_exe
from place_samples import FULL, PLACER
from ai_router import backend_client
from ai_router.place import gate
import run_job

b64 = lambda s: base64.b64encode(s.encode()).decode()


@pytest.fixture
def srv(monkeypatch):
    s = api._srv(); monkeypatch.setattr(s, 'tm_can_place', lambda cfg: True); return s


def post(body, token=api.TOKEN, path='/api/place'):
    import http.client
    c = http.client.HTTPConnection('127.0.0.1', api._state['port'], timeout=20)
    c.request('POST', path, json.dumps(body), dict({'Content-Type': 'application/json'}, **({'Authorization': 'Bearer ' + token} if token else {}))); r = c.getresponse(); d = json.loads(r.read() or b'{}'); c.close(); return r.status, d


def test_a_placement_job_is_queued_as_its_own_kind(srv):
    o = {'keep': ['U1'], 'scratch': False, 'tries': 2, 'sizes': {'U1': [7, 7.5, 0, -1]}}; code, d = post({'board_b64': b64('board-p1'), 'intent_b64': b64('{}'), 'options': o}); assert code == 200 and not d['duplicate']
    rec = srv._jobs[d['job_id']]; assert rec['kind'] == 'place' and rec['overrides'] == o and rec['status'] == 'queued'
    assert os.path.isfile(os.path.join(srv.job_dir(d['job_id']), 'input.ai-router-intent.json'))
    assert post({'board_b64': b64('board-p1'), 'intent_b64': b64('{}'), 'options': o})[1]['duplicate']
    assert not post({'board_b64': b64('board-p1'), 'intent_b64': b64('{}')}, path='/api/runs')[1]['duplicate'], 'a route of the same board is another job'


@pytest.mark.parametrize('o,field', [({'mode': 'llm'}, 'options.mode'), ({'full_min': -1}, 'options.full_min'), ({'full_min': True}, 'options.full_min'), ({'full_min': 1441}, 'options.full_min'), ({'keep': 'U1'}, 'options.keep'), ({'sizes': [1]}, 'options.sizes'), ({'sizes': {'U1': [1]}}, 'options.sizes'), ({'sizes': {'U1': [0, 5]}}, 'options.sizes'), ({'sizes': {'U1': [5, '5']}}, 'options.sizes'), ({'sizes': {'U1': [5, 5, 0, 2000]}}, 'options.sizes'), ({'keep': [1]}, 'options.keep'), ({'scratch': 1}, 'options.scratch'), ({'tries': 0}, 'options.tries'), ({'tries': 25}, 'options.tries'), ({'both_sides': 1}, 'options.both_sides'), ({'tries': True}, 'options.tries'), ({'seed': 0}, 'options.seed'), ({'seed': '1'}, 'options.seed')])
def test_options_outside_the_list_are_refused(srv, o, field):
    code, d = post({'board_b64': b64('x'), 'options': o}); assert code == 400 and d['field'] == field


def test_who_may_place_and_an_engine_without_a_placer(srv, monkeypatch):
    assert post({'board_b64': b64('x')}, token=None)[0] == 401 and post({'board_b64': b64('x')}, token='wrong')[0] == 401
    assert post({})[0] == 400 and post({'board_b64': b64('x'), 'options': [1]})[0] == 400
    assert srv._required_role('POST', '/api/place') == 'operator' and srv._required_role('GET', '/api/runs/a/place') == 'viewer' and srv._required_role('GET', '/api/runs/a/place/b') == 'admin'
    monkeypatch.setattr(srv, 'tm_can_place', lambda cfg: False); code, d = post({'board_b64': b64('x')}); assert code == 409 and 'cannot place parts' in d['error']


def test_the_placer_is_recognised_by_what_it_takes(tmp_path, monkeypatch):
    s = api._srv(); monkeypatch.setattr(s, 'tm_exe', lambda v: str(tmp_path / 'tracemaker')); assert not s.tm_can_place({})
    if os.name == 'nt': return                                                      # the backend runs on Linux
    p = write_fake_exe(str(tmp_path / 'tracemaker-place'), '#!/usr/bin/env python3\nprint("--mode")'); assert not s.tm_can_place({})
    os.remove(p); write_fake_exe(str(tmp_path / 'tracemaker-place'), '#!/usr/bin/env python3\nprint("--mode --constraints FILE")'); assert s.tm_can_place({})


def test_the_runner_places_and_leaves_the_usual_files(tmp_path, monkeypatch):
    j = tmp_path / 'job'; j.mkdir(); (j / 'input.kicad_pcb').write_text(FULL, encoding='utf-8'); (j / 'input.kicad_pro').write_text('{}')
    exe = write_fake_exe(str(tmp_path / 'tracemaker-place'), PLACER); (j / 'input.ai-router-intent.json').write_text(json.dumps({'version': 2, 'placement': {'anchors': [{'ref': 'U1'}]}}))
    monkeypatch.setattr(gate, 'drc', lambda *a, **k: {'violations': [], 'unconnected_items': []}); monkeypatch.setattr(gate, 'probe', lambda *a: {'vias': 0, 'length_mm': 1.0}); rec = {}
    run_job.run_place({'placer_path': exe}, str(j), {'tries': 2, 'keep': ['R1']}, lambda **k: rec.update(k))
    assert rec['status'] == 'done' and rec['placement']['tries'] == 2 and rec['placement']['moved'] == 1
    r = json.loads((j / 'place.json').read_text(encoding='utf-8')); assert {a['ref'] for a in r['spec']['anchors']} == {'U1', 'R1'} and r['placed'] == 'result.kicad_pcb' and r['headline'] and isinstance(r['rows'], list)
    assert (j / 'result.kicad_pcb').is_file() and (j / 'result.kicad_pro').is_file()
    run_job.run_place({'placer_path': exe}, str(j), {'tries': 2, 'seed': 11}, rec.update); assert rec['placement']['seed'] in (11, 12)
    got = {}; from ai_router.place import flow; monkeypatch.setattr(flow, 'place', lambda *a, **k: got.update(k) or (_ for _ in ()).throw(KeyError('seen')))
    for o, want in (({}, (0, 0)), ({'full_min': 90}, (flow.FINALS, 5400))):
        with pytest.raises(KeyError): run_job.run_place({}, str(j), o, rec.update)
        assert (got['full'], got['full_s']) == want
    with pytest.raises(RuntimeError, match='options.tries'): run_job.run_place({}, str(j), {'tries': 99}, rec.update)


def test_the_report_is_served_and_the_client_reads_it(srv, tmp_path):
    b = tmp_path / 'b.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); url = 'http://127.0.0.1:%d' % api._state['port']
    jid = backend_client.submit_place(url, api.TOKEN, str(b), {'tries': 1}, intent={'version': 2}); assert srv._jobs[jid]['kind'] == 'place'
    with open(os.path.join(srv.job_dir(jid), 'input.ai-router-intent.json'), encoding='utf-8') as f: assert json.load(f) == {'version': 2}
    import urllib.error
    with pytest.raises(urllib.error.HTTPError): backend_client.get_place(url, api.TOKEN, jid)
    with open(os.path.join(srv.job_dir(jid), 'place.json'), 'w') as f: f.write('{"seed": 1}')
    assert backend_client.get_place(url, api.TOKEN, jid) == {'seed': 1}
    with pytest.raises(RuntimeError, match='options.tries'): backend_client.submit_place(url, api.TOKEN, str(b), {'tries': 50})
