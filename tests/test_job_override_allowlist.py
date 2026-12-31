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

"""#335: a submitted job's overrides are untrusted input. Only the
keys the plugin dialog sends (plus the documented time_limit_s) are
accepted, LLM mode needs an admin's permission, and every numeric key
that stays overridable is clamped.
Tests are order-dependent (one live in-process server) and carry
numeric prefixes so pytest and the standalone runner agree.
Run: python3 tests/test_job_override_allowlist.py"""
import base64, http.client, importlib.machinery, importlib.util, json, os
import sys, tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
for _p in (os.path.join(ROOT, 'docker'), os.path.join(ROOT, 'ai_router')):
    if _p not in sys.path: sys.path.insert(0, _p)
import backend_client, config, run_job, ui_model

TOKEN = 'override-token-0123456789abcdef0123456789abcdef0'
PW = 'override password 1'
_state = {'n': 0, 'sessions': {}}

def _load_server(data, name):
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, 'docker', 'server.py'))
    srv = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, ld)); ld.exec_module(srv)
    for d in ('config', 'selftest', 'runs', 'tracemaker'): os.makedirs(os.path.join(data, d), exist_ok=True)
    return srv

def _srv():
    if 'srv' in _state: return _state['srv']
    data = tempfile.mkdtemp(prefix='air-ovr-')
    srv = _load_server(data, 'air_server_ovr')
    cfg = srv.default_config(); cfg['auth_token'] = TOKEN; srv.save_config(cfg)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _state.update(srv=srv, port=httpd.server_address[1], data=data)
    return srv

def _req(method, path, body=None, token=None, who=None):
    _srv()
    headers = {'Content-Type': 'application/json'}
    if token: headers['Authorization'] = 'Bearer ' + token
    if who: headers['Cookie'], headers['X-AIR-CSRF'] = _state['sessions'][who]
    conn = http.client.HTTPConnection('127.0.0.1', _state['port'], timeout=60)
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
    resp = conn.getresponse(); raw = resp.read(); hdrs = dict(resp.getheaders()); conn.close()
    return resp.status, (json.loads(raw) if raw else None), hdrs

def _submit(overrides, **kw):
    _state['n'] += 1
    board = base64.b64encode(b'override-board-%d' % _state['n']).decode()
    if not kw: kw = {'token': TOKEN}
    code, body, _h = _req('POST', '/api/runs', {'board_b64': board, 'board_name': 'o.kicad_pcb', 'overrides': overrides}, **kw)
    return code, body

def _jobs_count():
    return len(_srv()._jobs)

def _keep_session(who, code, body, hdrs):
    assert code == 200, (code, body)
    _state['sessions'][who] = (hdrs['Set-Cookie'].split(';')[0], body['csrf'])

def _save_routing(who, **routing):
    code, body, _h = _req('POST', '/api/config', {'routing': routing}, who=who)
    return code, body

def test_01_plugin_payload_is_accepted():
    # Contract: exactly what the dialog builds from the shipped
    # defaults, and from a config with every run action switched on.
    _srv()
    full = dict(config.DEFAULTS, deterministic=True, route_open_only=True,
                pair_negotiate=True, layer_cost='In1.Cu=10', max_tool_calls=60)
    for cfg in (config.DEFAULTS, full):
        payload = ui_model.build_overrides(cfg)
        assert set(payload) == set(ui_model.OVERRIDE_KEYS), payload
        code, body = _submit(payload)
        assert code == 200 and body['job_id'], (code, body)

def test_02_documented_time_limit_is_accepted():
    code, body = _submit({'time_limit_s': 600})
    assert code == 200, (code, body)

def test_02b_a_retired_key_is_taken_and_dropped():
    # plugins up to 1.13.0 send finish_rip_walls with every job
    import job_policy
    code, body = _submit({'finish_rip_walls': False, 'max_passes': 2})
    assert code == 200, (code, body)
    assert job_policy.accepted_overrides({'finish_rip_walls': True, 'max_passes': 2}) == {'max_passes': 2}

