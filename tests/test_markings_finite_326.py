# SPDX-License-Identifier: GPL-3.0-or-later
"""#326: a NaN typed in the editor was saved, and the next load refused
the whole markings file."""
import math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pytest
from ai_router import markings, markings_model as mm


@pytest.mark.parametrize('bad', [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize('data', [
    lambda v: {'impedance': [{'net': 'RF', 'z0_ohm': v}]},
    lambda v: {'power': [{'net': 'V', 'voltage': {'nominal_v': v}}]},
    lambda v: {'power_corners': {'ambient_c': v}}])
def test_a_non_finite_number_is_never_saved(tmp_path, bad, data):
    p = str(tmp_path / 'b.ai-router-markings.json')
    markings.save_markings(p, {'impedance': [{'net': 'RF', 'z0_ohm': 50.0}]})
    before = open(p).read()
    with pytest.raises(markings.MarkingsError, match='finite'):
        markings.save_markings(p, data(bad))
    assert open(p).read() == before


def test_an_overflowing_literal_is_refused_on_load(tmp_path):
    (tmp_path / 'b.ai-router-markings.json').write_text('{"impedance": [{"net": "RF", "z0_ohm": 1e999}]}')
    with pytest.raises(markings.MarkingsError, match='finite'):
        markings.load_markings(str(tmp_path / 'b.kicad_pcb'))


@pytest.mark.parametrize('typed', ['nan', 'inf', '-Infinity', '1e999', 'x'])
def test_the_form_names_the_field(typed):
    for read in (mm._req_float, mm._opt_float):
        with pytest.raises(ValueError, match='Target Z0 must be a number'):
            read({'z0': typed}, 'z0', 'Target Z0')
    assert mm._req_float({'z0': '50'}, 'z0', 'Target Z0') == 50.0
