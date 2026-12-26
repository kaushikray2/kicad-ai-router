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

"""Backend web UI end-to-end tests (Phase 4, backend-ui) -- DEV ONLY.

Drives the real web UI in headless Chromium (Playwright) against
real docker/server.py subprocesses on temp data dirs. Playwright is
a development dependency only: it is never in the shipped image,
and this file is deliberately NOT named test_*.py so the backend
pytest suite never collects it.

Covered: first-run setup; sign in / sign out; login lockout
(5 failures -> 429, Retry-After); settings save round-trip incl.
both interlocks (LLM mode clears+disables deterministic;
route_open_only clears+disables strip); role enforcement in the
browser (a viewer sees no operator/admin controls and the server
still answers 403 to direct POSTs); the jobs list rendering a
seeded finished job (+ search/filter); the job detail (gate
summary, the overrides table, the ledger, log streaming over the
chunked endpoint, the board preview); the result download; the
light/dark theme toggle; and the two browser-only risks called
out in Phase 3 -- Chart.js sizing when the dashboard canvas sits
inside an Alpine x-show container, and Alpine x-for over the
job-detail overrides object.

Screenshots of every main view in light and dark mode are written
to docs/ui-screenshots/ on every run (they are committed for the
PR). Failure screenshots go to a temp dir, not the repo.

Run:
  pip install -r tests/e2e/requirements.txt
  playwright install chromium
  python3 tests/e2e/run_e2e.py
Exit code 0 iff every scenario passes.
"""
import json, os, re, socket, subprocess, sys, tempfile, time
import urllib.error, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
SERVER = os.path.join(ROOT, 'docker', 'server.py')
SHOTS = os.path.join(ROOT, 'docs', 'ui-screenshots')
FIXTURE_BOARD = os.path.join(ROOT, 'docker', 'selftest', 'mapone.kicad_pcb')
FIXTURE_PRO = os.path.join(ROOT, 'docker', 'selftest', 'mapone.kicad_pro')

RESULTS = []
PAGE_ERRORS = []
# (#281): console errors that report a Content Security Policy
# violation. The final gate fails the run on any of them except
# the explicit allowlist below (library-caused only, each with a
# reason; our own markup must never appear here).
CSP_ERRORS = []
CSP_ALLOWLIST = []

def _console(msg):
    if msg.type == 'error' and 'Content Security Policy' in msg.text:
        CSP_ERRORS.append(msg.text)
FAIL_SHOTS = tempfile.mkdtemp(prefix='air-e2e-failshots-')


def record(name, ok, note=''):
    RESULTS.append((name, ok, note))
    print('[%s] %s%s' % ('PASS' if ok else 'FAIL', name,
                         (' -- ' + note) if note else ''), flush=True)


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]; s.close(); return p


class Server:
    """A real server.py subprocess on a temp AIR_DATA_DIR."""
    def __init__(self, tag, env_extra=None, seed=None):
        self.data = tempfile.mkdtemp(prefix='air-e2e-%s-' % tag)
        if seed: seed(self.data)
        self.port = free_port()
        self.base = 'http://127.0.0.1:%d' % self.port
        env = dict(os.environ)
        env.update({'AIR_DATA_DIR': self.data, 'AIR_PORT': str(self.port),
                    'TRACEMAKER_URL': '', 'PYTHONUNBUFFERED': '1'})
        env.pop('AIR_ADMIN_USER', None); env.pop('AIR_ADMIN_PASSWORD_FILE', None)
        if env_extra: env.update(env_extra)
        self._logf = open(os.path.join(tempfile.gettempdir(),
                                       'air-e2e-%s-server.log' % tag), 'wb')
        self.proc = subprocess.Popen([sys.executable, SERVER], env=env,
                                     stdout=self._logf, stderr=subprocess.STDOUT)
        self._wait_health()

    def _wait_health(self):
        deadline = time.time() + 90
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(self.base + '/health', timeout=5) as r:
                    if r.status == 200: return
            except Exception: pass
            if self.proc.poll() is not None:
                raise RuntimeError('server exited rc=%s' % self.proc.returncode)
            time.sleep(0.25)
        raise RuntimeError('server did not become healthy')

    def token(self):
        p = os.path.join(self.data, 'config', 'config.json')
        deadline = time.time() + 15
        while time.time() < deadline:
            if os.path.isfile(p):
                try: return json.load(open(p))['auth_token']
                except Exception: pass
            time.sleep(0.2)
        raise RuntimeError('no auth_token in config.json')

    def api(self, method, path, token=None, body=None):
        req = urllib.request.Request(self.base + path, method=method)
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            req.add_header('Content-Type', 'application/json')
        if token: req.add_header('Authorization', 'Bearer ' + token)
        try:
            with urllib.request.urlopen(req, data=data, timeout=30) as r:
                return r.status, json.loads(r.read() or b'{}'), dict(r.headers)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try: parsed = json.loads(raw or b'{}')
            except Exception: parsed = {}
            return e.code, parsed, dict(e.headers)

    def stop(self):
        self.proc.terminate()
        try: self.proc.wait(timeout=10)
        except Exception: self.proc.kill()


