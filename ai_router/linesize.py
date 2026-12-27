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
"""Track width (and pair gap) for a target impedance on one copper layer
of a stackup.  One model for the pipeline, the report and the KiCad
writer, so they cannot disagree."""
try:
    from . import tlcalc
except ImportError:
    import tlcalc


def layer_model(entry, cu, ncu):
    """Build the tlcalc model for ONE copper layer of an
    impedance marking: {'fn': w -> TLResult, 'model': name,
    'flags': [...]} or an {'error': ...} dict (with model/
    flags where the original solver path carried them).
    Extracted verbatim from _eng_layer_width so the width
    solver and the per-layer Z0 band check (#67 tol_pct,
    rfcheck GATE-13) share ONE model and can never drift."""
    f = entry.get('freq_hz') or 0.0
    t = cu.get('thickness_mm')
    flags = []
    if t is None:
        t = 0.035
        flags.append('cu_thickness_assumed_0.035')
    cls = cu.get('class')
    if cls in ('surface_top', 'surface_bottom'):
        diel = cu.get('diel_below') if cls == 'surface_top' else cu.get('diel_above')
        if not diel or not diel.get('thickness_mm'):
            return {'error': 'no dielectric inside the surface layer'}
        h = diel['thickness_mm']
        er = entry.get('dk') or diel.get('er')
        if not er:
            return {'error': 'dielectric er unknown and no dk in marking'}
        tand = diel.get('loss_tangent') or 0.0
        if entry.get('model') == 'coplanar':
            gap = entry.get('gap_mm')
            if not gap:
                return {'error': 'coplanar marking needs gap_mm'}
            fn = lambda w: tlcalc.coplanar(w, gap, h, t, er, f_hz=f,
                                            grounded=ncu > 1, tand=tand)
            model = 'coplanar'
        else:
            mask = None
            want = entry.get('mask')
            sm = cu.get('mask')
            if want == 'covered' or (want is None and sm):
                if sm and sm.get('thickness_mm'):
                    mask = (sm['thickness_mm'], sm.get('er') or 3.5)
                    if not sm.get('er'):
                        flags.append('mask_er_assumed_3.5')
                else:
                    mask = (0.02, 3.5)
                    flags.append('mask_assumed_0.02mm_er3.5')
            fn = lambda w: tlcalc.microstrip(w, h, t, er, f_hz=f,
                                              tand=tand, mask=mask)
            model = 'microstrip'
    elif cls == 'inner':
        da, db = cu.get('diel_above'), cu.get('diel_below')
        if (not da or not db or not da.get('thickness_mm')
                or not db.get('thickness_mm')):
            return {'error': 'inner layer lacks dielectric on both sides'}
        h1 = db['thickness_mm']  # gap from strip face to the lower plane
        h2 = da['thickness_mm']
        b = h1 + t + h2
        if entry.get('dk'):
            er = entry['dk']
        elif da.get('er') and db.get('er'):
            er = (da['er'] * h2 + db['er'] * h1) / (h1 + h2)
            if abs(da['er'] - db['er']) > 0.05:
                flags.append('mixed_dielectric_er_weighted')
        else:
            er = da.get('er') or db.get('er')
        if not er:
            return {'error': 'dielectric er unknown and no dk in marking'}
        tand = da.get('loss_tangent') or db.get('loss_tangent') or 0.0
        fn = lambda w: tlcalc.stripline(w, b, t, er, a=h1, f_hz=f, tand=tand)
        model = 'stripline'
    else:
        return {'error': 'unknown layer class %r' % (cls,)}
    return {'fn': fn, 'model': model, 'flags': flags}


