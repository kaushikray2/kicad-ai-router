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

"""Issue #178: the backend config page had no controls for the
Phase 2 run actions (the server accepted both keys since #171)
and never displayed tracemaker_provenance, so an operator could
not enable Reproducible / Finish-this-board from the page nor
tell which engine build a version string actually is (#173).

Phase 2 (backend-ui) migration: the page is now docker/web/
(index.html + app.js, Alpine models instead of getElementById
wiring). The assertions below check the same INTENT against the
new files: the controls exist with their labels, the form model
is populated from the loaded config, the save payload carries
the keys, and both interlocks are wired AND implemented. The
imperative loadAll/loadHealthOnly writes are gone -- one
reactive binding per value replaces them.
Run: python3 tests/test_config_page_controls.py"""
import os

ROOT = os.path.join(os.path.dirname(__file__), '..')
PAGE = open(os.path.join(ROOT, 'docker', 'web', 'index.html'), encoding='utf-8').read()
JS = open(os.path.join(ROOT, 'docker', 'web', 'app.js'), encoding='utf-8').read()
SERVER = open(os.path.join(ROOT, 'docker', 'server.py'), encoding='utf-8').read()

def test_controls_exist():
    assert 'id="rt_det"' in PAGE and 'id="rt_roo"' in PAGE
    assert 'Reproducible run' in PAGE and 'Finish this board' in PAGE
    # the controls are bound to the form model the save path reads
    assert 'x-model="form.det"' in PAGE and 'x-model="form.roo"' in PAGE

def test_load_and_save_wiring():
    # populated from the loaded config on load (was:
    # getElementById('rt_det').checked=!!c.routing.deterministic)
    # (#283): loadConfig reads the defaulted rt object, not
    # c.routing.* -- the assertions follow the fix.
    assert 'this.form.det = !!rt.deterministic;' in JS
    assert 'this.form.roo = !!rt.route_open_only;' in JS
    # sent on save (was: deterministic:document.getElementById(...))
    assert 'deterministic: this.form.det,' in JS
    assert 'route_open_only: this.form.roo' in JS

def test_llm_mode_guards_deterministic():
    # #185: the mode select must drive the same clear+disable the
    # dialog applies -- llm + checked rt_det is the poisoned pair.
    assert 'applyDetState' in JS
    assert '@change="applyDetState()"' in PAGE          # wired to the mode select
    assert "if (this.form.mode === 'llm') { this.form.det = false; }" in JS  # clears
    assert 'id="rt_det"' in PAGE and "form.mode === 'llm'" in PAGE           # disables

def test_finish_disables_strip():
    assert 'applyRooState' in JS
    assert '@change="applyRooState()"' in PAGE          # wired to the roo checkbox
    assert 'if (this.form.roo) { this.form.strip = false; }' in JS  # clears strip
    assert 'id="rt_strip"' in PAGE and 'form.roo' in PAGE                    # disables strip

def test_provenance_displayed():
    assert 'prov(health.tracemaker_provenance' in PAGE   # status card from /health
    assert 'prov(v.provenance' in PAGE                   # per-version, from /api/tracemaker

def test_legacy_page_still_served():
    # Phase 2 keeps the old single-file page reachable at /legacy
    # (ui.legacy_page, default true) while / serves the new UI.
    assert "path == '/legacy'" in SERVER
    legacy = open(os.path.join(ROOT, 'docker', 'config_page.html'), encoding='utf-8').read()
    assert 'id="rt_det"' in legacy  # the old page itself is unchanged

if __name__ == '__main__':
    test_controls_exist(); test_load_and_save_wiring()
    test_finish_disables_strip(); test_provenance_displayed()
    test_legacy_page_still_served()
    print('config page controls OK')