# --------------------------------------------------------------- seeding
def _write_job(data, jid, name, created, gate, overrides, log_text,
               ledger=None, board=None, pro=None):
    jd = os.path.join(data, 'runs', jid); os.makedirs(jd)
    rec = {'id': jid, 'kind': 'route', 'status': 'done', 'board_name': name,
           'created': created, 'started': created, 'finished': created,
           'digest': 'e2e' + jid, 'overrides': overrides, 'gate': gate}
    with open(os.path.join(jd, 'status.json'), 'w') as f:
        json.dump(rec, f, indent=1)
    if board is not None:
        open(os.path.join(jd, 'input.kicad_pcb'), 'wb').write(board)
        open(os.path.join(jd, 'result.kicad_pcb'), 'wb').write(board)
    if pro is not None:
        open(os.path.join(jd, 'result.kicad_pro'), 'wb').write(pro)
    open(os.path.join(jd, 'job.log'), 'w').write(log_text)
    if ledger is not None:
        with open(os.path.join(jd, 'ledger.json'), 'w') as f:
            json.dump(ledger, f, indent=1)


def seed_main(data):
    """Three finished jobs: gate values 3/0/1 unconnected (the trend
    chart needs >= 2), one with overrides + a ledger, one with a
    ~160 KB log so the detail view must follow more than one chunk."""
    board = open(FIXTURE_BOARD, 'rb').read()
    pro = open(FIXTURE_PRO, 'rb').read()
    big_log = ''.join('e2e log line %06d routing pass output lorem ipsum\n'
                      % i for i in range(1, 3001))
    _write_job(data, 'e2e00000000000000000000000a1', 'e2e-nomad-rev2.kicad_pcb',
               '2026-11-29 09:15:00',
               {'unconnected_total': 3, 'split_nets': 1, 'violations_total': 5,
                'copper_violations': 2, 'vias': 42, 'wirelength_mm': 1234.5,
                'banned_layer_tracks_delta': 0},
               {'max_passes': 2, 'layer_cost': 'In1.Cu=10'},
               'e2e nomad job log first line\nrouting finished ok\n',
               ledger=[{'step': 1, 'tool': 'route', 'unconnected_total': 9},
                       {'step': 2, 'tool': 'finish_leg', 'unconnected_total': 3}],
               board=board, pro=pro)
    _write_job(data, 'e2e00000000000000000000000a2', 'e2e-mapone.kicad_pcb',
               '2026-11-29 10:15:00',
               {'unconnected_total': 0, 'split_nets': 0, 'violations_total': 0,
                'copper_violations': 0, 'vias': 17, 'wirelength_mm': 321.0,
                'banned_layer_tracks_delta': 0},
               {}, 'e2e mapone job log\nall clean\n', board=board, pro=pro)
    _write_job(data, 'e2e00000000000000000000000a3', 'e2e-hbridge.kicad_pcb',
               '2026-11-29 11:15:00',
               {'unconnected_total': 1, 'split_nets': 0, 'violations_total': 1,
                'copper_violations': 0, 'vias': 8, 'wirelength_mm': 98.25,
                'banned_layer_tracks_delta': 0},
               {}, big_log, board=board, pro=pro)


