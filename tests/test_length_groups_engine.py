# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 4 item 4: the marked length groups reach the engine as named
groups (--bus), exactly their nets and nothing else, and a raced leg
knows the markings as a leg in the run's own process does."""
import json, os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pytest
from ai_router import engine_run as er, pipeline as pl

HELP = 'usage\n  --bus TEXT ...   Route these nets as a bus\n  --bus-first\n  --bus-skew-mm FLOAT\n'


@pytest.fixture
def engine(monkeypatch):
    box = {'help': HELP}
    monkeypatch.setattr(er, '_route_help', lambda p: box['help'])
    monkeypatch.setattr(pl.engine_run, '_route_help', lambda p: box['help'])
    return box


def g(name, nets, **k): return dict({'name': name, 'nets': nets, 'target_mode': 'longest', 'tolerance_mm': 2.0}, **k)


def hits(flags, nets):
    """{label: nets} as the engine finds them: one whole regular expression."""
    specs = [flags[i + 1] for i, f in enumerate(flags) if f == '--bus']
    return {s.split('=', 1)[0]: [n for n in nets if re.fullmatch(s.split('=', 1)[1], n)] for s in specs}


def test_each_group_is_exactly_its_nets(engine):
    odd = ['A[0]', 'A[1]', 'D(1)', 'x.y', 'x*y', 'a|b', 'a\\b', 'V+', '/S/CK?', '{N}', 'A[0-7]']
    near = ['A0', 'A1', 'xzy', 'xy', 'D1', 'a', 'b', 'VV', '/S/CKx', '/S/IN10', 'N']
    flags, left = er.bus_flags('e', [g('odd', odd), g('in', ['/S/IN1', '/S/IN2'])], set(odd + near + ['/S/IN1', '/S/IN2']))
    assert not left and hits(flags, odd + near + ['/S/IN1', '/S/IN2']) == {'odd': odd, 'in': ['/S/IN1', '/S/IN2']}
    assert flags[-2:] == ['--bus-skew-mm', '2']


def test_a_name_the_engine_takes_and_the_tightest_limit(engine):
    flags, _ = er.bus_flags('e', [g('a=b c', ['n1', 'n2'], tolerance_mm=0.5), g('a_b_c', ['n3', 'n4'])], {'n1', 'n2', 'n3', 'n4'})
    assert sorted(hits(flags, ['n1', 'n3'])) == ['a_b_c', 'a_b_c_2'] and flags[-1] == '0.5'


def test_a_net_goes_by_the_name_the_engine_sees(engine):
    flags, _ = er.bus_flags('e', [g('a', ['n1', 'n2'])], {'n1', 'n2'}, {'n1': 'AIRPAIR1+'})
    assert hits(flags, ['n1', 'AIRPAIR1+', 'n2', 'AIRPAIR11']) == {'a': ['AIRPAIR1+', 'n2']}


@pytest.mark.parametrize('group,why', [
    (g('a', ['n1', 'gone']), 'pads'), (g('a', ['n1', 'n2'], target_mode='length', target_value=40.0), 'target'),
    (g('a', ['n1', 'n2'], tolerance_mm=None, tolerance_ps=5.0), 'mm'), (g('a', ['n1', 'n2'], tolerance_mm=0.0), 'mm'),
    (g('a', ['p', 'n', 'n1']), 'pair'), ({'name': 'a', 'pair': 'USB', 'tolerance_mm': 1.0}, 'pads')])
def test_what_the_engine_cannot_match_is_left_out_with_the_reason(engine, group, why):
    flags, left = er.bus_flags('e', [group], {'n1', 'n2', 'p', 'n'}, pairs=[('p', 'n')])
    assert flags == [] and left[0][0] == 'a' and why in left[0][1]


def test_a_net_belongs_to_the_first_group_only(engine):
    flags, left = er.bus_flags('e', [g('a', ['n1', 'n2']), g('b', ['n2', 'n3'])], {'n1', 'n2', 'n3'})
    assert list(hits(flags, [])) == ['a'] and left == [('b', 'shares a net with another group')]


@pytest.mark.parametrize('text', [None, 'usage\n  --bus-first\n  --buses\n'])
def test_an_engine_without_named_groups_gets_none(engine, text):
    engine['help'] = text
    flags, left = er.bus_flags('e', [g('a', ['n1', 'n2'])], {'n1', 'n2'})
    assert flags == [] and 'does not know' in left[0][1]


BOARD = '(kicad_pcb (version 20260206) (footprint "x" (at 0 0) %s))' % ' '.join('(pad "%d" smd rect (at %d 0) (size 1 1) (layers "F.Cu") (net "%s"))' % (i, i, n) for i, n in enumerate(['n1', 'n2', 'D+', 'D-']))


