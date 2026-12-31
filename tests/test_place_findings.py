# SPDX-License-Identifier: GPL-3.0-or-later
"""What the outside review of the placement code found (2026-12-31), F1 to
F10, and the old zone fill in the first round."""
import json, os, signal, stat, subprocess, sys, threading, time, types, zipfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, os.path.join(ROOT, 'docker'), HERE]
from ai_router import child_registry, intent, kicad_text, orchestrator, pipeline
from ai_router.place import child, flow, gate, precheck, review
from fake_exe import write_fake_exe
from place_samples import FULL, PLACER, board, fp, two

SPEC = {'ties': [], 'rooms': [], 'clusters': [], 'anchors': [], 'separations': []}
PLAN = intent.validate({'version': 2, 'placement': {'anchors': [{'ref': 'U1'}]}})
ENGINE = '#!/usr/bin/env python3\nimport json, sys\na = sys.argv[1:]\nopen(a[a.index("-o") + 1], "w", encoding="utf-8").write(open(a[1], encoding="utf-8").read())\njson.dump(a, open(a[a.index("--json") + 1], "w"))\n'


def layers(text, *inner, names=()):
    """The board with these inner copper layers."""
    return text.replace('(2 "B.Cu" signal)', ' '.join('(%d "%s" signal%s)' % (4 + 2 * i, n, ' "%s"' % dict(names)[n] if n in dict(names) else '') for i, n in enumerate(inner)) + ' (2 "B.Cu" signal)', 1)


def pour(net, *on): return '(zone (net "%s") (layers %s) (polygon (pts (xy 0 0) (xy 9 0) (xy 9 9))))\n' % (net, ' '.join('"%s"' % x for x in on))


def add(text, more): return text.rstrip()[:-1] + more + ')\n'


@pytest.fixture
def placed(tmp_path, monkeypatch):
    b = tmp_path / 'b.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); (tmp_path / 'b.kicad_pro').write_text('{"own": 1}'); (tmp_path / 'b.kicad_dru').write_text('own'); exe = write_fake_exe(str(tmp_path / 'tracemaker-place'), PLACER)
    monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [], 'unconnected_items': [{}] * ('probe' in out)}); monkeypatch.setattr(gate, 'probe', lambda *a: {'vias': 1, 'length_mm': 1.0}); monkeypatch.setattr(flow, 'nudge', lambda *a: {})
    return b, lambda **k: flow.place(str(b), k.pop('plan', None), {'placer_path': exe}, str(tmp_path / 'work'), log=lambda s: None, **k)


AREA = '(zone (net 0) (net_name "") (layers "F.Cu") (name "AIR-KEEPOUT-corner") (keepout (tracks not_allowed)) (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))\n'


def auto(board_, cfg, until, log):
    """A stand-in for AUTO with a design intent: an area, a track, rules."""
    d = os.path.join(os.path.dirname(board_), 'full', 'run'); os.makedirs(d, exist_ok=True); o = os.path.join(d, 'final.kicad_pcb')
    with open(board_, encoding='utf-8') as f: t = f.read()
    with open(o, 'w', encoding='utf-8') as f: f.write(add(t, AREA + '(segment (start 1 1) (end 2 1) (width 0.2) (layer "F.Cu") (net "SIG"))\n'))
    for e, s in (('pro', '{"classes": "AI-HV"}'), ('dru', 'AIR rules')):
        with open(os.path.join(d, 'final.kicad_' + e), 'w') as f: f.write(s)
    with open(os.path.join(d, 'ledger.json'), 'w') as f: json.dump([{'step': 'gate', 'data': {'board': '/x/base.kicad_pcb', 'copper_violations': 3}}, {'step': 'final', 'data': {}}], f)
    return dict({'full_open': 0, 'full_copper': 5, 'routed': o, 'ledgers': [flow._ledger(o)]}, **flow._before(o))