# --------------------------------------------------------------- browser helpers
def shot(page, name):
    page.screenshot(path=os.path.join(SHOTS, name + '.png'), full_page=True)


def set_theme(page, want):
    cur = page.evaluate("document.documentElement.getAttribute('data-bs-theme')")
    if cur == want: return
    page.get_by_role('button', name=re.compile(r'Switch to (dark|light) theme')).click()
    page.wait_for_function(
        "document.documentElement.getAttribute('data-bs-theme') === '%s'" % want)


def nav(page, label):
    page.get_by_role('button', name=label, exact=True).click()


def section(page, label):
    return page.locator("section[aria-label='%s']" % label)


def sign_out(page):
    page.locator('.dropdown-toggle').click()
    item = page.locator('.dropdown-menu').get_by_role('button', name='Sign out', exact=True)
    item.wait_for(state='visible')
    item.click()
    try:
        page.wait_for_function("() => window.Alpine && Alpine.$data(document.body).view === 'login'", timeout=15000)
    except Exception:
        state = page.evaluate("() => { const d = Alpine.$data(document.body); return {view: d.view, me: d.me && d.me.username, section: d.section}; }")
        raise AssertionError('sign-out did not reach the login view; app state: %r' % (state,))
    page.wait_for_selector('#li_user', state='visible')


# --------------------------------------------------------------- instance A scenarios
def s_setup(expect, page, srv):
    page.goto(srv.base + '/')
    page.wait_for_selector('#su_token', state='visible')
    shot(page, 'setup-light')
    page.fill('#su_token', srv.token())
    page.fill('#su_user', 'e2eadmin')
    page.fill('#su_pw', 'e2e-admin-pass-1')
    page.get_by_role('button', name='Create administrator').click()
    page.wait_for_selector("nav[aria-label='Sections']", state='visible')
    expect(page.locator('.dropdown-toggle')).to_contain_text('e2eadmin')
    return 'first-run setup created the admin and entered the app'


def s_dashboard_chart(expect, page, srv, ext_reqs):
    dash = section(page, 'Dashboard')
    expect(dash.get_by_text('e2e-nomad-rev2.kicad_pcb')).to_be_visible()
    # The Phase 3 risk: the canvas lives inside x-show containers;
    # Chart.js must still size it and hold the trend data.
    page.wait_for_function(
        "() => { const cv = document.getElementById('gateChart'); "
        "const ch = window.Chart && Chart.getChart(cv); "
        "return !!ch && ch.data.datasets[0].data.length === 3; }")
    data = page.evaluate(
        "() => Chart.getChart(document.getElementById('gateChart'))"
        ".data.datasets[0].data")
    assert list(data) == [3, 0, 1], 'trend data %r' % (data,)
    box = page.locator('#gateChart').bounding_box()
    assert box and box['height'] >= 150 and box['width'] >= 300, 'canvas box %r' % (box,)
    assert not ext_reqs, 'external requests: %r' % (ext_reqs[:3],)
    # (#280): the must-change banner must stay hidden for an account
    # without the flag (Bootstrap .d-flex used to defeat its x-show
    # and show it to everyone).
    expect(page.get_by_text('Your password must be changed')).to_be_hidden()
    # (#281): the disk bar is a native <progress> now; its value
    # must be live (the CSP-blocked inline-style bar read 0/empty).
    pval = page.evaluate("() => { const p = document.querySelector('progress'); return p ? p.value : -1; }")
    assert pval > 0, 'disk progress value %r' % (pval,)
    # Hide + re-show the dashboard section: the chart must recover.
    nav(page, 'Jobs'); nav(page, 'Dashboard')
    page.wait_for_function(
        "() => { const cv = document.getElementById('gateChart'); "
        "return !!cv && cv.clientWidth > 300 && cv.clientHeight > 100; }")
    shot(page, 'dashboard-light')
    set_theme(page, 'dark'); shot(page, 'dashboard-dark')
    set_theme(page, 'light')
    return 'chart sized %dx%d, data [3, 0, 1], no external requests' % (
        int(box['width']), int(box['height']))


