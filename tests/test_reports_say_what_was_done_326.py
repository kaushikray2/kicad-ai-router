# SPDX-License-Identifier: GPL-3.0-or-later
"""#326: a confirmation covers one value, a report row claims a keepout
only when one was applied, and unapplied HV fields say so."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from ai_router import kbclient, markings_model as mm


def _est(v, cond='max'):
    return {'mpn': 'IC', 'datasheet_rev': 'C', 'kind': 'peak', 'value_a': v, 'conditions': cond, 'citation': {'page': 1}}


def _cache(tmp_path, *ests):
    c = kbclient.KbCache(str(tmp_path / 'kb.json'))
    c.store_estimates(ests)
    return c


def test_a_new_value_needs_a_new_confirmation(tmp_path):
    c = _cache(tmp_path, _est(1.0))
    assert c.confirm('IC', 'C', 'peak')
    c.store_estimates([_est(1.0)])
    assert c.confirmed('IC', 'C', 'peak')['value_a'] == 1.0, 'the same value again stays confirmed'
    for changed in (_est(9.0), _est(1.0, 'typical')):
        c.store_estimates([changed])
        c = kbclient.KbCache(c.path)
        assert c.confirmed('IC', 'C', 'peak') is None
        assert c.pending('IC', 'C') == [changed], 'and it is back in the review queue'
    assert c.confirm('IC', 'C', 'peak') and c.confirmed('IC', 'C', 'peak')['conditions'] == 'typical'


def test_a_record_from_before_values_were_kept(tmp_path):
    c = _cache(tmp_path, _est(1.0))
    c.confirm('IC', 'C', 'peak')
    rec = c.data['entries']['IC@C']['confirmed']['peak']
    rec.pop('value_a', None); rec.pop('conditions', None)
    assert c.confirmed('IC', 'C', 'peak'), 'still the estimate that was confirmed'
    c.store_estimates([_est(9.0)])
    assert c.confirmed('IC', 'C', 'peak') is None


def _hv(**kw):
    a = dict({'domain': 'HV', 'peak_v': 400, 'implicit': False}, **kw)
    r, = mm.summarize_report({'hv_domains': {'status': 'ok', 'pairs': [], 'assumptions': [a]}})['rows']
    return r['verdict'], r['detail']


def test_unapplied_insulation_is_not_a_pass():
    v, d = _hv(insulation='reinforced', material_group='II')
    assert v == 'WARN' and 'reinforced insulation is recorded only' in d and 'material group II' in d, (v, d)
    assert _hv(insulation='reinforced', min_clearance_mm=5.5)[0] == 'WARN', 'both distances are needed'
    assert _hv(insulation='reinforced', material_group='II', min_clearance_mm=5.5, min_creepage_mm=8.0) == ('PASS', 'peak 400 V')
    assert _hv(insulation='functional') == _hv() == ('PASS', 'peak 400 V')


def test_a_keepout_that_was_not_applied_is_not_claimed():
    q = {'name': 'Q', 'intrusions': [], 'pass': True, 'materialise': True, 'enforced_in_domains': False}
    r, = mm.summarize_report({'quiet_nets': {'results': [q]}})['rows']
    assert 'NOT applied' in r['detail'] and 'keepout materialised' not in r['detail'] and r['verdict'] == 'WARN', r