# ------------------------------------------------------------ F1
CASES = [
    ('two layers', FULL, {}, []),
    ('four layers', layers(FULL, 'In1.Cu', 'In2.Cu'), {}, ['In1.Cu']),
    ('a pour on the second', add(layers(FULL, 'In1.Cu', 'In2.Cu'), pour('GND', 'In2.Cu')), {}, ['In1.Cu', 'In2.Cu']),
    ('on all layers', add(layers(FULL, 'In1.Cu', 'In2.Cu'), pour('GND', 'F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu')), {'no_tracks_on': ' in1.cu '}, ['In1.Cu', 'In2.Cu']),
    ('named by the user', add(layers(FULL, 'In1.Cu', 'In2.Cu', names={'In1.Cu': 'Ground', 'In2.Cu': 'Power'}), pour('GND', 'Power')), {'no_tracks_on': 'ground'}, ['In1.Cu', 'In2.Cu']),
    ('policy off', add(layers(FULL, 'In1.Cu', 'In2.Cu'), pour('GND', 'In2.Cu')), {'layer_law_policy': 'off'}, ['In1.Cu']),
    ('a law of the user', add(layers(FULL, 'In1.Cu', 'In2.Cu'), pour('GND', 'In2.Cu')), {'no_tracks_on': 'In2.Cu'}, ['In2.Cu']),
    ('a price instead', add(layers(FULL, 'In1.Cu', 'In2.Cu'), pour('GND', 'In2.Cu')), {'layer_cost': 'In1.Cu=3'}, []),
    ('an area of no net', add(layers(FULL, 'In1.Cu', 'In2.Cu'), pour('', 'In2.Cu')), {}, ['In1.Cu'])]


@pytest.mark.parametrize('what,text,cfg,want', CASES, ids=[c[0] for c in CASES])
def test_the_test_route_closes_the_layers_auto_closes_first(what, text, cfg, want, monkeypatch):
    b = kicad_text.Board(text); got, cost = gate.closed_layers(b, cfg); assert got == want and cost == ('In1.Cu=3' if cfg.get('layer_cost') else '')
    # AUTO itself, on the same board: the first run it starts, with the layers it closes there
    alias = {k.lower(): c for c, u in b.copper for k in (u, c)}; poured = {'GND': ['In2.Cu']} if 'pour' in what or 'all' in what or 'named' in what or cfg else {}; summ = {'copper_layers': [c for c, _u in b.copper], 'layer_aliases': alias, 'pour_layers': poured}
    first = []; monkeypatch.setattr(orchestrator, '_run_auto_once', lambda c, p, log: first.append(c) or {'gate': {}, 'deadline_hit': True}); monkeypatch.setattr(orchestrator, 'Pipeline', lambda *a: types.SimpleNamespace(board_path='b'))
    orchestrator.run_auto(dict(cfg), types.SimpleNamespace(tool_board_summary=lambda: summ, board_path='b'), lambda m: None)
    p = object.__new__(pipeline.Pipeline); p.cfg = first[0]; p.log = lambda m: None; p._policy_recorded = True; p._layer_info = lambda *a: summ; assert p._banned_for('b') == want and p._layer_cost_spec('b') == cost


def test_the_engine_is_told_which_layers_are_closed(tmp_path):
    exe = write_fake_exe(str(tmp_path / 'tm'), ENGINE); b = tmp_path / 'p.kicad_pcb'; b.write_text(CASES[2][1], encoding='utf-8'); (tmp_path / 'p.kicad_pro').write_text('{}'); o = str(tmp_path / 'probe.kicad_pcb')
    gate.probe(str(b), o, {'tracemaker_path': exe}, 5); a = json.load(open(o + '.json')); assert a[a.index('--no-tracks-on') + 1] == 'In1.Cu,In2.Cu' and '--layer-cost' not in a and os.path.isfile(o[:-3] + 'pro')
    gate.probe(str(b), o, {'tracemaker_path': exe, 'layer_cost': 'In1.Cu=3'}, 5); a = json.load(open(o + '.json')); assert a[a.index('--layer-cost') + 1] == 'In1.Cu=3' and '--no-tracks-on' not in a
    b.write_text(FULL, encoding='utf-8'); gate.probe(str(b), o, {'tracemaker_path': exe}, 5); assert '--no-tracks-on' not in json.load(open(o + '.json'))


