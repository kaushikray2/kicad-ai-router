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

"""Issue #197: the config page interpolated the engine
provenance (text read from an installed archive's
PROVENANCE.txt -- archive-author-controlled) into innerHTML
unescaped at three sites, although the page's own esc() helper
existed. Provenance must go through prov() (join lines with
' | ' like the dialog, then esc), and the version/sha fields
rendered beside it through esc().

Phase 2 (backend-ui) migration: the new UI (docker/web/) renders
every dynamic string through Alpine x-text, which never parses
HTML -- the structural equivalent of the esc() discipline, kept
here as explicit assertions: prov() still exists and is what the
provenance bindings call, no HTML-binding mechanism exists
anywhere in the new files (no x-html directive, no innerHTML),
and the version fields beside the provenance are x-text too.
Count note: the legacy page wrote the status provenance twice
(loadAll + loadHealthOnly); the reactive UI binds it once.
Run: python3 tests/test_config_page_provenance_esc.py"""
import os, re

ROOT = os.path.join(os.path.dirname(__file__), '..')
HTML = os.path.join(ROOT, 'docker', 'web', 'index.html')
JS = os.path.join(ROOT, 'docker', 'web', 'app.js')

def _src(p):
    with open(p, encoding='utf-8') as f: return f.read()

def test_provenance_never_interpolated_raw():
    html, js = _src(HTML), _src(JS)
    assert 'function prov(' in js
    for src in (html, js):
        assert not re.search(r"\+\s*\(h\.tracemaker_provenance", src), 'raw tracemaker_provenance interpolation remains'
        assert not re.search(r"\+\s*\(v\.provenance", src), 'raw v.provenance interpolation remains'
        # the Alpine-era form of the same rule: nothing dynamic is
        # ever assigned as HTML, in either new file
        assert 'x-html' not in src, 'an HTML-binding directive remains'
        assert 'innerHTML' not in src, 'an innerHTML write remains'
    assert html.count('prov(health.tracemaker_provenance') == 1  # dashboard status card (one reactive binding; the legacy page wrote it in loadAll + loadHealthOnly)
    assert html.count('prov(v.provenance') == 1                  # the installed-versions table
    # the fields rendered beside the provenance are text-bound too
    assert 'x-text="v.version"' in html and 'x-text="health.backend_version || ' in html

def test_prov_joins_lines_without_escaping():
    # Round 16 (#283): the migration paragraph above predates the
    # audit finding -- prov() output reaches the DOM ONLY through
    # x-text, which never parses HTML, so esc() inside prov()
    # DOUBLE-escapes (a literal & rendered as &amp;). The safety
    # intent is unchanged and is what the assertions prove: prov()
    # joins lines and does not escape, its bindings are x-text
    # (test above), and no HTML-binding mechanism exists anywhere
    # in docker/web (test above: no x-html, no innerHTML).
    src = _src(JS)
    m = re.search(r'function prov\(s\)\{[^}]+\}', src)
    assert m, 'prov() missing'
    body = m.group(0)
    assert "' | '" in body and 'esc(' not in body

if __name__ == '__main__':
    test_provenance_never_interpolated_raw()
    test_prov_joins_lines_without_escaping()
    print('config page provenance esc OK')
