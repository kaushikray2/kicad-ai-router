# SPDX-License-Identifier: GPL-3.0-or-later
"""#321, pipeline area: small faults from the fourth review. Run:
python3 tests/test_pipeline_small_items_321.py"""
import hashlib, json, os, shutil, subprocess, sys, tempfile, zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'ai_router'))
import naming, orchestrator, suggest
import pipeline as pl


def _pipe(invariance, base_items, result=None):
    d = tempfile.mkdtemp(prefix='air-321p-'); p = object.__new__(pl.Pipeline)
    p.cfg = {}; p.workdir = d; p.base = p.current = os.path.join(d, 'base.kicad_pcb'); p.log = lambda m: None
    p._banned_for = lambda b: []; p._out = lambda s: os.path.join(d, s + '.kicad_pcb')
    p._design_invariance_error = lambda b: None
    p.tool_gate = lambda b: {'unconnected_total': 0, 'invariance': invariance}
    p.asked = []
    def worker(cmd, *a, **k):
        p.asked.append(cmd)
        if cmd == 'summary': return base_items
        with open(a[a.index('--out') + 1], 'w') as f: f.write('board')
        return result or {'status': 'routed', 'seconds': 1}
    p._worker = worker
    return p


def test_candidate_that_drops_user_copper_is_rejected():
    for lost, text in (({'locked_items': 1, 'free_vias': 4}, 'lost 2 locked items'), ({'locked_items': 3, 'free_vias': 3}, 'lost 1 free vias')):
        oc = _pipe(dict(lost, ok=False), {'locked_items': 3, 'free_vias': 4})._run_leg('freerouting')
        assert oc['status'] == 'failed' and oc['board'] is None and text in oc['error'], oc


def test_candidate_is_judged_against_its_base():
    # the loss was already in the base, so it is not this candidate's
    p = _pipe({'ok': False, 'locked_items': 0, 'free_vias': 3}, {'locked_items': 0, 'free_vias': 3})
    pl_key = pl._accept_key; pl._accept_key = lambda g: (0,)
    try:
        assert p._run_leg('freerouting')['status'] == 'finished'
        p = _pipe({'ok': True}, None); assert p._run_leg('freerouting')['status'] == 'finished'
        assert 'summary' not in p.asked  # nothing extra on a normal candidate
    finally: pl._accept_key = pl_key


def test_failed_engine_with_a_leftover_board_is_a_failed_candidate():
    for eng in ('freerouting', 'krt'):
        oc = _pipe({'ok': True}, None, {'status': 'run_failed', 'detail': 'exit code 1'})._run_leg(eng)
        assert oc['status'] == 'failed' and 'exit code 1' in oc['error'], oc


def test_engine_exit_codes_are_checked():
    import pytest
    pcbnew = pytest.importorskip('pcbnew')
    import importlib.machinery, importlib.util
    ld = importlib.machinery.SourceFileLoader('w321', os.path.join(ROOT, 'ai_router', 'worker.py'))
    w = importlib.util.module_from_spec(importlib.util.spec_from_loader('w321', ld)); ld.exec_module(w)
    d = tempfile.mkdtemp(prefix='air-321k-'); src = os.path.join(d, 'b.kicad_pcb'); pcbnew.SaveBoard(src, pcbnew.BOARD())
    os.makedirs(os.path.join(d, 'py_router')); open(os.path.join(d, 'py_router', 'autoroute.py'), 'w').close()
    old = os.environ.get('AI_ROUTER_KRT'); os.environ['AI_ROUTER_KRT'] = d
    old_bin, old_exp = w._freerouting_bin, pcbnew.ExportSpecctraDSN
    w._freerouting_bin = lambda: 'freerouting'; pcbnew.ExportSpecctraDSN = lambda b, p: True
    old_ses = pcbnew.ImportSpecctraSES; pcbnew.ImportSpecctraSES = lambda b, p: True
    try:
        for rc, want in ((1, 'run_failed'), (0, 'routed')):
            def run(cmd, timeout, cwd=None):
                shutil.copy(src, cmd[4] if cmd[0] == 'freerouting' else cmd[3])
                return subprocess.CompletedProcess(cmd, rc, 'out', 'err')
            w._run_group = run
            for name, fn in (('krt', w.cmd_krt_route), ('freerouting', w.cmd_freeroute)):
                r = fn(src, os.path.join(d, '%s-%d.kicad_pcb' % (name, rc)))
                assert r['status'] == want, (name, rc, r)
                if rc: assert 'exit code 1' in r['detail'], r
    finally:
        w._freerouting_bin = old_bin; pcbnew.ExportSpecctraDSN = old_exp; pcbnew.ImportSpecctraSES = old_ses
        if old is None: del os.environ['AI_ROUTER_KRT']
        else: os.environ['AI_ROUTER_KRT'] = old