def test_03_other_keys_are_refused_by_name():
    n = _jobs_count()
    for key, val in (('fix_violations', False), ('pour_skeleton', False), ('reroute_window_cap', 4),
                     ('portfolio_workers', 64), ('request_timeout_s', 86400), ('engine_portfolio', 'krt'),
                     ('work', 1000), ('endpoint', 'http://evil'), ('api_key', 'x'),
                     ('tracemaker_path', '/bin/sh'), ('allow_llm_jobs', True), ('no_such_key', 1)):
        code, body = _submit({'max_passes': 2, key: val})
        assert code == 400 and key in body['error'], (key, code, body)
        assert body['field'] == 'overrides.' + key, body
    assert _jobs_count() == n, 'a refused submission must not create a job'

def test_04_long_key_is_not_echoed_whole():
    code, body = _submit({'k' * 5000: 1})
    assert code == 400 and len(json.dumps(body)) < 700, (code, len(json.dumps(body)))

def test_05_mode_must_be_auto_or_llm():
    for bad in ('LLM', 'agent', '', None, 1, ['llm'], {'a': 1}):
        code, body = _submit({'mode': bad})
        assert code == 400 and body['field'] == 'overrides.mode', (bad, code, body)

def test_06_llm_is_refused_by_default():
    assert _srv().default_config()['routing']['allow_llm_jobs'] is False
    n = _jobs_count()
    code, body = _submit({'mode': 'llm'})
    assert code == 403 and 'LLM' in body['error'] and 'admin' in body['error'], (code, body)
    assert _jobs_count() == n
    code, body = _submit({'mode': 'auto'})
    assert code == 200, (code, body)

def test_07_only_an_admin_can_allow_llm_jobs():
    _srv()
    _keep_session('root', *_req('POST', '/auth/setup', {'token': TOKEN, 'username': 'root', 'password': PW}))
    code, body, _h = _req('POST', '/api/users', {'username': 'oper', 'password': PW, 'role': 'operator'}, who='root')
    assert code in (200, 201), (code, body)
    code, body, hdrs = _req('POST', '/auth/login', {'username': 'oper', 'password': PW})
    _keep_session('oper', code, body, hdrs)
    if body.get('must_change_pw'):
        code, body, hdrs = _req('POST', '/auth/password', {'current': PW, 'new': PW + '2'}, who='oper')
        assert code == 200, (code, body)
        code, body, hdrs = _req('POST', '/auth/login', {'username': 'oper', 'password': PW + '2'})
        _keep_session('oper', code, body, hdrs)
    code, body = _save_routing('oper', max_passes=3)
    assert code == 200, (code, body)       # operators keep the rest of the form
    code, body = _save_routing('oper', allow_llm_jobs=True)
    assert code == 403, (code, body)
    # An operator must not reach LLM through the default mode either.
    code, body = _save_routing('oper', mode='llm')
    assert code == 400 and body['field'] == 'routing.mode', (code, body)
    code, body = _submit({'mode': 'llm'}, who='oper')
    assert code == 403, (code, body)
    code, body = _save_routing('root', allow_llm_jobs='yes')
    assert code == 400 and body['field'] == 'routing.allow_llm_jobs', (code, body)

def test_08_llm_works_once_an_admin_allows_it():
    code, body = _save_routing('root', allow_llm_jobs=True)
    assert code == 200, (code, body)
    code, body, _h = _req('GET', '/api/config', who='oper')
    assert body['routing']['allow_llm_jobs'] is True, body
    assert _submit({'mode': 'llm'})[0] == 200
    assert _save_routing('oper', mode='llm')[0] == 200
    # Withdrawing it while the saved default is LLM would refuse
    # every job, so the save itself is refused.
    code, body = _save_routing('root', allow_llm_jobs=False)
    assert code == 400 and body['field'] == 'routing.mode', (code, body)
    code, body = _save_routing('root', allow_llm_jobs=False, mode='auto')
    assert code == 200, (code, body)
    assert _submit({'mode': 'llm'})[0] == 403

def test_09_default_mode_counts_when_the_job_names_none():
    # config.json edited by hand: LLM default, permission withheld.
    srv = _srv(); cfg = srv.load_config()
    cfg['routing'].update(mode='llm', allow_llm_jobs=False); srv.save_config(cfg)
    assert _submit({})[0] == 403
    assert _submit({'mode': 'auto'})[0] == 200
    cfg['routing']['mode'] = 'auto'; srv.save_config(cfg)