def test_the_test_route_keeps_the_design_intent(tmp_path, monkeypatch, placed):
    exe = write_fake_exe(str(tmp_path / 'tm'), ENGINE); d = tmp_path / 'x'; d.mkdir(); b = d / 'p.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); seen = {}
    class Auto:                                            # AUTO's working copy: an area more, its own rules, a view for the engine
        def __init__(self, cfg, path, log):
            seen.update(cfg=cfg, plan=intent.load(path).data); self.base = os.path.join(os.path.dirname(path), 'base.kicad_pcb'); t = open(path, encoding='utf-8').read(); open(self.base, 'w', encoding='utf-8').write(add(t, AREA)); open(self.base[:-3] + 'pro', 'w').write('intent')
        def _engine_view(self, inp, outp): assert inp == self.base; return inp, 'view'
        def _engine_restore(self, view, outp, reports, logs): seen.update(view=view, out=outp)
    monkeypatch.undo(); monkeypatch.setattr(pipeline, 'Pipeline', Auto); o = str(d / 'probe.kicad_pcb'); gate.probe(str(b), o, {'tracemaker_path': exe, 'mode': 'llm'}, 5, 8, PLAN)
    assert 'AIR-KEEPOUT' in open(o, encoding='utf-8').read() and open(o[:-3] + 'pro').read() == 'intent' and seen['view'] == 'view' and seen['out'] == o and seen['cfg']['mode'] == 'auto' and seen['plan']['placement']['anchors'] == [{'ref': 'U1'}]


def test_with_the_engineered_nets_off_the_design_intent_stays_out(tmp_path, monkeypatch, placed):
    """As in AUTO; the user's own rules hold all the same."""
    exe = write_fake_exe(str(tmp_path / 'tm'), ENGINE); d = tmp_path / 'x'; d.mkdir(); b = d / 'p.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); (d / 'p.kicad_dru').write_text('own')
    monkeypatch.undo(); monkeypatch.setattr(gate, '_intent_copy', None); o = str(d / 'probe.kicad_pcb'); gate.probe(str(b), o, {'tracemaker_path': exe, 'engineered_nets': False}, 5, 8, PLAN); assert open(o[:-9] + 'kicad_dru').read() == 'own'


def test_every_try_is_judged_with_the_design_intent(placed, monkeypatch):
    _b, run = placed; got = []; monkeypatch.setattr(gate, 'probe', lambda *a: got.append(a[5]) or {'vias': 1, 'length_mm': 1.0}); run(seeds=(1, 2), finals=1, plan=PLAN); assert len(got) == 3 and all(g is PLAN for g in got)


# ------------------------------------------------------------ F2, F3 and the old fill
def beside(p): return [open(os.path.splitext(p)[0] + e).read() for e in ('.kicad_pro', '.kicad_dru')]


def test_a_routed_result_comes_with_the_rules_it_was_routed_by(placed, monkeypatch, tmp_path):
    b, run = placed; assert beside(run(seeds=(1,))['placed']) == ['{"own": 1}', 'own']
    monkeypatch.setattr(flow, 'route_fully', auto); r = run(seeds=(1,), full=1); assert beside(r['placed']) == ['{"classes": "AI-HV"}', 'AIR rules'] and beside(r['unrouted']) == ['{"own": 1}', 'own']
    v = review.Review(str(b), None, str(tmp_path / 'review')); v.add(r); assert beside(v.save()) == ['{"classes": "AI-HV"}', 'AIR rules'] and beside(str(b)) == ['{"own": 1}', 'own']


