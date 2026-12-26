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

"""Section B (#245): .kicad_dru preflight integrity check.

KiCad's .kicad_dru parser accepts `#` comments only and silently
drops rules it cannot parse (e.g. rules annotated with `;`
comments). Before the pipeline copies the .dru into the workdir,
the preflight scans for unbalanced S-expressions, stray top-level
tokens and `;` comments, logging a warning and a `dru_preflight`
ledger entry. It NEVER blocks the run.

Run: python3 tests/test_dru_preflight.py"""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
import pipeline as pl

FIXTURE = os.path.join(os.path.dirname(__file__), '..', 'docker', 'selftest', 'mapone.kicad_pcb')

BAD_SEMICOLON = "(version 1)\n; a lisp-style comment KiCad does not honour\n(rule \"x\" (condition \"A.NetClass == 'Default'\"))\n"
UNBALANCED = "(version 1)\n(rule \"x\" (condition \"A.NetClass == 'Default'\")\n"
STRAY = "(version 1)\nstray_token\n(rule \"x\")\n"
CLEAN = "# a KiCad comment\n(version 1)\n(rule \"semi;colon and (parens) in a string\" (condition \"A.NetClass == 'Default'\"))\n"


def test_semicolon_comment_flagged():
    kinds = [f['kind'] for f in pl.dru_preflight_findings(BAD_SEMICOLON)]
    assert 'semicolon_comment' in kinds, kinds


def test_unbalanced_flagged():
    kinds = [f['kind'] for f in pl.dru_preflight_findings(UNBALANCED)]
    assert 'unbalanced_parens' in kinds, kinds


def test_stray_token_flagged():
    kinds = [f['kind'] for f in pl.dru_preflight_findings(STRAY)]
    assert 'stray_token' in kinds, kinds


def test_clean_dru_no_findings():
    assert pl.dru_preflight_findings(CLEAN) == [], pl.dru_preflight_findings(CLEAN)


def test_bom_is_not_a_finding():
    # #254(b): a UTF-8 BOM at the head of an otherwise clean
    # file is not a stray token.
    assert pl.dru_preflight_findings('\ufeff' + CLEAN) == [], pl.dru_preflight_findings('\ufeff' + CLEAN)
    td = tempfile.mkdtemp()
    p = os.path.join(td, 'x.kicad_dru')
    with open(p, 'wb') as f:
        f.write(b'\xef\xbb\xbf' + CLEAN.encode('utf-8'))
    assert pl.dru_preflight(p) == [], pl.dru_preflight(p)


def _pipeline_with_dru(dru_text):
    td = tempfile.mkdtemp(prefix='dru-preflight-')
    board = os.path.join(td, 'test.kicad_pcb')
    shutil.copy(FIXTURE, board)
    shutil.copy(os.path.splitext(FIXTURE)[0] + '.kicad_pro', os.path.join(td, 'test.kicad_pro'))
    with open(os.path.join(td, 'test.kicad_dru'), 'w') as f:
        f.write(dru_text)
    logs = []
    pipe = pl.Pipeline({'strip_existing': False}, board, logs.append)
    return pipe, logs, td


def test_pipeline_warns_and_ledgers_on_bad_dru():
    pipe, logs, td = _pipeline_with_dru(BAD_SEMICOLON)
    try:
        entries = [e for e in pipe.ledger if e['step'] == 'dru_preflight']
        assert entries, pipe.ledger
        kinds = [f['kind'] for f in entries[0]['data']['findings']]
        assert 'semicolon_comment' in kinds, kinds
        assert any('WARNING' in l and 'kicad_dru' in l for l in logs), logs
        # the copy still happened -- the check surfaces, never blocks
        assert os.path.exists(os.path.join(pipe.workdir, 'input.kicad_dru'))
    finally:
        shutil.rmtree(td, ignore_errors=True)


def test_pipeline_clean_dru_no_entry():
    pipe, logs, td = _pipeline_with_dru(CLEAN)
    try:
        assert not [e for e in pipe.ledger if e['step'] == 'dru_preflight'], pipe.ledger
        assert not any('dru preflight' in l for l in logs), logs
    finally:
        shutil.rmtree(td, ignore_errors=True)


if __name__ == '__main__':
    test_semicolon_comment_flagged()
    test_unbalanced_flagged()
    test_stray_token_flagged()
    test_clean_dru_no_findings()
    test_bom_is_not_a_finding()
    test_pipeline_warns_and_ledgers_on_bad_dru()
    test_pipeline_clean_dru_no_entry()
    print('dru preflight OK')
