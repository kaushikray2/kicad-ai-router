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
"""The solver adapter: (board, constraints, seed, budget) -> placed board
and report.  The default solver is the engine's placer, tracemaker-place;
another one only has to offer the same run()."""
import collections
import json
import math
import os
import re
import subprocess

from .. import naming
from . import child

SOFT_MOAT_MIN, SOFT_MOAT_MAX = 1.0, 4.5     # mm
MOAT, OWN_GAP = 2.0, 2.0     # scale of the free space round a big chip; mm to the parts tied to it, which else lie across the pins beside their own
BETA = 1                     # mm of wire one mm of crowding is worth
EXITS = 2                    # mm of wire one mm of blocked way out of a chip's signal pin is worth: capacitors else stand across the pins beside their own


class SolverError(RuntimeError):
    pass


class TooSlow(SolverError):
    """The placer was stopped by the clock."""


def track_and_gap(board_path):
    """Track width and clearance of the board's default net class (mm)."""
    try:
        with open(naming.sidecar_paths(board_path)[0] or '', encoding='utf-8') as f: c = json.load(f)['net_settings']['classes'][0]
        return float(c.get('track_width') or 0.2), float(c.get('clearance') or 0.2)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return 0.2, 0.2


def moats(P, track, gap):
    """{ref: mm} of free space a chip needs round it for its tracks to get
    out: more pins on an edge need more, more signal layers need less."""
    out = {}; layers = max(1, len(P.b.copper) - (2 if len(P.b.copper) >= 4 else 0))
    for r, f in P.parts.items():
        pads = [p for p in f['pads'] if p['net']]
        if f['cls'] not in ('ic', 'conn') or len(pads) < 8: continue
        c, s = math.cos(math.radians(f['rot'])), math.sin(math.radians(f['rot'])); at = []
        for p in pads:                                     # the part's own frame
            dx, dy = p['x'] - f['x'], p['y'] - f['y']; at.append((dx * c - dy * s, dx * s + dy * c, p))
        x0, x1 = min(a[0] for a in at), max(a[0] for a in at); y0, y1 = min(a[1] for a in at), max(a[1] for a in at)
        near = sorted(math.hypot(a[0] - b[0], a[1] - b[1]) for i, a in enumerate(at) for b in at[i + 1:]); pitch = near[0] if near else 9
        if len(pads) < 16 and pitch > 0.8: continue
        if any(p['drill'] for p in pads) and pitch > 1.5: continue      # tracks leave a header between its pins
        edge = max(sum(abs(a[0] - x0) < .3 for a in at), sum(abs(a[0] - x1) < .3 for a in at), sum(abs(a[1] - y0) < .3 for a in at), sum(abs(a[1] - y1) < .3 for a in at))
        out[r] = round(min(SOFT_MOAT_MAX, max(SOFT_MOAT_MIN, edge * (track + gap) / layers * 0.6)), 2)
    return out


def constraint_file(spec, P, track=0.2, gap=0.2, moat=MOAT, own_gap=OWN_GAP):
    """The engine's --constraints file for one set of constraints.  `moat`
    scales the free space round big chips, `own_gap` is the distance (mm)
    of the parts tied to such a chip; moat 0 leaves both out."""
    known = P.parts; dist = []
    ties = [{k: t[k] for k in ('part', 'pad', 'to', 'to_pad', 'weight')} for t in spec['ties'] if t['part'] in known and t['to'] in known and t['pad'] and t['to_pad']]
    for s in spec['separations']:
        a, b = [r for r in s['a'] if r in known], [r for r in s['b'] if r in known]
        if a and b: dist.append({'a': a, 'b': b, 'mm': s['mm'], 'soft': bool(s.get('soft'))})
    own = {}
    for t in spec['ties']: own.setdefault(t['to'], set()).add(t['part'])
    if moat:
        for r, mm in sorted(moats(P, track, gap).items()):
            near = sorted(x for x in own.get(r, ()) if x != r and x in known)
            dist.append({'a': [r], 'b': '*', 'except': near, 'mm': round(mm * moat, 2), 'soft': True})
            if near: dist.append({'a': [r], 'b': near, 'mm': own_gap, 'soft': True})
    once = collections.Counter(f['ref'] for f in P.b.footprints)      # a hole without a net may have to stay too
    out = {'version': 1, 'ties': ties, 'distances': dist, 'rooms': one_room([dict(m, refs=[r for r in m['refs'] if r in known]) for m in spec['rooms']], {a['ref'] for a in spec['anchors']} | {r for r, f in known.items() if f['locked']}),
           'fixed': [a['ref'] for a in spec['anchors'] if a['ref'] in known or once[a['ref']] == 1]}
    return out