def _pipe(tmp_path, groups, **cfg):
    p = object.__new__(pl.Pipeline); p.base = str(tmp_path / 'b.kicad_pcb'); open(p.base, 'w').write(BOARD)
    p.cfg = dict({'tracemaker_path': 'e'}, **cfg); p._eng = {'length_groups': groups, 'pairs': []}; p.said = []; p.rec = []
    p.log = p.said.append; p._record = lambda k, v: p.rec.append((k, v))
    return p


def test_the_run_gives_them_and_says_so_once(engine, tmp_path):
    p = _pipe(tmp_path, [g('a', ['n1', 'n2']), g('usb', ['D+', 'D-'])])
    assert p._length_flags(None) == p._length_flags(None) == ['--bus', 'a=(n1|n2)', '--bus-skew-mm', '2']
    assert p.rec == [('engine_length_groups', {'given': 1, 'left_out': [['usb', 'holds a differential pair']]})] and len(p.said) == 2


def test_off_or_unmarked_changes_nothing(engine, tmp_path):
    assert _pipe(tmp_path, [g('a', ['n1', 'n2'])], engine_length_groups=False)._length_flags(None) == []
    for eng in (None, False, {'error': 'x', 'first_nets': []}):
        p = _pipe(tmp_path, []); p._eng = eng
        assert p._length_flags(None) == [] and not p.said and not p.rec


class Stage(pl.Pipeline):
    """The first stage without an engine: the open count with and without the groups."""
    def __init__(self, tmp_path, groups, **opens):
        self.__dict__.update(_pipe(tmp_path, groups).__dict__); self.opens = opens; self.ran = []; self.start()

    def start(self): self.current = 'with'; self.last_gate = {'board': 'with'}; self.last_route = {'source': 'with'}

    def tool_portfolio(self, engines):
        self.ran.append((engines, bool(self._length_flags(None)))); o = self.opens['without']
        if isinstance(o, Exception): raise o
        if o is None: return None
        self.current = 'without'; self.last_gate = {'board': 'without'}; self.last_route = {'source': 'without'}
        return {'unconnected_total': o}


@pytest.mark.parametrize('with_, without, keep', [(3, 1, False), (3, 3, True), (3, 5, True), (3, None, True), (3, RuntimeError('x'), True)])
def test_a_group_never_costs_the_first_stage_a_connection(engine, tmp_path, with_, without, keep):
    p = Stage(tmp_path, [g('a', ['n1', 'n2'])], without=without); gate = {'unconnected_total': with_}
    r = p.tool_groups_cost(['tm_relax'], gate); side = 'with' if keep else 'without'
    assert p.ran == [(['tm_relax'], False)] and (r is gate) == keep
    assert (p.current, p.last_gate['board'], p.last_route['source']) == (side,) * 3
    assert bool(p._length_flags(None)) == keep                       # and so for every engine pass after it
    assert p.rec[-1][0] == 'length_groups_cost' and p.rec[-1][1]['kept'] == keep


def test_the_second_first_stage_runs_only_where_it_can_matter(engine, tmp_path):
    for groups, opens in (([g('a', ['n1', 'n2'])], 0), ([], 3), ([g('usb', ['D+', 'D-'])], 3)):
        p = Stage(tmp_path, groups, without=0); gate = {'unconnected_total': opens}
        assert p.tool_groups_cost(['tm_relax'], gate) is gate and not p.ran and p.current == 'with'


def test_a_raced_leg_knows_the_markings(tmp_path, monkeypatch):
    p = _pipe(tmp_path, [g('a', ['n1', 'n2'])]); p.workdir = str(tmp_path); p._intent = object(); p._domains_path = 'd.json'
    p._eng.update(diff={'U': {'nets': ['D+', 'D-'], 'width_mm': 0.2}}, first_nets=['n1'], entries={'not': 'sent'})

    class Proc:
        pid = 1
        def __init__(self, *a, **k): pass
    monkeypatch.setattr(pl.subprocess, 'Popen', Proc); monkeypatch.setattr(pl.child_registry, 'register_group', lambda *a: None)
    h = p._spawn_leg(0, 'tm_relax'); job = json.load(open(os.path.join(h['dir'], 'job.json')))
    assert job['eng'] == {k: p._eng[k] for k in ('first_nets', 'diff', 'pairs', 'length_groups')}
    assert job['domains_path'] == 'd.json' and job['intent'] is True
    p._eng = False; p._intent = None
    job = json.load(open(os.path.join(p._spawn_leg(1, 'tm_relax')['dir'], 'job.json')))
    assert job['eng'] is None and job['intent'] is False