def test_the_next_round_starts_without_what_the_routing_added(placed, monkeypatch, tmp_path):
    b, run = placed; monkeypatch.setattr(flow, 'route_fully', auto); r = run(seeds=(1,), full=1); v = review.Review(str(b), None, str(tmp_path / 'review')); v.add(r); src = v.source()[0]
    new, old = (open(p, encoding='utf-8').read() for p in (r['placed'], src)); assert 'AIR-KEEPOUT' in new and 'AIR-KEEPOUT' not in old and flow.positions(old) == flow.positions(new)


def test_the_first_round_starts_without_the_old_fill(placed, tmp_path):
    b, run = placed; b.write_text(add(FULL, '(zone (net "GND") (layer "F.Cu") (polygon (pts (xy 0 0) (xy 9 0) (xy 9 9))) (filled_polygon (layer "F.Cu") (pts (xy 0 0) (xy 9 0) (xy 9 9))))\n'), encoding='utf-8'); run(seeds=(1,))
    t = (tmp_path / 'work' / 'input.kicad_pcb').read_text(encoding='utf-8'); assert 'filled_polygon' not in t and '(polygon' in t


def test_the_backend_hands_out_the_rules_the_bare_board_and_the_right_record(tmp_path, monkeypatch):
    import run_job; import test_backend_api_contract as api
    j = tmp_path / 'job'; j.mkdir(); (j / 'input.kicad_pcb').write_text(FULL, encoding='utf-8'); (j / 'input.kicad_pro').write_text('{"own": 1}'); exe = write_fake_exe(str(tmp_path / 'tracemaker-place'), PLACER)
    monkeypatch.setattr(gate, 'drc', lambda board, out, cli=None, **k: {'violations': [], 'unconnected_items': [{}] * ('probe' in out)}); monkeypatch.setattr(gate, 'probe', lambda *a: {'vias': 0, 'length_mm': 1.0}); monkeypatch.setattr(flow, 'route_fully', auto); monkeypatch.setattr(flow, 'nudge', lambda *a: {})
    run_job.run_place({'placer_path': exe}, str(j), {'tries': 1, 'full_min': 1}, lambda **k: None); r = json.loads((j / 'place.json').read_text(encoding='utf-8'))
    assert (j / 'result.kicad_pro').read_text() == '{"classes": "AI-HV"}' and (j / 'result.kicad_dru').read_text() == 'AIR rules' and [e['step'] for e in json.loads((j / 'ledger.json').read_text())] == ['gate', 'final']
    assert r['unrouted'] == 'unrouted.kicad_pcb' and 'ledgers' not in r and 'AIR-KEEPOUT' not in (j / 'unrouted.kicad_pcb').read_text(encoding='utf-8') and str(tmp_path) not in json.dumps({k: r[k] for k in ('placed', 'unrouted', 'routed')})
    # served, and no record of another try where none was routed
    s = api._srv(); d = s.job_dir('pl1'); os.makedirs(os.path.join(d, 'place', 'seed9')); open(os.path.join(d, 'place', 'seed9', 'ledger.json'), 'w').write('[{"step": "seed9"}]'); open(os.path.join(d, 'unrouted.kicad_pcb'), 'w').write('bare')
    s._jobs['pl1'] = {'id': 'pl1', 'kind': 'place', 'status': 'done'}
    try:
        from ai_router import backend_client; url = 'http://127.0.0.1:%d' % api._state['port']; assert backend_client.download_sidecar(url, api.TOKEN, 'pl1', 'unrouted', str(tmp_path / 'u')) and (tmp_path / 'u').read_text() == 'bare'
        assert 'ledger' not in backend_client.get_job(url, api.TOKEN, 'pl1') and s._required_role('GET', '/api/runs/a/unrouted') == 'viewer'
    finally: s._jobs.pop('pl1')