def s_jobs_list(expect, page, srv):
    nav(page, 'Jobs')
    jobs = section(page, 'Jobs')
    for name in ('e2e-nomad-rev2.kicad_pcb', 'e2e-mapone.kicad_pcb',
                 'e2e-hbridge.kicad_pcb'):
        expect(jobs.get_by_text(name, exact=True)).to_be_visible()
    page.fill('#job_q', 'nomad')
    expect(jobs.get_by_text('1 jobs')).to_be_visible()
    expect(jobs.get_by_text('e2e-mapone.kicad_pcb', exact=True)).to_be_hidden()
    page.fill('#job_q', '')
    expect(jobs.get_by_text('3 jobs')).to_be_visible()
    page.select_option('#job_status', 'done')
    expect(jobs.get_by_text('3 jobs')).to_be_visible()
    page.select_option('#job_status', 'failed')
    expect(jobs.get_by_text('0 jobs')).to_be_visible()
    expect(jobs.get_by_text('No jobs match.')).to_be_visible()
    page.select_option('#job_status', '')
    # (#280): the pager must stay hidden while there is a single
    # page of jobs (same .d-flex/x-show defect as the banner).
    expect(page.locator("nav[aria-label='Jobs pages']")).to_be_hidden()
    shot(page, 'jobs-light')
    set_theme(page, 'dark'); shot(page, 'jobs-dark')
    set_theme(page, 'light')
    return 'seeded jobs render; search + status filter behave'


def s_job_detail(expect, page, srv):
    jobs = section(page, 'Jobs')
    row = jobs.locator('tr', has_text='e2e-nomad-rev2.kicad_pcb')
    row.get_by_role('button', name='details').click()
    det = section(page, 'Job detail')
    expect(det.get_by_role('heading', name='e2e-nomad-rev2.kicad_pcb')).to_be_visible()
    gate = det.locator('tr', has_text='Unconnected').first
    expect(gate).to_contain_text('3')
    # The Phase 3 risk: x-for over the overrides OBJECT must render
    # one row per key with its value.
    ov = det.locator('tr', has_text='max_passes')
    expect(ov).to_contain_text('2')
    ov2 = det.locator('tr', has_text='layer_cost')
    expect(ov2).to_contain_text('In1.Cu=10')
    expect(det.locator('th', has_text='step').first).to_be_visible()
    expect(det.get_by_text('finish_leg').first).to_be_visible()
    det.get_by_role('button', name='Raw JSON').click()
    expect(det.locator('pre.air-pre')).to_contain_text('"finish_leg"')
    det.get_by_role('button', name='Table', exact=True).click()
    expect(page.locator('#jobLog')).to_contain_text('e2e nomad job log first line')
    # Board preview: renders where kicad-cli exists (the zorinbox,
    # the backend image); the graceful error path elsewhere.
    state = page.wait_for_function(
        "() => { const img = document.querySelector(\"img[alt^='Board preview']\"); "
        "if (img && img.naturalWidth > 0) return 'rendered'; "
        "const p = [...document.querySelectorAll('p')].find(e => "
        "e.textContent.includes('Preview unavailable')); "
        "if (p && p.offsetParent !== null) return 'unavailable'; return ''; }")
    shot(page, 'job-detail-light')
    set_theme(page, 'dark'); shot(page, 'job-detail-dark')
    set_theme(page, 'light')
    return 'gate + overrides x-for + ledger + log ok; preview: %s' % state.json_value()


def s_log_streaming(expect, page, srv):
    nav(page, 'Jobs')
    jobs = section(page, 'Jobs')
    row = jobs.locator('tr', has_text='e2e-hbridge.kicad_pcb')
    row.get_by_role('button', name='details').click()
    det = section(page, 'Job detail')
    expect(det.get_by_text('end of log')).to_be_visible(timeout=20000)
    text = page.locator('#jobLog').inner_text()
    assert 'e2e log line 000001' in text, 'first log line missing'
    assert 'e2e log line 003000' in text, 'last log line missing'
    assert len(text) > 100000, 'log view only has %d chars' % len(text)
    return 'followed the chunked endpoint to EOF (%d chars)' % len(text)


