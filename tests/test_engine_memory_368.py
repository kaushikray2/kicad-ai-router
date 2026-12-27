# SPDX-License-Identifier: GPL-3.0-or-later
"""#368: the engine's memory of earlier runs is off unless asked for, and
the record says whether it was really used."""
import os, sqlite3, sys, time
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [ROOT, os.path.join(ROOT, 'docker')]
from ai_router import config, engine_run as er, pipeline as pl, ui_model

ON = {'engine_memory': True}


def test_off_unless_asked_for():
    assert config.DEFAULTS['engine_memory'] is False
    for kw in ({}, {'relax': True}, {'open_only': False}):
        assert '--no-kb' in er.route_flags(dict(config.DEFAULTS), 40000000, **kw)
        assert '--no-kb' not in er.route_flags(ON, 40000000, **kw)
    # a Reproducible run: the engine leaves its memory alone by itself
    both = dict(ON, deterministic=True)
    assert er.route_flags(both, 9) == er.route_flags({'deterministic': True}, 9) == ['--work', '9', '--deterministic']
    assert er.memory_state(both, True, 0) == 'off'


def _db(path, created=None):
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE runs(id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP)')
    if created == 'now': db.execute('INSERT INTO runs(id) VALUES(1)')
    elif created: db.execute('INSERT INTO runs(created) VALUES(?)', (created,))
    db.commit(); db.close()


def test_used_means_the_engine_left_a_row(tmp_path):
    t = time.time() - 1; p = lambda n: str(tmp_path / n)
    _db(p('new #1.sqlite'), 'now'); _db(p('old.sqlite'), '2020-01-01 00:00:00'); _db(p('empty.sqlite')); open(p('junk.sqlite'), 'w').write('no database')
    assert er.memory_state(ON, True, t, p('new #1.sqlite')) == 'used'
    for f in ('old.sqlite', 'empty.sqlite', 'junk.sqlite', 'missing.sqlite'):
        assert er.memory_state(ON, True, t, p(f)) == 'not_confirmed', f   # the engine says kb_used all the same
    assert not os.path.exists(p('missing.sqlite')), 'looking must not create it'
    assert er.memory_state(ON, False, t, p('new #1.sqlite')) == 'not_confirmed'
    assert er.memory_state({}, True, t, p('new #1.sqlite')) == 'off'


def test_the_file_is_where_the_engine_puts_it(monkeypatch):
    monkeypatch.setenv('HOME', '/h'); monkeypatch.delenv('XDG_DATA_HOME', raising=False)
    assert er.memory_path().replace(os.sep, '/') == '/h/.local/share/tracemaker/kb.sqlite'
    monkeypatch.setenv('XDG_DATA_HOME', '/x')
    assert er.memory_path().replace(os.sep, '/') == '/x/tracemaker/kb.sqlite'


def test_one_use_is_enough_for_the_job():
    p = pl.Pipeline.__new__(pl.Pipeline); said = []; p.log = said.append; p.engine_memory = None
    for s, want in ((None, None), ('off', 'off'), ('not_confirmed', 'not_confirmed'), ('used', 'used'), ('off', 'used'), (None, 'used')):
        p._note_memory(s); assert p.engine_memory == want
    assert len(said) == 2 and 'left no trace' in said[0] and 'used' in said[1]


def test_the_backend_takes_it_and_records_it():
    import run_job as rj, job_policy, inspect
    assert rj.build_cfg({}, {}, '/tm')['engine_memory'] is False
    assert rj.build_cfg({'engine_memory': True}, {}, '/tm')['engine_memory'] is True
    assert rj.build_cfg({'engine_memory': 'no'}, {}, '/tm')['engine_memory'] is False
    assert 'engine_memory' in job_policy.OVERRIDE_KEYS and 'engine_memory' in ui_model.OVERRIDE_KEYS
    assert "engine_memory=res.get('engine_memory')" in inspect.getsource(rj.main)
    for f, n in (('docker/server.py', 3), ('docker/web/app.js', 2), ('docker/config_page.html', 2), ('docker/web/index.html', 1)):
        assert open(os.path.join(ROOT, f), encoding='utf-8').read().count('engine_memory') >= n, f