def test_the_window_takes_the_rules_from_the_backend(tmp_path, monkeypatch):
    pytest.importorskip('wx'); from ai_router import place_dialog as D
    (tmp_path / 'b.kicad_pcb').write_text(FULL, encoding='utf-8'); (tmp_path / 'b.kicad_pro').write_text('own'); (tmp_path / 'b.kicad_dru').write_text('own'); has = {'unrouted': 'bare', 'result.pro': 'AI-HV'}
    def side(url, tok, jid, kind, dest):
        if kind in has: open(dest, 'w').write(has[kind])
        return kind in has
    def result(url, tok, jid, dest): open(dest, 'w').write('routed'); return dest
    monkeypatch.setattr(D, 'backend_client', types.SimpleNamespace(submit_place=lambda *a, **k: 'j', get_place=lambda *a: {}, download_result=result, download_sidecar=side))
    d = types.SimpleNamespace(cfg={}, _say=lambda m: None, _follow=lambda *a: None, rev=review.Review(str(tmp_path / 'b.kicad_pcb'), None, str(tmp_path / 'w')))
    r = D.PlaceDialog._remote(d, 1, True); assert beside(r['placed']) == ['AI-HV', 'own'] and open(r['unrouted']).read() == 'bare' and beside(r['unrouted']) == ['own', 'own']
    has.clear(); r = D.PlaceDialog._remote(d, 1, True); assert beside(r['placed']) == ['own', 'own'] and r['unrouted'] is None       # an older backend


# ------------------------------------------------------------ F4
def test_faults_the_user_excluded_were_not_there_before(tmp_path, monkeypatch):
    b = tmp_path / 'b.kicad_pcb'; b.write_text(FULL, encoding='utf-8'); v = {'type': 'clearance', 'severity': 'error', 'items': []}
    monkeypatch.setattr(gate, 'drc', lambda *a, **k: {'violations': [v, dict(v, excluded=True), dict(v, excluded=True)]}); assert gate.judge(str(b), SPEC, str(tmp_path), {}, route=False)['own_copper'] == 1


def test_what_routing_added_is_counted_from_autos_own_first_check(placed, monkeypatch):
    _b, run = placed; monkeypatch.setattr(flow, 'route_fully', auto); r = run(seeds=(1,), full=1); assert (r['full_copper'], r['copper_added']) == (5, 2)
    assert flow._before(os.path.join('nowhere', 'final.kicad_pcb')) == {}


# ------------------------------------------------------------ F5
SLEEP = [sys.executable, '-c', 'import time; time.sleep(60)']


@pytest.fixture
def stop():
    e = threading.Event(); threading.Timer(.5, e.set).start(); t0 = time.time()
    with child.stopping(e.is_set): yield e
    assert time.time() - t0 < 25


def test_stop_ends_what_auto_is_running(stop):
    p = object.__new__(pipeline.Pipeline); done = []
    with pytest.raises(child.Cancelled):
        try: pipeline._run(SLEEP, capture_output=True, timeout=60)
        except Exception: done.append('went on')                 # AUTO goes on after an error
    assert not done and p is not None


def test_without_a_placement_auto_runs_programs_as_before(monkeypatch):
    seen = []; monkeypatch.setattr(pipeline.subprocess, 'run', lambda *a, **k: seen.append((a, k)) or 'done'); assert pipeline._run(['x'], timeout=3) == 'done' and seen == [((['x'],), {'timeout': 3})]


def test_stop_ends_the_electrical_check(stop, tmp_path):
    cli = write_fake_exe(str(tmp_path / 'kicad-cli'), '#!/usr/bin/env python3\nimport time; time.sleep(60)')
    with pytest.raises(child.Cancelled): precheck._erc(str(tmp_path / 'b.kicad_pcb'), cli)


def test_stop_ends_the_datasheet_comparison(stop, tmp_path):
    tm = write_fake_exe(str(tmp_path / 'tm'), '#!/usr/bin/env python3\nimport time; time.sleep(60)')
    with pytest.raises(child.Cancelled): precheck._land_patterns('b', tm, 'lib')