def s_download(expect, page, srv):
    nav(page, 'Jobs')
    jobs = section(page, 'Jobs')
    row = jobs.locator('tr', has_text='e2e-mapone.kicad_pcb')
    with page.expect_download() as dl:
        row.get_by_role('link', name=re.compile(r'result')).click()
    download = dl.value
    assert download.suggested_filename == 'e2e-mapone.kicad_pcb', \
        download.suggested_filename
    path = os.path.join(tempfile.mkdtemp(prefix='air-e2e-dl-'), 'result.kicad_pcb')
    download.save_as(path)
    got = open(path, 'rb').read()
    want = open(FIXTURE_BOARD, 'rb').read()
    assert got == want, 'download bytes differ (%d vs %d)' % (len(got), len(want))
    return 'result download: filename + %d bytes identical' % len(got)


def s_settings(expect, page, srv):
    nav(page, 'Settings')
    code, cfg, _h = srv.api('GET', '/api/config', token=srv.token())
    assert code == 200
    want_passes = (cfg.get('routing') or {}).get('max_passes', 4)
    expect(page.locator('#rt_passes')).to_have_value(str(want_passes))
    # Interlock 1: LLM mode clears + disables deterministic.
    page.check('#rt_det')
    expect(page.locator('#rt_det')).to_be_checked()
    page.check('#rt_allow_llm')  # (#335): LLM can be picked only once an admin allows LLM jobs
    page.select_option('#rt_mode', 'llm')
    expect(page.locator('#rt_det')).not_to_be_checked()
    expect(page.locator('#rt_det')).to_be_disabled()
    page.select_option('#rt_mode', 'auto')
    page.uncheck('#rt_allow_llm')
    expect(page.locator('#rt_det')).to_be_enabled()
    # Interlock 2: route_open_only clears + disables strip.
    expect(page.locator('#rt_strip')).to_be_checked()  # shipped default
    page.check('#rt_roo')
    expect(page.locator('#rt_strip')).not_to_be_checked()
    expect(page.locator('#rt_strip')).to_be_disabled()
    page.uncheck('#rt_roo')
    expect(page.locator('#rt_strip')).to_be_enabled()
    # Save round-trip: values persist server-side and across reload.
    page.fill('#rt_passes', '3')
    page.fill('#llm_endpoint', 'http://e2e.invalid:1234/v1')
    page.fill('#llm_key', 'e2e-secret-key')
    page.get_by_role('button', name='Save settings').click()
    expect(page.locator('span[role="status"]').first).to_contain_text('Saved.')
    code, cfg, _h = srv.api('GET', '/api/config', token=srv.token())
    assert cfg['routing']['max_passes'] == 3, cfg['routing']
    assert cfg['llm']['endpoint'] == 'http://e2e.invalid:1234/v1', cfg['llm']
    assert cfg['llm']['api_key_set'] is True, cfg['llm']
    page.reload()
    page.wait_for_selector("nav[aria-label='Sections']", state='visible')
    nav(page, 'Settings')
    expect(page.locator('#rt_passes')).to_have_value('3')
    expect(page.locator('#llm_endpoint')).to_have_value('http://e2e.invalid:1234/v1')
    expect(page.get_by_text('(a key is saved)')).to_be_visible()
    shot(page, 'settings-light')
    set_theme(page, 'dark'); shot(page, 'settings-dark')
    set_theme(page, 'light')
    return 'both interlocks + save round-trip (API-verified, survives reload)'