def one_room(rooms, stay=()):
    """[{refs, rect}] with every part in one room: the placer takes no
    more.  A part in several gets what they share; those that `stay` need
    none."""
    got = collections.OrderedDict(); out = collections.OrderedDict()
    for m in rooms:
        for r in dict.fromkeys(m['refs']): got.setdefault(r, []).append(m)
    for r, ms in got.items():
        q = tuple(f(m['rect'][i] for m in ms) for i, f in enumerate((max, max, min, min)))
        if len(ms) > 1 and r in stay: continue
        if len(ms) > 1 and (q[0] >= q[2] or q[1] >= q[3]): raise ValueError('%s is to be in areas that do not overlap: %s. Change one of them in the design intent' % (r, ' and '.join(m.get('name') or 'an area' for m in ms)))
        out.setdefault((tuple(m.get('name') for m in ms), q), []).append(r)
    return [{'refs': refs, 'rect': list(q)} for (_n, q), refs in out.items()]


def placer_path(cfg):
    """tracemaker-place: set by the user, or beside the router."""
    p = (cfg or {}).get('placer_path') or ''
    if p: return p
    t = (cfg or {}).get('tracemaker_path') or ''
    return os.path.join(os.path.dirname(t), 'tracemaker-place' + ('.exe' if t.lower().endswith('.exe') else '')) if t else ''


_help = {}


def supports(path, flag):
    st = os.stat(path); key = (path, st.st_mtime_ns, st.st_size)
    if key not in _help: _help[key] = subprocess.run([path, '--help'], capture_output=True, encoding='utf-8', errors='replace', timeout=30).stdout
    return re.search(re.escape(flag) + r'\b', _help[key]) is not None


def side_flags(engine, stay):
    """Placer options that let parts change side, all but `stay`."""
    if getattr(engine, 'path', None) and not supports(engine.path, '--flip'): raise SolverError('This tracemaker-place is too old: it cannot use both sides of the board.')
    return ['--flip'] + (['--keep-side', ','.join(stay)] if stay else [])


def can_arrange(engine):
    """Can this placer start from different arrangements of the big parts?"""
    return bool(getattr(engine, 'path', None)) and supports(engine.path, '--arrange')


class EnginePlacer:
    """tracemaker-place in full mode; from scratch unless told otherwise."""

    def __init__(self, path, threads=8, effort=1.0, timeout_s=1800):
        if not path or not os.path.isfile(path): raise SolverError('Placing on this computer needs the program tracemaker-place beside TraceMaker%s. Without it, place on a backend.' % (': it was not found at %s' % path if path else ''))
        if not supports(path, '--constraints'): raise SolverError('This tracemaker-place is too old: it does not take placement constraints.')
        self.path, self.threads, self.effort, self.timeout_s = path, threads, effort, timeout_s

    def run(self, board, constraints, out, seed=1, scratch=True, extra=()):
        """Writes the placed board to `out`; returns the solver's report."""
        cf, rep = out + '.constraints.json', out + '.place.json'
        with open(cf, 'w', encoding='utf-8') as f: json.dump(constraints, f, indent=1)
        cmd = [self.path, board, '-o', out, '--mode', 'full', '--seed', str(seed), '--threads', str(self.threads), '--effort', str(self.effort), '--no-decap-affinity', '--component-rules', 'off', '--beta', str(BETA), '--constraints', cf, '--json', rep]
        cmd += (['--exits', str(EXITS)] if supports(self.path, '--exits') else []) + (['--scratch'] if scratch else []) + list(extra)
        try: p = child.run(cmd, self.timeout_s)
        except subprocess.TimeoutExpired: raise TooSlow('the placer did not finish within %d s' % self.timeout_s)
        # 0 legal, 2 written but with conflicts; anything else wrote nothing useful
        if p.returncode not in (0, 2) or not os.path.isfile(out): raise SolverError((p.stderr or p.stdout or '').strip()[-400:] or 'the placer stopped with code %s' % p.returncode)
        with open(rep, encoding='utf-8') as f: r = json.load(f)
        return dict(r, legal=p.returncode == 0)