def test_repair_keeps_the_users_track_width():
    import pytest
    pcbnew = pytest.importorskip('pcbnew')
    import importlib.machinery, importlib.util
    ld = importlib.machinery.SourceFileLoader('w321b', os.path.join(ROOT, 'ai_router', 'worker.py'))
    w = importlib.util.module_from_spec(importlib.util.spec_from_loader('w321b', ld)); ld.exec_module(w)
    NM = lambda v: int(v * 1e6); V = lambda x, y: pcbnew.VECTOR2I(NM(x), NM(y))
    def board():
        b = pcbnew.BOARD(); code = {}
        for n in 'AB':
            ni = pcbnew.NETINFO_ITEM(b, n); b.Add(ni); code[n] = ni.GetNetCode()
        for i, (n, x, y) in enumerate((('A', 20, 20), ('A', 60, 20), ('B', 40, 10), ('B', 40, 30))):
            fp = pcbnew.FOOTPRINT(b); fp.SetReference('U%d' % i); p = pcbnew.PAD(fp)
            p.SetPosition(V(x, y)); p.SetSize(V(1, 1)); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
            ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls); p.SetNumber('1'); p.SetNetCode(code[n]); fp.Add(p); b.Add(fp)
        for n, a, z, wd in (('A', (20, 20), (60, 20), 0.25), ('B', (40, 10), (40, 30), 0.8)):  # B, 0.8 mm wide, crosses A
            t = pcbnew.PCB_TRACK(b); t.SetStart(V(*a)); t.SetEnd(V(*z)); t.SetWidth(NM(wd)); t.SetLayer(pcbnew.F_Cu); t.SetNetCode(code[n]); b.Add(t)
        return b
    widths = lambda b: [w.mm(t.GetWidth()) for t in b.GetTracks() if t.GetNetname() == 'B' and t.Type() != pcbnew.PCB_VIA_T]
    b = board(); assert w._fix_one_violation(b, 'B', 40, 20) and min(widths(b)) < 0.8  # router copper: class width, as before
    b = board(); assert w._fix_one_violation(b, 'B', 40, 20, keep_widths=True)
    assert widths(b) and min(widths(b)) >= 0.799, widths(b)


def test_local_time_limit_becomes_a_deadline():
    cfg = {'time_limit_s': 60}
    run = pl.with_deadline(cfg, now=1000.0)
    assert run['deadline_epoch'] == 1060.0 and 'deadline_epoch' not in cfg
    for off in ({}, {'time_limit_s': 0}, {'time_limit_s': 'x'}, {'time_limit_s': None}): assert 'deadline_epoch' not in pl.with_deadline(off), off
    p = object.__new__(pl.Pipeline); p.cfg = run; p.deadline_hit = False
    assert p.deadline_passed() and p.deadline_hit
    with open(os.path.join(ROOT, 'ai_router', 'dialog.py'), encoding='utf-8') as f: src = f.read()
    assert src.count('with_deadline(cfg)') == 2 and 'Pipeline(cfg,' not in src


def test_repeat_guard_knows_every_failure():
    for st in ('rolled_back', 'reverted_worse', 'engine_failed', 'no_output', 'lock_failed', 'lock_restore_failed', 'failed'):
        g = orchestrator.RepeatGuard()
        for i in range(orchestrator.REPEAT_LIMIT):
            assert g.check('finish_leg', {'net': 'A'}) is None
            g.record('finish_leg', {'net': 'A'}, json.dumps({'status': st, 'attempt': i}))
        assert g.check('finish_leg', {'net': 'A'}), st
    assert orchestrator._payload_failed({'status': 'partial', 'bridges': 0})
    assert not orchestrator._payload_failed({'status': 'partial', 'bridges': 2})


