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

"""cmd_summary's report-only censuses must degrade, not abort
(F1 part 2, owner review on PR #328, refs #301).

The #301 crash proved a reporting path can kill the whole
summary. The three report-only censuses -- _via_on_pad_census,
_pour_stranded, _split_details -- now run through
_report_only_census: a failure records {'error': '<Type>: <msg>'}
in the census's slot, logs one stderr line, and the summary
completes with every gate number unchanged. Gate-critical counts
stay unwrapped and still fail loudly.

The board is synthetic: a split SIG net (two unconnected pads,
one carrying a centred via so the via-on-pad census is nonzero)
and a POUR net whose only in-outline pad is stranded (one-pad
island), so all three censuses produce real output.

Run: python3 tests/test_summary_census_guard.py"""
import contextlib, importlib.machinery, importlib.util, io, json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_router'))
try:
    import pcbnew
except ImportError:
    import pytest
    pcbnew = pytest.importorskip('pcbnew')
ld = importlib.machinery.SourceFileLoader('w', os.path.join(os.path.dirname(__file__), '..', 'ai_router', 'worker.py'))
sp = importlib.util.spec_from_loader('w', ld); w = importlib.util.module_from_spec(sp); sp.loader.exec_module(w)


def NM(v): return int(round(v * 1e6))


def _board(path):
    b = pcbnew.BOARD()
    sig = pcbnew.NETINFO_ITEM(b, 'SIG'); b.Add(sig); sig_code = sig.GetNetCode()
    pour = pcbnew.NETINFO_ITEM(b, 'POUR'); b.Add(pour); pour_code = pour.GetNetCode()

    def pad(ref, x, y, code):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); b.Add(fp)
        p = pcbnew.PAD(fp); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetSize(pcbnew.VECTOR2I(NM(2), NM(2)))
        p.SetPosition(pcbnew.VECTOR2I(NM(x), NM(y)))
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.F_Cu); p.SetLayerSet(ls)
        p.SetNetCode(code); p.SetName('1'); fp.Add(p); return p
    pad('U1', 10, 10, sig_code)
    pad('U2', 80, 10, sig_code)  # SIG split: two clusters
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(pcbnew.VECTOR2I(NM(10), NM(10)))  # centred on U1's pad
    v.SetWidth(NM(0.8)); v.SetDrill(NM(0.4)); v.SetNetCode(sig_code)
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); b.Add(v)
    pad('P1', 30, 30, pour_code)  # inside the pour outline, alone on its island
    pad('P2', 90, 80, pour_code)
    z = pcbnew.ZONE(b)
    z.SetLayer(pcbnew.F_Cu); z.SetNetCode(pour_code)
    z.SetLocalClearance(NM(0.2))
    poly = z.Outline(); poly.NewOutline()
    for (x, y) in [(20, 20), (45, 20), (45, 45), (20, 45)]:
        poly.Append(pcbnew.VECTOR2I(NM(x), NM(y)))
    b.Add(z)
    filler = pcbnew.ZONE_FILLER(b); filler.Fill(b.Zones())
    pcbnew.SaveBoard(path, b)


_PATH = None


def _path():
    global _PATH
    if _PATH is None:
        td = tempfile.mkdtemp(); _PATH = os.path.join(td, 'g.kicad_pcb')
        _board(_PATH)
    return _PATH


def _summary(fast=True):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        res = w.cmd_summary(_path(), fast=fast)
    return res, err.getvalue()


def _canon(res, drop_top=(), strip_split=False):
    r = dict(res)
    for k in drop_top: r.pop(k, None)
    nets = []
    for n in r['nets']:
        n = dict(n)
        if strip_split:
            for k in ('split_endpoints', 'split_endpoints_total', 'split_overlaps'): n.pop(k, None)
        nets.append(n)
    r['nets'] = nets
    return json.dumps(r, sort_keys=True, default=str)