def test_10_upgrade_keeps_a_backend_already_set_to_llm():
    old = os.environ.get('AIR_DATA_DIR')
    try:
        for mode, want in (('llm', True), ('auto', False)):
            data = tempfile.mkdtemp(prefix='air-ovr-up-')
            srv = _load_server(data, 'air_server_ovr_up_' + mode)
            cfg = srv.default_config(); cfg['routing'].pop('allow_llm_jobs', None); cfg['routing']['mode'] = mode
            with open(srv.cfg_path(), 'w') as f: json.dump(cfg, f)
            assert srv.load_config()['routing']['allow_llm_jobs'] is want, mode
            with open(srv.cfg_path()) as f: assert json.load(f)['routing']['allow_llm_jobs'] is want, mode
    finally:
        os.environ['AIR_DATA_DIR'] = old

def test_11_runner_drops_keys_outside_the_list():
    # Second line of defence: a status.json that did not come
    # through the submit check.
    import job_policy
    rec = {'overrides': {'max_passes': 2, 'fix_violations': False, 'api_key': 'x'}}
    assert job_policy.accepted_overrides(rec['overrides']) == {'max_passes': 2}
    assert job_policy.accepted_overrides(None) == {} and job_policy.accepted_overrides([1]) == {}

def test_12_runner_checks_the_mode():
    import job_policy
    assert job_policy.checked_mode({}) == 'auto'
    assert job_policy.checked_mode({'mode': 'llm', 'allow_llm_jobs': True}) == 'llm'
    for bad in ({'mode': 'llm'}, {'mode': 'llm', 'allow_llm_jobs': 'yes'}, {'mode': 'agent', 'allow_llm_jobs': True}):
        try: job_policy.checked_mode(bad)
        except ValueError: continue
        raise AssertionError('accepted %r' % bad)

def test_13_every_numeric_override_is_clamped():
    import job_policy
    numeric = [k for k in job_policy.OVERRIDE_KEYS
               if isinstance(config.DEFAULTS[k], (int, float)) and not isinstance(config.DEFAULTS[k], bool)]
    assert sorted(numeric) == ['max_passes', 'max_tool_calls', 'time_limit_s'], numeric
    for key, lo, hi in (('max_passes', 1, 8), ('max_tool_calls', 1, 1000), ('time_limit_s', 0, 86400)):
        for given, want in ((10 ** 9, hi), (-5, lo), (lo + 1, lo + 1)):
            cfg = run_job.build_cfg({key: given}, {}, '/tm'); run_job.apply_clamps(cfg)
            assert cfg[key] == want, (key, given, cfg[key])
    for junk in ('lots', None, [1], float('inf'), float('nan')):
        cfg = {'max_tool_calls': junk}; run_job.apply_clamps(cfg)
        assert 'max_tool_calls' not in cfg, junk     # the orchestrator's own default applies

def test_14_plugin_shows_the_servers_reason():
    _srv(); d = tempfile.mkdtemp(prefix='air-ovr-b-'); p = os.path.join(d, 'b.kicad_pcb')
    with open(p, 'wb') as f: f.write(b'plugin-board')
    try: backend_client.submit('http://127.0.0.1:%d' % _state['port'], TOKEN, p, {'mode': 'llm'})
    except Exception as e: assert '403' in str(e) and 'admin' in str(e), str(e)
    else: raise AssertionError('the submission should be refused')

def test_15_list_matches_the_plugin_the_page_and_the_image():
    import job_policy
    assert set(job_policy.OVERRIDE_KEYS) == set(ui_model.OVERRIDE_KEYS) | {'time_limit_s'}
    read = lambda *p: open(os.path.join(ROOT, *p), encoding='utf-8').read()
    assert 'Allowed keys: %s. ' % ', '.join(job_policy.OVERRIDE_KEYS) in read('docker', 'web', 'index.html')
    assert 'docker/job_policy.py' in read('docker', 'Dockerfile')

def test_16_engine_memory_is_saved_and_checked():
    # #368: off in a new backend, saved by an operator, only true or false
    srv = _srv()
    assert srv.default_config()['routing']['engine_memory'] is False
    code, body, _h = _req('POST', '/api/config', {'routing': {'engine_memory': 'yes'}}, who='oper')
    assert code == 400 and 'engine_memory' in str(body), (code, body)
    for want in (True, False):
        code, body, _h = _req('POST', '/api/config', {'routing': {'engine_memory': want}}, who='oper')
        assert code == 200, (code, body)
        code, body, _h = _req('GET', '/api/config', who='oper')
        assert body['routing']['engine_memory'] is want, body

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_job_override_allowlist (%d tests)' % len(_fns))
