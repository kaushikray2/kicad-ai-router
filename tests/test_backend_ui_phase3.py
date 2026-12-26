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

"""Backend web UI upgrade, Phase 3: intent-level tests for the new
views (job detail with log streaming + preview, new job, security,
account, about/licenses, the forced password change, the dashboard
gate-trend chart) and for the Chart.js vendoring discipline. Same
style as the migrated config-page tests: the assertions name the
intent (view exists, is wired to its endpoint, role-gated in the
markup) rather than the old page's DOM ids. DOM behaviour in a real
browser is covered by the Phase 4 Playwright suite; the static
routes the views depend on are exercised here against a live
in-process server.
Run: python3 tests/test_backend_ui_phase3.py"""
import hashlib, http.client, importlib.machinery, importlib.util, json, os
import tempfile, threading
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
WEB = os.path.join(ROOT, 'docker', 'web')
HTML = open(os.path.join(WEB, 'index.html'), encoding='utf-8').read()
JS = open(os.path.join(WEB, 'app.js'), encoding='utf-8').read()
NOTICES = open(os.path.join(WEB, 'THIRD_PARTY_NOTICES.md'), encoding='utf-8').read()

def test_new_sections_exist():
    for sec in ('jobdetail', 'newjob', 'security', 'account', 'about'):
        assert "section === '%s'" % sec in HTML, sec
    for sec in ('security', 'account', 'about'):
        assert "go('%s')" % sec in HTML, 'sidebar entry for ' + sec
    assert "section === 'security'" in HTML and "can('admin')" in HTML  # admin-gated in the markup too
    assert "view === 'forcepw'" in HTML  # the forced password change screen

def test_job_detail_wiring():
    assert "openJob(r.id)" in HTML  # jobs list entry point
    assert '/preview.svg' in HTML and '@error="previewErr = true"' in HTML
    assert "'/api/runs/' + detail.id + '/result'" in HTML
    assert "'/api/runs/' + detail.id + '/result.pro'" in HTML
    assert "'/api/runs/' + detail.id + '/result.dru'" in HTML
    assert 'id="jobLog"' in HTML and 'x-model="logFollow"' in HTML
    assert 'detailRaw' in HTML and 'ledgerCols()' in HTML  # ledger table + raw JSON toggle
    assert "/log?offset=' + this.logOffset + '&limit=65536'" in JS  # chunked streaming, follows next_offset
    assert 'this.logOffset = j.next_offset' in JS
    assert "'/api/runs/' + this.detailId" in JS

def test_new_job_wiring():
    assert '@drop.prevent="njDrop($event)"' in HTML
    assert 'accept=".kicad_pcb,.kicad_pro,.kicad_dru"' in HTML
    assert 'njSubmit()' in HTML
    assert '200 * 1024 * 1024' in JS  # client-side check against the server cap
    assert 'j.duplicate' in JS  # the duplicate flag is surfaced
    assert 'board_b64: await this.njB64(this.njFiles.board)' in JS

def test_security_and_account_wiring():
    for frag in ('/api/users', '/api/sessions/', '/api/token', '/api/audit?limit=100'):
        assert frag in JS, frag
    assert 'id="rotateModal"' in HTML and "rotateText !== 'ROTATE'" in HTML  # typed confirmation
    assert 'id="userPwModal"' in HTML and 'reset-password' in JS  # reset sets must_change_pw server-side
    assert 'x-model="hostsText"' in HTML and 'x-model="legacyChoice"' in HTML
    assert 'allowed_hosts: hosts' in JS and 'legacy_token_login: lv' in JS
    assert 'doPasswordInline()' in HTML  # account page change form
    assert 'routeAfterAuth' in JS and "this.view = 'forcepw'" in JS  # forced flow routing

def test_about_and_notices_wiring():
    assert 'GPL-3.0-or-later' in HTML and 'github.com/kaushikray2/kicad-ai-router' in HTML
    assert '/static/THIRD_PARTY_NOTICES.md' in JS  # fetched as text, rendered via x-text
    assert 'x-text="notices ||' in HTML

def test_chartjs_vendoring():
    assert 'Chart.js \u2014 4.4.7 \u2014 MIT' in NOTICES
    p = os.path.join(WEB, 'vendor', 'chartjs', 'chart.umd.js')
    h = hashlib.sha256(open(p, 'rb').read()).hexdigest()
    assert h in NOTICES, 'chart.umd.js sha256 not recorded in THIRD_PARTY_NOTICES.md'
    assert h == '2812cb8825fdc57469eb2f7bb055e9429244e599920511ee477e828499b632cb', h
    lic = open(os.path.join(WEB, 'vendor', 'chartjs', 'LICENSE'), encoding='utf-8').read()
    assert 'MIT License' in lic
    assert hashlib.sha256(open(os.path.join(WEB, 'vendor', 'chartjs', 'LICENSE'), 'rb').read()).hexdigest() in NOTICES
    assert '/static/vendor/chartjs/chart.umd.js' in HTML  # loaded, deferred, before app.js runs
    assert 'id="gateChart"' in HTML and 'gateTrend()' in JS and 'window.Chart' in JS
    assert 'gate.unconnected_total' in JS  # the trend plots the gate field the jobs API already returns

def test_no_cdn_or_html_binding():
    for base, _dirs, files in os.walk(WEB):
        for f in files:
            src = open(os.path.join(base, f), encoding='utf-8', errors='replace').read()
            assert 'https://cdn' not in src, 'CDN reference in ' + f
    assert 'x-html' not in HTML and 'x-html' not in JS

def test_static_routes_serve_chart_and_notices():
    data = tempfile.mkdtemp(prefix='air-uip3-')
    os.environ['AIR_DATA_DIR'] = data
    ld = importlib.machinery.SourceFileLoader('air_server_uip3', os.path.join(ROOT, 'docker', 'server.py'))
    sp = importlib.util.spec_from_loader('air_server_uip3', ld)
    srv = importlib.util.module_from_spec(sp); ld.exec_module(srv)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    def get(path):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        conn.request('GET', path)
        resp = conn.getresponse(); body = resp.read(); hdrs = dict(resp.getheaders())
        conn.close()
        return resp.status, body, hdrs
    code, body, hdrs = get('/static/vendor/chartjs/chart.umd.js?v=1.12.5')
    assert code == 200 and b'Chart.js' in body[:2000], (code, body[:80])
    assert 'javascript' in hdrs.get('Content-Type', ''), hdrs
    code, body, hdrs = get('/static/THIRD_PARTY_NOTICES.md')
    assert code == 200 and b'Chart.js' in body, (code, body[:80])
    code, _b, _h = get('/static/vendor/chartjs/../../server.py')
    assert code in (403, 404), code  # the traversal guard still holds
    httpd.shutdown()

if __name__ == '__main__':
    _fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_')]
    for _n, _f in _fns:
        _f(); print('ok', _n)
    print('PASS test_backend_ui_phase3 (%d tests)' % len(_fns))