def layer_width(entry, cu, ncu):
    m = layer_model(entry, cu, ncu)
    if m.get('error'):
        return m
    fn, model, flags = m['fn'], m['model'], m['flags']
    target = entry['z0_ohm']
    try:
        w = tlcalc.solve_width(lambda ww: fn(ww).z0, target)
    except ValueError as e:
        # #145 (B20 row 4): one unsolvable geometry (e.g. a
        # coplanar gap the thickness correction consumes) must
        # fail THIS net, not the whole sizing stage
        return {'model': model, 'flags': flags,
                'error': 'geometry unsolvable: %s' % e}
    if w is None:
        return {'model': model, 'flags': flags,
                'error': 'target z0 unreachable in width range'}
    res = fn(w)
    return {'model': model, 'width_mm': round(w, 4),
            'z0_at_width': round(res.z0, 3), 'eps_eff': round(res.eps_eff, 4),
            'in_range': res.in_range, 'flags': flags + list(res.flags),
            'loss_db_per_mm': res.loss_db_per_mm}


def diff_model(pair, cu):
    # #67 Step 3: edge-coupled pair geometry for one layer.  Surface
    # layers use tlcalc's IPC-2141A / AN-905 differential microstrip
    # form, inner layers the Cohn differential stripline; the
    # single-ended companion is the same layer's Step 1 model.
    # Solder mask is not modelled for pairs in this draft (flagged).
    t = cu.get('thickness_mm') or 0.035
    cls = cu.get('class')
    flags = ['diff_mask_not_modelled'] if cls in ('surface_top', 'surface_bottom') else []
    if cls in ('surface_top', 'surface_bottom'):
        diel = cu.get('diel_below') if cls == 'surface_top' else cu.get('diel_above')
        if not diel or not diel.get('thickness_mm'):
            return {'error': 'no dielectric inside the surface layer'}
        h = diel['thickness_mm']
        er = pair.get('dk') or diel.get('er')
        if not er:
            return {'error': 'dielectric er unknown and no dk in marking'}
        diff_of = lambda w, s: tlcalc.diff_microstrip(w, s, h, t, er)
        single_of = lambda w: tlcalc.microstrip(w, h, t, er, f_hz=pair.get('freq_hz') or 0.0)
        model = 'diff_microstrip'
    elif cls == 'inner':
        da, db = cu.get('diel_above'), cu.get('diel_below')
        if (not da or not db or not da.get('thickness_mm')
                or not db.get('thickness_mm')):
            return {'error': 'inner layer lacks dielectric on both sides'}
        h1 = db['thickness_mm']
        h2 = da['thickness_mm']
        b = h1 + t + h2
        if pair.get('dk'):
            er = pair['dk']
        elif da.get('er') and db.get('er'):
            er = (da['er'] * h2 + db['er'] * h1) / (h1 + h2)
        else:
            er = da.get('er') or db.get('er')
        if not er:
            return {'error': 'dielectric er unknown and no dk in marking'}
        if da.get('er') and db.get('er') and not pair.get('dk') and abs(da['er'] - db['er']) > 0.05:
            flags.append('mixed_dielectric_er_weighted')
        diff_of = lambda w, s: tlcalc.diff_stripline(w, s, b, t, er, a=h1)
        single_of = lambda w: tlcalc.stripline(w, b, t, er, a=h1)
        model = 'diff_stripline'
    else:
        return {'error': 'unknown layer class %r' % (cls,)}
    return {'diff_of': diff_of, 'single_of': single_of, 'model': model, 'flags': flags}


def diff_layer(pair, cu, ncu):
    m = diff_model(pair, cu)
    if m.get('error'):
        return m
    model, flags = m['model'], m['flags']
    r = tlcalc.solve_diff_geometry(m['diff_of'], m['single_of'], pair['zdiff_ohm'],
                                    gap_mm=pair.get('gap_mm'),
                                    width_mm=pair.get('width_mm'))
    if 'error' in r:
        return {'model': model, 'flags': flags, 'error': r['error']}
    r = dict(r)
    r['model'] = model
    r['flags'] = flags + list(r.get('flags') or [])
    return r