def test_stop_ends_what_the_program_has_started_too(stop, tmp_path):
    f = tmp_path / 'n'; inner = 'import time\nfor i in range(400): open(%r, "a").write("x"); time.sleep(.05)' % str(f)
    t0 = time.time()
    with pytest.raises(child.Cancelled): child.run([sys.executable, '-c', 'import subprocess, sys; subprocess.run([sys.executable, "-c", %r])' % inner], 60)
    assert time.time() - t0 < 10                          # not when the inner one is done
    time.sleep(.6); n = f.stat().st_size if f.exists() else 0; time.sleep(.6); assert n == (f.stat().st_size if f.exists() else 0)


@pytest.mark.skipif(os.name == 'nt', reason='Windows ends the whole tree in one go')
def test_stop_ends_a_program_that_starts_the_next_one_at_once(monkeypatch):
    """Killing the inner program first lets the outer one start another, which holds the output open until it is done."""
    real = os.kill; monkeypatch.setattr(child_registry.os, 'kill', lambda k, s: (real(k, s), time.sleep(.2) if s == signal.SIGKILL else None))
    t0 = time.time(); p = subprocess.Popen(['sh', '-c', 'for i in 1 2 3; do sleep 9; done'], stdout=subprocess.PIPE); time.sleep(.3); child_registry._end(p); p.communicate(); assert time.time() - t0 < 6


def test_a_program_of_the_placement_ends_with_the_job(monkeypatch):
    seen = {}; real = subprocess.Popen; monkeypatch.setattr(child_registry, 'spawn_kwargs', lambda: {'bufsize': 7})
    monkeypatch.setattr(child_registry.subprocess, 'Popen', lambda *a, **k: seen.update(k) or real(*a, **dict(k, bufsize=-1))); child.run([sys.executable, '-c', ''], 60); assert seen['bufsize'] == 7


# ------------------------------------------------------------ F6
def test_a_pin_through_the_board_is_reached_on_an_inner_layer():
    pcbnew = pytest.importorskip('pcbnew'); sys.path.insert(0, os.path.join(ROOT, 'ai_router')); import nudge
    def shut(n, kind, *closed):
        b = pcbnew.BOARD(); b.SetCopperLayerCount(n); net = pcbnew.NETINFO_ITEM(b, 'A'); b.Add(net); f = pcbnew.FOOTPRINT(b); p = pcbnew.PAD(f); p.SetAttribute(kind); p.SetLayerSet(pcbnew.PAD.PTHMask() if kind == pcbnew.PAD_ATTRIB_PTH else pcbnew.PAD.SMDMask()); f.Add(p); b.Add(f); p.SetNet(net)
        z = pcbnew.ZONE(b); z.SetIsRuleArea(True); z.SetDoNotAllowTracks(True); s = pcbnew.LSET(); [s.AddLayer(x) for x in closed]; z.SetLayerSet(s); o = z.Outline(); o.NewOutline(); [o.Append(x * 1000000, y * 1000000) for x, y in ((-5, -5), (5, -5), (5, 5), (-5, 5))]; b.Add(z); return nudge._shut_in(list(f.Pads()), nudge._shut(b))
    th, smd = pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_SMD; assert shut(2, th, pcbnew.F_Cu, pcbnew.B_Cu) and not shut(4, th, pcbnew.F_Cu, pcbnew.B_Cu) and shut(4, th, pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu) and shut(4, smd, pcbnew.F_Cu) and not shut(4, smd, pcbnew.B_Cu)


# ------------------------------------------------------------ F7
def test_a_part_that_is_let_go_is_asked_for_its_size(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, 'drc', lambda *a, **k: {}); pads = [('1', 'SIG', '', -3, 0), ('2', 'GND', '', 3, 0)]; hole = lambda s: s.replace(' smd ', ' thru_hole ').replace('(layers "F.Cu")', '(drill 1) (layers "*.Cu")')
    b = tmp_path / 'b.kicad_pcb'; b.write_text(board(hole(fp('SW1', 'x', 30, 30, pads, yard=False)), two('R1', '1k', 10, 10, 'SIG', 'GND')), encoding='utf-8'); v = review.Review(str(b), None, str(tmp_path / 'w')); refs = lambda: [g['refs'] for g in v.unsized()]
    v.keep = {'SW1'}; v.check({}); assert refs() == [['SW1']] and not v.bad(); v.asked = {'SW1'}; v.check({}); assert refs() == []           # it stays: asked once, no answer is an answer
    v.keep = set(); v.check({}); assert v.bad() and refs() == [['SW1']]                                                                       # now it has to be placed
    v.settle(); assert v.leave == ['SW1'] and refs() == []