def test_suggestions_see_sheet_nets():
    eps = [['U1', '1'], ['U2', '1'], ['C1', '1']]
    def got(fn, nets): return fn({'nets': nets, 'footprints': {}})
    assert [c['net'] for c in got(suggest.detect_power_rails, {'/pwr/VDD': eps, '/+5V': eps, '/a/3V3': eps, '/a/GND': eps, '/VDD/SDA': eps})] == ['/pwr/VDD', '/+5V', '/a/3V3']
    bus = {'/mem/ADDR%d' % i: [['U1', str(i)], ['U2', str(i)]] for i in range(3)}
    bus['/io/ADDR3'] = [['U1', '9'], ['U2', '9']]  # another sheet's net is another bus
    b = got(suggest.detect_bus_groups, bus); assert len(b) == 1 and b[0]['nets'] == ['/mem/ADDR0', '/mem/ADDR1', '/mem/ADDR2'], b
    assert [c['net'] for c in got(suggest.detect_hv_candidates, {'/x/HV_OUT': eps, '/HV/SDA': eps, '/400V': eps})] == ['/400V', '/x/HV_OUT']
    rf = got(suggest.detect_rf_chains, {'/rf/ANT': [['J1', '1'], ['L1', '1']], '/rf/RFIO': [['L1', '2'], ['U1', '1']]})
    assert len(rf) == 1 and rf[0]['antenna_net'] == '/rf/ANT', rf


def test_sidecars_in_a_folder_with_brackets():
    d = os.path.join(tempfile.mkdtemp(prefix='air-321s-'), 'Board [rev2]'); os.makedirs(d)
    for n in ('proj.kicad_pro', 'proj.kicad_dru', 'renamed.kicad_pcb'): open(os.path.join(d, n), 'w').close()
    b = os.path.join(d, 'renamed.kicad_pcb')
    assert naming.sidecar_paths(b) == (os.path.join(d, 'proj.kicad_pro'), os.path.join(d, 'proj.kicad_dru'))
    assert naming.project_stem(b) == 'proj'


def test_package_has_lf_and_matching_hashes():
    d = tempfile.mkdtemp(prefix='air-321b-'); shutil.copy(os.path.join(ROOT, 'build_package.py'), d)
    os.makedirs(os.path.join(d, 'ai_router', 'place')); names = os.listdir(os.path.join(ROOT, 'ai_router')) + ['place/' + n for n in os.listdir(os.path.join(ROOT, 'ai_router', 'place'))]
    for n in names:
        p = os.path.join(ROOT, 'ai_router', n)
        if not os.path.isfile(p): continue
        with open(p, 'rb') as f: data = f.read()
        if n.endswith('.py'): data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')  # a Windows checkout
        with open(os.path.join(d, 'ai_router', n), 'wb') as f: f.write(data)
    r = subprocess.run([sys.executable, 'build_package.py'], cwd=d, capture_output=True, text=True); assert r.returncode == 0, r.stderr
    repo = os.path.join(d, 'pcm-repo'); z = [n for n in os.listdir(repo) if n.endswith('.zip')][0]
    with zipfile.ZipFile(os.path.join(repo, z)) as f:
        assert {'plugins/ai_router/' + n for n in names if n.endswith('.py')} <= set(f.namelist())
        for n in f.namelist():
            if n.endswith('.py'): assert b'\r\n' not in f.read(n), n
        with open(os.path.join(ROOT, 'ai_router', 'icon.png'), 'rb') as g: assert f.read('plugins/ai_router/icon.png') == g.read()
    with open(os.path.join(repo, 'packages.json'), 'rb') as f: pk = f.read()
    with open(os.path.join(repo, 'repository.json'), 'rb') as f: rp = f.read()
    assert b'\r\n' not in pk + rp and json.loads(rp)['packages']['sha256'] == hashlib.sha256(pk).hexdigest()


if __name__ == '__main__':
    for _k, _f in sorted(globals().items()):
        if _k.startswith('test_'): _f(); print('ok', _k)
    print('PASS test_pipeline_small_items_321')