def s_views_sweep(expect, page, srv):
    checks = [
        ('TraceMaker', 'TraceMaker', 'Pinned sha256'),
        ('Self-test', 'Self-test', 'Self-test (corpus baselines)'),
        ('Security', 'Security', 'e2eadmin'),
        ('Account', 'Account', 'Signed in as'),
        ('About & licenses', 'About and licenses', 'Bootstrap'),
    ]
    for label, sec_label, marker in checks:
        nav(page, label)
        sec = section(page, sec_label)
        expect(sec.get_by_text(marker).first).to_be_visible()
        if label == 'Security':
            # (#289): wait for secLoad to settle -- masked token
            # populated and audit rows rendered -- so the shot
            # does not catch the view mid-load.
            page.wait_for_function(
                "() => { const d = Alpine.$data(document.body); "
                "return !!d.tokenMasked && d.auditEntries.length > 0; }")
        shot(page, label.lower().replace(' & ', '-').replace(' ', '-') + '-light')
    nav(page, 'Jobs')
    page.get_by_role('button', name='New job').click()
    sec = section(page, 'New job')
    expect(sec.get_by_text('Drag & drop')).to_be_visible()
    shot(page, 'new-job-light')
    set_theme(page, 'dark')
    for label, sec_label, _m in checks:
        nav(page, label)
        expect(section(page, sec_label)).to_be_visible()
        if label == 'Security':
            page.wait_for_function(
                "() => { const d = Alpine.$data(document.body); "
                "return !!d.tokenMasked && d.auditEntries.length > 0; }")
        shot(page, label.lower().replace(' & ', '-').replace(' ', '-') + '-dark')
    nav(page, 'Jobs')
    page.get_by_role('button', name='New job').click()
    shot(page, 'new-job-dark')
    set_theme(page, 'light')
    return 'tracemaker/selftest/security/account/about/new-job render, both themes'


def s_logout_login(expect, page, srv):
    sign_out(page)
    expect(section(page, 'Dashboard')).to_be_hidden()
    shot(page, 'login-light')
    page.evaluate("localStorage.setItem('air-theme', 'dark')")
    page.reload(); page.wait_for_selector('#li_user', state='visible')
    shot(page, 'login-dark')
    page.evaluate("localStorage.setItem('air-theme', 'light')")
    page.reload(); page.wait_for_selector('#li_user', state='visible')
    page.fill('#li_user', 'e2eadmin')
    page.fill('#li_pw', 'e2e-admin-pass-1')
    page.get_by_role('button', name='Sign in', exact=True).click()
    page.wait_for_selector("nav[aria-label='Sections']", state='visible')
    code, health, _h = srv.api('GET', '/health')
    expect(page.locator('.navbar-brand').locator('..').locator('.badge').first).to_contain_text('v' + health['backend_version'])
    return 'sign out -> sign-in view (both themes) -> signed back in'


# --------------------------------------------------------------- instance B scenarios (roles)
def _login_with_forced_change(expect, page, username, pw, new_pw):
    page.fill('#li_user', username)
    page.fill('#li_pw', pw)
    page.get_by_role('button', name='Sign in', exact=True).click()
    # Admin-created accounts must change password at first sign-in.
    page.wait_for_selector('#fpw_cur', state='visible')
    page.fill('#fpw_cur', pw)
    page.fill('#fpw_new', new_pw)
    page.get_by_role('button', name='Change password and continue').click()
    page.wait_for_selector("nav[aria-label='Sections']", state='visible')


def s_viewer(expect, page, srv):
    page.goto(srv.base + '/')
    page.wait_for_selector('#li_user', state='visible')
    _login_with_forced_change(expect, page, 'e2eview', 'e2e-viewer-pass',
                              'e2e-viewer-pass-2')
    expect(page.get_by_role('button', name='Security', exact=True)).to_be_hidden()
    nav(page, 'Jobs')
    expect(page.get_by_role('button', name='New job')).to_be_hidden()
    nav(page, 'Settings')
    sec = section(page, 'Settings')
    expect(sec.get_by_text('settings are read-only')).to_be_visible()
    expect(page.locator('#rt_passes')).to_be_disabled()
    expect(page.get_by_role('button', name='Save settings')).to_be_disabled()
    shot(page, 'viewer-settings-light')
    # Server-side enforcement, not just hidden controls: direct
    # POSTs from the viewer's own session must be refused.
    codes = page.evaluate(
        "async () => { const out = {}; "
        "const h = {'Content-Type': 'application/json'}; "
        "let r = await fetch('/api/config', {method: 'POST', credentials: 'same-origin', headers: h, body: JSON.stringify({routing: {max_passes: 2}})}); out.config = r.status; "
        "r = await fetch('/api/runs', {method: 'POST', credentials: 'same-origin', headers: h, body: JSON.stringify({board_b64: 'AAAA', board_name: 'x.kicad_pcb', overrides: {}})}); out.runs = r.status; out.runs_body = (await r.text()).slice(0, 120); "
        "return out; }")
    assert codes['config'] == 403 and codes['runs'] == 403, codes
    return 'viewer: controls hidden/disabled, direct POSTs -> 403/403'