# ------------------------------------------------------------ F8
def test_a_zip_install_can_run_the_placer(tmp_path, monkeypatch):
    import test_backend_api_contract as api
    s = api._srv(); root = tmp_path / 'root'; root.mkdir(); monkeypatch.setattr(s, 'tm_root', lambda: str(root)); monkeypatch.setattr(s, 'tm_smoke', lambda exe: '9.9.9'); mode = {}; real = os.chmod
    monkeypatch.setattr(s.os, 'chmod', lambda p, m, **k: mode.update({os.path.basename(p): m}) or real(p, m)); z = tmp_path / 'a.zip'
    with zipfile.ZipFile(z, 'w') as f:
        for n in ('tracemaker', 'tracemaker-place'): f.writestr('tracemaker-9.9.9-linux/bin/' + n, '#!/usr/bin/env python3\nimport sys; sys.stderr.write("--constraints FILE")\n')
    assert s.tm_install_from_archive(str(z), None) == '9.9.9' and mode == {'tracemaker': 0o755, 'tracemaker-place': 0o755}
    if os.name == 'nt': return                                                      # the backend runs on Linux
    assert os.stat(root / '9.9.9' / 'bin' / 'tracemaker-place').st_mode & stat.S_IXUSR
    assert s.tm_can_place({'tracemaker': {'selected_version': '9.9.9'}}) and s.tm_can_place({})          # the only one there is, as the runner takes it
    os.makedirs(root / '1.0.0' / 'bin'); (root / '1.0.0' / 'bin' / 'tracemaker').write_text(''); assert not s.tm_can_place({})


# ------------------------------------------------------------ F9, F10
def test_a_text_on_the_courtyard_layer_is_no_courtyard():
    has = lambda s: kicad_text.Board(board(two('R1', '1k', 10, 10, 'A', 'B', yard=False).replace('\n(pad', s + '\n(pad', 1))).by_ref()['R1']['courtyard']
    assert not has('(fp_text user "x" (at 0 0) (layer "F.CrtYd"))') and not has('(property "Note" "x" (at 0 0) (layer "F.CrtYd"))') and not has('(fp_text_box "x" (start 0 0) (end 1 1) (layer "F.CrtYd"))')
    assert has('(fp_line (start 0 0) (end 1 0) (layer "F.CrtYd"))') and has('(fp_poly (pts (xy 0 0) (xy 1 0) (xy 1 1)) (layer "B.Courtyard"))')


def test_parts_without_a_name_are_told_apart():
    U = '11111111-2222-3333-4444-%012d'; pads = [('1', 'A', '', -1, 0), ('2', 'B', '', 1, 0)]; un = lambda n, x: fp('', 'x', x, 10, pads, yard=False).replace('(property', '(uuid "%s") (property' % (U % n), 1); t = board(un(1, 10), un(2, 20)); f = kicad_text.Board(t).footprints; a, b = map(precheck.name, f)
    assert a != b and a.startswith('(no name') and [precheck.name(x) for x in kicad_text.Board(t.replace('(at 10 10', '(at 33 44')).footprints] == [a, b]       # also after a move
    assert [bool(x['locked']) for x in kicad_text.Board(precheck.hold(t, {b})).footprints] == [False, True] and precheck.repair(t, [{'fix': True, 'refs': [a]}])[1] == [a]
    q = [dict(f[0], uuid=None), dict(f[1], uuid=None)]; assert precheck.name(q[0]) != precheck.name(q[1])