def _baseline():
    res, errlog = _summary()
    assert errlog == '', errlog
    sig = [n for n in res['nets'] if n['net'] == 'SIG'][0]
    assert sig['components'] == 2 and 'split_endpoints' in sig, sig
    assert res['via_on_pad']['centre_same_net'] >= 1, res['via_on_pad']
    assert res.get('pour_stranded_total', 0) >= 1, res.get('pour_stranded')
    assert 'pour_stranded_error' not in res and 'split_details_error' not in res, res
    return res


def _patched(fname, fnattr):
    orig = getattr(w, fnattr)
    def raiser(*a, **k): raise RuntimeError('boom-' + fname)
    setattr(w, fnattr, raiser)
    try:
        return _summary()
    finally:
        setattr(w, fnattr, orig)


def test_via_on_pad_failure_records_error_and_completes():
    base = _baseline()
    res, errlog = _patched('via_on_pad', '_via_on_pad_census')
    assert res['via_on_pad'] == {'error': 'RuntimeError: boom-via_on_pad'}, res['via_on_pad']
    lines = [l for l in errlog.splitlines() if l.strip()]
    assert len(lines) == 1 and 'via_on_pad' in lines[0], errlog
    r = dict(res); r['via_on_pad'] = base['via_on_pad']
    assert _canon(r) == _canon(base)  # gate numbers + other censuses unchanged


def test_pour_stranded_failure_records_error_and_completes():
    base = _baseline()
    res, errlog = _patched('pour_stranded', '_pour_stranded')
    assert res['pour_stranded_error'] == {'error': 'RuntimeError: boom-pour_stranded'}, res.get('pour_stranded_error')
    assert 'pour_stranded' not in res and 'pour_stranded_total' not in res, res
    lines = [l for l in errlog.splitlines() if l.strip()]
    assert len(lines) == 1 and 'pour_stranded' in lines[0], errlog
    assert _canon(res, drop_top=('pour_stranded_error',)) == _canon(base, drop_top=('pour_stranded', 'pour_stranded_total'))


def test_split_details_failure_records_error_and_completes():
    base = _baseline()
    res, errlog = _patched('split_details', '_split_details')
    assert res['split_details_error'] == {'error': 'RuntimeError: boom-split_details'}, res.get('split_details_error')
    sig = [n for n in res['nets'] if n['net'] == 'SIG'][0]
    assert sig['components'] == 2 and 'split_endpoints' not in sig, sig  # split COUNT (gate) intact, detail absent
    lines = [l for l in errlog.splitlines() if l.strip()]
    assert len(lines) == 1 and 'split_details' in lines[0], errlog
    assert _canon(res, drop_top=('split_details_error',), strip_split=True) == _canon(base, strip_split=True)


def test_full_path_via_on_pad_failure_records_error():
    orig = w._via_on_pad_census
    def raiser(*a, **k): raise RuntimeError('boom-via_on_pad')
    w._via_on_pad_census = raiser
    try:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            res = w.cmd_summary(_path(), fast=False)
    finally:
        w._via_on_pad_census = orig
    assert res['via_on_pad'] == {'error': 'RuntimeError: boom-via_on_pad'}, res['via_on_pad']
    assert res['tracks'] == 0 and res['vias'] == 1, res  # full summary still complete


def test_gate_critical_failure_still_propagates():
    # the layer census feeds gate-critical counts (tracks_by_layer ->
    # banned_layer_tracks): it is NOT behind the guard, so a failure
    # must abort the summary exactly as before.
    orig = w.copper_stack
    def raiser(*a, **k): raise RuntimeError('boom-copper_stack')
    w.copper_stack = raiser
    try:
        try:
            w.cmd_summary(_path(), fast=True)
        except RuntimeError as e:
            assert 'boom-copper_stack' in str(e), e
        else:
            raise AssertionError('gate-critical failure was swallowed')
    finally:
        w.copper_stack = orig


if __name__ == '__main__':
    test_via_on_pad_failure_records_error_and_completes()
    test_pour_stranded_failure_records_error_and_completes()
    test_split_details_failure_records_error_and_completes()
    test_full_path_via_on_pad_failure_records_error()
    test_gate_critical_failure_still_propagates()
    print('summary census guard OK')