def s_operator(expect, page, srv):
    sign_out(page)
    _login_with_forced_change(expect, page, 'e2eop', 'e2e-operator-pass',
                              'e2e-operator-pass-2')
    expect(page.get_by_role('button', name='Security', exact=True)).to_be_hidden()
    nav(page, 'Jobs')
    expect(page.get_by_role('button', name='New job')).to_be_visible()
    nav(page, 'Settings')
    expect(page.locator('#rt_passes')).to_be_enabled()
    return 'operator: job submit + settings enabled, security hidden'


# --------------------------------------------------------------- instance C scenario (lockout)
def s_lockout(expect, page, srv):
    page.goto(srv.base + '/')
    page.wait_for_selector('#li_user', state='visible')
    for i in range(5):
        page.fill('#li_user', 'lockadmin')
        page.fill('#li_pw', 'wrong-password-%d' % i)
        page.get_by_role('button', name='Sign in', exact=True).click()
        expect(page.get_by_text(re.compile(r'invalid username or password', re.I))).to_be_visible()
    page.fill('#li_user', 'lockadmin')
    page.fill('#li_pw', 'lock-admin-pass-1')
    page.get_by_role('button', name='Sign in', exact=True).click()
    expect(page.get_by_text(re.compile(r'Too many failed attempts'))).to_be_visible()
    code, _j, hdrs = srv.api('POST', '/auth/login',
                             body={'username': 'lockadmin', 'password': 'lock-admin-pass-1'})
    assert code == 429, code
    ra = int(hdrs.get('Retry-After') or hdrs.get('retry-after') or 0)
    assert ra > 0, hdrs
    return '5 failures lock the account; correct password still 429 (Retry-After %ds)' % ra


# --------------------------------------------------------------- runner
def run_scenario(name, fn, page):
    try:
        note = fn()
        record(name, True, note or '')
    except Exception as e:
        record(name, False, '%s: %s' % (type(e).__name__, str(e)[:300]))
        try: page.screenshot(path=os.path.join(FAIL_SHOTS, name + '.png'),
                              full_page=True)
        except Exception: pass


def main():
    from playwright.sync_api import sync_playwright, expect
    expect.set_options(timeout=10000)
    os.makedirs(SHOTS, exist_ok=True)
    servers = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            # ---- instance A: setup + the full app as admin
            srvA = Server('main', seed=seed_main); servers.append(srvA)
            ctxd = browser.new_context(viewport={'width': 1440, 'height': 950})
            ctxd.add_init_script(
                "try { localStorage.setItem('air-theme', 'dark'); } catch (e) {}")
            pd = ctxd.new_page(); pd.goto(srvA.base + '/')
            pd.wait_for_selector('#su_token', state='visible')
            shot(pd, 'setup-dark'); ctxd.close()
            ctx = browser.new_context(viewport={'width': 1440, 'height': 950},
                                      accept_downloads=True)
            page = ctx.new_page()
            page.on('pageerror', lambda e: PAGE_ERRORS.append(str(e)))
            page.on('console', _console)
            ext_reqs = []
            def _track(r):
                if not (r.url.startswith(srvA.base) or r.url.startswith('data:')
                        or r.url.startswith('blob:')):
                    ext_reqs.append(r.url)
            page.on('request', _track)
            run_scenario('setup-first-run', lambda: s_setup(expect, page, srvA), page)
            run_scenario('dashboard-gate-chart', lambda: s_dashboard_chart(expect, page, srvA, ext_reqs), page)
            run_scenario('jobs-list-seeded', lambda: s_jobs_list(expect, page, srvA), page)
            run_scenario('job-detail', lambda: s_job_detail(expect, page, srvA), page)
            run_scenario('job-log-streaming', lambda: s_log_streaming(expect, page, srvA), page)
            run_scenario('result-download', lambda: s_download(expect, page, srvA), page)
            run_scenario('settings-interlocks-roundtrip', lambda: s_settings(expect, page, srvA), page)
            run_scenario('views-sweep', lambda: s_views_sweep(expect, page, srvA), page)
            run_scenario('logout-login', lambda: s_logout_login(expect, page, srvA), page)
            ctx.close()
            # ---- instance B: env-bootstrapped admin + role accounts
            pwdir = tempfile.mkdtemp(prefix='air-e2e-pw-')
            pwfile = os.path.join(pwdir, 'admin.pw')
            open(pwfile, 'w').write('root-admin-pass-1\n'); os.chmod(pwfile, 0o600)
            srvB = Server('roles', env_extra={'AIR_ADMIN_USER': 'rootadmin',
                                              'AIR_ADMIN_PASSWORD_FILE': pwfile})
            servers.append(srvB)
            tokB = srvB.token()
            for uname, pw_, role in (('e2eop', 'e2e-operator-pass', 'operator'),
                                     ('e2eview', 'e2e-viewer-pass', 'viewer')):
                code, j, _h = srvB.api('POST', '/api/users', token=tokB,
                                       body={'username': uname, 'password': pw_, 'role': role})
                assert code in (200, 201), (code, j)
            ctxB = browser.new_context(viewport={'width': 1440, 'height': 950})
            pageB = ctxB.new_page()
            pageB.on('pageerror', lambda e: PAGE_ERRORS.append(str(e)))
            pageB.on('console', _console)
            run_scenario('viewer-restrictions', lambda: s_viewer(expect, pageB, srvB), pageB)
            run_scenario('operator-access', lambda: s_operator(expect, pageB, srvB), pageB)
            ctxB.close()
            # ---- instance C: login lockout (own instance: the
            # throttle also keys on client IP)
            pwfile2 = os.path.join(pwdir, 'admin2.pw')
            open(pwfile2, 'w').write('lock-admin-pass-1\n'); os.chmod(pwfile2, 0o600)
            srvC = Server('lock', env_extra={'AIR_ADMIN_USER': 'lockadmin',
                                             'AIR_ADMIN_PASSWORD_FILE': pwfile2})
            servers.append(srvC)
            ctxC = browser.new_context(viewport={'width': 1440, 'height': 950})
            pageC = ctxC.new_page()
            pageC.on('pageerror', lambda e: PAGE_ERRORS.append(str(e)))
            pageC.on('console', _console)
            run_scenario('login-lockout', lambda: s_lockout(expect, pageC, srvC), pageC)
            ctxC.close()
            browser.close()
    finally:
        for s in servers: s.stop()
    _csp_bad = [t for t in CSP_ERRORS if not any(a in t for a in CSP_ALLOWLIST)]
    record('no-csp-violations', not _csp_bad,
           ('%d CSP violations, first: %s' % (len(_csp_bad), _csp_bad[0][:200])) if _csp_bad else 'no CSP violations in console (%d allowlisted)' % (len(CSP_ERRORS) - len(_csp_bad)))
    record('no-page-errors', not PAGE_ERRORS,
           ('%d page errors, first: %s' % (len(PAGE_ERRORS), PAGE_ERRORS[0][:160])) if PAGE_ERRORS else 'no uncaught page errors in any instance')
    bad = [r for r in RESULTS if not r[1]]
    print('e2e: %d/%d scenarios passed' % (len(RESULTS) - len(bad), len(RESULTS)))
    if PAGE_ERRORS:
        print('page errors seen: %r' % (PAGE_ERRORS[:5],))
    if bad: print('failure screenshots in %s' % FAIL_SHOTS)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
