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

"""Deterministic pipeline tools for the AI Router plugin.

Every tool works on FILES in a work directory; the user's open board is
never modified. The gate is kicad-cli DRC after a zone refill — the same
gate used to validate the method by hand."""
import copy, hashlib, json, math, os, re, shutil, signal, subprocess, sys, time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
WORKER = os.path.join(HERE, 'worker.py')
RACE_LEG = os.path.join(HERE, 'race_leg.py')  # Phase 2E (#66): one portfolio leg, run as a child process

ENGINE_NOT_SET = 'TraceMaker is not configured. Set the path to its program (tracemaker_path), or run on a backend.'

def _run(cmd, **kw):
    # AUTO inside a placement (place/flow.py): the program that is running
    # ends when the user stops it.  Every other run: subprocess.run.
    return child_registry.run(cmd, **kw) if child_registry.stoppable() else subprocess.run(cmd, **kw)


class PipelineError(Exception):
    pass

class DeadlinePassed(PipelineError):
    # Phase 2E (#61): the run's shared deadline has passed -- a
    # tool raises this instead of STARTING new work. It is a
    # PipelineError so the policies' existing failure handling
    # unwinds the run to finalize (which delivers the best board
    # so far), never a hard crash.
    pass

# Phase 2E (#61): the one wall-clock deadline shared by every
# worker in a run. It is an absolute point in time (epoch
# seconds), never a duration: run_job converts the configured
# time_limit_s once, at job start, and every process in the run
# -- this pipeline, its worker subprocesses, the portfolio race
# children -- compares against the same instant, inherited
# through this environment variable (cfg['deadline_epoch'] is
# the in-process spelling and wins when both are present).
DEADLINE_ENV = 'AIR_DEADLINE_EPOCH'

def with_deadline(cfg, now=None):
    # (#321): a copy of cfg with time_limit_s turned into the run's
    # deadline, for local runs; before, only the backend did this and
    # the setting did nothing locally. A copy, because the dialog keeps
    # and saves its cfg, and the next run needs its own deadline.
    try: limit = int(cfg.get('time_limit_s') or 0)
    except (TypeError, ValueError): limit = 0
    out = dict(cfg)
    if limit > 0: out['deadline_epoch'] = (time.time() if now is None else now) + limit
    return out

def _atomic_copy(src, dst):
    # #61: write beside the target, rename over it -- a reader
    # (or a kill) at any instant sees either the old complete
    # file or the new complete file, never a partial one.
    tmp = dst + '.tmp-%d' % os.getpid()
    shutil.copy(src, tmp)
    os.replace(tmp, dst)

# DRC classes a finish/heal step can plausibly ADD with its copper;
# the gate guard reverts a step that increases any of them (v1.2.3:
# widened from the original 3 -- hole_clearance and tracks_crossing
# are real finisher failure modes the old guard could not see).
# P2.1b (#155): the order tool_fix_violations works fault classes
# in -- shorts before clearances before hole rules before the
# cosmetic end of the list (plan.md P2.1b).
FAULT_FIX_ORDER = ('shorting_items', 'tracks_crossing', 'clearance',
                   'hole_clearance', 'hole_to_hole', 'items_not_allowed',
                   'copper_edge_clearance', 'annular_width', 'via_diameter',
                   'drill_out_of_range', 'track_width', 'solder_mask_bridge',
                   'track_dangling', 'via_dangling', 'copper_sliver')
FAULT_CLASSES = ('shorting_items', 'clearance', 'items_not_allowed',
                 'tracks_crossing', 'hole_clearance', 'hole_to_hole',
                 'copper_edge_clearance', 'annular_width', 'via_diameter',
                 'drill_out_of_range', 'track_width', 'solder_mask_bridge',
                 'track_dangling', 'via_dangling', 'copper_sliver')  # v1.9.6 (#39): sliver added -- clean-pass counts it, so the accept key must see it
# Copper-layer DRC classes for reporting (excludes silk/text/library
# noise and unconnected_items, which is tracked separately).
COPPER_CLASSES = FAULT_CLASSES  # v1.9.6 (#39): identical since sliver joined FAULT_CLASSES (kept as a name for reporting call sites)

# v1.11.5 (#123): relative import FIRST (dialog.py's pattern) -- in
# KiCad's package context a top-level 'config' module is not
# importable, and the old absolute-only import silently fell back
# to {} there, leaving hard-coded literals to disagree with
# config.py for any caller passing a partial config. The literals
# at the use sites are reconciled with config.py: reroute_accept
# 'connectivity' (was 'faults' in tool_reroute_window).
try:
    from .config import DEFAULTS as _CFG_DEFAULTS
except Exception:
    try:
        from config import DEFAULTS as _CFG_DEFAULTS
    except Exception:
        _CFG_DEFAULTS = {}

try:
    from . import naming
    from . import kicad_tools
except Exception:
    import naming
    import kicad_tools
# v1.12.2 (#170): the Phase 2 engine run contracts (pure helpers:
# route flags, exit-code mapping, stopped_by, why_open lines).
try:
    from . import engine_run
except Exception:
    import engine_run
# (#311): cgroup OOM-kill confirmation for the SIGKILL naming
# surfaces (_worker, the gate DRC, engine_error callers).
try:
    from . import oom_probe
except Exception:
    import oom_probe
# (#314): the backend runner's child-process registry -- detached
# children register their process groups so a cancel reaches the
# whole tree; spawn_kwargs arms PR_SET_PDEATHSIG on Linux when
# the registry is configured.
try:
    from . import child_registry
except Exception:
    import child_registry
# (#334): KiCad's per-type DRC report limit, shared with worker.py.
try:
    from . import drc_caps
except Exception:
    import drc_caps

try:
    from . import netclasses as _netclasses
    from .netclasses import _ENG_DEFAULT_CLASS, _nc_priority, _nc_open, _nc_match, _nc_effective, _nc_add, _nc_label, _nc_save
except Exception:
    import netclasses as _netclasses
    from netclasses import _ENG_DEFAULT_CLASS, _nc_priority, _nc_open, _nc_match, _nc_effective, _nc_add, _nc_label, _nc_save

# Engineered nets (#67 Step 1, branch-only): markings sidecar + TL
# calculator.  Defensive import in the config pattern -- a run without
# markings must behave byte-identically to before, so any failure here
# simply disables the feature.
_ENG_IMPORT_ERROR = None
try:
    from ai_router import markings as _markings
    from ai_router import tlcalc as _tlcalc
    from ai_router import linesize as _linesize
    from ai_router import rfcheck as _rfcheck
    from ai_router import engineview as _engineview
    from ai_router import kicad_text as _kicad_text
    from ai_router import powertree as _powertree
    from ai_router import powerplan as _powerplan
    from ai_router import wcca as _wcca
    from ai_router import kbclient as _kbclient
    from ai_router import library_rules as _library_rules
    from ai_router import placement_audit as _placement_audit
    from ai_router import lengthmatch as _lengthmatch
    from ai_router import hvdomains as _hvdomains
    from ai_router import quietnets as _quietnets
    from ai_router import intent as _intent_mod
    from ai_router import kicad_writer as _kicad_writer
    from ai_router import fabs as _fabs
    from ai_router import rolecheck as _rolecheck
except Exception as _e:
    # #140 (B14): the old flat-import fallback could never
    # succeed -- five of these modules use relative imports, so
    # the fallback always collapsed to all-None after partially
    # binding names, indistinguishable from a real failure.  It
    # is gone: package import or nothing, the exception is kept
    # for the loud failure in setup() (#150), and every handle is
    # defined either way.
    _ENG_IMPORT_ERROR = repr(_e)
    _markings = _rolecheck = _fabs = None
    _tlcalc = None
    _linesize = None
    _rfcheck = None
    _engineview = _kicad_text = None
    _powertree = None
    _powerplan = None
    _wcca = None
    _kbclient = None
    _library_rules = None
    _placement_audit = None
    _lengthmatch = None
    _hvdomains = None
    _quietnets = None

def resolve_ban_names(raw, aliases):
    # v1.10.1 (#49): the ONE layer-law resolution point. raw config
    # names (canonical, board-specific, any case) -> canonical names
    # via the board's alias map from the worker summary; anything else
    # comes back as unknown so the caller can fail loudly instead of
    # each consumer silently dropping the name (the finisher resolved
    # names since v1.9, but TraceMaker's command line, the gate census
    # and the law policy string-matched the raw config).
    out, unknown = [], []
    for n in raw:
        c = (aliases or {}).get(str(n).strip().lower())
        if c is None: unknown.append(n)
        elif c not in out: out.append(c)
    return out, unknown

def _parse_factor(tok):
    # v1.11.5 (#121): a layer-cost factor is a number 1..1000 with
    # up to two decimal places ('1', '1.5', '1.25') -- the range
    # where a price nudges rather than switches is roughly 1.1-3,
    # mostly fractional, and the engine has always accepted
    # fractions (per-mille internally). Returns the float, or None
    # when the token is not of that shape. The worker carries the
    # same check (it loads standalone).
    if not tok or tok.count('.') > 1: return None
    whole, dot, frac = tok.partition('.')
    if not whole.isdigit(): return None
    if dot and (not frac.isdigit() or len(frac) > 2): return None
    return float(tok)

def parse_layer_cost(spec):
    # v1.11 (#73): the layer_cost config spec, engine syntax:
    # comma-separated LAYER=FACTOR pairs ('In1.Cu=10,In2.Cu=10'),
    # factor a number 1..1000 (1 = normal cost; fractional factors
    # to two decimal places since v1.11.5, #121). Returns
    # (pairs, error): pairs is a list of (name, factor) in spec
    # order, [] for an empty/off spec; on ANY malformed token the
    # whole spec is rejected -- (None, reason) -- and the caller
    # treats layer_cost as off. Partial pricing would silently
    # misprice a layer the user named, so there is no salvage mode.
    if spec is None: return [], None
    spec = str(spec).strip()
    if not spec: return [], None
    pairs, seen = [], set()
    for tok in spec.split(','):
        tok = tok.strip()
        if not tok: continue
        if '=' not in tok:
            return None, 'token %r is not LAYER=FACTOR' % tok
        name, _eq, fac = tok.partition('=')
        name = name.strip(); fac = fac.strip()
        if not name:
            return None, 'token %r has an empty layer name' % tok
        f = _parse_factor(fac)
        if f is None:
            return None, 'factor %r for layer %r is not a number (up to two decimal places)' % (fac, name)
        if f < 1 or f > 1000:
            return None, 'factor %r for layer %r is outside 1..1000' % (fac, name)
        if name.lower() in seen:
            return None, 'layer %r is priced twice' % name
        seen.add(name.lower())
        pairs.append((name, f))
    if not pairs:
        return None, 'spec %r names no layers' % spec
    return pairs, None

def resolve_cost_names(pairs, aliases):
    # v1.11 (#73): resolve parsed layer_cost pairs against a board's
    # alias map, the resolve_ban_names discipline -- canonical name
    # out, unknown names reported (never silently dropped by this
    # function; the caller warns and drops). Two spellings of one
    # canonical layer: the first in spec order wins.
    out, unknown, seen = [], [], set()
    for name, fac in pairs or []:
        c = (aliases or {}).get(str(name).strip().lower())
        if c is None: unknown.append(name)
        elif c not in seen:
            seen.add(c); out.append((c, fac))
    return out, unknown

def _fmt_factor(f):
    # Canonical factor spelling: integral factors without a decimal
    # point (an integer spec's engine command line stays
    # byte-identical to the pre-fractional format), fractions
    # trimmed of trailing zeros.
    f = float(f)
    if f == int(f): return str(int(f))
    return ('%.2f' % f).rstrip('0')

def format_layer_cost(pairs):
    # Canonical spec string for --layer-cost / the ledger.
    return ','.join('%s=%s' % (n, _fmt_factor(f)) for n, f in pairs or [])

def cost_tail(g):
    # v1.11.4 (#114): the layer-cost tail shared by every keep/discard
    # key in the stack (_accept_key here, the orchestrator's
    # _final_key). The gate dict carries cost_weighted_wirelength_mm
    # only when a layer_cost spec resolved onto the board; without
    # one the tail is a constant 0.0, so uncosted runs compare
    # exactly as they did before the term existed.
    w = (g or {}).get('cost_weighted_wirelength_mm')
    return 0.0 if w is None else float(w)

def starved_delta(g):
    # v1.11.5 (#116): the routing-caused starved_thermal delta the
    # gate baked into this record (CP_delta style: the board's own
    # base count subtracted, floored at 0 -- pre-existing
    # placement-caused thermals are not the routing's to answer
    # for). Absent on records from before the tier existed: 0.
    return int((g or {}).get('starved_thermal_delta') or 0)

def banned_delta(g):
    # v1.12.2 (#175): the routing-caused banned-layer delta the gate
    # baked into this record (the #116 treatment: the base board's
    # own count under the same law subtracted, floored at 0 --
    # inherited tracks on a banned layer are not this run's to
    # answer for, and each variant Pipeline baking its own base
    # reference is what removes the A/B asymmetry). Records from
    # before the field existed fall back to the RAW count, so old
    # ledgers keep their historical meaning.
    if (g or {}).get('banned_layer_tracks_delta') is None:
        return int((g or {}).get('banned_layer_tracks') or 0)
    return int(g['banned_layer_tracks_delta'] or 0)

def _accept_key(g):
    # v1.8.2 (#16): step acceptance is lexicographic -- a step is kept
    # only if it is no worse in (copper faults, unconnected items,
    # split nets), in that order. fault_count alone (pre-v1.8.2) kept
    # steps that left the board LESS connected (e.g. a refill that
    # isolates another net's pour fragment), and prune was not gated
    # at all.
    # v1.10.1 (#59): None-is-worst, matching _unc_key -- the old
    # 'or 0' mapped a MISSING unconnected_total to 0, the best value
    # (the mirror image of C1).
    # v1.11.4 (#114): layer-cost-weighted wirelength as the LAST term
    # -- tie-break only; it can never trade a connection or a fault
    # for cost. Before, a finisher leg could displace priced-layer
    # copper and be kept whenever the three gate numbers tied,
    # because no decision site consulted the price (NAS layer-cost
    # run: engine passes placed In1.Cu segments, the delivered board
    # had none).
    # v1.11.5 (#116): starved_thermal as its own tier after the
    # fault/connectivity block and before the cost tail -- a step
    # that starves pour thermals at equal faults/connectivity is
    # now rejected (the NAS layer-cost runs added +11/+8 starved
    # thermals while every key improved or tied), but the tier can
    # never trade a fault or a connection away, and it keys on the
    # routing-caused DELTA, so inherited base thermals don't block.
    # v1.12 (#63): skeleton intrusions price as their own term
    # after starved_delta and before the cost tail: the reservation
    # yields first under congestion, so it never costs a connection
    # -- a leg that closes a split by crossing a corridor is kept
    # and the intrusion recorded; a leg that only adds intrusions
    # still loses on this term. With the feature off the term is 0
    # and the key is the old key plus a constant. #158: intrusions
    # are NOT part of fault_count -- this term is where they are
    # priced in this key.
    _intr = int((g or {}).get('skeleton_intrusions') or 0)
    return (fault_count(g), 10 ** 9 if (g or {}).get('unconnected_total') is None else int(g['unconnected_total']),
            len((g or {}).get('split_nets') or []), starved_delta(g), _intr, cost_tail(g))

# Treatments that add vias or pours extend the pour skeleton itself (it
# runs through every joined via), so copper that was there all along
# starts to count as an intrusion: 11 on the RF fixture, from four
# ground vias beside the line.  They are not judged on that count.
_GROWS_POUR = ('rf_vias', 'rf_fence', 'power_vias', 'audit_zones')


def _treatment_key(g, intrusions=True):
    # v1.11.5 (#133): engineered treatments (meanders, power
    # widening, RF fences/vias, audit zones) are judged on the
    # acceptance key without its last element, the cost tail. That
    # tail (layer-cost-weighted wirelength) measures routing cost: a
    # length-adding treatment increases it BY DESIGN, so on the full
    # key every meander would revert whenever a layer cost is set.
    # #326 (G10): only the tail goes. Cutting the key to three also
    # dropped starved thermals and skeleton intrusions, and a
    # treatment that starved six thermals was adopted.
    k = _accept_key(g)[:-1]
    return k if intrusions else k[:-1]

def _unc_key(g):
    # v1.8.2 (#13): None-safe -- 'unconnected_total or 9999' mapped a
    # fully connected board (0) to 9999, the WORST key, so the pass
    # loop restored worse passes over perfect ones and a layer-law
    # escalation that connected everything lost to the split variant.
    u = (g or {}).get('unconnected_total')
    return 10 ** 9 if u is None else u

def _final_key(g):
    # The run-level pass/variant key: (unconnected, splits, faults,
    # starved delta, skeleton intrusions, cost tail).
    # v1.11.4 (#115): the same layer-cost tail as _accept_key,
    # appended last -- this key's (unconnected, splits, faults)
    # order is deliberate (#37) and unchanged; the tail only breaks
    # full ties, so between two passes equal on the gate the cheaper
    # one now wins instead of whichever came first.
    # Merged key (P2.1b merge, 2026-11-26): the starved-thermal
    # delta tier (#116) and the skeleton-intrusion tier (#63/#158)
    # both price after real faults and before the cost tail --
    # starved is a connectivity-quality signal, intrusions a
    # policy census, so starved ranks first of the two.
    # Phase 2E (#61): defined HERE (moved from orchestrator.py) --
    # the best-so-far checkpoint hook prices candidate boards with
    # this key, so it must be the same function the policy's own
    # best-tracking uses; the orchestrator imports it from here.
    _intr = int(g.get('skeleton_intrusions') or 0)
    return (_unc_key(g), len(g.get('split_nets') or []), fault_count(g), starved_delta(g), _intr, cost_tail(g))

_PORTFOLIO_ENGINES = ('freerouting', 'krt', 'tm_relax', 'tm_global', 'tm_escape')


# #45 tolerance (Phase 2E item 3): footprint POSITIONS compare
# within 1 um, not exactly. An external engine whose file
# format round-trips the board (Freerouting via Specctra
# DSN/SES) shifts every footprint by unit-conversion noise --
# 3-53 nm measured on STM32/juniper candidates -- which is not
# a placement change; an exact compare made that leg unusable
# on any board whose coordinates do not round-trip exactly.
# 1 um is ~20x the observed noise and 1000x below any real
# placement decision (KRT's decap moves are mm-scale and still
# fail). Orientation, side, pad-nets, zones and the outline
# stay exact.
_FOOTPRINT_TOL_NM = 1000


def _footprints_match(base_list, cand_list):
    if len(base_list) != len(cand_list):
        return False
    # #231: refs are NOT unique -- unannotated parts (REF**),
    # mounting holes, fiducials and graphics footprints share a
    # ref, so a dict keyed by ref collapses them and the old
    # code rejected every candidate on such boards. Match as a
    # multiset instead: group candidates by ref and pair each
    # base entry with a distinct candidate of the same ref,
    # same orientation/side, closest first within tolerance.
    by_ref = {}
    for e in cand_list:
        by_ref.setdefault(e[0], []).append(e)
    for e in base_list:
        group = by_ref.get(e[0])
        if not group:
            return False
        best_i, best_d = None, None
        for i, o in enumerate(group):
            if o[3] != e[3] or o[4] != e[4]:
                continue
            dx, dy = abs(o[1] - e[1]), abs(o[2] - e[2])
            if dx > _FOOTPRINT_TOL_NM or dy > _FOOTPRINT_TOL_NM:
                continue
            d = dx + dy
            if best_d is None or d < best_d:
                best_i, best_d = i, d
        if best_i is None:
            return False
        group.pop(best_i)
    return True


def _design_diff(section, base_list, cand_list):
    # #45: a compact, ledger-sized description of how a portfolio
    # candidate's design fingerprint differs from the base's:
    # per-section counts plus the first few entries present on
    # one side only.
    bs = {json.dumps(e, sort_keys=True) for e in base_list}
    cs = {json.dumps(e, sort_keys=True) for e in cand_list}
    parts = ['%s: base %d, candidate %d' % (section, len(base_list), len(cand_list))]
    for label, items in (('base-only', sorted(bs - cs)),
                         ('candidate-only', sorted(cs - bs))):
        for it in items[:3]:
            parts.append('%s %s' % (label, it[:120]))
    return '; '.join(parts)


def _portfolio_complete(g):
    # Phase 2E (#66): a portfolio candidate is COMPLETE when it
    # connected everything and added no faults -- the two zero
    # counts WeaveEngine's first_accepted accepts on (its key's
    # open-connection and violation counts; _accept_key here keys
    # faults first, so both counts are named explicitly). A
    # missing unconnected_total is not 0: not complete.
    return (g or {}).get('unconnected_total') == 0 and fault_count(g) == 0


def _race_winner(outcomes):
    # Phase 2E (#66): portfolio selection, a pure function of the
    # outcomes IN FIXED CANDIDATE ORDER -- the first COMPLETE
    # finished candidate wins; failing that, the best _accept_key
    # among finished candidates, ties keeping the earlier
    # candidate (the pre-#66 strict-< scan). Failed, no-board,
    # out-raced and not-run legs can never win. Nothing here reads
    # a clock or a finish order, so the winner is the same for any
    # worker count: legs after a complete one may or may not have
    # finished when the decision lands, and this scan has already
    # passed the complete leg before their keys could matter.
    best = None
    for i, oc in enumerate(outcomes):
        if oc.get('status') != 'finished':
            continue
        if _portfolio_complete(oc.get('gate')):
            return i
        if best is None or (tuple(oc['key']) < tuple(outcomes[best]['key'])
                            and not _cap_blocks(oc.get('gate'), outcomes[best].get('gate'), _accept_key)):  # #334
            best = i
    return best


def fault_count(g):
    c = (g or {}).get('classes') or {}
    # v1.3.2: tracks on a banned layer (the layer-law census) count
    # as faults -- DRC cannot see them (the pour refills around a
    # track drawn on its own plane), so the census is the only guard.
    # #158: skeleton_intrusions is deliberately NOT in this count.
    # It is a secondary census, priced as its own term in
    # _accept_key / _final_key / _conn_key the way main prices
    # starved_thermal_delta -- never folded into the fault total.
    # Folding it in broke every caller that compares fault_count
    # against a board that structurally has no intrusions (the
    # portfolio skip guard vs the stripped base) or prices it with
    # no intrusion slot of its own (the fix_violations acceptance
    # test, the reroute connectivity key). The census still rides
    # every gate record, so intrusion movement stays visible in
    # the ledger and in finalize's records.
    # v1.12.2 (#175): the term keys on the DELTA above the base
    # board's own count (banned_delta), not the raw census.
    return sum(c.get(k, 0) for k in FAULT_CLASSES) + banned_delta(g)

def _conn_key(g):
    # tool_reroute_window's 'connectivity' acceptance key:
    # unconnected (None-is-worst, #59), splits, real faults, then
    # skeleton intrusions as their own term (#158) -- a reroute can
    # never trade a real fault for fewer corridor crossings.
    return (10 ** 9 if (g or {}).get('unconnected_total') is None else int(g['unconnected_total']),
            len((g or {}).get('split_nets') or []), fault_count(g),
            int((g or {}).get('skeleton_intrusions') or 0))

# (#334, owner's ruling 2026-12-26): a DRC count at KiCad's report
# limit is only a minimum, so a comparison that rests on it cannot
# show that the new board is no worse. Such a change is rejected and
# the current board stays. The keys themselves are unchanged; these
# helpers sit beside every comparison of them. Per key: the position
# of the fault total, the unconnected count and the starved-thermal
# count.
_KEY_TERMS = {_accept_key: (0, 1, 3), _final_key: (2, 0, 3), _conn_key: (2, 0, None)}

def _deciding_caps(g):
    # The capped types a key counts; silkscreen, library and similar
    # types never decide anything, and an exact count is not a cap.
    exact = (g or {}).get('exact_counts') or {}
    return [t for t in drc_caps.capped_types((g or {}).get('classes'))
            if t not in exact and (t in FAULT_CLASSES or t in ('unconnected_items', 'starved_thermal'))]

def _cap_blocks(after, before, key):
    # True when the first key term that could decide rests on a capped
    # count of the NEW board. A term ahead of it that already differs
    # decides on exact numbers. A cap on the old board alone is safe:
    # the new count is exact and below that minimum.
    faults, unc, starved = _KEY_TERMS[key]
    at = [unc if t == 'unconnected_items' else starved if t == 'starved_thermal' else faults for t in _deciding_caps(after)]
    at = [i for i in at if i is not None]
    return bool(at) and key(after)[:min(at)] == key(before)[:min(at)]

# A repair's own faults get one go at being fixed before it is undone,
# when there are few of them (_fix_first).
FIX_FIRST_MAX = 16
FIX_FIRST_S = 300
# The engine's repair windows on the finished board (tool_engine_repair).
ENGINE_REPAIR_WORK = 10000000
ENGINE_REPAIR_S = 300
FOCUSED_WORK = 3000000   # tool_engine_repair(focused=True), for each open connection: 10M closed no more on 33 boards and often ran out of time
CLOSE_SLACK_UM = 100     # tool_close_gaps: how far a way may miss the rules to copper that can be moved
CLOSE_S = 600            # its safety net; the engine bounds the step by work, about a minute
NUDGE_OPEN, NUDGE_TRIES, NUDGE_S = 4, 24, 2400    # tool_nudge: from how few open connections on, moves tried, seconds in all
CLOSE_ALONE_CAP = 6      # nets tried one by one when all together were refused

def _keep_step(after, before):
    # A repair step stands when it is no worse, and that is known.
    return _accept_key(after) <= _accept_key(before) and not _cap_blocks(after, before, _accept_key)

def _beats(new, old, key=_final_key):
    # A selection replaces the earlier board only when it is better,
    # and that is known.
    return key(new) < key(old) and not _cap_blocks(new, old, key)

def _router_added(cur, base):
    # tool_fix_violations' base diff (#155): a current fault is
    # router-added when no base fault of the same type sits within
    # 0.5 mm of it -- matched greedily 1-to-1, nearest pairs first,
    # so one base fault can mask at most one current fault. #160:
    # the old 0.5 mm grid snap implemented a different rule -- it
    # chased base faults that jittered 0.02 mm across a bucket
    # boundary and masked genuinely new faults sharing a cell
    # 0.68 mm away, outside the documented tolerance.
    pairs = []
    for i, f in enumerate(cur):
        for j, g in enumerate(base):
            if g['type'] != f['type']: continue
            d = math.hypot(f['x'] - g['x'], f['y'] - g['y'])
            if d <= 0.5: pairs.append((d, i, j))
    pairs.sort()
    used_cur, used_base, matched = set(), set(), set()
    for _d, i, j in pairs:
        if i in used_cur or j in used_base: continue
        used_cur.add(i); used_base.add(j); matched.add(i)
    return [f for i, f in enumerate(cur) if i not in matched]


def _hv_worst_pair_req_mm(d, doms, terminations=True):
    return 0.0 if _hvdomains is None else _hvdomains.worst_pair_req_mm(d, doms, terminations)


def dru_preflight_findings(text):
    # Section B (#245): .kicad_dru integrity scan. KiCad's .kicad_dru
    # parser accepts `#` comments only and silently drops rules it
    # cannot parse -- a rule annotated with a `;` comment, a file
    # with unbalanced S-expressions, or stray top-level tokens can
    # lose design rules without any signal. This scanner reports
    # those classes (plus unterminated strings) as findings; it is
    # a diagnostic only and never judges the file unusable.
    if text.startswith('\ufeff'): text = text[1:]  # #254(b): a BOM is not a stray token
    findings = []
    depth = 0
    line = 1
    i, n = 0, len(text)
    token = []
    token_line = 1

    def flush_token():
        nonlocal token
        if token and depth == 0 and len(findings) < 20:
            findings.append({'kind': 'stray_token', 'line': token_line,
                             'detail': ''.join(token)[:40]})
        token = []

    while i < n:
        c = text[i]
        if c == '\n':
            line += 1; flush_token(); i += 1; continue
        if c == '#':
            flush_token()
            while i < n and text[i] != '\n': i += 1
            continue
        if c == ';':
            flush_token()
            if len(findings) < 20:
                findings.append({'kind': 'semicolon_comment', 'line': line,
                                 'detail': 'KiCad .kicad_dru accepts # comments only; a ; comment can silently drop the rule it annotates'})
            while i < n and text[i] != '\n': i += 1
            continue
        if c == '"':
            flush_token()
            start = line; i += 1; closed = False
            while i < n:
                if text[i] == '\\': i += 2; continue
                if text[i] == '"': closed = True; i += 1; break
                if text[i] == '\n': line += 1
                i += 1
            if not closed and len(findings) < 20:
                findings.append({'kind': 'unterminated_string', 'line': start,
                                 'detail': 'string literal never closes'})
            continue
        if c == '(':
            flush_token(); depth += 1; i += 1; continue
        if c == ')':
            flush_token(); depth -= 1
            if depth < 0:
                if len(findings) < 20:
                    findings.append({'kind': 'unbalanced_parens', 'line': line,
                                     'detail': 'closing paren without a matching open'})
                depth = 0
            i += 1; continue
        if c.isspace():
            flush_token(); i += 1; continue
        if not token: token_line = line
        token.append(c); i += 1
    flush_token()
    if depth > 0 and len(findings) < 20:
        findings.append({'kind': 'unbalanced_parens', 'line': line,
                         'detail': '%d unclosed ( at end of file' % depth})
    return findings


def dru_preflight(path):
    # Findings for the .kicad_dru at `path`; [] when the file is
    # clean -- and [] when it cannot be read, because a diagnostic
    # must never become a failure mode of its own.
    try:
        # #254(b): utf-8-sig, so a BOM is consumed on read
        # instead of surfacing as a stray token.
        with open(path, encoding='utf-8-sig', errors='replace') as f:
            return dru_preflight_findings(f.read())
    except OSError:
        return []


class Pipeline:
    def __init__(self, cfg, board_path, log):
        self.cfg = dict(cfg)  # #189: the run coerces keys (route_open_only forces strip_existing off); that write belongs to the run, not to the caller's dict
        self.log = log
        if self.cfg.get('tracemaker_path') == '':
            raise PipelineError(ENGINE_NOT_SET)  # #319: before any work is done
        self.board_path = os.path.abspath(board_path)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        self.workdir = os.path.join(os.path.dirname(self.board_path), 'ai-route-' + stamp)
        os.makedirs(self.workdir, exist_ok=True)
        self.pass_no = 0
        self.ledger = []
        self.last_gate = None
        self.last_route = None
        self.deadline_hit = False  # #61: set once the shared deadline stops work
        self.nondeterministic = False  # #302: set when a child wall-clock timeout (not the run deadline) made an outcome host-timing-dependent
        self.engine_memory = None  # #368: see _note_memory
        self._nondet_sources = []  # #317: the sources that set the flag, first-seen order (see _mark_nondeterministic)
        self._engine_flags_ignored = []  # Phase 1 item 3 Step 2 (hold round): ticked opt-in flags the configured engine does not support, omitted from its command line (see _note_engine_flags_ignored)
        self.best_so_far_path = None  # #61: checkpoint output artifact (backend runs set this; None = hook off, e.g. local runs)
        self._best_state = {'key': None}  # #61: best run key checkpointed so far; run_auto shares this dict across its layer-law variant Pipelines
        src_copy = os.path.join(self.workdir, 'input.kicad_pcb')
        shutil.copy(self.board_path, src_copy)
        _pro, _dru = naming.sidecar_paths(self.board_path)  # (#182): project-stem resolution, not splitext(board) -- a renamed board keeps its netclasses / DRC rules
        if _pro:
            shutil.copy(_pro, os.path.join(self.workdir, 'input.kicad_pro'))
        if _dru:
            # Section B (#245): preflight integrity scan BEFORE the
            # copy -- KiCad's .kicad_dru parser accepts # comments
            # only and silently drops rules it cannot parse (rules
            # annotated with ; comments are the known case). Surface,
            # never gate: a warning + a ledger entry, and the copy
            # proceeds exactly as before.
            _dru_findings = dru_preflight(_dru)
            if _dru_findings:
                self.log('WARNING: .kicad_dru preflight: %d integrity finding(s) in %s (KiCad silently drops rules it cannot parse): %s' % (len(_dru_findings), os.path.basename(_dru), '; '.join('%s at line %d' % (f['kind'], f['line']) for f in _dru_findings[:5])))
                self._record('dru_preflight', {'file': _dru, 'findings': _dru_findings})
            shutil.copy(_dru, os.path.join(self.workdir, 'input.kicad_dru'))
        self._gseq = 0   # v1.8.2 (#15): unique gate report names
        self._oseq = 0   # v1.8.2 (#14): unique step output names
        if self.cfg.get('mode') == 'llm' and self.cfg.get('deterministic'):
            # (#194): Reproducible is an AUTO-mode property (#171).
            # #185 enforced that at the config boundaries (dialog,
            # run_job.build_cfg), but a direct Pipeline caller could
            # still hand an LLM run --deterministic; the pipeline is
            # the layer every construction path passes through, so
            # the coercion lives here too.
            self.cfg['deterministic'] = False
            self.log('deterministic forced off -- mode is llm (Reproducible is an Auto-mode property)')
        if self.cfg.get('route_open_only') and self.cfg.get('strip_existing', True):
            # v1.12.2 (#171): Finish-this-board routes only what is
            # open and never touches existing copper -- stripping
            # first would delete the copper the mode exists to keep.
            self.cfg['strip_existing'] = False
            self.log('route_open_only: strip_existing forced off (existing copper is kept)')
        self._intent = None
        self._intent_prepare()
        if self.cfg.get('strip_existing', True):
            self.base = os.path.join(self.workdir, 'base.kicad_pcb')
            r = self._worker('strip', '--board', src_copy, '--out', self.base)
            self.log('Stripped existing routing: %s items removed; kept %s locked items, %s free vias' % (r.get('removed_tracks_vias'), r.get('kept_locked'), r.get('kept_free_vias')))  # v1.11.5 (#119)
        else:
            self.base = src_copy
        self.current = self.base
        self._record('setup', {'base': self.base})
        if self.cfg.get('route_open_only'):
            # v1.12.2 (#174): structural copper protection for
            # Finish-this-board. Strip is already forced off above;
            # now snapshot the input's lock flags and lock EVERY
            # pre-existing track/via on the working base, so no
            # engine, finisher or victim selection can remove or
            # displace the user's copper during the run. finalize()
            # restores the snapshot onto the delivered board.
            _locked_base = os.path.join(self.workdir, 'base.kicad_pcb')
            _lr = self._worker('lock_all', '--board', self.base, '--out', _locked_base)
            self._locks_file = _lr.get('locks_file')
            self._locks_protected = True
            self.base = _locked_base
            self.current = self.base
            self._record('lock_protect', {'items': _lr.get('items'), 'newly_locked': _lr.get('newly_locked')})
            self.log('route_open_only: %s pre-existing items locked for the run (original lock flags are restored at finalize)' % _lr.get('items'))
        self._eng = None
        if _markings is None or _tlcalc is None or _hvdomains is None or _quietnets is None:
            # v1.11.5 (#150): a markings sidecar exists but the
            # engineered modules failed to import (e.g. a PCM zip
            # that does not ship them) -- fail LOUDLY. Silently
            # running unmarked would route the board as if it had
            # no markings at all.
            _sc = next((p for p in (naming.project_sidecar_path(self.board_path, x) for x in ('.ai-router-intent.json', '.ai-router-markings.json')) if os.path.exists(p)), None)
            if _sc:
                raise RuntimeError('markings sidecar present (%s) but the engineered-nets '
                                   'modules failed to import (%s) -- refusing to run unmarked'
                                   % (_sc, _ENG_IMPORT_ERROR))
        self._domains_path = None  # #80: set by _domain_setup when materialise markings exist
        self._quiet_enforced = set()  # indices of the quiet entries whose keepout is in that file
        try:
            self._engineered_setup()
        except Exception as e:
            # Markings must never break a route: surface it and continue.
            self._eng = {'error': 'engineered setup failed: %s' % e}
            self.log('Engineered nets: setup failed (%s) -- continuing unmarked' % e)
            self._record('engineered_nets', {'error': str(e)})
        self._audit = None
        self._audit_apply = False
        try:
            self.tool_placement_audit()
        except Exception as e:
            # The audit must never break a route either.
            self.log('Placement audit failed (%s) -- continuing without it' % e)
            self._record('placement_audit', {'error': str(e)})
        if self.current != self.base:
            # v1.11.5 (#132): a gate-adopted audit materialisation
            # becomes part of the base every pass starts from.
            self.base = self.current
        try:
            _mk = _markings.load_markings(self.board_path)
            # #138 (B13): domain setup is an engineered stage too
            if _mk is not None and (_mk.hv_domains or _mk.quiet)                     and self.cfg.get('engineered_nets', True):
                try:
                    self._domain_setup(_mk)
                except Exception as e:
                    # the HV classes and the net roles do not depend on it
                    self.log('Domain setup failed (%s) -- continuing' % e)
            if _mk is not None and _mk.hv_domains                     and self.cfg.get('engineered_nets', True):
                # #148 (B24): HV spacing must bind the ENGINE, not
                # only the finisher grid and a post-route report.
                try:
                    self._eng_hv_classes = self._eng_patch_pro_hv(_mk)
                    if self._eng_hv_classes:
                        self._eng_verify_hv(self._eng_hv_classes)
                        self.log('HV netclasses enforced: %s'
                                 % ', '.join('%s=%.3f mm' % (
                                     v['class'], v['clearance_mm'])
                                     for v in self._eng_hv_classes.values()))
                except Exception as e:
                    self.log('HV netclass setup failed (%s) -- '
                             'continuing report-only' % e)
            if self._intent is not None and self.cfg.get('engineered_nets', True):
                self._role_setup()
        except Exception as e:
            self.log('Domain setup failed (%s) -- continuing' % e)

    def _intent_prepare(self):
        """Phase 2: the design intent's keepouts, stackup and fab minimums
        go into the working copy before anything is measured or routed.
        Without them, and with a markings file alone, nothing changes."""
        if _markings is None or not self.cfg.get('engineered_nets', True):
            return
        try:
            mk = _markings.load_markings(self.board_path)
        except _markings.MarkingsError:
            return   # reported by _engineered_setup
        self._intent = getattr(mk, 'intent', None)
        if self._intent is None:
            return
        old = _intent_mod.stale_markings(self.board_path)
        if old:
            self.log('Design intent: %s was changed after it was taken over; those changes are not used' % old)
        try:
            rec = _kicad_writer.prepare_route(os.path.join(self.workdir, 'input.kicad_pcb'), os.path.join(self.workdir, 'input.kicad_pro'), self._intent)
        except Exception as e:
            self.log('Design intent: the working copy could not be prepared (%s) -- continuing without its keepouts and fab limits' % e)
            self._record('intent', {'error': str(e)})
            return
        if rec:
            self._record('intent', rec)
            self.log('Design intent: %s' % '; '.join('%s (%s)' % (x['what'], x['how']) for x in rec['done']))
            for x in rec['skipped']:
                self.log('Design intent: %s left out -- %s' % (x['what'], x['why']))

    # ------------------------------------------------------------ internals
    def _record(self, step, data):
        entry = {'t': time.strftime('%H:%M:%S'), 'step': step, 'data': data}
        self.ledger.append(entry)
        # #61: the ledger is a run artifact too -- write beside +
        # rename, so a kill mid-write never leaves it torn.
        _lp = os.path.join(self.workdir, 'ledger.json')
        _lt = _lp + '.tmp-%d' % os.getpid()
        with open(_lt, 'w') as f:
            json.dump(self.ledger, f, indent=1)
        os.replace(_lt, _lp)

    def _sidecars(self, board_path):
        # v1.8.2 (#17): the project file and the custom-rules file
        # travel with every board explicitly. TraceMaker and the
        # workers' SaveBoard happen to chain the .kicad_pro today,
        # but the gate and the workers resolve rules from the board's
        # own basename -- guarantee them instead of relying on the
        # side effect, and propagate .kicad_dru (never copied before).
        base = os.path.splitext(board_path)[0]
        for ext in ('.kicad_pro', '.kicad_dru'):
            src = os.path.join(self.workdir, 'input' + ext)
            if os.path.exists(src):
                dst = base + ext
                if os.path.abspath(dst) != os.path.abspath(src):
                    shutil.copy(src, dst)

    def _out(self, name):
        # v1.8.2 (#14): every step writes a UNIQUE output file, so a
        # step's input and output paths never coincide and a revert
        # restores a file that still holds the pre-step board.
        self._oseq += 1
        return os.path.join(self.workdir, '%s-%d.kicad_pcb' % (name, self._oseq))

    # ------------------------------------------ #61: deadline + best-so-far
    def _deadline_epoch(self):
        # The run's shared deadline as an absolute epoch, or None.
        # cfg wins; the environment is the channel subprocess
        # workers (worker.py children, race legs) inherit.
        v = self.cfg.get('deadline_epoch')
        if v is None:
            v = os.environ.get(DEADLINE_ENV)
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def deadline_passed(self):
        d = self._deadline_epoch()
        if d is None:
            return False
        if time.time() >= d:
            self.deadline_hit = True
            return True
        return False

    def _deadline_remaining(self):
        d = self._deadline_epoch()
        return None if d is None else d - time.time()

    def _check_deadline(self, what):
        if self.deadline_passed():
            raise DeadlinePassed('deadline passed -- %s not started (#61)' % what)

    def _mark_nondeterministic(self, source):
        # #317: THE labelling channel for a wall-clock timeout or
        # an OOM kill that decided an outcome. Every timeout
        # handler in this pipeline routes through here (the
        # worker and engine subprocess caps, the engine's own
        # time_limited report, the 900 s gate DRC, the race
        # watchdog, the finisher children's timeout_hit channel,
        # and confirmed engine-leg OOM kills): the flag is set
        # and the source is recorded in the ledger, so a labelled
        # run says WHICH host-timing event decided it.
        # deadline_hit is never touched -- it stays reserved for
        # the run's own shared deadline (#302). Shell-built
        # Pipelines (race children, tests) may lack the ledger /
        # log wiring; the flag and the source list are the
        # contract, the record is written when the wiring exists.
        self.nondeterministic = True
        sources = getattr(self, '_nondet_sources', None)
        if sources is None:
            sources = self._nondet_sources = []
        if source not in sources:
            sources.append(source)
        if getattr(self, 'ledger', None) is not None and getattr(self, 'workdir', None):
            self._record('nondeterministic', {'source': source, 'sources': list(sources)})
        _log = getattr(self, 'log', None)
        if callable(_log):
            _log('run labelled non-deterministic: %s (#317)' % source)

    def _note_timeouts(self, r, child):
        # A worker command says with timeout_hit that one of its
        # children was stopped by the clock, and with timeout_children
        # which.  Every run is labelled, not only a Reproducible one:
        # two runs of any kind may be compared.  Never deadline_hit,
        # which gates the escalation to Variant A (#241, #302).
        if (r or {}).get('timeout_hit'): self._mark_nondeterministic(','.join(r.get('timeout_children') or [child]))

    def _note_engine_flags_ignored(self, flags):
        # Phase 1 item 3 Step 2 (hold round): route_flags omitted
        # these ticked opt-in flags because the capability probe
        # positively reports the configured engine lacks them (the
        # phase-2-end engine rejects them with exit 2, which would
        # fail every leg). Never fatal: each flag is logged once
        # per run in plain words and recorded -- the cumulative
        # list rides the run record as 'engine_flags_ignored' and
        # a ledger entry of the same name. Shell-built Pipelines
        # (race children, tests) may lack the ledger / log wiring;
        # the accumulated list is the contract, the records are
        # written when the wiring exists (the _mark_nondeterministic
        # pattern). In a race the child's list rides its outcome
        # back and the parent re-notes it here (_poll_leg).
        acc = getattr(self, '_engine_flags_ignored', None)
        if acc is None:
            acc = self._engine_flags_ignored = []
        for flag in flags or []:
            if flag in acc:
                continue
            acc.append(flag)
            _log = getattr(self, 'log', None)
            if callable(_log):
                _log('engine does not support %s; setting ignored' % flag)
            if getattr(self, 'ledger', None) is not None and getattr(self, 'workdir', None):
                self._record('engine_flags_ignored', {'engine_flags_ignored': list(acc), 'flag': flag})

    def _checkpoint(self, board, gate):
        # #61 checkpoint hook: whenever a gated board that IS the
        # run's current board beats the best-so-far run key, the
        # output artifact is rewritten with it -- atomically, with
        # its sidecars, so the artifact is always a complete,
        # gate-checkable board. Called from tool_gate (every gate
        # of the current board) and from tool_portfolio (the
        # adopted winner, whose gate ran inside its leg, never as
        # this pipeline's current board). Inert unless a run
        # configured an output path: backend jobs do; local runs
        # leave it None and behave exactly as before.
        out = getattr(self, 'best_so_far_path', None)
        if not out or not board or gate is None or not os.path.exists(board):
            return
        state = getattr(self, '_best_state', None)
        if state is None:
            state = self._best_state = {'key': None}
        key = _final_key(gate)
        if state['key'] is not None and (not key < state['key'] or _cap_blocks(gate, state['gate'], _final_key)):  # #334
            return
        _atomic_copy(board, out)
        stem = os.path.splitext(out)[0]
        for ext in ('.kicad_pro', '.kicad_dru'):
            src = os.path.splitext(board)[0] + ext
            if os.path.exists(src):
                _atomic_copy(src, stem + ext)
        state['key'] = key; state['gate'] = gate
        self._record('best_so_far', {'key': list(key), 'board': board, 'out': out,
                                      'unconnected': gate.get('unconnected_total')})
        self.log('Best-so-far checkpoint: %s (unconnected %s, key %s)' % (os.path.basename(out), gate.get('unconnected_total'), key))

    def _note_kernel(self, k):
        # #318: once per run, say whether the finishers use the native
        # kernel. Same results without it, but slower searches can run
        # into the stage time limits.
        if not k or getattr(self, 'native_kernel', None): return
        self.native_kernel = k
        self._record('native_kernel', k)
        if 'python' in (k.get('search'), k.get('stamp')):
            self.log('Native kernel: search %s, grid stamping %s (%s) -- repair steps will be slower' % (k.get('search'), k.get('stamp'), k.get('reason')))

    def _note_memory(self, state):
        # #368: did any engine run of this job use its memory of
        # earlier runs?  used > not_confirmed > off; None: no engine ran.
        rank = [None, 'off', 'not_confirmed', 'used']
        if state in rank and rank.index(state) > rank.index(getattr(self, 'engine_memory', None)):
            self.engine_memory = state
            if state != 'off':
                self.log('Engine memory: %s' % ('used; earlier runs on this machine can change this result' if state == 'used' else
                                                'on, but the engine left no trace of using it (is its file readable and writable?)'))
        return state

    def _worker(self, cmd, *args, timeout=1800):
        py = kicad_tools.python_exe()
        self._wseq = getattr(self, '_wseq', 0) + 1
        result_path = os.path.join(self.workdir, 'worker-%s-%d.json' % (cmd, self._wseq))
        for _i, _a in enumerate(args):
            if _a == '--board' and _i + 1 < len(args):
                try: self._sidecars(args[_i + 1])
                except Exception: pass
        _rem = self._deadline_remaining()
        if _rem is not None:
            # #61: a worker op never runs far past the run's
            # deadline; the grace covers its own write-out. Ops
            # the unwind still needs (finalize's refill, the final
            # gate's summary) are quick and fit inside it.
            timeout = min(timeout, max(_rem, 0.0) + 300)
        cmdline = [py, WORKER, cmd] + list(args) + ['--result', result_path]
        _oom_base = oom_probe.oom_kill_count()  # (#311): baseline for the SIGKILL naming below
        try:
            p = _run(cmdline, capture_output=True, encoding='utf-8', errors='replace', timeout=timeout, env=kicad_tools.child_env(), **child_registry.spawn_kwargs())  # v1.10.1 (#55): per-command -- engine commands pass 3900 so the worker outlives the engines' own 2400/3600 s timeouts
        except subprocess.TimeoutExpired:
            # #317: the worker's wall clock (1800 s default; the
            # engine-carrying commands pass 3900) decided this
            # outcome. Label before the expiry propagates --
            # whichever stage catch absorbs it into a degraded
            # run must not deliver that run unlabelled.
            self._mark_nondeterministic('worker_timeout')
            raise
        if os.path.exists(result_path):
            try:
                with open(result_path, encoding='utf-8', errors='replace') as f: return json.load(f)
            except Exception:
                pass
        lines = [l for l in p.stdout.strip().splitlines() if l.strip()]
        marked = [l for l in lines if l.startswith('AIR_RESULT ')]
        if not marked:
            if p.returncode == -9:  # -SIGKILL (literal: signal.SIGKILL does not exist on Windows -- evaluating it crashed every no-result worker failure there)
                # (#311): a SIGKILLed worker. The confirmed
                # out-of-memory wording prints only when the
                # cgroup oom_kill counter rose across the call
                # (oom_probe); our own kills say "likely".
                raise PipelineError(oom_probe.killed_by_sigkill_text('worker %s' % cmd, _oom_base))
            raise PipelineError('worker %s produced no result line: %s' % (cmd, (lines[-1] if lines else p.stderr[-400:])[:300]))
        try:
            return json.loads(marked[-1][len('AIR_RESULT '):])
        except Exception:
            raise PipelineError('worker %s bad output: %s' % (cmd, marked[-1][:300]))

    # ------------------------------------------------------------ tools
    # ------------------------------------------------- engineered nets (#67)
    def _engineered_first_nets(self):
        eng = getattr(self, '_eng', None)
        if isinstance(eng, dict):
            base = list(eng.get('first_nets') or [])
        else:
            base = []
        # v1.11.5 (#132): the audit's extras join ONLY when the audit
        # is in apply mode (markings present, or placement_audit =
        # 'apply'). By default the audit is report-only: an unmarked
        # board's routing order must not change because a library
        # footprint happened to classify as an RF module.
        extra = []
        if getattr(self, '_audit_apply', False):
            extra = ((getattr(self, '_audit', None) or {}).get('first_nets_extra') or [])
        return base + [n for n in extra if n not in base]

    def _engineered_setup(self):
        # #67 Step 1: when a markings sidecar exists for the input board,
        # size its impedance-marked nets from the board stackup, write
        # the computed widths into the working copy's project netclasses
        # (one AI-IMP-* class per net, cloned from the net's current
        # class), and remember the nets so tool_route puts them first.
        # No sidecar -> self._eng stays False and nothing changes.
        if _markings is None or _tlcalc is None:
            self._eng = False
            return
        if not self.cfg.get('engineered_nets', True):
            self._eng = False
            return
        try:
            mk = _markings.load_markings(self.board_path)
        except _markings.MarkingsError as e:
            self._eng = {'error': str(e), 'first_nets': []}
            self.log('Engineered nets: %s -- continuing unmarked' % e)
            self._record('engineered_nets', {'error': str(e)})
            return
        if mk is None:
            self._eng = False
            return
        nets = mk.impedance_nets()
        pairs = mk.differential
        legs = [n for p in pairs for n in p['nets']]
        all_marked = nets + [l for l in legs if l not in nets]
        state = {'markings_file': os.path.basename(mk.path or ''),
                 'first_nets': all_marked, 'nets': {},
                 'entries': {e['net']: e for e in mk.impedance},
                 'diff_entries': {p['name']: p for p in pairs}, 'diff': {},
                 'pairs': [list(p['nets']) for p in pairs], 'length_groups': mk.length_groups}
        self._eng = state
        if not nets and not pairs:
            self._record('engineered_nets',
                         {'note': 'sidecar present, no impedance or differential markings'})
            return
        su = self._worker('stackup', '--board', self.base, '--nets', ','.join(all_marked))
        state['stackup_defined'] = bool(su.get('defined'))
        state['stackup_placeholder'] = bool(su.get('placeholder'))
        state['placeholder_reasons'] = su.get('placeholder_reasons') or []
        if not su.get('defined'):
            self.log('Engineered nets: no stackup in the board file -- marked '
                     'nets %s join first_nets but cannot be sized' % all_marked)
            self._record('engineered_nets',
                         {'stackup_defined': False,
                          'placeholder_reasons': state['placeholder_reasons'],
                          'first_nets': all_marked})
            return
        copper = {c['name']: c for c in su.get('copper') or []}
        sized = {}
        for entry in mk.impedance:
            net = entry['net']
            info = (su.get('nets') or {}).get(net) or {}
            cand = [c for c in (entry.get('layers') or info.get('pad_layers') or [])
                    if c in copper]
            per_layer = {lname: self._eng_layer_width(entry, copper[lname], len(copper))
                         for lname in cand}
            primary = next((l for l in cand if per_layer[l].get('width_mm')), None)
            rec = {'target_z0': entry['z0_ohm'], 'freq_hz': entry.get('freq_hz'),
                   'dk_basis': entry.get('dk_basis') or 'stackup',
                   'candidate_layers': cand, 'per_layer': per_layer,
                   'primary_layer': primary,
                   'width_mm': per_layer[primary]['width_mm'] if primary else None,
                   'pads': info.get('pads', 0)}
            if not cand:
                rec['warning'] = 'net has no pads on any copper layer (not on board?)'
            elif primary is None:
                rec['warning'] = 'no layer produced a solvable width'
            sized[net] = rec
            state['nets'][net] = rec
        dsized = {}
        for pair in pairs:
            pname = pair['name']
            pad_layers = sorted({l for n in pair['nets']
                                 for l in (((su.get('nets') or {}).get(n) or {}).get('pad_layers') or [])})
            cand = [c for c in (pair.get('layers') or pad_layers) if c in copper]
            per_layer = {lname: self._eng_diff_layer(pair, copper[lname], len(copper))
                         for lname in cand}
            primary = next((l for l in cand if per_layer[l].get('width_mm')), None)
            rec = {'nets': pair['nets'], 'target_zdiff': pair['zdiff_ohm'],
                   'freq_hz': pair.get('freq_hz'), 'candidate_layers': cand,
                   'per_layer': per_layer, 'primary_layer': primary,
                   'width_mm': per_layer[primary]['width_mm'] if primary else None,
                   'gap_mm': per_layer[primary]['gap_mm'] if primary else None}
            if not cand:
                rec['warning'] = 'pair legs have no pads on any copper layer (not on board?)'
            elif primary is None:
                rec['warning'] = 'no layer produced a solvable pair geometry'
            dsized[pname] = rec
            state['diff'][pname] = rec
        floor = su.get('min_track_width_mm') or 0.0
        for what, rec, names in ([(n, r, [n]) for n, r in sized.items()]
                                 + [(p, r, r['nets']) for p, r in dsized.items()]):
            w = rec.get('width_mm')
            pads = [x for x in (((su.get('nets') or {}).get(n) or {}).get('min_pad_mm') for n in names) if x]
            if not w:
                continue
            if w < floor - 1e-6:
                rec['floor_mm'] = round(floor, 4)
                rec['width_note'] = ('needs %.3f mm, below the board minimum track width of %.3f mm: '
                                     'it is routed at the minimum' % (w, floor))
            elif pads and w > 1.5 * min(pads):
                rec['width_note'] = ('needs %.2f mm, much wider than its smallest pad (%.2f mm): '
                                     'hard to route on this stackup' % (w, min(pads)))
            if rec.get('width_note'):
                self.log('Engineered nets: %s %s' % (what, rec['width_note']))
        applied = self._eng_patch_pro(sized, su)
        dapplied = self._eng_patch_pro_diff(dsized, su) if dsized else {}
        su2 = self._worker('stackup', '--board', self.base, '--nets', ','.join(all_marked))
        for net, rec in sized.items():
            got = ((su2.get('nets') or {}).get(net) or {}).get('netclass_width_mm')
            rec['applied_class'] = applied.get(net)
            rec['applied_width_mm'] = got
            rec['width_verified'] = bool(
                got is not None and rec['width_mm'] is not None
                and abs(got - rec['width_mm']) < 0.001)
        for pname, rec in dsized.items():
            rec['applied_class'] = dapplied.get(pname)
            ok = bool(rec.get('width_mm') and rec.get('gap_mm'))
            rec['applied_per_leg'] = {}
            for leg in rec['nets']:
                li = (su2.get('nets') or {}).get(leg) or {}
                gw, gs = li.get('netclass_diff_width_mm'), li.get('netclass_diff_gap_mm')
                rec['applied_per_leg'][leg] = {'diff_width_mm': gw, 'diff_gap_mm': gs}
                ok = bool(ok and gw is not None and gs is not None
                          and abs(gw - rec['width_mm']) < 0.001
                          and abs(gs - rec['gap_mm']) < 0.001)
            rec['verified'] = ok
        self._record('engineered_nets', {
            'stackup_defined': True, 'placeholder': state['stackup_placeholder'],
            'sized': {n: {'primary_layer': r['primary_layer'],
                          'width_mm': r['width_mm'],
                          'verified': r.get('width_verified')}
                      for n, r in sized.items()},
            'diff_sized': {p: {'primary_layer': r['primary_layer'],
                               'width_mm': r['width_mm'], 'gap_mm': r['gap_mm'],
                               'verified': r.get('verified')}
                           for p, r in dsized.items()}})
        self.log('Engineered nets: sized %s'
                 % {n: r['width_mm'] for n, r in sized.items()})

    # one model for sizing, checking and writing: linesize.py
    def _eng_layer_model(self, entry, cu, ncu):
        return _linesize.layer_model(entry, cu, ncu)

    def _eng_layer_width(self, entry, cu, ncu):
        return _linesize.layer_width(entry, cu, ncu)

    def _eng_diff_model(self, pair, cu):
        return _linesize.diff_model(pair, cu)

    def _eng_diff_layer(self, pair, cu, ncu):
        return _linesize.diff_layer(pair, cu, ncu)

    def _eng_patch_pro(self, sized, su):
        # Write one AI-IMP-* netclass per sized net into the WORKDIR copy
        # of the project file (never the user's own): the net's current
        # values with the track width replaced.  _sidecars() propagates
        # the patched file beside every board the workers/engine touch.
        pro_path = os.path.join(self.workdir, 'input.kicad_pro')
        profiles = _netclasses._nc_profiles(pro_path, 'AI-IMP-')
        data, ns = _nc_open(pro_path, 'AI-IMP-')
        applied = {}
        for net, rec in sized.items():
            if not rec.get('width_mm'):
                continue
            v = _nc_effective(ns, net)
            v['track_width'] = round(rec['width_mm'], 4)
            if profiles.get(net) and not v.get('tuning_profile'): v['tuning_profile'] = profiles[net]
            applied[net] = _nc_add(ns, _nc_label('AI-IMP-', net, 'NET'), v, [net])
        _nc_save(pro_path, data)
        return applied

    def _eng_patch_pro_hv(self, mk):
        # #148 (B24): one AI-HV-* netclass per HV domain in the
        # WORKDIR project copy, clearance = the domain's required
        # spacing against its worst neighbour (every other declared
        # domain, plus the implicit rest-of-board at 0 V), taking
        # the larger of the conductor/termination requirements.
        # Netclasses are net-selective (the property rule areas
        # lacked, #80), the engine reads them (the same channel
        # the impedance classes use), and the kicad-cli gate scores
        # netclass clearance violations as faults -- so the spacing
        # is enforced during routing, not just reported after it.
        if _hvdomains is None:
            return {}
        doms = list(mk.hv_domains or [])
        if not doms:
            return {}
        # #200: one shared worst-pair computation (both sides of
        # every pair + the implicit 0 V rest-of-board domain),
        # shared with _domain_setup so the netclass path and the
        # finisher-rect path can never disagree again.
        reqs = [max(_hv_worst_pair_req_mm(d, doms, terminations=True),
                    d.get('min_clearance_mm') or 0.0)
                for d in doms]
        pro_path = os.path.join(self.workdir, 'input.kicad_pro')
        data, ns = _nc_open(pro_path, 'AI-HV-')
        applied = {}
        for d, req in zip(doms, reqs):
            if req <= 0:
                continue
            # One class per set of values the domain's nets have now, so
            # each keeps its own width and vias; a clearance the user
            # already set higher is never lowered.
            groups = []
            for net in d['nets']:
                v = _nc_effective(ns, net)
                v['clearance'] = max(round(req, 4), float(v.get('clearance') or 0.0))
                for vals, nets in groups:
                    if vals == v: nets.append(net); break
                else: groups.append((v, [net]))
            base = _nc_label('AI-HV-', d['name'], 'DOMAIN')
            names = [_nc_add(ns, base, v, nets) for v, nets in groups]
            applied[d['name']] = {'class': names[0],
                                  'clearance_mm': round(req, 4),
                                  'nets': list(d['nets'])}
            if len(names) > 1: applied[d['name']]['classes'] = names
        if applied:
            _nc_save(pro_path, data)
        return applied

    def _eng_verify_hv(self, applied):
        """#325: read back what KiCad really applies to each net."""
        nets = sorted({n for v in applied.values() for n in v['nets']})
        if not nets: return
        got = self._worker('stackup', '--board', self.base, '--nets', ','.join(nets)).get('nets') or {}
        for name, v in applied.items():
            bad = [n for n in v['nets']
                   if ((got.get(n) or {}).get('netclass_clearance_mm') or 0.0) < v['clearance_mm'] - 0.001]
            v['verified'] = not bad
            if bad:
                v['not_applied'] = bad
                self.log('HV spacing for %s (%.3f mm) is NOT in force on %s -- '
                         'another netclass overrides it' % (name, v['clearance_mm'], bad))

    def _eng_patch_pro_diff(self, dsized, su):
        # #67 Step 3: one AI-DIFF-* netclass per pair in the workdir
        # project file, same discipline as _eng_patch_pro: the first
        # leg's current values with track width, diff-pair width and
        # diff-pair gap replaced; both legs share it.
        pro_path = os.path.join(self.workdir, 'input.kicad_pro')
        profiles = _netclasses._nc_profiles(pro_path, 'AI-DIFF-')
        data, ns = _nc_open(pro_path, 'AI-DIFF-')
        applied = {}
        for pname, rec in dsized.items():
            if not rec.get('width_mm') or not rec.get('gap_mm'):
                continue
            legs = [_nc_effective(ns, n) for n in rec['nets']]
            v = dict(legs[0], clearance=max(float(x.get('clearance') or 0.0) for x in legs),
                     track_width=round(rec['width_mm'], 4),
                     diff_pair_width=round(rec['width_mm'], 4),
                     diff_pair_gap=round(rec['gap_mm'], 4))
            keep = next((profiles[n] for n in rec['nets'] if profiles.get(n)), None)
            if keep and not v.get('tuning_profile'): v['tuning_profile'] = keep
            applied[pname] = _nc_add(ns, _nc_label('AI-DIFF-', pname, 'PAIR'), v, list(rec['nets']))
        _nc_save(pro_path, data)
        return applied

    # ---- #67 Step 2: RF checks + treatments (branch-only) ----
    # Annex band conventions: thresholds are evaluated at the band TOP,
    # loss estimates at the band-centre frequency listed here; the
    # return-via ceiling is 2.54 mm up to 3 GHz and 1.5 mm above it
    # (annex GATE-4/GEN-3, from the Keysight via-design note).
    _BAND_TOP_HZ = {'SUB': 1e9, 'MID': 3e9, 'HIGH': 6e9}
    _BAND_MID_HZ = {'SUB': 5e8, 'MID': 2e9, 'HIGH': 4.5e9}
    _BAND_CEILING_MM = {'SUB': 2.54, 'MID': 2.54, 'HIGH': 1.5}

    def _eng_rf_spec(self, board, unrated=False):
        """Build the rfgeom spec + rfcheck contexts for every marked net
        from the markings state and a fresh stackup read of `board`.
        Returns (spec, ctxs).  The reference map mirrors the adjacency
        logic of engineered_report; h is the dielectric thickness
        between the routed layer and that reference.
        unrated=True also takes nets marked without a frequency, for the
        checks that need none (the report); the treatments leave those
        nets alone."""
        eng = self._eng
        entries = eng.get('entries') or {}
        su = self._worker('stackup', '--board', board,
                          '--nets', ','.join(entries.keys()))
        copper = su.get('copper') or []
        order = [c['name'] for c in copper]
        by_name = {c['name']: c for c in copper}
        spec, ctxs = {'nets': {}}, {}
        for net, entry in entries.items():
            info = (su.get('nets') or {}).get(net) or {}
            routed = sorted((info.get('track_layers') or {}).keys())
            # #145 (B20 row 1): the ground net for this entry --
            # its own declaration, else the board's pour evidence
            # ('GND' if it pours anywhere, else the sole pour net,
            # else 'GND').  Never a bare hardcoded 'GND': on AGND /
            # GND_RF / VSS boards every corridor read as severed.
            all_pours = {pn for c in copper
                         for pn in (c.get('pour_nets') or [])}
            gnd = entry.get('gnd_net') or (
                'GND' if 'GND' in all_pours else
                next((p for p in sorted(all_pours) if _hvdomains.ground_like(p)), None) or
                (next(iter(all_pours)) if len(all_pours) == 1 else 'GND'))
            refs, refs_any = {}, {}
            for lname in routed:
                if lname not in by_name:
                    continue
                k = order.index(lname)
                cls = by_name[lname].get('class')
                cu = by_name[lname]
                cand = []
                if cls == 'surface_top':
                    cand = [(order[k + 1], (cu.get('diel_below') or {}).get('thickness_mm'))] if k + 1 < len(order) else []
                elif cls == 'surface_bottom':
                    cand = [(order[k - 1], (cu.get('diel_above') or {}).get('thickness_mm'))] if k > 0 else []
                else:
                    if k > 0:
                        cand.append((order[k - 1], (cu.get('diel_above') or {}).get('thickness_mm')))
                    if k + 1 < len(order):
                        cand.append((order[k + 1], (cu.get('diel_below') or {}).get('thickness_mm')))
                # #145 (B20 row 3): a neighbouring layer is a
                # reference plane only if it actually carries a
                # pour of the ground net -- a neighbouring SIGNAL
                # layer is not a plane, however close it sits.
                refs[lname] = [{'ref_layer': a, 'h_mm': h}
                               for (a, h) in cand if h
                               and gnd in (by_name[a].get('pour_nets') or [])]
                # The rfcheck reference map (ctx['refs']) is the
                # PHYSICAL plane: the first candidate that pours
                # ANY net.  #145 row 3 still holds -- a layer with
                # no pour is not a plane -- but a layer pouring a
                # DIFFERENT net (+3V3 under B.Cu) is a real plane
                # and exactly what GATE-12 must catch; filtering
                # ctx refs to GND pours made GATE-12 unreachable
                # for the case it exists for.  The corridor spec
                # keeps the GND-only refs above.
                refs_any[lname] = [{'ref_layer': a, 'h_mm': h}
                                   for (a, h) in cand if h
                                   and (by_name[a].get('pour_nets') or [])]
            band = _tlcalc.band_of(entry.get('freq_hz') or 0)
            if band not in self._BAND_TOP_HZ and not (unrated and band is None):
                # #145 (B20 row 5): tlcalc's band contract says
                # callers must REFUSE above 6 GHz (and for unknown
                # bands) -- the old .get(band, 3e9) silently sized
                # them against the 3 GHz limits
                spec.setdefault('refused', {})[net] = (
                    'frequency band %r is outside the validated '
                    'range (max 6 GHz); refusing to size' % (band,))
                continue
            sized = (eng.get('nets') or {}).get(net) or {}
            prim = (sized.get('per_layer') or {}).get(sized.get('primary_layer') or '') or {}
            eps_eff = prim.get('eps_eff')
            f_top = self._BAND_TOP_HZ.get(band, 3e9)
            lam_top = _tlcalc.lambda_g_mm(eps_eff, f_top) if eps_eff and band else None
            lam_f = _tlcalc.lambda_g_mm(eps_eff, entry['freq_hz']) if eps_eff and entry.get('freq_hz') else None
            ceiling = self._BAND_CEILING_MM.get(band)
            pi = entry.get('pi') or {}
            pi_refs = list(pi.get('radio') or []) + list(pi.get('antenna') or [])
            spec['nets'][net] = {'gnd_net': gnd, 'ceiling_mm': ceiling or 2.54,
                                 'refs': refs, 'pi_refs': pi_refs}
            layer_z0 = {}
            # #237: every copper layer in the stackup, not only
            # the layers the sizing pass solved widths for (the
            # marking's candidate layers). GATE-13 skipped any
            # segment on an unsolved layer, so a net detouring
            # there at the primary width was never band-checked
            # -- the same width is a different impedance as
            # stripline. The model builder is shared with the
            # solver (_eng_layer_model), so an unsolved layer's
            # model cannot drift from the solved ones.
            for lname in by_name:
                lm = self._eng_layer_model(entry, by_name[lname],
                                            len(copper))
                if lm.get('fn'):
                    layer_z0[lname] = lm['fn']
            ctxs[net] = {
                'band': band, 'freq_hz': entry.get('freq_hz'),
                'stub_limit_mm': (lam_top / 20.0) if lam_top else None,
                'return_ceiling_mm': ceiling,
                # the width it can be routed at: the board minimum when
                # the solved one is below it (GATE-13 judges the ohms)
                'width_mm': sized.get('floor_mm') or sized.get('width_mm'),
                'w_over_lambda_g': (round(sized['width_mm'] / lam_f, 4)
                                    if lam_f and sized.get('width_mm') else None),
                'est_loss_db': (round(prim['loss_db_per_mm'] * (info.get('length_mm') or 0.0), 3)
                                if prim.get('loss_db_per_mm') is not None else None),
                'length_mm': round(info.get('length_mm') or 0.0, 2),
                'finish': su.get('copper_finish'), 'eps_eff': eps_eff,
                'gnd_net': gnd, 'gnd_declared': entry.get('gnd_net'),
                # #145 (B20 row 6): the user's loss budget reaches
                # rfcheck (it read ctx['loss_budget_db'] all along;
                # the pipeline never passed it)
                'loss_budget_db': entry.get('loss_budget_db'),
                'refs': {ln: {'ref_layer': rl[0]['ref_layer'],
                              'pour_nets': by_name[rl[0]['ref_layer']].get('pour_nets') or []}
                         for ln, rl in refs_any.items() if rl},
                # #67 tol_pct band (rfcheck GATE-13): the target,
                # the tolerance (marking's own, else the markings
                # default) and the per-layer stackup models.
                'z0_ohm': entry.get('z0_ohm'),
                'tol_pct': entry.get('tol_pct') or
                    (_markings.DEFAULT_TOL_PCT if _markings else 10.0),
                'layer_z0': layer_z0}
        return spec, ctxs

    def _eng_gate_try(self, cmd, args, label, extra_ok=None):
        """Run a worker command on a copy of the current board and adopt
        the copy only if the TREATMENT key does not regress (and an
        optional extra predicate on the after-gate holds). The
        treatment key is _accept_key without its cost tail -- see _treatment_key (#133)."""
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        priced = cmd not in _GROWS_POUR
        kb = _treatment_key(before, priced)
        outp = self._out(label)
        shutil.copy(self.current, outp)
        r = self._worker(cmd, '--board', outp, *args)
        adopted = False
        if os.path.exists(outp):
            prev = self.current
            self.current = outp
            after = self.tool_gate()
            ka = _treatment_key(after, priced)
            # #134 (B9): DOMINANCE, not lexicographic order -- a
            # treatment is adopted only if it is no worse in EVERY
            # component of the treatment key.  The old
            # lexicographic comparison adopted a treatment that
            # removed one fault while adding unconnected items,
            # and no later stage could recover them (the N17
            # pattern, cf. #58).
            dominated = all(a <= b for a, b in zip(ka, kb))
            bad = not dominated or (extra_ok is not None and not extra_ok(before, after))
            if bad:
                self.current = prev
                self.last_gate = before
                r = dict(r)
                r['status'] = ('reverted_dominance'
                               if dominated is False and ka <= kb
                               else 'reverted_faults')
            else:
                self.last_gate = after
                adopted = True
                if _accept_key(after) > _accept_key(before):
                    # v1.11.5 (#133): adopted on the treatment key
                    # although the FULL key regressed -- that
                    # regression is the stripped cost tail alone,
                    # recorded distinctly as 'reverted_cost' (what
                    # the pre-fix full-key gate would have done),
                    # never conflated with a fault rejection.
                    r = dict(r); r['full_key_status'] = 'reverted_cost'
        r = dict(r); r['adopted'] = adopted
        return r

    def tool_rf_treatments(self):
        # #67 Step 2 treatments: return-path vias for every marked net,
        # then GCPW ground-tying fences for coplanar nets that asked.
        # Each command is admitted as a unit through the gate.
        eng = getattr(self, '_eng', None)
        if not isinstance(eng, dict) or eng.get('error') or _rfcheck is None:
            return {'status': 'skipped'}
        entries = eng.get('entries') or {}
        if not entries:
            return {'status': 'no_markings'}
        spec, ctxs = self._eng_rf_spec(self.current)
        out = {'status': 'ok'}
        vspec = {'nets': {n: {'gnd_net': ctxs[n].get('gnd_net') or 'GND',
                              'ceiling_mm': ctxs[n]['return_ceiling_mm']}
                          for n in spec['nets']}}
        p = os.path.join(self.workdir, 'rf_vias_spec.json')
        with open(p, 'w') as fh:
            json.dump(vspec, fh)
        r = self._eng_gate_try('rf_vias', ['--spec', p], 'rf_vias')
        out['return_vias'] = r
        self._record('rf_vias', {'placed': len(r.get('placed') or []),
                                 'unplaced': r.get('unplaced'),
                                 'adopted': r.get('adopted')})
        self.log('rf_vias: %d placed, %d unplaced, adopted=%s'
                 % (len(r.get('placed') or []), len(r.get('unplaced') or []), r.get('adopted')))
        fence_nets = {}
        for n, e in entries.items():
            if e.get('model') == 'coplanar' and e.get('fence') and ctxs.get(n, {}).get('eps_eff'):
                band = ctxs[n]['band']
                lam = _tlcalc.lambda_g_mm(ctxs[n]['eps_eff'], self._BAND_TOP_HZ.get(band, 3e9))
                if lam:
                    fence_nets[n] = {'gnd_net': ctxs[n].get('gnd_net') or 'GND',
                                     'pitch_mm': round(lam / (10.0 if band == 'HIGH' else 20.0), 3),
                                     'gap_mm': e.get('gap_mm')}
        if fence_nets:
            p = os.path.join(self.workdir, 'rf_fence_spec.json')
            with open(p, 'w') as fh:
                json.dump({'nets': fence_nets}, fh)
            r = self._eng_gate_try('rf_fence', ['--spec', p], 'rf_fence')
            out['fence'] = r
            self._record('rf_fence', {'placed': len(r.get('placed') or []),
                                      'adopted': r.get('adopted')})
            self.log('rf_fence: %d placed, adopted=%s' % (len(r.get('placed') or []), r.get('adopted')))
        return out

    def tool_smooth_marked(self):
        # #67 Step 2 smoothing: one net per gated call; a net is kept
        # only if the acceptance key AND the clearance class both hold.
        eng = getattr(self, '_eng', None)
        if not isinstance(eng, dict) or eng.get('error'):
            return {'status': 'skipped'}
        entries = eng.get('entries') or {}
        targets = [n for n, e in entries.items() if e.get('smooth')]
        if not targets:
            return {'status': 'no_marked_smooth'}
        agg = {'status': 'ok', 'per_net': {}}
        for net in targets:
            def _clr_ok(b4, af):
                return ((af.get('classes') or {}).get('clearance', 0)
                        <= (b4.get('classes') or {}).get('clearance', 0))
            r = self._eng_gate_try('smooth', ['--net', net], 'smooth', extra_ok=_clr_ok)
            agg['per_net'][net] = r
            self._record('rf_smooth', {'net': net,
                                       'smoothed': len(r.get('smoothed') or []),
                                       'skipped': len(r.get('skipped') or []),
                                       'adopted': r.get('adopted')})
            self.log('smooth[%s]: %d joints, adopted=%s'
                     % (net, len(r.get('smoothed') or []), r.get('adopted')))
        return agg

    def tool_placement_audit(self):
        # #42: pre-routing placement audit + library-rule
        # materialisation.  Runs on the working copy after strip,
        # before any route pass.  The audit never moves a part; it
        # reports placement facts.  v1.11.5 (#132): REPORT-ONLY by
        # default -- library rule-area zones are written (through
        # the gate, with provenance in the ledger) and first_nets
        # advice for RF-class parts is contributed ONLY when a
        # markings sidecar exists or placement_audit == 'apply'.
        if _placement_audit is None or _library_rules is None:
            return {'status': 'unavailable'}
        if not self.cfg.get('placement_audit', True):
            return {'status': 'disabled'}
        facts = self._worker('auditgeom', '--board', self.current) or {}
        libs = {}
        try:
            libs = _library_rules.load_library_rules(self.board_path)
        except Exception as e:
            self.log('placement audit: library tables unreadable: %s' % e)
        library = _library_rules.rules_for(libs, [fp.get('fpid') for fp in facts.get('footprints') or []])
        rep = _placement_audit.audit(facts, library)
        rep['status'] = 'ok'
        self._audit = rep
        # v1.11.5 (#132): REPORT-ONLY by default. The audit runs on
        # every board and its report is always recorded, but writing
        # zones into the base and reordering first_nets are side
        # effects an unmarked board never asked for: they apply only
        # when a markings sidecar exists for the board, or the
        # placement_audit setting explicitly says 'apply'.
        apply = (self.cfg.get('placement_audit') == 'apply')
        if not apply and _markings is not None                 and self.cfg.get('engineered_nets', True):
            # #203: sidecar PRESENCE alone must not apply -- with
            # the engineered_nets switch off the audit stays
            # report-only on local runs, exactly as on backend
            # runs (where the gated upload means no sidecar is
            # present).  The explicit placement_audit == 'apply'
            # opt-in above stays independent of the switch.
            try:
                apply = _markings.load_markings(self.board_path) is not None
            except Exception:
                apply = False
        self._audit_apply = bool(apply)
        rep['applied'] = self._audit_apply
        rep['materialised'] = []
        if rep.get('materialise') and self._audit_apply:
            p = os.path.join(self.workdir, 'audit_zones.json')
            with open(p, 'w') as fh:
                json.dump(rep['materialise'], fh)
            # Through the gate, like every other board mutation: the
            # zones land on a candidate and are adopted only if the
            # acceptance key does not regress.
            r = self._eng_gate_try('audit_zones', ['--spec', p], 'audit_zones')
            if r.get('adopted'):
                rep['materialised'] = r.get('added') or []
                for m in rep['materialise']:
                    self._record('placement_materialise',
                                 {'ref': m['ref'], 'provenance': m['provenance'],
                                  'layers': m['layers'], 'keepout': m['keepout']})
                self.log('placement audit: materialised %d library rule zones (gate-adopted)'
                         % len(rep['materialised']))
            else:
                self.log('placement audit: zone materialisation reverted by the gate (%s)'
                         % r.get('status'))
        elif rep.get('materialise'):
            self.log('placement audit: %d library rule zones reported only '
                     '(no markings, placement_audit not "apply")' % len(rep['materialise']))
        bad = sum(1 for it in rep['footprints'].values()
                  for c in it['checks'] if c.get('ok') is False
                  or c['kind'] == 'keepout_intrusion')
        self._record('placement_audit',
                     {'footprints': len(rep['footprints']),
                      'failed_checks': bad,
                      'applied': self._audit_apply,
                      'gaps': [g['ref'] for g in rep['gaps']],
                      'first_nets_extra': rep['first_nets_extra']})
        self.log('placement audit: %d footprints, %d failed checks, %d library gaps'
                 % (len(rep['footprints']), bad, len(rep['gaps'])))
        return rep

    def _eng_layer_delay_info(self):
        su = self._worker('stackup', '--board', self.current)
        layers = {}
        for c in ((su or {}).get('copper') or []):
            cls = c.get('class')
            diel = (c.get('diel_below') if cls != 'surface_bottom'
                    else c.get('diel_above')) or c.get('diel_above') or c.get('diel_below') or {}
            # #152 (B23): key by the BOARD's layer name, as #84 did
            # for the power stage -- routed segments carry board
            # names, so canonical keys silently missed renamed
            # layers and member_stats fell back to er 4.5 stripline.
            layers[c.get('board_name') or c['name']] = {'class': cls,
                                 'er': diel.get('er') or 4.5,
                                 'h_mm': diel.get('thickness_mm') or 0.2,
                                 'thickness_mm': c.get('thickness_mm') or 0.035}
        return layers

    def _eng_member_stats(self, nets, layers):
        facts = self._worker('powergeom', '--board', self.current,
                             '--nets', ','.join(nets)) or {}
        out = {}
        for net in nets:
            segs = []
            for t in (facts.get(net) or {}).get('tracks', []):
                if t.get('arc'):
                    segs.append({'layer': t['layer'], 'length_mm': t['length_mm'],
                                 'width_mm': t['w']})
                else:
                    import math as _m
                    segs.append({'layer': t['layer'],
                                 'length_mm': _m.hypot(t['x2'] - t['x1'], t['y2'] - t['y1']),
                                 'width_mm': t['w']})
            out[net] = _lengthmatch.member_stats(segs, layers)
            # KiCad's length and skew checks, and the engine's, count the
            # height of each via.  Without it a group the engine had
            # matched looked up to 13 mm out, and "correcting" one net
            # took the others out of KiCad's limit.
            out[net]['length_mm'] += sum(v.get('height_mm') or 0.0 for v in (facts.get(net) or {}).get('vias', []))
        return out

    def tool_length_match(self):
        # #69: length-matched groups -- evaluate, meander the short
        # members through the exact-checker gate, re-evaluate, and
        # report per member with shortfalls stated.
        if _lengthmatch is None:
            return {'status': 'unavailable'}
        try:
            mk = _markings.load_markings(self.board_path)
        except Exception as e:
            return {'status': 'markings_error', 'error': str(e)}
        if mk is None or not mk.length_groups:
            return {'status': 'no_length_groups'}
        layers = self._eng_layer_delay_info()
        diff_by_name = {p['name']: p for p in mk.differential}
        groups = []
        for entry in mk.length_groups:
            nets = entry.get('nets')
            if not nets and entry.get('pair'):
                pair = diff_by_name.get(entry['pair'])
                if pair is None:
                    groups.append({'name': entry['name'], 'error':
                                   'pair %r not in differential markings' % entry['pair']})
                    continue
                nets = pair['nets']
            stats = self._eng_member_stats(nets, layers)
            ev = _lengthmatch.evaluate_group(entry, stats)
            ev['assumptions'] = [
                'delay from geometry + stackup eps_eff (microstrip form on '
                'surface layers, eps_r on inner layers); no field solver',
                'meander legs are spaced >= max(3W, 3H_diel, 2*clr + 0.2) '
                'against self-coupling (H_diel = dielectric to the nearest '
                'pour plane, 0 when no stackup/pour); residual coupling '
                'beyond the spacing rule is not modelled',
                'via height counts in the length as in KiCad\'s own check, not in the delay']
            for net, m in ev['members'].items():
                if m['within_tolerance']:
                    continue
                # #99: the need comes from whichever criteria
                # actually FAIL.  #152 (B23): it now aims at the
                # CENTRE of the tolerance band (lengthmatch.
                # meander_need), not the edge -- edge-aimed tuning
                # could round to just outside the band.
                st = stats[net]
                rate = (st['delay_ps'] / st['length_mm']) if st['length_mm'] else 6.0
                need = _lengthmatch.meander_need(m, entry, rate)
                if need is None or need <= 0:
                    continue
                # the key does not count length faults, so KiCad's total
                # has to agree that the meander made nothing worse
                r = self._eng_gate_try('meander', ['--net', net, '--add-mm', '%.3f' % need], 'meander',
                                       extra_ok=lambda b, a: (a.get('violations_total') or 0) <= (b.get('violations_total') or 0))
                if r.get('added_mm') == 0:
                    # a no-op meander (the worker found no legal
                    # site) is not an adoption, whatever the gate
                    # said about the unchanged board (#69 closure)
                    r = dict(r); r['adopted'] = False
                m['meander'] = r
                self._record('length_meander', {'group': entry['name'], 'net': net,
                                                'requested_mm': round(need, 3),
                                                'adopted': r.get('adopted')})
                self.log('meander[%s/%s]: +%.2f mm requested, adopted=%s'
                         % (entry['name'], net, need, r.get('adopted')))
            stats2 = self._eng_member_stats(nets, layers)
            ev['after'] = _lengthmatch.evaluate_group(entry, stats2)['members']
            for net, m in ev['members'].items():
                m['after'] = ev['after'].get(net)
                if m['after'] and not m['after']['within_tolerance']:
                    m['failed'] = True
                    m['shortfall_mm'] = m['after']['delta_mm']
                    m['shortfall_ps'] = m['after']['delta_ps']
            groups.append(ev)
        self._eng_length_plan = {'groups': groups}
        self._record('length_match', {'groups': [g['name'] for g in groups]})
        return {'status': 'ok', 'groups': len(groups)}

    def _eng_power_netlist(self):
        # #68 Step 2: the schematic netlist joins the run inputs.
        # Order: explicit config path, a sibling <board>.net export,
        # then kicad-cli export from a sibling .kicad_sch.  Returns a
        # path or None (the power stage then reports unavailable --
        # it never guesses a tree).
        p = self.cfg.get('power_netlist')
        if p and os.path.exists(p):
            return p
        net = naming.project_sidecar_path(self.board_path, '.net')
        if os.path.exists(net):
            return net
        sch = naming.project_sidecar_path(self.board_path, '.kicad_sch')
        cli = shutil.which('kicad-cli')
        if os.path.exists(sch) and cli:
            out = os.path.join(self.workdir, 'power_netlist.net')
            try:
                subprocess.run([cli, 'sch', 'export', 'netlist', '--format',
                                'kicadsexpr', '-o', out, sch],
                               capture_output=True, timeout=180)
            except Exception as e:
                if isinstance(e, subprocess.TimeoutExpired): self._mark_nondeterministic('netlist_timeout')
                self.log('power: netlist export failed: %s' % e)
                return None
            if os.path.exists(out):
                return out
        return None

    def tool_power(self):
        # #68 Step 2: per-segment WCCA sizing on the routed board.
        # Plan first (pure), then widen-only + via arrays, each
        # admitted through the exact checker like every other
        # engineered stage; the plan is kept for the report.
        if _powertree is None or _powerplan is None:
            return {'status': 'unavailable'}
        try:
            mk = _markings.load_markings(self.board_path)
        except Exception as e:
            return {'status': 'markings_error', 'error': str(e)}
        if mk is None or not mk.power:
            return {'status': 'no_power_markings'}
        marked_nets = [e.get('net') for e in mk.power]
        netlist = self._eng_power_netlist()
        if netlist is None:
            self._eng_power_plan = {'status': 'netlist_unavailable',
                                    'marked_nets': marked_nets,
                                    'note': 'no schematic netlist found beside '
                                            'the board and kicad-cli export '
                                            'unavailable; power analysis skipped'}
            self._record('power', {'status': 'netlist_unavailable'})
            return self._eng_power_plan
        try:
            parsed = _powertree.parse_netlist(open(netlist).read())
            entries = mk.power
            resolutions = []
            if _kbclient is not None and any(
                    'kb' in s for e in entries
                    for s in (e.get('loads') or {}).values()):
                cache_path = self.cfg.get('kb_cache') or (
                    os.path.splitext(self.board_path)[0] + '.ai-router-kb-cache.json')
                cache = _kbclient.KbCache(cache_path)
                kb = None
                if self.cfg.get('kb_endpoint'):
                    try:
                        kb = _kbclient.HttpKb(self.cfg['kb_endpoint'])
                    except Exception as e:
                        self.log('power: KB endpoint unusable: %s' % e)
                entries, resolutions = _kbclient.resolve_loads(entries, cache, kb)
            tree = _powertree.compute_currents(
                _powertree.build_tree(parsed, entries))
        except Exception as e:
            self._eng_power_plan = {'status': 'tree_failed', 'error': str(e),
                                    'marked_nets': marked_nets}
            self._record('power', {'status': 'tree_failed', 'error': str(e)})
            return self._eng_power_plan
        su = self._worker('stackup', '--board', self.current)
        if not (su or {}).get('copper'):
            # #136 (B11): the board file carries no stackup -- say
            # so and skip, instead of sizing against an empty layer
            # set and dying downstream with KeyError 'F.Cu'.
            self._eng_power_plan = {
                'status': 'needs_stackup',
                'marked_nets': marked_nets,
                'note': 'board file carries no stackup (worker '
                        'reasons: %s); power sizing skipped rather '
                        'than sized against an invented stackup'
                        % ((su or {}).get('reasons') or 'no copper layers')}
            self._record('power', {'status': 'needs_stackup'})
            return self._eng_power_plan
        layers = {}
        cu_total = 0.0
        for c in ((su or {}).get('copper') or []):
            t = c.get('thickness_mm') or 0.035
            # #84: key by the BOARD's layer name -- cmd_powergeom
            # facts (and _build_graph's pad attachment) use board
            # names, so canonical keys (In1.Cu for a layer the board
            # calls GND) silently detached every pad on that layer.
            layers[c.get('board_name') or c['name']] = {'type': 'copper', 'thickness_mm': t}
            cu_total += t
        bt = (su or {}).get('board_thickness_mm') or 0.0
        if bt > cu_total:
            layers['__dielectric__'] = {'type': 'dielectric',
                                        'thickness_mm': bt - cu_total}
        corners = dict(_wcca.DEFAULT_CORNERS)
        corners.update(mk.power_corners())
        nets_wanted = sorted(set(tree['rails']) | {tree['return_net']})
        facts = self._worker('powergeom', '--board', self.current,
                             '--nets', ','.join(nets_wanted)) or {}
        entries_by_net = {e['net']: e for e in entries}
        plan = _powerplan.plan_power(tree, parsed, facts, layers, corners,
                                     entries_by_net)
        plan['status'] = 'ok'
        plan['netlist'] = os.path.basename(netlist)
        if resolutions:
            plan['kb_resolutions'] = resolutions
        self._eng_power_plan = plan
        applied = {}
        if plan.get('widen'):
            p = os.path.join(self.workdir, 'power_widen.json')
            with open(p, 'w') as fh:
                json.dump(plan['widen'], fh)
            r = self._eng_gate_try('power_widen', ['--spec', p], 'power_widen')
            applied['widen'] = r
            self._record('power_widen', {'applied': len(r.get('applied') or []),
                                         'adopted': r.get('adopted')})
            self.log('power_widen: %d applied, adopted=%s'
                     % (len(r.get('applied') or []), r.get('adopted')))
        if plan.get('via_adds'):
            p = os.path.join(self.workdir, 'power_vias.json')
            with open(p, 'w') as fh:
                json.dump(plan['via_adds'], fh)
            r = self._eng_gate_try('power_vias', ['--spec', p], 'power_vias')
            applied['vias'] = r
            self._record('power_vias', {'placed': len(r.get('placed') or []),
                                        'adopted': r.get('adopted')})
            self.log('power_vias: %d placed, adopted=%s'
                     % (len(r.get('placed') or []), r.get('adopted')))
        plan['applied'] = applied
        # #136 (B11): the plan was stored before the gates ran --
        # mark every widened segment with its gate outcome so the
        # report shows adopted vs reverted per segment, not only
        # in aggregate under 'applied'.
        _outcome = ('adopted' if (applied.get('widen') or {}).get('adopted')
                    else 'reverted')
        for _net, _uuids in (plan.get('widen') or {}).items():
            for _seg in (plan['rails'].get(_net) or {}).get('segments', []):
                if _seg.get('uuid') in _uuids:
                    _seg['widen_outcome'] = _outcome
        self._record('power', {'status': 'ok',
                               'rails': sorted(plan['rails']),
                               'widen_segments': sum(len(v) for v in plan['widen'].values()),
                               'via_adds': len(plan['via_adds'])})
        return {'status': 'ok', 'applied': applied}

    @staticmethod
    def _pad_shape_items(p):
        """hvdomains items for one pad's REAL shape (#146 (B21)).
        Facts exported before the SDF fields existed fall back to
        the old inscribed disc.  Rects become their four edges
        (corner radius ignored -- the rect overstates the copper,
        the safe direction for a minimum-gap check); ovals become
        their capsule spine."""
        import math
        kind = p.get('skind')
        if not kind:
            return [('disc', p['x'], p['y'], max(p['w'], p['h']) / 2.0)]
        x, y, sx, sy, rot = p['x'], p['y'], p['sx'], p['sy'], p.get('rot', 0.0)
        if kind == 'disc':
            return [('disc', x, y, sx)]
        if kind == 'oval':
            r = min(sx, sy)
            d = abs(sx - sy)
            if sx >= sy:
                ux, uy = math.cos(rot), math.sin(rot)
            else:
                ux, uy = -math.sin(rot), math.cos(rot)
            return [('seg', x - d * ux, y - d * uy,
                     x + d * ux, y + d * uy, r)]
        cs = []
        for (lx, ly) in ((sx, sy), (sx, -sy), (-sx, -sy), (-sx, sy)):
            cs.append((x + lx * math.cos(rot) - ly * math.sin(rot),
                       y + lx * math.sin(rot) + ly * math.cos(rot)))
        return [('seg', cs[i][0], cs[i][1], cs[(i + 1) % 4][0],
                 cs[(i + 1) % 4][1], 0.0) for i in range(4)]

    def _hv_items(self, facts, net, layer, zones=True):
        """Copper items of one net on one layer, hvdomains shapes."""
        items, filled = [], []
        nf = facts.get('nets', {}).get(net)
        if not nf:
            return items, filled
        for t in nf.get('tracks', []):
            if t['layer'] == layer:
                items.append(('seg', t['x1'], t['y1'], t['x2'], t['y2'],
                              t['w'] / 2.0))
        for p in nf.get('pads', []):
            if layer in (p.get('layers') or []):
                items += self._pad_shape_items(p)
        for v in nf.get('vias', []):
            items.append(('disc', v['x'], v['y'], v['d'] / 2.0))
        for z in nf.get('zones', []) if zones else ():
            if z['layer'] == layer:
                pts = [tuple(q) for q in z['pts']]
                filled.append(pts)
                for i in range(len(pts)):
                    x1, y1 = pts[i]
                    x2, y2 = pts[(i + 1) % len(pts)]
                    items.append(('seg', x1, y1, x2, y2, 0.0))
        return items, filled

    def _hv_pad_items(self, facts, net, layer):
        """Pad geometry of one net on one layer (terminations,
        for the #127 A6/A7 rule; real shapes since #146)."""
        nf = facts.get('nets', {}).get(net)
        if not nf:
            return []
        out = []
        for p in nf.get('pads', []):
            if layer in (p.get('layers') or []):
                out += self._pad_shape_items(p)
        return out

    def _hv_foreign(self, facts, layer, skip):
        """Copper of every net outside `skip` on one layer, for
        hvdomains.creepage: each pour is one piece, the rest singly."""
        out = []
        for net, nf in facts.get('nets', {}).items():
            if net in skip:
                continue
            loose, _f = self._hv_items(facts, net, layer, zones=False)
            out += [(net, [it], None) for it in loose]
            for z in nf.get('zones', []):
                if z['layer'] == layer:
                    its, poly = self._hv_items({'nets': {net: {'zones': [z]}}}, net, layer)
                    out.append((net, its, poly[0]))
        return out

    def tool_hv_domains(self):
        """#70: per domain pair, required (IPC-2221B Table 6-1) vs
        measured clearance and surface creepage, with the limiting
        geometry located.  Report-only: never moves copper."""
        if _hvdomains is None:
            return None
        try:
            mk = _markings.load_markings(self.board_path)
        except Exception as e:
            return {'error': 'markings_error: %s' % e}
        if mk is None or not mk.hv_domains:
            return None
        H = _hvdomains
        facts = self._worker('hvgeom', '--board', self.current)
        if not facts:
            return {'error': 'hvgeom_failed'}
        layers = facts.get('layers') or []
        if not layers:
            return {'error': 'no_copper_layers'}
        surface = {layers[0], layers[-1]}
        outline = [tuple(p) for p in (facts.get('outline') or [])]
        cutouts = [[tuple(p) for p in c]
                   for c in (facts.get('cutouts') or [])]
        doms = mk.hv_domains
        # #146 (B21): verify every declared net exists -- a
        # mistyped name used to pass silently with zero pairs.
        all_nets = set(facts.get('nets', {}))
        missing_nets = [{'domain': d['name'], 'net': n}
                        for d in doms for n in d['nets']
                        if n not in all_nets]
        # #146 (B21): copper outside every declared domain is a
        # domain too -- the implicit rest-of-board at 0 V.  Without
        # it, declaring just the HV net (the natural minimal
        # marking) checked nothing at all.
        declared = {n for d in doms for n in d['nets']}
        rest_nets = sorted(all_nets - declared)
        doms_ext = list(doms)
        if rest_nets:
            doms_ext.append({'name': '(rest of board)', 'nets': rest_nets,
                             'voltage_v': 0.0, 'peak_v': 0.0,
                             'coating': 'uncoated', 'altitude_m': 0,
                             'implicit': True})
        items, filled = {}, {}
        for layer in layers:
            for net in facts.get('nets', {}):
                items[(net, layer)], filled[(net, layer)] = self._hv_items(facts, net, layer)
        pairs = []
        for i in range(len(doms_ext)):
            for j in range(i + 1, len(doms_ext)):
                da, db = doms_ext[i], doms_ext[j]
                dv = H.pair_delta_v(da, db)  # #323: AC peaks add
                pair = {'a': da['name'], 'b': db['name'],
                        'delta_v': dv, 'layers': [], 'violations': []}
                if dv <= 0:
                    pair['note'] = ('same declared potential; no spacing '
                                    'requirement')
                    pairs.append(pair)
                    continue
                for layer in layers:
                    surf = layer in surface
                    ia = [it for n in da['nets']
                          for it in items.get((n, layer), [])]
                    ib = [it for n in db['nets']
                          for it in items.get((n, layer), [])]
                    if not ia or not ib:
                        continue
                    gap, pa, pb = H.min_clearance(ia, ib)
                    # #127 (B1): a termination (pad) is judged by
                    # the A6/A7 column alongside the conductor
                    # column (pads are openings in solder mask --
                    # never B4).  #323: that holds for EVERY pad,
                    # not only when a pad is the pair's nearest
                    # point, so the closest pad gets its own check
                    # and the tighter of the two is reported.
                    pad_near, pads_a, pads_b = None, [], []
                    if surf:
                        pads_a = [it for n in da['nets'] for it in
                                  self._hv_pad_items(facts, n, layer)]
                        pads_b = [it for n in db['nets'] for it in
                                  self._hv_pad_items(facts, n, layer)]
                        cand = []
                        if pads_a:
                            cand.append(H.min_clearance(pads_a, ib))
                        if pads_b:
                            cand.append(H.min_clearance(ia, pads_b))
                        if cand:
                            pad_near = min(cand, key=lambda r: r[0])
                    # #200: the shared symmetric primitive --
                    # both sides evaluated, the larger governs
                    # (identical semantics to the open-coded pair
                    # this replaces; the materialise paths now
                    # use the same primitive via
                    # _hv_worst_pair_req_mm).
                    req, col, cond_col = H.pair_required_symmetric_mm(
                        dv, surf, da, db, False)
                    preq, pcol = req, col
                    if pad_near is not None:
                        preq, pcol, _ = H.pair_required_symmetric_mm(
                            dv, surf, da, db, True)
                    # Tier 1 explicit overrides (#70 follow-up):
                    # a declared min_clearance_mm /
                    # min_creepage_mm on EITHER side governs its
                    # comparison in place of the table value --
                    # the override is the design's own IEC
                    # 62368-1/60664-1 determination.  Creepage
                    # never requires less than the (possibly
                    # overridden) clearance in this single-table
                    # model.
                    clr_ov = max([v for v in (da.get('min_clearance_mm'),
                                              db.get('min_clearance_mm'))
                                  if v], default=None)
                    crp_ov = max([v for v in (da.get('min_creepage_mm'),
                                              db.get('min_creepage_mm'))
                                  if v], default=None)
                    if clr_ov is not None:
                        req, col = clr_ov, 'explicit override'
                        preq, pcol = req, col
                    # #236: the spec comment above is explicit
                    # -- creepage never requires less than the
                    # (possibly overridden) clearance -- so a
                    # smaller creepage override is floored at
                    # req, not substituted for it.
                    req_crp = max(crp_ov, req) if crp_ov is not None else req
                    preq_crp = max(crp_ov, preq) if crp_ov is not None else preq
                    pad_first = pad_near is not None and pad_near[0] <= gap + 1e-9
                    faults = []
                    if gap < req - 1e-9 and not (pad_first and preq > req):
                        faults.append((req, gap, pa, pb, pad_first))
                    if preq > req and pad_near[0] < preq - 1e-9:
                        faults.append((preq,) + tuple(pad_near) + (True,))
                    # the entry shows whichever has less room to spare
                    term = pad_first or (pad_near is not None and
                                         pad_near[0] - preq < gap - req)
                    all_gap = gap
                    if term:
                        (gap, pa, pb), req, col = pad_near, preq, pcol
                    entry = {'layer': layer, 'column': col,
                             'conductor_column': cond_col,
                             'termination': term,
                             'required_mm': round(req, 3),
                             'creepage_required_mm': round(preq_crp if term else req_crp, 3),
                             'closest_copper_mm': round(all_gap, 3),
                             'requirement_source':
                                 'explicit override' if (clr_ov is not None
                                                         or crp_ov is not None)
                                 else 'IPC-2221B Table 6-1'}
                    if dv > 500:
                        # #128 (B2): disclose the whole-voltage
                        # reading alongside the primary one
                        alt = H.pair_required_alt_symmetric_mm(
                            dv, surf, da, db, term)
                        entry['required_mm_whole_voltage_reading'] = round(alt, 3)
                    entry['clearance_mm'] = round(gap, 3)
                    entry['clearance_at'] = [round(pa[0], 2),
                                             round(pa[1], 2)]
                    for freq, fgap, fa, _fb, fpad in faults:
                        pair['violations'].append(
                            {'kind': 'clearance', 'layer': layer,
                             'required_mm': round(freq, 3),
                             'actual_mm': round(fgap, 3),
                             'termination': fpad,
                             'at': [round(fa[0], 2), round(fa[1], 2)]})
                    if surf:
                        na, nb = set(da['nets']), set(db['nets'])
                        foreign = self._hv_foreign(facts, layer, na | nb)
                        inside = [z for n in na | nb for z in filled.get((n, layer), [])]
                        res = H.creepage(ia, ib, foreign, outline, cutouts,
                                         req_crp, inside)
                        shown, cfaults = (res, req_crp), []
                        if res['status'] == 'violation':
                            cfaults.append((req_crp, res, False, None))
                        # #323: the pads' own path against the pads' own
                        # requirement.  Copper is a free bridge, so the
                        # pad's own domain leaves its other copper out: a
                        # path along its own track is a track-to-copper
                        # path and is judged by the conductor column.
                        if (preq_crp > req_crp
                                and not (res['at_least'] or 0.0) >= preq_crp - 1e-9):
                            runs = [H.creepage(p, o, foreign, outline, cutouts, preq_crp, inside)
                                    for p, o in ((pads_a, ib), (pads_b, ia)) if p]
                            rank = {'violation': 0, 'not_verified': 1, 'ok': 2}
                            pres = min(runs, key=lambda r: (rank[r['status']], r['at_least'] or 0.0))
                            if pres['status'] == 'violation':
                                if cfaults and pres['at_least'] <= res['at_least'] + 1e-9:
                                    cfaults = []  # the pad IS the nearest copper
                                cfaults.insert(0, (preq_crp, pres, True, pad_near[1]))
                            if pres['status'] != 'ok':
                                shown = (pres, preq_crp)
                        got, entry['creepage_required_mm'] = shown[0], round(max(shown[1], req_crp), 3)
                        if term and got is res:
                            entry['creepage_required_mm'] = round(preq_crp, 3)
                        # #146 (B21): unmeasurable is NOT a pass
                        entry['creepage_status'] = 'violation' if cfaults else got['status']
                        entry['creepage_mm'] = None if got['mm'] is None else round(got['mm'], 2)
                        if got['at_least'] is not None:
                            entry['creepage_at_least_mm'] = round(got['at_least'], 3)
                        if got['pitch']:
                            entry['creepage_pitch_mm'] = got['pitch']
                        for creq, cres, cpad, cat in cfaults:
                            pair['violations'].append(
                                {'kind': 'creepage', 'layer': layer,
                                 'required_mm': round(creq, 3),
                                 'actual_mm': round(cres['mm'], 2),
                                 # how much shorter the grid's path could
                                 # really be; 0 where it is exact
                                 'pitch_margin_mm': round(cres['mm'] - cres['at_least'], 3),
                                 'termination': cpad,
                                 'at': ([round(cat[0], 2), round(cat[1], 2)]
                                        if cat else entry['clearance_at'])})
                    pair['layers'].append(entry)
                if pair['delta_v'] > 0 and not pair['layers']:
                    pair['note'] = ('no copper found for one or both '
                                    'domains on any layer -- check '
                                    'the net names')
                pairs.append(pair)
        rep = {
            'standard': 'IPC-2221B Table 6-1 (single spacing table '
                        'applied to both clearance and creepage); '
                        'above-500 V reading: 500 V band value + '
                        'excess x column rate (para. 6.3 form, '
                        'IPC-A-610 worked example), with the '
                        'whole-voltage reading shown per pair; '
                        'IPC-2221C (Dec 2023) supersedes B -- '
                        'values not re-verified against C (#128)',
            'assumptions': [
                {'domain': d['name'], 'peak_v': d.get('peak_v', d['voltage_v']),
                 'ac': bool(d.get('ac')), 'phase': d.get('phase'),
                 'coating': d.get('coating', 'uncoated'),
                 'altitude_m': d.get('altitude_m', 0),
                 'rms_v': round(H.effective_rms_v(d), 3),
                 'rms_v_source': ('declared' if d.get('rms_v') else
                                  'derived_ac_peak' if d.get('ac')
                                  else 'peak_dc'),
                 'insulation': d.get('insulation'),
                 'insulation_applied': False,
                 'min_clearance_mm': d.get('min_clearance_mm'),
                 'min_creepage_mm': d.get('min_creepage_mm'),
                 'pollution_degree': d.get('pollution_degree'),
                 'pollution_degree_applied': False,
                 'material_group': d.get('material_group'),
                 'material_group_applied': False,
                 'implicit': bool(d.get('implicit'))}
                for d in doms_ext],
            'missing_nets': missing_nets,
            'creepage_grid_pitch_mm': max(
                [e['creepage_pitch_mm'] for pr in pairs
                 for e in pr['layers'] if 'creepage_pitch_mm' in e]
                or [0.25]),
            'not_verified': sum(
                1 for pr in pairs for e in pr['layers']
                if e.get('creepage_status') == 'not_verified'),
            'unmodelled': ['under-component creepage paths (no body data)',
                           'cross-layer creepage',
                           'clearance to enclosure/chassis',
                           'IEC 62368-1 creepage tables (see the research '
                           'annex on issue #70)'],
            'pairs': pairs,
            'enforced_netclasses': getattr(self, '_eng_hv_classes', None),
        }
        # #146 (B21): an evaluation that checked nothing, or could
        # not measure, is an error state -- never a silent pass.
        evaluated = [pr for pr in pairs if pr['layers']]
        if missing_nets:
            rep['status'] = 'error'
            rep['error'] = ('declared domain nets not found on the '
                            'board: %s' % ', '.join(
                                '%s:%s' % (m['domain'], m['net'])
                                for m in missing_nets))
        elif not evaluated and any(pr['delta_v'] > 0 for pr in pairs):
            rep['status'] = 'error'
            rep['error'] = 'no domain pair could be evaluated'
        elif any(pr['violations'] for pr in pairs):
            rep['status'] = 'violations'
        elif rep['not_verified']:
            rep['status'] = 'not_verified'
        else:
            rep['status'] = 'ok'
        self._eng_hv_report = rep
        self.log('HV domains: %d pair(s), %d violation(s)' % (
            len(pairs), sum(len(p['violations']) for p in pairs)))
        return rep

    def _role_setup(self):
        """#266: the ground and power nets the user confirmed, for the
        repair legs, which otherwise know them by a few names only."""
        roles = [{'kind': 'role', 'name': n, 'nets': nets, 'rects': []}
                 for n, nets in (('ground', self._intent.nets_with_role('ground')),
                                 ('power', self._intent.nets_with_role('power', 'high_voltage'))) if nets]
        if not roles:
            return
        entries = []
        if self._domains_path:
            with open(self._domains_path) as f:
                entries = json.load(f)
        self._domains_path = os.path.join(self.workdir, 'domains.json')
        with open(self._domains_path, 'w') as f:
            json.dump(entries + roles, f)
        self._record('net_roles', {r['name']: r['nets'] for r in roles})

    def _domain_setup(self, mk):
        # #80 (supersedes the #70/#71 materialise step): markings
        # flagged materialise used to be written onto the board as
        # solid rule areas around the marked nets' own pads -- but
        # KiCad rule areas are not net-selective, so the areas sealed
        # the pads and the marked nets were unroutable.  The same
        # geometry is now computed as rects and handed to the
        # finisher/repair legs, whose Grid stamps them for every
        # routed net except the entry's own/allowed nets
        # (worker.Grid.build).  The TraceMaker passes no longer see
        # rule areas in the board itself; quiet entries reach them as
        # net-selective rules in a private copy (engineview, #326).
        # The post-route hv/quiet checkers remain the
        # authoritative gate for anything the engine leaves behind.
        if _hvdomains is None and _quietnets is None:
            return None
        facts = self._worker('hvgeom', '--board', self.current)
        if not facts:
            return None
        layers = facts.get('layers') or []
        if not layers:
            return None
        entries = []
        if _hvdomains is not None:
            H = _hvdomains
            for d in [d for d in mk.hv_domains if d.get('materialise')]:
                # #200: the rects are stamped around PADS, so the
                # requirement is the shared worst-pair value WITH
                # termination columns and WITH the implicit 0 V
                # rest-of-board domain -- the old loop maximised
                # over declared domains only, with the conductor
                # column (B2), so a single materialise domain got
                # req 0 (zero keepouts) and every other board got
                # a radius understated by the B2-vs-A6 difference.
                req = _hv_worst_pair_req_mm(d, mk.hv_domains,
                                            terminations=True)
                # #236: _eng_patch_pro_hv (the netclass path)
                # additionally floors the requirement at the
                # domain's Tier 1 overrides; #200's rule is
                # that the paths can never disagree, so the
                # materialise radius takes the same maximum
                # (clearance AND creepage -- the stamped rect
                # is a surface keepout, where creepage binds).
                req = max(req, d.get('min_clearance_mm') or 0.0,
                          d.get('min_creepage_mm') or 0.0)
                if req <= 0:
                    continue
                rects = []
                for net in d['nets']:
                    nf = facts.get('nets', {}).get(net) or {}
                    for p in nf.get('pads', []):
                        r = max(p['w'], p['h']) / 2.0 + req
                        x, y = p['x'], p['y']
                        rects.append({'rect': [x - r, y - r, x + r, y + r],
                                      'layers': p.get('layers') or [layers[0]]})
                if rects:
                    entries.append({'kind': 'hv', 'name': d['name'],
                                    'nets': list(d['nets']),
                                    'rects': rects})
        if _quietnets is not None:
            pads_by_net, pads_by_ref = {}, {}
            for net, nf in (facts.get('nets') or {}).items():
                for p in nf.get('pads', []):
                    p = dict(p, net=net)
                    pads_by_net.setdefault(net, []).append(p)
                    pads_by_ref.setdefault(p.get('ref'), []).append(p)
            for qi, e in [(i, e) for i, e in enumerate(mk.quiet) if e.get('materialise')]:
                cfg = _quietnets.resolve(e)
                iso = cfg['isolation_mm']
                raw = []
                if e.get('ref'):
                    ps = pads_by_ref.get(e['ref']) or []
                    nets = {p['net'] for p in ps if p['net']}
                    if ps:
                        r = max(max(p['w'], p['h']) for p in ps) / 2.0
                        raw.append([min(p['x'] for p in ps) - r - iso,
                                    min(p['y'] for p in ps) - r - iso,
                                    max(p['x'] for p in ps) + r + iso,
                                    max(p['y'] for p in ps) + r + iso])
                else:
                    nets = {e['net']}
                for n in nets:
                    for p in pads_by_net.get(n, []):
                        r = max(p['w'], p['h']) / 2.0 + iso
                        raw.append([p['x'] - r, p['y'] - r,
                                    p['x'] + r, p['y'] + r])
                allowed = set(nets) | set(cfg['allow_nets'] or [])
                if cfg.get('guard_net'):
                    allowed.add(cfg['guard_net'])
                if raw:
                    self._quiet_enforced.add(qi)
                    entries.append({'kind': 'quiet', 'name': cfg['name'],
                                    'nets': sorted(allowed),
                                    'rects': [{'rect': r, 'layers': layers,
                                               'near': self._quiet_near(r, pads_by_net, cfg)}
                                              for r in raw]})
        if not entries:
            return None
        sp = os.path.join(self.workdir, 'domains.json')
        with open(sp, 'w') as f:
            json.dump(entries, f)
        self._domains_path = sp
        out = {'entries': len(entries),
               'rects': sum(len(e['rects']) for e in entries),
               'note': 'net-selective (#80): Grid enforcement in the '
                       'finisher/repair legs, quiet areas also in the '
                       'engine passes (engineview); post-route '
                       'hv/quiet checkers remain the gate'}
        self.ledger.append({'tool': 'domain_enforce', **out})
        self.log('domain enforcement: %d entr(ies), %d rect(s) -- '
                 'finisher/repair legs; quiet areas also in the engine passes'
                 % (out['entries'], out['rects']))
        return out

    def _quiet_near(self, rect, pads_by_net, cfg):
        """Nets the engine must let into a quiet area (_engine_view):
        those with a pad reaching into it, which have to get out, and
        ground, which quietnets.evaluate does not count either."""
        near = {n for n in pads_by_net if n and _hvdomains.ground_like(n)} | set(cfg['ground_nets'])
        for n, ps in pads_by_net.items():
            for p in ps:
                its = [('disc', p['x'], p['y'], 0.0)] + self._pad_shape_items(p)
                if n and any(_quietnets._seg_hits_rect(it, rect, 0.0) for it in its):
                    near.add(n)
        return sorted(near)

    def _quiet_ctx(self, facts):
        layers = facts.get('layers') or []
        items, zones, pads, vias = {}, {}, [], []
        for net, nf in (facts.get('nets') or {}).items():
            for layer in layers:
                it, fi = self._hv_items(facts, net, layer)
                if it:
                    items[(net, layer)] = it
                if fi:
                    zones[(net, layer)] = fi
            for p in nf.get('pads', []):
                pads.append({'ref': p.get('ref'), 'net': net,
                             'x': p['x'], 'y': p['y'], 'w': p['w'],
                             'h': p['h'], 'layers': p.get('layers') or []})
            for v in nf.get('vias', []):
                vias.append({'net': net, 'x': v['x'], 'y': v['y'],
                             'd': v['d']})
        return {'layers': layers, 'items': items, 'pads': pads,
                'vias': vias, 'zones': zones}

    def tool_quiet_nets(self):
        """#71: isolation gates for quiet markings -- intrusions
        with locations, load-cap ground returns, guard continuity.
        Report-only: never moves copper."""
        if _quietnets is None or _hvdomains is None:
            return None
        try:
            mk = _markings.load_markings(self.board_path)
        except Exception as e:
            return {'error': 'markings_error: %s' % e}
        if mk is None or not mk.quiet:
            return None
        facts = self._worker('hvgeom', '--board', self.current)
        if not facts:
            return {'error': 'hvgeom_failed'}
        ctx = self._quiet_ctx(facts)
        # #147 (B22): supply nets from the power section, so a
        # component entry's quiet set is its signal nets only.
        ctx['power_nets'] = [e['net'] for e in mk.power if e.get('net')]
        results = []
        for qi, e in enumerate(mk.quiet):
            r = _quietnets.evaluate(e, ctx)
            # #219: intent is not enforcement -- stamp whether this
            # entry's keepout actually landed in the domains.json
            # the finisher legs read (written by _domain_setup at
            # construction when materialise entries produced rects).
            # #326: per entry -- another entry's keepout used to count.
            r['enforced_in_domains'] = bool(
                self._domains_path and qi in self._quiet_enforced)
            results.append(r)
        rep = {'limitation': 'geometric isolation only -- no coupling '
                             'simulation, no dB claims',
               'results': results}
        self._eng_quiet_report = rep
        self.log('quiet nets: %d entrie(s), %d intrusion(s)' % (
            len(results), sum(len(r['intrusions']) for r in results)))
        return rep

    def engineered_report(self, final_board):
        # #67 Step 1 per-net verification report.  Verifies geometry and
        # stackup math only -- it does not predict S11 (annex VER-2).
        eng = getattr(self, '_eng', None)
        if not isinstance(eng, dict):
            return None
        if eng.get('error'):
            return {'error': eng['error']}
        rep = {'scope': 'Verifies geometry and stackup math only; '
                        'it does not predict S11.',
               'stackup_defined': eng.get('stackup_defined'),
               'stackup_placeholder': eng.get('stackup_placeholder'),
               'placeholder_reasons': eng.get('placeholder_reasons') or [],
               'fab_notes': [
                   'Request an impedance test coupon per panel '
                   '(IPC-TM-650 2.5.5.7) and the fab as-built stackup '
                   'calculation for every marked net.',
                   'Dk basis is recorded per net; widths are solved with '
                   'Dk at the operating frequency (annex CALC-3) -- a '
                   '1 MHz Dk on a GHz design invalidates the width.',
                   'Widths assume the solder-mask state recorded per net; '
                   'ENIG above 1 GHz adds loss the calculator does not '
                   'model (annex WARN-2).',
                   'A coupon verifies the fab process on coupon geometry; '
                   'it is not a measurement of the routed feed itself.'],
               'nets': {}}
        rep['prefab_checklist'] = [
            'Disposition every GATE failure in the per-net checks before '
            'releasing the design to fab; corridor severances (GATE-1) and '
            'return-via gaps (GATE-4/5) are layout defects - fix them in '
            'the layout, not in the markings.',
            'Warnings (WARN-*) are recorded dispositions: keep this report '
            'with the fab package.',
            'Archive the markings sidecar (%s) with the design: it is the '
            'source of the RF intent these checks verify.' % eng.get('markings_file')]
        treats = [e2.get('data') for e2 in self.ledger
                  if e2.get('step') in ('rf_vias', 'rf_fence', 'rf_smooth')]
        if treats:
            rep['treatments'] = treats
        if self._intent is not None and _rolecheck is not None:
            try:
                with open(final_board, encoding='utf-8') as fh:
                    roles = _rolecheck.check(fh.read(), self._intent)
            except Exception as exc:
                roles = {'error': str(exc)}
            if roles:
                rep['roles'] = roles
        plan = getattr(self, '_eng_power_plan', None)
        if plan is not None:
            rep['power'] = plan
        audit = getattr(self, '_audit', None)
        if audit is not None:
            rep['placement_audit'] = audit
        qrep = getattr(self, '_eng_quiet_report', None)
        if qrep is not None:
            rep['quiet_nets'] = qrep
        hvrep = getattr(self, '_eng_hv_report', None)
        if hvrep is not None:
            rep['hv_domains'] = hvrep
        lplan = getattr(self, '_eng_length_plan', None)
        if lplan is not None:
            rep['length_groups'] = lplan
        nets = list((eng.get('nets') or {}).keys())
        if not nets and not (eng.get('diff') or {}):
            if plan is None:
                rep['note'] = 'sidecar present, no impedance markings'
            return rep
        all_marked = nets + [l for r in (eng.get('diff') or {}).values()
                             for l in r['nets'] if l not in nets]
        checks, checks_refused = {}, {}
        if _rfcheck is not None and (eng.get('entries') or {}):
            try:
                spec, ctxs = self._eng_rf_spec(final_board, unrated=True)
                checks_refused = spec.get('refused') or {}
                sp = os.path.join(self.workdir, 'rfgeom_spec.json')
                with open(sp, 'w') as fh:
                    json.dump(spec, fh)
                facts = self._worker('rfgeom', '--board', final_board, '--spec', sp)
                for n, f in (facts or {}).items():
                    if n in ctxs:
                        checks[n] = _rfcheck.evaluate_net(
                            (eng.get('entries') or {}).get(n) or {}, ctxs[n], f)
            except Exception as exc:
                checks = {'error': str(exc)}
        su = self._worker('stackup', '--board', final_board, '--nets', ','.join(all_marked))
        copper = su.get('copper') or []
        order = [c['name'] for c in copper]
        by_name = {c['name']: c for c in copper}
        for net in nets:
            sized = (eng.get('nets') or {}).get(net) or {}
            info = (su.get('nets') or {}).get(net) or {}
            routed_layers = sorted((info.get('track_layers') or {}).keys())
            ref = []
            for lname in routed_layers:
                if lname not in by_name:
                    continue
                k = order.index(lname)
                cls = by_name[lname].get('class')
                if cls == 'surface_top':
                    adj = [order[k + 1]] if k + 1 < len(order) else []
                elif cls == 'surface_bottom':
                    adj = [order[k - 1]] if k > 0 else []
                else:
                    adj = ([order[k - 1]] if k > 0 else []) + \
                          ([order[k + 1]] if k + 1 < len(order) else [])
                for a in adj:
                    ref.append({'layer': lname, 'reference_layer': a,
                                'gnd_pour': bool(by_name[a].get('gnd_pour')),
                                'result': 'ok' if by_name[a].get('gnd_pour') else 'warn'})
            e = {'target_z0_ohm': sized.get('target_z0'),
                 'freq_hz': sized.get('freq_hz'),
                 'band': _tlcalc.band_of(sized.get('freq_hz') or 0) if _tlcalc else None,
                 'dk_basis': sized.get('dk_basis'),
                 'primary_layer': sized.get('primary_layer'),
                 'computed_width_mm': sized.get('width_mm'),
                 # the netclass width, i.e. the plan; the copper is
                 # in routed_widths_mm
                 'applied_width_mm': sized.get('applied_width_mm'),
                 'routed_widths_mm': _rfcheck.widths_by_layer(info.get('segments')) if _rfcheck else None,
                 'width_verified': sized.get('width_verified'),
                 'in_range': ((sized.get('per_layer') or {}).get(sized.get('primary_layer') or '') or {}).get('in_range'),
                 'per_layer': sized.get('per_layer'),
                 'routed_layers': routed_layers,
                 'vias': info.get('vias'),
                 'routed_length_mm': round(info.get('length_mm') or 0.0, 2),
                 'reference_plane': ref,
                 'warnings': []}
            zr = []
            for lname, ws in (e['routed_widths_mm'] or {}).items():
                m = (self._eng_layer_model((eng.get('entries') or {})[net], by_name[lname], len(copper))
                     if lname in by_name and net in (eng.get('entries') or {}) else {})
                for w in ws:
                    try: zr.append(m['fn'](w).z0)
                    except Exception: pass
            if zr:
                e['routed_z0_ohm'] = [round(min(zr), 1), round(max(zr), 1)]
            if sized.get('width_note'):
                e['warnings'].append(sized['width_note'])
            if sized.get('warning'):
                e['warnings'].append(sized['warning'])
            if e['in_range'] is False:
                e['warnings'].append('impedance model out of range on %s' % e['primary_layer'])
            if any(r['result'] == 'warn' for r in ref):
                e['warnings'].append('no ground pour found on a reference layer')
            f = sized.get('freq_hz')
            prim = (sized.get('per_layer') or {}).get(sized.get('primary_layer') or '') or {}
            if f and prim.get('eps_eff'):
                lam = _tlcalc.lambda_g_mm(prim['eps_eff'], f)
                e['rf'] = {
                    'lambda_g_mm': round(lam, 2) if lam else None,
                    'w_over_lambda_g': (round(sized['width_mm'] / lam, 4)
                                        if lam and sized.get('width_mm') else None),
                    'loss_db_per_mm': prim.get('loss_db_per_mm'),
                    'est_feed_loss_db': (round(prim['loss_db_per_mm'] * (info.get('length_mm') or 0.0), 3)
                                         if prim.get('loss_db_per_mm') is not None else None)}
            if net not in checks:
                # no measurement is not a pass
                e['not_checked'] = str(checks_refused.get(net) or checks.get('error')
                                       or 'the routed copper could not be read')
            if isinstance(checks, dict) and net in checks:
                e['checks'] = checks[net]
                e['check_summary'] = {
                    'fail': sum(1 for x in checks[net] if x['severity'] == 'fail'),
                    'warn': sum(1 for x in checks[net] if x['severity'] == 'warn')}
            rep['nets'][net] = e
        diffs = []
        for pname, rec in (eng.get('diff') or {}).items():
            lens = {leg: round(((su.get('nets') or {}).get(leg) or {}).get('length_mm') or 0.0, 2)
                    for leg in rec['nets']}
            pair = (eng.get('diff_entries') or {}).get(pname) or {}
            zd = {}
            for lname, cu in by_name.items():
                m = self._eng_diff_model(pair, cu)
                if m.get('diff_of'):
                    zd[lname] = (lambda w, g, f=m['diff_of']: f(w, g))
            legs = [((su.get('nets') or {}).get(leg) or {}).get('segments') for leg in rec['nets']]
            routed = (_rfcheck.measure_pair(legs[0], legs[1], zd, rec['target_zdiff'],
                                            _markings.DEFAULT_TOL_PCT)
                      if _rfcheck is not None and len(legs) == 2 and rec.get('target_zdiff') else None)
            diffs.append({
                'name': pname, 'nets': rec['nets'],
                'routed': routed, 'width_note': rec.get('width_note'),
                'target_zdiff_ohm': rec.get('target_zdiff'),
                'primary_layer': rec.get('primary_layer'),
                'per_layer': rec.get('per_layer'),
                'applied_width_mm': rec.get('width_mm'),
                'applied_gap_mm': rec.get('gap_mm'),
                'applied_class': rec.get('applied_class'),
                'verified': rec.get('verified'),
                'in_range': ((rec.get('per_layer') or {}).get(rec.get('primary_layer') or '') or {}).get('in_range'),
                'leg_lengths_mm': lens,
                'skew_mm': (round(abs(lens[rec['nets'][0]] - lens[rec['nets'][1]]), 2)
                            if len(lens) == 2 else None),
                'note': 'Skew is a measured fact only: length matching is a '
                        'separate item, and KiCad DRC diff-pair checks '
                        'remain the authority.'})
        if diffs:
            rep['differential'] = diffs
        self._record('engineered_report', {'nets': list(rep['nets'].keys())})
        return rep

    def tool_board_summary(self):
        r = self._worker('summary', '--board', self.current)
        split = [n for n in r['nets'] if n['components'] > 1 and n['net'] not in ('GND',)]
        r['split_nets'] = split
        self._record('summary', {'split_nets': [s['net'] for s in split]})
        eng_first = self._engineered_first_nets()
        if eng_first:
            # #214 (option (b)): the model sees the engineered
            # first-nets explicitly; tool_route auto-prepends
            # them to any route call regardless of what the
            # model passes.
            r['engineered_first_nets'] = eng_first
        return r

    def tool_skeleton(self, board=None):
        # #63: pour-skeleton state of a board (default: current) --
        # per-pour pad components, severed tree edges, the intrusion
        # census. The P2.1b pour fault definition compares the base
        # board's reading with the final board's.
        r = self._worker('skeleton', '--board', board or self.current)
        self._record('skeleton', r)
        return r

    def tool_scorecard(self):
        r = self._worker('scorecard', '--board', self.base)
        self._record('scorecard', r)
        return r

    def _engine_view(self, inp, outp):
        """(board for the engine, view to undo it).  The board itself
        and None unless the markings need one -- see engineview."""
        eng = getattr(self, '_eng', None)
        pairs = [r['nets'] for r in ((eng.get('diff') or {}).values() if isinstance(eng, dict) else ())
                 if r.get('width_mm') and len(r.get('nets') or []) == 2]
        kos = []
        if getattr(self, '_domains_path', None):
            with open(self._domains_path) as f:
                kos = [{'rect': r['rect'], 'allowed': sorted(set(e['nets']) | set(r.get('near') or []))}
                       for e in json.load(f) if e['kind'] == 'quiet' for r in e['rects']]
        if _engineview is None or not (pairs or kos or getattr(self, '_intent', None) is not None):
            return inp, None
        try:
            self._sidecars(inp)
            dru = os.path.splitext(inp)[0] + '.kicad_dru'; ours = False
            if getattr(self, '_intent', None) is not None and os.path.exists(dru):
                with open(dru, encoding='utf-8', errors='surrogateescape') as f: ours = _engineview.rules_of_intent(f.read())
            if not (pairs or kos or ours):
                return inp, None
            view = _engineview.prepare(inp, os.path.splitext(outp)[0] + '.engine.kicad_pcb', pairs, kos)
            if view is None:
                return inp, None
            if view.names:
                pro = os.path.splitext(view.path)[0] + '.kicad_pro'
                if os.path.exists(pro):
                    data, ns = _nc_open(pro, '\0')
                    _engineview.alias_netclasses(ns, view.names, _nc_match)
                    _nc_save(pro, data)
            by_class = 0
            if ours:
                vs = os.path.splitext(view.path)[0]; data, ns = _nc_open(vs + '.kicad_pro', '\0')
                with open(vs + '.kicad_dru', encoding='utf-8', errors='surrogateescape') as f: text = f.read()
                with open(view.path, encoding='utf-8') as f: nets = _engineview.net_names(f.read())
                least = _fabs.board_min(((data.get('board') or {}).get('design_settings') or {}).get('rules'), 'min_clearance')
                text, by_class = _engineview.simplify(text, ns, _netclasses, nets, least)
                with open(vs + '.kicad_dru', 'w', encoding='utf-8', errors='surrogateescape') as f: f.write(text)
                _nc_save(vs + '.kicad_pro', data)
        except Exception as e:
            self.log('Marked pairs and quiet areas could not be given to the engine (%s): routing without them' % e)
            self._record('engine_view', {'error': str(e)[:200]})
            return inp, None
        rec = {'pairs': len(view.names) // 2, 'quiet_areas': view.areas, 'quiet_skipped': view.skipped, 'spacing_by_class': by_class}
        self._record('engine_view', rec)
        if by_class: self.log('Engine input: %d spacing limit(s) given by netclass, so the engine keeps its fast search' % by_class)
        if pairs or kos: self.log('Engine input: %d marked pair(s) named as pairs, %d quiet area(s) kept clear%s' % (rec['pairs'], rec['quiet_areas'],
                 ', %d left out (a net name with a quote or backslash)' % view.skipped if view.skipped else ''))
        return view.path, view

    def _length_flags(self, view):
        # Phase 4 item 4: the marked length groups, as the engine's named
        # groups.  tool_length_match still measures and reports them, and
        # tries its own meanders on what is left.
        eng = getattr(self, '_eng', None)
        groups = (eng.get('length_groups') if isinstance(eng, dict) else None) or []
        if not groups or not self.cfg.get('engine_length_groups', True):
            return []
        pairs = list(eng.get('pairs') or [])
        for g in groups:                 # and the ones KiCad and the engine know by their names
            nets = g.get('nets') or []
            pairs += [(a, b) for i, a in enumerate(nets) for b in nets[i + 1:] if _engineview.is_named_pair(a, b)]
        try:
            if getattr(self, '_pad_nets', None) is None:
                with open(self.base, encoding='utf-8') as f: self._pad_nets = {p['net'] for fp in _kicad_text.Board(f.read()).footprints for p in fp['pads'] if p['net']}
            flags, left = engine_run.bus_flags(self.cfg.get('tracemaker_path'), groups, self._pad_nets, view.names if view else None, pairs)
        except Exception as e:
            self.log('Length groups could not be given to the engine (%s): matched after routing only' % e)
            return []
        if not getattr(self, '_length_flags_said', False):
            self._length_flags_said = True
            self._record('engine_length_groups', {'given': flags.count('--bus'), 'left_out': [list(x) for x in left]})
            if flags: self.log('Engine input: %d length group(s) to match while routing' % flags.count('--bus'))
            for name, why in left: self.log('Length group %s is not matched by the engine: %s' % (name, why))
        return flags

    def _engine_restore(self, view, outp, reports, logs):
        if view is None:
            return
        try:
            view.restore(outp, reports, logs)
        except Exception as e:
            # never let a board with stand-in names or areas through
            if os.path.exists(outp): os.remove(outp)
            raise PipelineError('the engine board could not be turned back: %s' % e)

    def tool_route(self, first_nets=None, work=None, from_current=False, priority=None, regions=None):
        self._check_deadline('route pass')  # #61
        self.pass_no += 1
        inp = self.current if from_current else self.base
        outp = os.path.join(self.workdir, 'pass%d.kicad_pcb' % self.pass_no)
        advice = os.path.join(self.workdir, 'advice%d.json' % self.pass_no)
        first_nets = list(first_nets or [])
        eng_first = self._engineered_first_nets()
        if eng_first:
            first_nets = eng_first + [n for n in first_nets if n not in eng_first]
        if str(self.cfg.get('first_nets_policy', 'auto')).lower() == 'none':
            # v1.11.5 (#132): the policy is applied AFTER the extras
            # are merged -- 'none' means no first_nets advice at all,
            # engineered extras included (the prepend used to bypass
            # the policy entirely). The 64-net cap likewise applies
            # to the merged list, below.
            first_nets = []
        if len(first_nets) > 64:  # TraceMaker rejects advice files with >64 first_nets
            self.log('first_nets capped at 64 (was %d)' % len(first_nets))
            first_nets = first_nets[:64]
        adv = {'version': 1, 'first_nets': first_nets}
        if priority: adv['priority'] = [list(p) for p in priority][:512]
        if regions: adv['regions'] = list(regions)[:24]
        with open(advice, 'w') as f:
            json.dump(adv, f)
        log_path = os.path.join(self.workdir, 'tm-pass%d.log' % self.pass_no)
        if getattr(self, '_copper_layers', None) is None:
            try: self._copper_layers = self._worker('summary', '--board', inp).get('copper_layers') or []
            except Exception: self._copper_layers = []
        banned = self._banned_for(inp)  # v1.10.1 (#49): resolved once against this board's stack; unmatched names warn loudly instead of being silently dropped (TraceMaker still receives canonical names only, which it requires)
        einp, view = self._engine_view(inp, outp)
        if view: view.to_engine(advice)
        cmdline = [self.cfg['tracemaker_path'], 'route', einp, '-o', outp,
                   '--json', os.path.join(self.workdir, 'route%d.json' % self.pass_no),
                   '--stuck-report', os.path.join(self.workdir, 'stuck%d.json' % self.pass_no),
                   '--advice', advice, '--soft-zones', '--keep-vias-off-pads',
                   '--diff-pairs', '--si-rules', '--critical-auto', '--cut-report']
        cmdline += self._length_flags(view)
        if banned:
            cmdline += ['--no-tracks-on', ','.join(banned)]
        _cost = self._layer_cost_spec(inp)  # v1.11 (#73)
        if _cost: cmdline += ['--layer-cost', _cost]
        # #61: with a deadline in force, the engine's own --time
        # becomes the time left, so an in-flight pass stops at the
        # deadline with a partial board (a normal rc-3 partial)
        # instead of overrunning it; the subprocess cap is the
        # backstop. Under deterministic, route_flags drops --time
        # (the work budget alone bounds the leg) and only the cap
        # applies -- the run is labelled non-deterministic if it
        # binds. No deadline: the historical line, byte-identical.
        _rem = self._deadline_remaining()
        _kw = {'time_s': max(1, min(3600, int(_rem)))} if _rem is not None else {}
        _ign = []
        cmdline += engine_run.route_flags(self.cfg, work or self.cfg.get('work', 40000000), ignored_out=_ign, **_kw)  # v1.12.2 (#170/#171)
        self._note_engine_flags_ignored(_ign)
        _timeout = engine_run.scaled_timeout(3900, work or self.cfg.get('work', 40000000))  # v1.12.2 (#176): scales with the work budget
        if _rem is not None:
            _timeout = min(_timeout, max(_rem, 0.0) + 300)
        _oom_base = oom_probe.oom_kill_count()  # (#311): baseline for engine_error SIGKILL wording below
        _t0 = time.time()
        try:
            with open(log_path, 'w') as lf:
                p = _run(cmdline, stdout=lf, stderr=subprocess.STDOUT, timeout=_timeout, **child_registry.spawn_kwargs())
            self._engine_restore(view, outp, [os.path.join(self.workdir, '%s%d.json' % (x, self.pass_no)) for x in ('route', 'stuck')], [log_path])
        except subprocess.TimeoutExpired:
            # #317: our own wall clock, not the engine, ended
            # this pass -- label before the expiry propagates
            # (the orchestrator absorbs a failed pass into a
            # best-so-far run; that run is host-timing-dependent).
            self._mark_nondeterministic('engine_pass_timeout')
            self._note_memory(engine_run.memory_state(self.cfg, None, _t0))
            raise
        if not os.path.exists(outp):
            self._note_memory(engine_run.memory_state(self.cfg, None, _t0))  # an engine that failed was running too
            _err = engine_run.engine_error(p.returncode, None, oom_baseline=_oom_base)
            if _err:
                if p.returncode == -9 and oom_probe.oom_confirmed(_oom_base):
                    # #317 (issue #317, comment 7431283258): a
                    # CONFIRMED OOM kill of the engine leg labels
                    # the run before the error propagates -- a
                    # runner that absorbs it into a degraded
                    # 'done' must not deliver that done unlabelled.
                    self._mark_nondeterministic('engine_oom')
                _tail = ''
                try: _tail = open(log_path, encoding='utf-8', errors='replace').read().strip().splitlines()[-1][:200]
                except Exception: pass
                raise PipelineError('%s: %s (see %s)' % (_err, _tail, log_path))
            raise PipelineError('TraceMaker produced no board (see %s)' % log_path)
        try:
            self._worker('refill', '--board', outp, '--out', outp)  # zone fills must track the new layout before this board is saved/used
        except Exception as e:
            self.log('WARNING: post-route refill failed (%s) — continuing; the gate refills before measuring' % e)
        self._sidecars(outp)
        text = open(log_path, encoding='utf-8', errors='replace').read()
        # v1.9 (Phase 1.4): read the engine's JSON diagnostics -- the
        # route report (counts, completion, per-variant results) and
        # the stuck report (structured unrouted connections with
        # reasons, crowding and a corridor region each). The log
        # regexes remain as a fallback for a missing/corrupt report.
        unrouted = []
        routed = (None, None)
        stuck = {'unrouted': [], 'by_reason': []}
        rj = {}
        try:
            rj = json.load(open(os.path.join(self.workdir, 'route%d.json' % self.pass_no), encoding='utf-8', errors='replace'))
            routed = (rj.get('routed'), rj.get('connections'))
            stuck['route'] = {k: rj.get(k) for k in ('completion_pct', 'seconds', 'open', 'unconnected_after_refill')}
            stuck['failures'] = rj.get('failures') or []
            cuts = {k: rj[k] for k in rj if 'cut' in k}
            if cuts: stuck['cuts'] = cuts
        except Exception:
            pass
        try:
            sj = json.load(open(os.path.join(self.workdir, 'stuck%d.json' % self.pass_no), encoding='utf-8', errors='replace'))
            for u in sj.get('unrouted') or []:
                fr, to = u.get('from') or {}, u.get('to') or {}
                stuck['unrouted'].append({'net': u.get('net'),
                    'from': '%s.%s' % (fr.get('part'), fr.get('pad')),
                    'to': '%s.%s' % (to.get('part'), to.get('pad')),
                    'reason': u.get('reason'), 'length_mm': u.get('length_mm'),
                    'fails': u.get('fails'), 'region_mm': u.get('region_mm')})
            stuck['by_reason'] = sj.get('unrouted_by_reason') or []
        except Exception:
            pass
        # (#193): a failed pass (rc / route-JSON exit_code 1-2)
        # must not move ANY run state -- the old order assigned
        # last_stuck / last_stuck_board / current / last_route
        # first and raised afterwards, so the failed board became
        # current, overwrote a prior valid last_route, and could
        # be delivered by the orchestrator's best-is-None path.
        _mem = self._note_memory(engine_run.memory_state(self.cfg, rj.get('kb_used'), _t0))
        _err = engine_run.engine_error(p.returncode, rj, oom_baseline=_oom_base)
        if _err:
            if (p.returncode == -9 or rj.get('exit_code') == -9) and oom_probe.oom_confirmed(_oom_base):
                self._mark_nondeterministic('engine_oom')  # #317: confirmed OOM kill of the engine leg (comment 7431283258)
            _tail = ''
            try: _tail = text.strip().splitlines()[-1][:200]
            except Exception: pass
            raise PipelineError('%s: %s (see %s)' % (_err, _tail, log_path))
        if rj.get('time_limited') or rj.get('stopped_by') == 'time':
            # #317: the engine's own report says a clock bound,
            # not the work budget, ended this pass -- the outcome
            # is host-timing-dependent even though the pass
            # completed and its board stands.
            self._mark_nondeterministic('engine_time_limited')
        self.last_stuck = stuck
        self.last_stuck_board = outp  # v1.10.1 (#48): the stuck report describes the route OUTPUT; v1.9.6 tagged the pre-route board, so valid corridors were discarded and a restored earlier board could receive a newer pass's corridor
        if stuck['unrouted']:
            unrouted = [{'net': u['net'], 'from': u['from'], 'to': u['to'], 'note': u.get('reason') or ''} for u in stuck['unrouted']]
        else:
            for m in re.finditer(r'unrouted:\s+(\S+):\s+(\S+)\s+->\s+(\S+)\s+\(([^)]*)\)', text):
                unrouted.append({'net': m.group(1), 'from': m.group(2), 'to': m.group(3), 'note': m.group(4)})
        if routed[0] is None:
            m = re.search(r'routed (\d+)/(\d+) connections', text)
            routed = (int(m.group(1)), int(m.group(2))) if m else (None, None)
        self.current = outp
        self.last_route = {'pass': self.pass_no, 'routed': routed, 'unrouted': unrouted, 'board': outp,
                           'stuck_unrouted': len(stuck['unrouted']), 'by_reason': stuck['by_reason'],
                           'route_stats': stuck.get('route'), 'cuts': stuck.get('cuts')} 
        # v1.12.2 (#170): the structured contract -- the exit code,
        # stopped_by and why_open come from the route JSON / process
        # return code, not from log inference. rc 1/2 aborts the
        # pass with the engine's message (checked above, #193);
        # rc 3 is a normal partial.
        self.last_route['exit_code'] = rj.get('exit_code', p.returncode)
        self.last_route['stopped_by'] = rj.get('stopped_by')
        self.last_route['route_open_only'] = bool(rj.get('route_open_only'))
        self.last_route['open_at_start'] = rj.get('open_at_start')
        self.last_route['engine_memory'] = _mem
        self.last_route['exit_reason'] = rj.get('exit_reason')  # Phase 1 item 3 Step 2: the engine's own reason the pass ended ('complete', 'open_connections', 'unconnected_after_refill', ...). The phase-4-end engine emits it; the phase-2-end engine does not -- None records absent, never an invented value
        if rj.get('stopped_by'):
            self.log('Pass %d: engine stopped: %s' % (self.pass_no, engine_run.stopped_by_text(rj.get('stopped_by'))))
        for _line in engine_run.why_open_lines(rj):
            self.log(_line)
        self._record('route', self.last_route)
        self.log('Pass %d: routed %s/%s connections; %d unrouted' % (self.pass_no, routed[0], routed[1], len(unrouted)))
        return self.last_route

    def tool_portfolio(self, engines):
        self._check_deadline('portfolio stage')  # #61: no new work after the deadline
        # v1.9.5 (Phase 1.2): alternative engines run from the same
        # stripped base; every candidate is gated and the winner by
        # the acceptance key becomes the current board. A candidate
        # that violates the layer law keys worse (banned tracks are
        # faults), so selection cannot prefer a law-breaking board
        # over a clean one at the same connectivity.
        # Phase 2E (#66): the candidates are RACED, in heats, and
        # selection keeps the first COMPLETE candidate in the list's
        # fixed priority order -- never the first to finish
        # (WeaveEngine's first_accepted discipline, adapted; the
        # selection itself is _race_winner). Complete = no
        # unconnected items and no faults. When no candidate
        # completes, the winner is the best _accept_key over the
        # candidates that finished -- the pre-#66 selection over
        # the same set -- so the only boards whose winner changes
        # are boards a candidate completed. The outcome never
        # depends on worker count or finish order: with one worker
        # the legs run in-process, in order, stopping after the
        # first complete one. No wall-clock deadline decides
        # anything (deadlines are #61's, and are labelled
        # non-deterministic there); every leg stays bounded by its
        # work budget alone, so deterministic runs stay
        # deterministic.
        # #61: a run deadline in force stops NEW legs from
        # starting (the entry check above, the per-leg check in
        # _run_leg, the per-heat checks in _race_portfolio /
        # _race_heat) and labels the run -- it still never
        # decides a winner among finished legs.
        engines = list(engines)
        # v1.11.3 (#109): freerouting/krt cannot honour layer_cost --
        # they take no layer-law arguments, and priced layers leave
        # the effective ban set, so the gate levies no penalty on
        # their priced-layer tracks: they would compete at 1x against
        # TraceMaker's priced cost with the mis-score invisible.
        # Exclude them while a valid cost spec is in force, loudly.
        excluded = []
        excluded_roo = []
        excluded_det = []
        _cost = self._layer_cost_spec(self.base)
        if _cost:
            for eng in ('freerouting', 'krt'):
                if eng in engines:
                    engines.remove(eng)
                    excluded.append(eng)
                    self.log('portfolio: %s excluded -- cannot honour layer_cost %s; priced-layer tracks would carry no gate penalty (#109)' % (eng, _cost))
        # v1.12.2 (#174): under route_open_only the same two engines
        # are excluded for the stronger reason -- they re-route the
        # base from scratch and know nothing of the mode, so a win
        # would replace the user's existing copper wholesale.
        if self.cfg.get('route_open_only'):
            for eng in ('freerouting', 'krt'):
                if eng in engines:
                    engines.remove(eng)
                    excluded_roo.append(eng)
                    self.log('portfolio: %s excluded -- route_open_only keeps existing copper; %s re-routes from scratch (#174)' % (eng, eng))
        # v1.12.2 (#176): deterministic mode excludes the same two
        # engines for its own reason -- freerouting's optimisation
        # passes are time-bounded (run-variant even at -mt 1, #46)
        # and krt has no determinism contract, so neither may win
        # a Reproducible run.
        if self.cfg.get('deterministic'):
            for eng in ('freerouting', 'krt'):
                if eng in engines:
                    engines.remove(eng)
                    excluded_det.append(eng)
                    self.log('portfolio: %s excluded -- deterministic mode requires the reproducible engine only (#176)' % eng)
        # Fixed priority order = list order. Unknown names keep
        # their historical behaviour: logged, never run, and still
        # listed in the record's 'engines'.
        candidates = []
        for eng in engines:
            if eng in _PORTFOLIO_ENGINES:
                candidates.append(eng)
            else:
                self.log('portfolio: unknown engine %r skipped' % eng)
        try:
            workers = int(self.cfg.get('portfolio_workers', 4) or 1)
        except (TypeError, ValueError):
            workers = 1
        if workers < 1:
            workers = 1
        raced = workers > 1 and len(candidates) > 1
        outcomes = []
        if raced:
            outcomes = self._race_portfolio(candidates, workers)
        else:
            _tail_detail = None
            for eng in candidates:
                oc = self._run_leg(eng)
                outcomes.append(oc)
                self._log_leg_outcome(oc)
                if oc['status'] == 'finished' and _portfolio_complete(oc['gate']):
                    break
                if oc['status'] == 'not-run' and oc.get('detail') == 'deadline':
                    _tail_detail = 'deadline'
                    break  # #61: later legs would refuse identically; the tail loop records them not-run
            for eng in candidates[len(outcomes):]:
                oc = {'engine': eng, 'status': 'not-run'}
                if _tail_detail:
                    # #242: a deadline tail is not an
                    # early-completion tail -- the legs inherit
                    # the break's cause, so the log and the
                    # ledger stop claiming an earlier candidate
                    # completed.
                    oc['detail'] = _tail_detail
                outcomes.append(oc)
                self._log_leg_outcome(oc)
        wi = _race_winner(outcomes)
        winner = outcomes[wi] if wi is not None else None
        adopted = None
        if winner is not None:
            adopted = winner['board']
            if raced:
                # The winning leg ran in its own workdir; adopt its
                # board into this one, under the name the sequential
                # path would have produced for it.
                dst = self._out('pf-' + re.sub(r'[^A-Za-z0-9]+', '-', winner['engine']))
                shutil.copy(adopted, dst)
                adopted = dst
                self._sidecars(adopted)
        if raced:
            # The legs gated in their own processes; record their
            # verdicts in this ledger, in candidate order -- the
            # same shape the sequential path's in-process gates
            # produce. The winner's record names the adopted board.
            for oc in outcomes:
                if oc['status'] == 'finished':
                    rec = oc['gate']
                    if oc is winner:
                        rec = copy.deepcopy(rec)
                        rec['board'] = adopted
                    self._record('gate', rec)
        results = []
        for oc in outcomes:
            e = {'engine': oc['engine'], 'termination': oc['status']}
            if oc['status'] == 'finished':
                g = oc['gate']
                e.update({'key': list(oc['key']),
                          'board': adopted if oc is winner else oc['board'],
                          'unconnected': g.get('unconnected_total'),
                          'copper': g.get('copper_violations'),
                          'banned': g.get('banned_layer_tracks'),
                          'seconds': oc.get('seconds')})
                # #52: the leg's own run facts ride the record --
                # for a tm_relax leg, the round budget it ran
                # under, its seconds, and whether a bound ended
                # it (time_limited): at the floored budget a leg
                # reaches its natural stop well inside the time
                # backstop, so a true here proves a bound -- not
                # the tournament -- decided the endpoint.
                _rt = oc.get('route') or {}
                e['engine_memory'] = self._note_memory(_rt.get('engine_memory'))
                for _k in ('stopped_by', 'time_limited', 'rounds'):
                    if _rt.get(_k) is not None:
                        e[_k] = _rt[_k]
                e['exit_reason'] = _rt.get('exit_reason')  # Phase 1 item 3 Step 2: every finished leg records the engine's exit_reason in the ledger (None = that engine emitted none) -- unlike the keys above it is recorded even when absent, so a missing reason is distinguishable from a leg that never ran
            elif oc['status'] == 'failed':
                e['error'] = oc.get('error')
            elif oc['status'] == 'no_board':
                e['seconds'] = oc.get('seconds')
            # #242: the outcome's detail (above all 'deadline')
            # and its interrupted flag ride the ledger record
            # -- before this, a raced outcome's detail was
            # dropped here even though the outcome carried it.
            if oc.get('detail'):
                e['detail'] = oc['detail']
            if oc.get('interrupted'):
                e['interrupted'] = True
            results.append(e)
        _rec = {'engines': list(engines), 'results': results,
                'winner': adopted}
        if excluded: _rec['excluded_layer_cost'] = excluded
        if excluded_roo: _rec['excluded_route_open_only'] = excluded_roo
        if excluded_det: _rec['excluded_deterministic'] = excluded_det
        _rec['racing'] = {'workers': workers,
                          'mode': 'parallel' if raced else 'sequential',
                          'selection': ('first-complete' if winner is not None and _portfolio_complete(winner['gate'])
                                        else 'best-key' if winner is not None else 'none'),
                          'winner_engine': winner['engine'] if winner is not None else None}
        self._record('portfolio', _rec)
        if winner is not None:
            self.current = adopted
            wg = winner['gate']
            self._checkpoint(adopted, wg)  # #61: the adopted winner is a finished variant -- checkpoint it (its gate ran inside its leg, never as this pipeline's current board, so tool_gate's hook could not see it)
            if raced:
                wg = copy.deepcopy(wg)
                wg['board'] = adopted
                self.last_gate = wg
            # v1.12.2 (#177): a TraceMaker win seeds the job route
            # record from the winning variant's route JSON -- with
            # the main passes skipped on a clean win, nothing else
            # would ever populate it.
            _wr = winner.get('route')
            if _wr:
                self.last_route = dict(_wr, source='portfolio:' + winner['engine'])
                self._record('route', self.last_route)
            return wg
        return None

    def tool_groups_cost(self, engines, gate):
        # Phase 4 item 4: a connection comes before a length.  The engine
        # keeps the tracks of a matched group where they are, so on a
        # full board the steps after it have less room: two of fourteen
        # boards ended with two open connections that they closed without
        # the groups, and on both the first stage was already behind.
        # So where that stage leaves something open, it runs once more
        # without the groups, and the run goes on with whichever left
        # fewer open; a tie keeps the groups.
        if not _unc_key(gate) or not self._length_flags(None):   # asked here: a raced leg builds its flags in its own process
            return gate
        was = (self.current, self.last_gate, self.last_route)
        self.cfg['engine_length_groups'] = False
        try: other = self.tool_portfolio(engines)
        except Exception as e:
            other = None; self.log('The first stage without length groups failed (%s)' % e)
        drop = other is not None and _unc_key(other) < _unc_key(gate)
        if not drop:
            self.cfg['engine_length_groups'] = True
            self.current, self.last_gate, self.last_route = was
        self._record('length_groups_cost', {'open_with': gate.get('unconnected_total'), 'open_without': (other or {}).get('unconnected_total'), 'kept': not drop})
        self.log('Length groups while routing: %s open with them, %s without -- %s' % (gate.get('unconnected_total'), (other or {}).get('unconnected_total', 'no result'),
                 'going on without; lengths are matched after routing where there is room' if drop else 'kept'))
        return other if drop else gate

    def _design_invariance_error(self, board):
        # #45: compare a portfolio candidate's design fingerprint
        # (footprint ref/pos/orientation/side, pad-net assignments,
        # zone census, board outline) against the stripped base's.
        # Returns None when the design is unchanged, else a short
        # diff description. The base fingerprint is computed once
        # per Pipeline; race children each compute their own from
        # their byte-identical base copy.
        base = getattr(self, '_base_design', None)
        if base is None:
            base = self._worker('design_fingerprint', '--board', self.base)
            self._base_design = base
        cand = self._worker('design_fingerprint', '--board', board)
        diffs = []
        for sec in ('footprints', 'pads', 'zones', 'edges'):
            b, c = base.get(sec) or [], cand.get(sec) or []
            differ = (not _footprints_match(b, c)) if sec == 'footprints' else (b != c)
            if differ:
                diffs.append(_design_diff(sec, b, c))
        return '; '.join(diffs) if diffs else None

    def _lost_user_items(self, gate):
        # (#321): the gate counts locked items and free vias against
        # the input but only warned. Freerouting rewrites the tracks,
        # so its candidate can drop them and still win on connections.
        # Compared with the base, which every candidate starts from.
        inv = (gate or {}).get('invariance') or {}
        if inv.get('ok', True): return None
        ref = getattr(self, '_base_items', None)
        if ref is None:
            ref = self._base_items = self._worker('summary', '--board', self.base, '--fast')
        lost = ['%d %s' % (ref[k] - (inv.get(k) or 0), label) for k, label in (('locked_items', 'locked items'), ('free_vias', 'free vias'))
                if ref.get(k) is not None and (inv.get(k) or 0) < ref[k]]
        return 'lost ' + ' and '.join(lost) if lost else None

    def _run_leg(self, eng):
        # #66: one portfolio candidate, run from the base and gated.
        # Returns an outcome dict and never raises -- a failed leg
        # is data, exactly as it was when this body ran inline in
        # tool_portfolio's loop -- and never touches self.current
        # or self.last_route: selection and adoption live in
        # tool_portfolio. Runs identically in this process
        # (sequential mode) and in a race child (race_leg.py), which
        # is what makes the two modes' outcomes comparable.
        if self.deadline_passed():
            # #61: a leg that would start after the run's deadline
            # is not-run data, exactly like a leg behind a complete
            # one -- never an exception, never a started engine.
            return {'engine': eng, 'status': 'not-run', 'board': None,
                    'detail': 'deadline'}
        outp = self._out('pf-' + re.sub(r'[^A-Za-z0-9]+', '-', eng))
        try:
            if eng == 'freerouting':
                # #46: the external engines receive the same layer
                # law the TraceMaker legs run under (freerouting:
                # banned layers exported as DSN power layers; krt:
                # rule-area keepouts) -- until now they were told
                # nothing and their banned-layer tracks counted as
                # faults at the gate, so they lost by construction.
                r = self._worker('freeroute', '--board', self.base, '--out', outp,
                                 '--no-tracks-on', ','.join(self._banned_for(self.base)), timeout=3900)
            elif eng == 'krt':
                r = self._worker('krt_route', '--board', self.base, '--out', outp,
                                 '--no-tracks-on', ','.join(self._banned_for(self.base)), timeout=3900)
            else:
                r = self._route_variant(eng, outp)
        except Exception as e:
            return {'engine': eng, 'status': 'failed', 'board': None,
                    'error': str(e)}
        self._note_timeouts(r, eng)
        if not os.path.exists(outp):
            return {'engine': eng, 'status': 'no_board', 'board': None,
                    'seconds': (r or {}).get('seconds'),
                    'detail': (r or {}).get('status')}
        if (r or {}).get('status', 'routed') != 'routed':
            # (#321): the engine failed but left a file behind; it may
            # be half written.
            return {'engine': eng, 'status': 'failed', 'board': None,
                    'error': '%s: %s' % (r['status'], r.get('detail')),
                    'seconds': r.get('seconds')}
        # #45: design-invariance gate -- a candidate that moved a
        # part, changed the zone set or the board outline, or
        # rewired a pad is not a routing of this design, whatever
        # its gate numbers say, and never reaches selection. Every
        # candidate is checked: the external engines are the known
        # movers (KRT's decap step relocates capacitors, its chain
        # pours its own planes), but the contract is one contract.
        # Fail-closed: a check that cannot run fails the leg.
        try:
            _inv = self._design_invariance_error(outp)
        except Exception as e:
            _inv = 'invariance check failed: %s' % e
        if _inv:
            return {'engine': eng, 'status': 'failed', 'board': None,
                    'error': 'design-invariance: %s' % _inv,
                    'seconds': (r or {}).get('seconds')}
        try:
            g = self.tool_gate(outp)
        except Exception as e:
            # A leg whose board cannot be gated has produced no
            # usable candidate: a failed leg, in both modes (the
            # pre-#66 loop let a gate exception abort the whole
            # stage; with legs isolated per process that asymmetry
            # would make the outcome depend on the worker count).
            return {'engine': eng, 'status': 'failed', 'board': None,
                    'error': 'gate failed: %s' % e}
        try:
            _lost = self._lost_user_items(g)
        except Exception as e:
            _lost = 'item count failed: %s' % e
        if _lost:
            return {'engine': eng, 'status': 'failed', 'board': None,
                    'error': 'design-invariance: %s' % _lost,
                    'seconds': (r or {}).get('seconds')}
        oc = {'engine': eng, 'status': 'finished', 'board': outp,
              'gate': g, 'key': list(_accept_key(g)),
              'seconds': (r or {}).get('seconds')}
        if (r or {}).get('route'):
            oc['route'] = r['route']
        return oc

    def _log_leg_outcome(self, oc):
        # The per-leg log lines, emitted at resolution time: in
        # sequential mode that is immediately after the leg (the
        # pre-#66 points); in raced mode it is in candidate order
        # as each heat resolves, so the run log is deterministic
        # even though the legs were not.
        eng = oc['engine']
        if oc['status'] == 'finished':
            g = oc['gate']
            self.log('portfolio: %s key %s (unc %s, copper %s, banned %s)' %
                     (eng, tuple(oc['key']), g.get('unconnected_total'),
                      g.get('copper_violations'), g.get('banned_layer_tracks')))
        elif oc['status'] == 'failed':
            self.log('portfolio: %s failed (%s)' % (eng, oc.get('error')))
        elif oc['status'] == 'no_board':
            self.log('portfolio: %s produced no board (%s)' % (eng, oc.get('detail')))
        elif oc['status'] == 'out-raced':
            self.log('portfolio: %s out-raced -- terminated once the outcome was decided' % eng)
        elif oc['status'] == 'not-run':
            if oc.get('interrupted'):
                self.log('portfolio: %s interrupted -- the run deadline passed mid-leg (#61)' % eng)
            elif oc.get('detail') == 'deadline':
                self.log('portfolio: %s not run -- the run deadline passed (#61)' % eng)
            else:
                self.log('portfolio: %s not run -- an earlier candidate completed' % eng)

    def _race_portfolio(self, candidates, workers):
        # #66: heats of up to `workers` leg processes, in fixed
        # priority order. A heat resolves in candidate order (see
        # _race_heat): once its resolved prefix ends in a complete
        # leg, later heats never start. Returns one outcome per
        # candidate, in candidate order.
        outcomes = [None] * len(candidates)
        heats = 0
        for start in range(0, len(candidates), workers):
            if self.deadline_passed():
                break  # #61: no new heat starts after the deadline; the tail loop records the rest not-run
            heat = candidates[start:start + workers]
            heats += 1
            self.log('portfolio: racing heat %d -- %s (%d workers)' % (heats, ', '.join(heat), workers))
            heat_outcomes = self._race_heat(heat, start)
            for j, oc in enumerate(heat_outcomes):
                outcomes[start + j] = oc
                self._log_leg_outcome(oc)
            if any(oc['status'] == 'finished' and _portfolio_complete(oc['gate']) for oc in heat_outcomes):
                break
        for i, oc in enumerate(outcomes):
            if oc is None:
                outcomes[i] = {'engine': candidates[i], 'status': 'not-run'}
                if self.deadline_passed():
                    outcomes[i]['detail'] = 'deadline'  # #61
                self._log_leg_outcome(outcomes[i])
        return outcomes

    def _race_heat(self, heat, start_index):
        # One heat: every leg starts together; results are taken
        # in candidate order, never finish order (first_accepted).
        # The heat is decided the moment the resolved prefix ends
        # in a complete leg -- legs still running are terminated
        # and recorded out-raced; a leg that wrote its result
        # before the kill lands keeps it.
        handles = [self._spawn_leg(start_index + j, eng) for j, eng in enumerate(heat)]
        outcomes = [None] * len(heat)
        deadline = time.time() + self._leg_watchdog_s()
        _wd_marked = False  # #317: the watchdog labels the run once per heat
        try:
            pending = set(range(len(heat)))
            while pending:
                progressed = False
                for j in sorted(pending):
                    oc = self._poll_leg(handles[j])
                    if oc is not None:
                        outcomes[j] = oc
                        pending.discard(j)
                        progressed = True
                decided = False
                for j in range(len(heat)):
                    if outcomes[j] is None:
                        break
                    if outcomes[j]['status'] == 'finished' and _portfolio_complete(outcomes[j]['gate']):
                        decided = True
                _dl = self.deadline_passed()  # #61
                if decided or _dl or time.time() > deadline:
                    for j in sorted(pending):
                        oc = self._poll_leg(handles[j])
                        if oc is not None:
                            outcomes[j] = oc
                        else:
                            self._kill_leg(handles[j])
                            if decided:
                                outcomes[j] = {'engine': heat[j], 'status': 'out-raced'}
                            elif _dl:
                                # #242: this leg was IN FLIGHT
                                # when the deadline killed it --
                                # 'interrupted' keeps that
                                # distinct from a leg that never
                                # started (the tail above), which
                                # reads identically otherwise.
                                outcomes[j] = {'engine': heat[j], 'status': 'not-run',
                                               'detail': 'deadline',
                                               'interrupted': True}
                            else:
                                if not _wd_marked:
                                    # #317: the race watchdog, not
                                    # a leg result, decided this
                                    # leg's outcome -- label the run.
                                    self._mark_nondeterministic('race_watchdog')
                                    _wd_marked = True
                                outcomes[j] = {'engine': heat[j], 'status': 'failed',
                                               'error': 'leg watchdog: no result within %d s' % self._leg_watchdog_s()}
                    pending.clear()
                    break
                if not progressed:
                    child_registry.check(); time.sleep(0.2)
        finally:
            for h in handles:
                if h['proc'].poll() is None:
                    self._kill_leg(h)
        return outcomes

    def _leg_watchdog_s(self):
        # Backstop only: every leg's own subprocess calls already
        # carry timeouts (worker legs 3900 s; engine legs scaled by
        # the work budget). A leg alive past the largest of those
        # plus margin is wedged, not slow; the watchdog reaps it
        # and the leg records as failed. It never decides a winner.
        return max(3900, engine_run.scaled_timeout(2400, self.cfg.get('work', 40000000))) + 1800

    def _spawn_leg(self, idx, eng):
        # Start one leg in its own process (race_leg.py), in its
        # own session so the whole tree can be terminated as a
        # group. The job JSON carries everything the child needs to
        # rebuild the leg's Pipeline state, including this run's
        # base-gate references (the #175 discipline: deltas key
        # against the base board's own first-gate counts).
        slug = re.sub(r'[^A-Za-z0-9]+', '-', eng)
        eng_state = getattr(self, '_eng', None)
        if not isinstance(eng_state, dict): eng_state = None
        legdir = os.path.join(self.workdir, 'race-%d-%s' % (idx, slug))
        os.makedirs(legdir, exist_ok=True)
        job = {'engine': eng, 'workdir': legdir,
               'parent_workdir': self.workdir, 'base': self.base,
               'cfg': self.cfg,
               'base_starved': getattr(self, '_base_starved', None),
               'base_banned': getattr(self, '_base_banned', None),
               'base_sha': getattr(self, '_base_sha', None),
               'copper_layers': getattr(self, '_copper_layers', None),
               'locks_protected': bool(getattr(self, '_locks_protected', False)),
               # what _engine_view and _length_flags go by; without it a
               # raced leg routed as if nothing were marked
               'eng': {k: eng_state.get(k) for k in ('first_nets', 'diff', 'pairs', 'length_groups')} if eng_state else None,
               'domains_path': getattr(self, '_domains_path', None),
               'intent': getattr(self, '_intent', None) is not None}
        job_path = os.path.join(legdir, 'job.json')
        with open(job_path, 'w') as f:
            json.dump(job, f, default=str)
        out_path = os.path.join(legdir, 'child.out')
        with open(out_path, 'ab') as out:
            proc = subprocess.Popen([kicad_tools.python_exe(), RACE_LEG, job_path],
                                    env=kicad_tools.child_env(),
                                    stdout=out, stderr=subprocess.STDOUT,
                                    start_new_session=True,
                                    **child_registry.spawn_kwargs())
        # (#314): the leg roots its own session, out of reach of
        # the runner's process-group SIGTERM -- register its group
        # so the runner's cancel handler takes the whole leg tree
        # down with the job.
        child_registry.register_group(proc.pid, 'race-leg:%s' % eng)
        return {'engine': eng, 'dir': legdir, 'proc': proc, 'stdout_path': out_path}

    def _poll_leg(self, h):
        # A leg's outcome once it is knowable: its result file
        # (written atomically by the child), or a failure if the
        # child exited without one. None while it is still running.
        rp = os.path.join(h['dir'], 'leg-result.json')
        if os.path.exists(rp):
            try:
                with open(rp, encoding='utf-8', errors='replace') as f:
                    oc = json.load(f)
                oc['engine'] = h['engine']
                if oc.get('nondeterministic'):
                    # #317: the leg child labelled its own run (a
                    # timeout or a confirmed OOM kill inside the
                    # leg); the label belongs to this run too,
                    # with the child's sources.
                    for _src in (oc.get('nondet_sources') or []):
                        self._mark_nondeterministic(_src)
                if oc.get('engine_flags_ignored'):
                    # Step 2 hold round: the leg child's engine
                    # lacked a ticked opt-in flag; the omission
                    # belongs to this run's record too.
                    self._note_engine_flags_ignored(oc.get('engine_flags_ignored'))
                return oc
            except Exception:
                pass  # mid-replace; read again on the next poll
        if h['proc'].poll() is not None:
            return {'engine': h['engine'], 'status': 'failed',
                    'error': 'leg runner exited %s without a result (see %s)' % (h['proc'].returncode, h['stdout_path'])}
        return None

    def _kill_leg(self, h):
        # Terminate a leg whose result is no longer needed (or
        # that outlived the watchdog). The child runs in its own
        # session: a group TERM reaches the child and the
        # engine/worker processes it spawned; a group KILL follows
        # after a grace period for anything still alive. (The
        # timeout kill in worker._kill_group is the twin pattern;
        # it cannot be imported here -- worker.py is a subprocess
        # script that imports pcbnew.)
        p = h['proc']
        if p.poll() is not None:
            return
        if os.name == 'nt':
            try:
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True, timeout=30)
            except Exception:
                try: p.kill()
                except Exception: pass
            return
        import signal as _signal
        try:
            os.killpg(os.getpgid(p.pid), _signal.SIGTERM)
        except Exception:
            try: p.terminate()
            except Exception: pass
        try:
            p.wait(timeout=5)
            return
        except Exception:
            pass
        try:
            os.killpg(os.getpgid(p.pid), _signal.SIGKILL)
        except Exception:
            pass
        try: p.wait(timeout=10)
        except Exception: pass

    def _route_variant(self, eng, outp):
        # TraceMaker with a portfolio flag set and no advice -- the
        # variant IS the experiment. Mirrors tool_route's law handling
        # (ban names filtered to this board's copper layers).
        flag = {'tm_relax': '--relax', 'tm_global': '--global', 'tm_escape': '--escape-plan'}[eng]
        if getattr(self, '_copper_layers', None) is None:
            try: self._copper_layers = self._worker('summary', '--board', self.base).get('copper_layers') or []
            except Exception: self._copper_layers = []
        banned = self._banned_for(self.base)  # v1.10.1 (#49)
        einp, view = self._engine_view(self.base, outp)
        cmdline = [self.cfg['tracemaker_path'], 'route', einp, '-o', outp, flag,
                   '--json', outp + '.route.json',  # v1.12.2 (#177): the variant's structured record, seeded into last_route if it wins
                   *engine_run.VARIANT_FLAGS]
        cmdline += self._length_flags(view)
        if banned: cmdline += ['--no-tracks-on', ','.join(banned)]
        _cost = self._layer_cost_spec(self.base)  # v1.11 (#73)
        if _cost: cmdline += ['--layer-cost', _cost]
        _rem = self._deadline_remaining()  # #61: same treatment as tool_route -- the leg's --time becomes the time left
        _ts = max(1, min(1800, int(_rem))) if _rem is not None else 1800
        _ign = []
        cmdline += engine_run.route_flags(self.cfg, self.cfg.get('work', 40000000), _ts, relax=(eng == 'tm_relax'), ignored_out=_ign)  # v1.12.2 (#170/#171); relax: #184 (deterministic round budget)
        self._note_engine_flags_ignored(_ign)
        _vtimeout = engine_run.scaled_timeout(2400, self.cfg.get('work', 40000000))  # v1.12.2 (#176)
        if _rem is not None:
            _vtimeout = min(_vtimeout, max(_rem, 0.0) + 300)
        log_path = outp + '.tm.log'
        _oom_base = oom_probe.oom_kill_count()  # (#311): baseline for engine_error SIGKILL wording below
        _t0 = time.time()
        try:
            with open(log_path, 'w') as lf:
                _rc = _run(cmdline, stdout=lf, stderr=subprocess.STDOUT, timeout=_vtimeout, **child_registry.spawn_kwargs()).returncode
            self._engine_restore(view, outp, [outp + '.route.json'], [log_path])
        except subprocess.TimeoutExpired:
            # #317: our own wall clock ended this variant leg --
            # label before the expiry propagates (in a race the
            # mark rides the leg outcome back to the parent).
            self._mark_nondeterministic('engine_variant_timeout')
            self._note_memory(engine_run.memory_state(self.cfg, None, _t0))
            raise
        if _rc not in (0, 3):
            self.log('TraceMaker variant %s exited with code %d (log: %s)' % (eng, _rc, log_path))  # v1.9.6 (#40); #188: rc 3 is a normal partial result, not an error
        if not os.path.exists(outp):
            self._note_memory(engine_run.memory_state(self.cfg, None, _t0))
            # #188: surface the engine's own message, as tool_route
            # does -- the bare 'produced no board' discarded the
            # refusal text (it sat unread in the .tm.log; the
            # deterministic tm_relax refusal hid there on every
            # Reproducible run until #184).
            _err = engine_run.engine_error(_rc, None, oom_baseline=_oom_base)
            if _err:
                if _rc == -9 and oom_probe.oom_confirmed(_oom_base):
                    self._mark_nondeterministic('engine_oom')  # #317: confirmed OOM kill of the engine leg (comment 7431283258)
                _tail = ''
                try: _tail = open(log_path, encoding='utf-8', errors='replace').read().strip().splitlines()[-1][:200]
                except Exception: pass
                raise PipelineError('%s: %s (see %s)' % (_err, _tail, log_path))
            raise PipelineError('TraceMaker variant %s produced no board (see %s)' % (eng, log_path))
        try: self._worker('refill', '--board', outp, '--out', outp)
        except Exception: pass
        self._sidecars(outp)
        # v1.12.2 (#177): hand the caller the variant's structured
        # record (same fields tool_route bakes into last_route), so
        # a portfolio win can seed the job's route record.
        _rj = {}
        try: _rj = json.load(open(outp + '.route.json', encoding='utf-8', errors='replace'))
        except Exception: pass
        # (#193): engine_error was consulted only when the output
        # file was MISSING -- a variant that failed (rc / JSON
        # exit_code 1-2) after writing a board returned 'routed'
        # and competed in the portfolio on its gate numbers, and a
        # win seeded last_route with the failed record. A failed
        # variant is a failed leg: raise, and tool_portfolio's
        # per-leg catch logs it with the engine's message.
        _err = engine_run.engine_error(_rc, _rj, oom_baseline=_oom_base)
        if _err:
            if (_rc == -9 or _rj.get('exit_code') == -9) and oom_probe.oom_confirmed(_oom_base):
                self._mark_nondeterministic('engine_oom')  # #317: confirmed OOM kill of the engine leg (comment 7431283258)
            _tail = ''
            try: _tail = open(log_path, encoding='utf-8', errors='replace').read().strip().splitlines()[-1][:200]
            except Exception: pass
            raise PipelineError('%s: %s (see %s)' % (_err, _tail, log_path))
        if _rj.get('time_limited') or _rj.get('stopped_by') == 'time':
            self._mark_nondeterministic('engine_time_limited')  # #317: the engine reports a clock bound ended this leg
        _rec = {'engine': eng, 'board': outp,
                'exit_code': _rj.get('exit_code', _rc),
                'stopped_by': _rj.get('stopped_by'),
                'time_limited': _rj.get('time_limited'),
                'route_open_only': bool(_rj.get('route_open_only')),
                'open_at_start': _rj.get('open_at_start'),
                'engine_memory': self._note_memory(engine_run.memory_state(self.cfg, _rj.get('kb_used'), _t0)),
                'exit_reason': _rj.get('exit_reason')}  # Phase 1 item 3 Step 2: as in tool_route -- None records absent
        if eng == 'tm_relax':
            # #52: record the round budget this leg ran under;
            # seconds + time_limited ride alongside, so the
            # ledger shows which bound ended the leg.
            _rb = engine_run.relax_round_budget(self.cfg.get('work', 40000000))
            if _rb:
                _rec['rounds'] = {'round_work': _rb[0], 'rounds': _rb[1]}
        return {'status': 'routed', 'seconds': _rj.get('seconds'), 'route': _rec}

    def _drc_measure(self, board):
        # v1.9: parse the JSON DRC report -- structured output instead
        # of regexes over the text report, whose layout is a KiCad
        # display detail. Field semantics are identical to the text
        # parse (verified class-by-class on fixture boards): the JSON
        # 'violations' list excludes unconnected items, exactly like
        # the text header total; unconnected entries carry their
        # items' descriptions, whose first word is the item kind and
        # whose [brackets] carry the net, same as the text blocks.
        # Falls back to the text report when JSON is unavailable or
        # malformed; a failed DRC still raises (v1.8.2 #15).
        self._gseq += 1
        seq = self._gseq
        _oom_base = oom_probe.oom_kill_count()  # (#311): baseline for the SIGKILL naming in the text path below
        jp = os.path.join(self.workdir, 'gate-%03d.drc.json' % seq)
        try:
            p = _run([kicad_tools.kicad_cli(self.cfg.get('kicad_cli')), 'pcb', 'drc', '--refill-zones',
                                '--format', 'json', '--output', jp, board], capture_output=True, encoding='utf-8', errors='replace', timeout=900, **child_registry.spawn_kwargs())
            if p.returncode == 0 and os.path.exists(jp):
                doc = json.load(open(jp, encoding='utf-8', errors='replace'))
                viols = doc['violations']; uncs = doc['unconnected_items']
                classes = dict(Counter(v.get('type') or 'unknown' for v in viols))
                if uncs: classes['unconnected_items'] = len(uncs)
                pour, signal = 0, []
                for u in uncs:
                    items = u.get('items') or []
                    kinds = [str(it.get('description', '')).split(' ', 1)[0] for it in items]
                    nets = sorted({m.group(1) for it in items for m in [re.search(r'\[([^\]]+)\]', str(it.get('description', '')))] if m})
                    if items and all(k == 'Zone' for k in kinds):
                        pour += 1
                    else:
                        signal.append({'nets': nets, 'text': ' '.join(str(it.get('description', '')) for it in items)[:200]})
                return len(viols), len(uncs), classes, pour, signal
        except subprocess.TimeoutExpired:
            # #317: the gate's 900 s wall clock bound this
            # measure. The text fallback below still runs, but
            # the verdict is host-timing-dependent either way.
            self._mark_nondeterministic('gate_drc_timeout')
        except Exception:
            pass
        tp = os.path.join(self.workdir, 'gate-%03d.drc.txt' % seq)
        try:
            p = _run([kicad_tools.kicad_cli(self.cfg.get('kicad_cli')), 'pcb', 'drc', '--refill-zones',
                                '--output', tp, board], capture_output=True, encoding='utf-8', errors='replace', timeout=900, **child_registry.spawn_kwargs())
        except subprocess.TimeoutExpired:
            self._mark_nondeterministic('gate_drc_timeout')  # #317
            raise
        if p.returncode != 0 or not os.path.exists(tp):
            if p.returncode == -9:  # -SIGKILL ('signal' is a local list in this method)
                # (#311): the gate's kicad-cli died by SIGKILL;
                # the confirmed out-of-memory wording prints
                # only when the cgroup oom_kill counter rose
                # across the measure (oom_probe).
                raise PipelineError(oom_probe.killed_by_sigkill_text('kicad-cli DRC', _oom_base) + ' on ' + os.path.basename(board))
            raise PipelineError('kicad-cli DRC failed (rc=%s) on %s: %s' % (p.returncode, os.path.basename(board), (p.stderr or '')[-300:]))
        d = open(tp, encoding='utf-8', errors='replace').read()
        total = int(re.search(r'Found (\d+) DRC violations', d).group(1))
        unc = int(re.search(r'Found (\d+) unconnected', d).group(1))
        classes = dict(Counter(re.findall(r'^\[(\w+)\]', d, re.M)))
        pour, signal = 0, []
        for m in re.finditer(r'\[unconnected_items\].*?(?=\n\[|\Z)', d, re.S):
            block = m.group(0)
            items = re.findall(r"@\([^)]*\):\s+(\w+)(?:\s+'[^']*')?\s+\[([^\]]+)\]", block)
            if items and all(k == 'Zone' for k, _n in items):
                pour += 1
            else:
                signal.append({'nets': sorted(set(n for _k, n in items)), 'text': ' '.join(block.split())[:200]})
        return total, unc, classes, pour, signal

    def _layer_info(self, board, summ=None):
        # v1.10.1 (#49): one cached summary per board for layer data.
        # v1.11.2 (#101): a caller already holding this board's fast
        # summary (tool_gate fetches one for its census) seeds the
        # cache with it -- otherwise every gate of a fresh step board
        # paid for a second summary subprocess. The cache stays
        # lazily initialised via getattr: tests build Pipeline via
        # object.__new__ and never run __init__.
        cache = getattr(self, '_layer_info_cache', None)
        if cache is None: cache = self._layer_info_cache = {}
        if board not in cache:
            if summ is None:
                summ = self._worker('summary', '--board', board, '--fast')
            aliases = summ.get('layer_aliases') or {c.lower(): c for c in (summ.get('copper_layers') or [])}
            cache[board] = {'copper_layers': summ.get('copper_layers') or [], 'layer_aliases': aliases}
        return cache[board]

    def _cost_pairs(self):
        # v1.11 (#73): parse the configured layer_cost spec ONCE per
        # Pipeline. A malformed spec warns loudly and prices nothing
        # -- layer_cost is off, exactly as if unset (never raises).
        if getattr(self, '_cost_parse_cache', None) is None:
            pairs, err = parse_layer_cost(self.cfg.get('layer_cost', ''))
            if err:
                self.log('WARNING: layer_cost %r is invalid (%s) -- treated as off' % (self.cfg.get('layer_cost'), err))
                pairs = []
            self._cost_parse_cache = pairs
        return self._cost_parse_cache

    def _effective_policy(self, board, summ=None):
        # v1.11 (#73): the run's layer law for THIS board after the
        # layer_cost conflict rule -- a priced layer is NOT banned,
        # so costed layers leave the effective ban set. Returns
        # (effective_bans, cost_pairs, unknown_bans, unknown_costs),
        # canonical names throughout. The first computation is
        # recorded in the ledger ('layer_policy') so a run proves
        # which policy governed it; the un-banning and any dropped
        # cost names are logged once per Pipeline.
        info = self._layer_info(board, summ)
        aliases = info['layer_aliases']
        cost, unknown_costs = resolve_cost_names(self._cost_pairs(), aliases)
        cost_names = {n for n, _f in cost}
        raw = [x.strip() for x in str(self.cfg.get('no_tracks_on', 'In1.Cu')).split(',') if x.strip()]
        bans, unknown_bans = resolve_ban_names(raw, aliases)
        removed = [b for b in bans if b in cost_names]
        eff = [b for b in bans if b not in cost_names]
        if removed and not getattr(self, '_cost_unban_logged', False):
            self._cost_unban_logged = True
            self.log('layer_cost: %s priced, not banned -- removed from the effective no_tracks_on set (configured bans: %s)' % (', '.join(removed), ','.join(bans) or 'none'))
        if unknown_costs and not getattr(self, '_cost_unknown_logged', False):
            self._cost_unknown_logged = True
            self.log('WARNING: layer_cost names not on this board (dropped): %s (board layers: %s)' % (unknown_costs, info['copper_layers']))
        if not getattr(self, '_policy_recorded', False):
            self._policy_recorded = True
            self._record('layer_policy', {'layer_cost': format_layer_cost(cost),
                                          'no_tracks_on_effective': eff,
                                          'no_tracks_on_configured': raw,
                                          'layer_law_policy': str(self.cfg.get('layer_law_policy', 'auto'))})
        return eff, cost, unknown_bans, unknown_costs

    def _layer_cost_spec(self, board):
        # Canonical '--layer-cost' argument for this board ('' = off).
        return format_layer_cost(self._effective_policy(board)[1])

    def _leg_layer_args(self):
        # v1.11 (#73): extra worker-leg arguments carrying the run's
        # layer_cost (board-resolved canonical spec, the same string
        # the engine receives). [] when off -- leg command lines are
        # then exactly what they were before the feature.
        spec = self._layer_cost_spec(self.current)
        return ['--layer-cost', spec] if spec else []

    def _leg_skeleton_args(self):
        # v1.12 (#63): the pour-skeleton reservation flag for worker
        # legs and the gate's summary. [] when off -- leg command
        # lines are then exactly what they were before the feature,
        # the layer-cost rule.
        return ['--skeleton'] if self.cfg.get('pour_skeleton', True) else []

    def _leg_ban_args(self):
        # v1.11.2 (#104): legs receive the EFFECTIVE ban set for the
        # current board -- canonical, board-resolved, priced layers
        # removed -- exactly the law the engine paths run under. The
        # flag is always emitted: with layer_cost pricing every
        # configured ban the effective set is legitimately empty, and
        # for worker legs an omitted flag means the worker's default
        # {In1_Cu} ban, not 'ban nothing'. NOT _banned_for(): it logs
        # a WARNING on every call when a configured name is unknown
        # on this board, which would spam once per leg;
        # _effective_policy's own warnings are once per Pipeline.
        return ['--no-tracks-on', ','.join(self._effective_policy(self.current)[0])]

    def _banned_for(self, board):
        # v1.10.1 (#49): the layer law, resolved against THIS board.
        # A name that resolves (board spelling or canonical, any case)
        # bans that layer for every consumer. A name matching no layer
        # on this board bans nothing here -- the standing server config
        # names the 4-layer GND plane, and a 2-layer board must not fail
        # for it -- but it is logged loudly, exactly as the gate census
        # warns, never silently dropped. (First cut raised instead of
        # warning; the scratch-backend smoke caught it failing every route on
        # 2-layer boards under the standing config.)
        eff, _cost, unknown, _unknown_costs = self._effective_policy(board)
        if unknown:
            info = self._layer_info(board)
            self.log('WARNING: no_tracks_on names not on this board (ban vacuous here): %s (board layers: %s)' % (unknown, info['copper_layers']))
        return eff

    def _gate_cache_key(self, board, sha):
        # P2.7a: everything a gate verdict depends on besides the
        # board's own bytes. The config fingerprint covers the layer
        # law / layer cost / skeleton switches the census reads. The
        # starved/banned deltas are keyed against the base board's
        # first-gate references, so the reference values belong in
        # the key: a board measured before the references existed
        # (its deltas keyed against itself) is never served again
        # once they do. For the base board itself the references ARE
        # its own counts -- its deltas are 0 by construction --
        # marked 'self'. The invariance census flips its reference
        # when finalize() restores the input's lock flags
        # (_locks_protected True -> False), so the flag is in the
        # key too: a verdict measured against the protected base is
        # never served for the delivered board, or vice versa.
        # Round 7 (#207): the verdict is read by kicad-cli against
        # the sibling .kicad_pro (netclasses) and .kicad_dru
        # (custom rules) -- _sidecars() has just placed the run's
        # copies beside this board (tool_gate calls it before
        # keying), so fingerprint the files the DRC will actually
        # read. A sibling change under identical board bytes must
        # never be served the pre-change verdict.
        _sidefp = []
        _stem = os.path.splitext(board)[0]
        for _ext in ('.kicad_pro', '.kicad_dru'):
            try:
                with open(_stem + _ext, 'rb') as _f:
                    _sidefp.append(hashlib.sha256(_f.read()).hexdigest())
            except Exception:
                _sidefp.append(None)
        try:
            _cfgfp = hashlib.sha256(json.dumps(self.cfg, sort_keys=True, default=str).encode()).hexdigest()
        except Exception:
            _cfgfp = 'nocfg'
        # Round 7 (#208): a file carrying the base's exact bytes
        # (the finalize pattern) shares the base's 'self' keying --
        # its counts ARE the base's, so its deltas against the base
        # references are 0, exactly the base record's self-relative
        # deltas. tool_gate records _base_sha whenever the base is
        # gated. A board measured before the references existed
        # still keys under the unset tuple, never 'self', so the
        # pre-references invariant above is untouched.
        if board == self.base or (getattr(self, '_base_sha', None) is not None and sha == self._base_sha):
            _refs = 'self'
        else:
            _refs = (getattr(self, '_base_starved', None), getattr(self, '_base_banned', None))
        return (sha, _cfgfp, _refs, bool(getattr(self, '_locks_protected', False)), tuple(_sidefp))

    def tool_gate(self, board=None):
        board = board or self.current
        self._sidecars(board)
        # P2.7a: verdict cache keyed on the board's exact bytes. A
        # gate is a pure measurement of (board bytes, this run's
        # config, base-reference and census state -- see
        # _gate_cache_key), and the policies re-gate unchanged boards
        # constantly: the base twice at AUTO start, the portfolio
        # winner after selection, the current board at every stage
        # boundary a stage already gated internally, and the final
        # board again by finalize's callers. Identical bytes under
        # identical state reproduce the verdict exactly, so those
        # repeats are served from the cache; any mutation changes
        # the bytes and misses, so a stale verdict can never be
        # served for a changed board. The refill-before-measure side
        # condition is preserved: the cached verdict was itself
        # computed by _drc_measure (which refills) on these bytes.
        _sha = hashlib.sha256(open(board, 'rb').read()).hexdigest()
        if board == self.base: self._base_sha = _sha  # #208: byte-identical files share the base's cache entry
        _key = self._gate_cache_key(board, _sha)
        _cache = getattr(self, '_gate_cache', None)
        if _cache is None: _cache = self._gate_cache = {}
        _hit = _cache.get(_key)
        if _hit is not None:
            rec = copy.deepcopy(_hit)
            rec['board'] = board
            rec['cached'] = True
            if board == self.base:
                # the base's first gate sets the delta references;
                # keep that bookkeeping true even if a base gate is
                # somehow served as a run's first cache hit
                if getattr(self, '_base_starved', None) is None: self._base_starved = rec.get('starved_thermal')
                if getattr(self, '_base_banned', None) is None: self._base_banned = rec.get('banned_layer_tracks')
            self.last_gate = rec
            self._record('gate', rec)
            self.log('Gate: %d unconnected (%d pour, %d signal), %d violations (cached -- board bytes unchanged)' % (rec['unconnected_total'], rec['pour_items'], len(rec['signal_items']), rec['violations_total']))
            if not (rec.get('invariance') or {}).get('ok', True): self.log('WARNING: invariance census -- this board lost locked items or free vias vs the input: %s' % rec['invariance'])
            if rec.get('skeleton_intrusions'):
                self.log('Gate: %d foreign items inside reserved pour corridors (%.1f mm) -- router-added pour faults (#63)' % (rec['skeleton_intrusions'], rec.get('skeleton_intrusion_mm') or 0.0))
            for _sr in rec.get('split_reports') or []:
                for _ov in _sr['overlaps']:
                    self.log('Gate: split %s -- endpoints share (%.2f, %.2f) across %s with no via there (#247)' % (_sr['net'], _ov['x'], _ov['y'], '/'.join(_ov['layers'])))
            if rec.get('pour_stranded'):
                self.log('Gate: %d pad(s) inside a pour outline reach no island with >= 2 pads of their net (#246): %s' % (rec.get('pour_stranded_total'), ', '.join('%s.%s [%s] island %d, thermal gap %.2f mm, zone clearance %.2f mm' % (e['ref'], e['pad'], e['net'], e['island_pads'], e['thermal_gap_mm'], e['zone_clearance_mm']) for e in rec['pour_stranded'][:5])))
            if board == self.current: self._checkpoint(board, rec)  # #61
            return rec
        # v1.8.2 (#15): a UNIQUE report per gate + the return code is
        # checked. Before, every post-pass gate reused gate<pass>.drc.txt
        # and a failed kicad-cli silently left the PREVIOUS board's
        # report to be parsed as this board's gate.
        total, unc, classes, pour, signal = self._drc_measure(board)
        _exact = {}
        if any(t in drc_caps.COUNTABLE for t in drc_caps.capped_types(classes)):
            # #334: KiCad stopped listing; count these sizes from the
            # board. Never runs for a board below the limit.
            try: _sz = self._worker('size_census', '--board', board)
            except Exception as e: _sz = {'status': 'error: %s' % str(e)[:120]}
            classes, _exact = drc_caps.use_exact(classes, _sz)
            self.log('Gate: counted from the board: %s (#334)' % (', '.join('%s %d' % kv for kv in sorted(_exact.items())) or 'nothing (%s)' % _sz.get('status')))
        summ = self._worker('summary', '--board', board, '--fast', *self._leg_skeleton_args())  # v1.9.6 (#40): the gate discards crossings/RUDY
        self._note_kernel(summ.get('native_kernel'))
        # v1.3.2 layer census: any track on a cfg-banned layer is a
        # layer-law fault, counted into fault_count via the gate dict.
        _tbl = summ.get('tracks_by_layer') or {}
        # v1.10.1 (#49): census against the board-resolved canonical
        # names; unknown names warn here (a gate must always measure)
        # -- the route path fails loudly on them via _banned_for.
        # v1.11 (#73): the census keys off the EFFECTIVE ban set -- a
        # layer_cost-priced layer is not banned, so its tracks are
        # legal here exactly as they are on the engine command line.
        _banned_names, _cost_pairs, _unknown_bans, _unknown_costs = self._effective_policy(board, summ)  # v1.11.2 (#101): seed the layer-info cache with the summary above -- no second summary run for this board
        if _unknown_bans: self.log('WARNING: no_tracks_on names not on this board (census ignores them): %s' % _unknown_bans)
        banned_layer_tracks = sum(v for k, v in _tbl.items() if k in _banned_names)
        # v1.5.1: exempt a pour net's tracks on its OWN plane layer(s)
        # (heal bridges there are legal by design); count the rest.
        _tbln = summ.get('tracks_by_layer_net') or {}
        _pl = summ.get('pour_layers') or {}
        banned_exempt_own_plane = 0
        for _net, _lays in _pl.items():
            for _lay in _lays:
                if _lay in _banned_names:
                    banned_exempt_own_plane += (_tbln.get(_lay) or {}).get(_net, 0)
        banned_layer_tracks = max(0, banned_layer_tracks - banned_exempt_own_plane)
        # v1.11.5 (#119): invariance census -- locked items and free
        # vias on the INPUT board vs this board. Strip keeps both by
        # construction; a later stage losing one is a defect no DRC
        # class can see, so every gate records the comparison and a
        # loss warns. In a portfolio race the same numbers reject the
        # candidate (#321, _lost_user_items).
        if getattr(self, '_input_census', None) is None:
            try:
                # v1.12.2 (#174): while route_open_only lock
                # protection is active the honest reference is the
                # protected base (every pre-existing item locked) --
                # a stage losing one must warn. finalize() restores
                # the original locks and resets the census, so the
                # delivered board is compared against the input.
                _census_src = self.base if getattr(self, '_locks_protected', False) else self.board_path
                _is = self._worker('summary', '--board', _census_src, '--fast')
                self._input_census = {'locked_items': _is.get('locked_items'), 'free_vias': _is.get('free_vias')}
            except Exception:
                self._input_census = {'locked_items': None, 'free_vias': None}
        _inv = {'input_locked_items': self._input_census.get('locked_items'), 'input_free_vias': self._input_census.get('free_vias'),
                'locked_items': summ.get('locked_items'), 'free_vias': summ.get('free_vias')}
        _inv['ok'] = not ((_inv['input_locked_items'] is not None and (_inv['locked_items'] or 0) < _inv['input_locked_items']) or
                          (_inv['input_free_vias'] is not None and (_inv['free_vias'] or 0) < _inv['input_free_vias']))
        if not _inv['ok']: self.log('WARNING: invariance census -- this board lost locked items or free vias vs the input: %s' % _inv)
        pour_nets = summ.get('pour_nets', [])
        split_nets = [n['net'] for n in summ['nets'] if n['components'] > 1 and n['net'] != 'GND']
        # v1.2.4: split_signal_nets excludes the board's actual pour nets
        # (the v3 audit's point: 'GND' is just one pour's name). split_nets
        # itself is unchanged -- AUTO derives pour finishing/healing from
        # split_nets x pour_nets, so narrowing it would disable both.
        split_signal_nets = [n['net'] for n in summ['nets'] if n['components'] > 1 and n['net'] not in pour_nets]
        # v1.2.5: split pour nets INCLUDING 'GND' -- heal/AUTO pour
        # consumers keyed off split_nets (which hard-excludes 'GND')
        # silently never healed a via-carrying GND fragment.
        split_pour_nets = [n['net'] for n in summ['nets'] if n['components'] > 1 and n['net'] in pour_nets]
        # Section B (#247): resolved split endpoints from the same
        # summary, capped -- report-only detail riding the gate
        # record, which is also the LLM gate tool's payload.
        split_reports = []
        for _n in summ['nets']:
            if _n['components'] > 1 and (_n.get('split_endpoints') or _n.get('split_overlaps')):
                split_reports.append({'net': _n['net'], 'endpoints': _n.get('split_endpoints') or [], 'endpoints_total': _n.get('split_endpoints_total') or len(_n.get('split_endpoints') or []), 'overlaps': _n.get('split_overlaps') or []})
            if len(split_reports) >= 10: break
        # v1.11.4 (#115): per-layer track length from the summary census
        # and, when a layer_cost spec resolved onto this board, the
        # cost-weighted wirelength (segment length x layer factor,
        # unpriced layers at 1). Recorded on every gate record, so a
        # layer-cost run is measurable from its ledger alone; the
        # weighted figure stays None when no spec is in force.
        _tll = summ.get('track_length_by_layer') or {}
        _cost_weighted = None
        if _cost_pairs and summ.get('track_length_by_layer') is not None:
            _fac = dict(_cost_pairs)
            _cost_weighted = round(sum(l * _fac.get(nm, 1) for nm, l in _tll.items()), 1)
        # v1.11.5 (#116): starved_thermal / isolated_copper are
        # reported on every gate; starved_thermal is also keyed, as
        # the routing-caused delta against the base board's own
        # count (the first gate of the base board sets the reference;
        # isolated_copper stays report-only -- mostly pour-shape
        # noise).
        _st = int(classes.get('starved_thermal') or 0)
        if board == self.base and getattr(self, '_base_starved', None) is None:
            self._base_starved = _st
        _st_delta = max(0, _st - int(getattr(self, '_base_starved', _st) or 0))
        # v1.12.2 (#175): same baking for the banned-layer census --
        # the first gate of the base board sets the reference under
        # THIS pipeline's law, later gates key on the excess only.
        if board == self.base and getattr(self, '_base_banned', None) is None:
            self._base_banned = banned_layer_tracks
        _banned_delta = max(0, banned_layer_tracks - int(getattr(self, '_base_banned', banned_layer_tracks) or 0))
        self.last_gate = {'violations_total': total, 'unconnected_total': unc,
                          'violations_excl_unconnected': total,  # v1.8.2 (#18): the KiCad header total ALREADY excludes unconnected items (proven on a live report); subtracting them again undercounted
                          'board_sha256': hashlib.sha256(open(board, 'rb').read()).hexdigest(),
                          'copper_violations': sum(classes.get(k, 0) for k in COPPER_CLASSES),
                          'vias': summ.get('vias'), 'wirelength_mm': summ.get('wirelength_mm'),
                          'classes': classes, 'starved_thermal': _st, 'starved_thermal_delta': _st_delta, 'isolated_copper': int(classes.get('isolated_copper') or 0), 'pour_items': pour, 'split_signal_nets': split_signal_nets, 'split_pour_nets': split_pour_nets,
                          'signal_items': signal, 'split_nets': split_nets, 'split_reports': split_reports,
                          'pour_nets': pour_nets, 'invariance': _inv, 'tracks_by_layer': _tbl, 'via_on_pad': summ.get('via_on_pad'), 'track_length_by_layer': _tll, 'cost_weighted_wirelength_mm': _cost_weighted, 'banned_layer_tracks': banned_layer_tracks, 'banned_layer_tracks_delta': _banned_delta, 'banned_exempt_own_plane': banned_exempt_own_plane, 'skeleton_intrusions': summ.get('skeleton_intrusions'), 'skeleton_intrusion_mm': summ.get('skeleton_intrusion_mm'), 'pour_stranded': summ.get('pour_stranded') or [], 'pour_stranded_total': summ.get('pour_stranded_total') or 0, 'pour_stranded_error': summ.get('pour_stranded_error'), 'split_details_error': summ.get('split_details_error'), 'board': board}
        if _exact: self.last_gate['exact_counts'] = _exact  # #334: counted by us; violations_total is still KiCad's
        _capped = [t for t in drc_caps.capped_types(classes) if t not in _exact]
        if _capped: self.last_gate['capped'] = _capped  # #334: these counts are minimums
        self._record('gate', self.last_gate)
        self.log('Gate: %d unconnected (%d pour, %d signal), %d violations' % (unc, pour, len(signal), total))
        if _capped:
            self.log('Gate: %s at KiCad\'s report limit -- the real counts may be higher (#334)' % ', '.join(_capped))
        if self.last_gate.get('skeleton_intrusions'):
            self.log('Gate: %d foreign items inside reserved pour corridors (%.1f mm) -- router-added pour faults (#63)' % (self.last_gate['skeleton_intrusions'], self.last_gate.get('skeleton_intrusion_mm') or 0.0))
        for _sr in self.last_gate.get('split_reports') or []:
            for _ov in _sr['overlaps']:
                self.log('Gate: split %s -- endpoints share (%.2f, %.2f) across %s with no via there (#247)' % (_sr['net'], _ov['x'], _ov['y'], '/'.join(_ov['layers'])))
        if self.last_gate.get('pour_stranded'):
            self.log('Gate: %d pad(s) inside a pour outline reach no island with >= 2 pads of their net (#246): %s' % (self.last_gate.get('pour_stranded_total'), ', '.join('%s.%s [%s] island %d, thermal gap %.2f mm, zone clearance %.2f mm' % (e['ref'], e['pad'], e['net'], e['island_pads'], e['thermal_gap_mm'], e['zone_clearance_mm']) for e in self.last_gate['pour_stranded'][:5])))
        _cache[_key] = copy.deepcopy(self.last_gate)  # P2.7a: verdict for these exact bytes, under the state _key captured at entry
        if board == self.current: self._checkpoint(board, self.last_gate)  # #61
        return self.last_gate

    def _drc_fault_items(self, board):
        # Item-level fault list for the fix_violations diff (#155):
        # [{type, x, y, nets}] from the JSON DRC report. nets are the
        # candidate offender nets in order -- track/via parties
        # first (a pad cannot be ripped; the copper that came to it
        # can). Fault point = mean of the items' positions.
        self._gseq += 1
        jp = os.path.join(self.workdir, 'fix-%03d.drc.json' % self._gseq)
        try:
            p = _run([kicad_tools.kicad_cli(self.cfg.get('kicad_cli')), 'pcb', 'drc', '--refill-zones',
                                '--format', 'json', '--output', jp, board], capture_output=True, encoding='utf-8', errors='replace', timeout=900, **child_registry.spawn_kwargs())
        except subprocess.TimeoutExpired:
            self._mark_nondeterministic('gate_drc_timeout')  # #317
            raise
        if p.returncode != 0 or not os.path.exists(jp):
            raise PipelineError('kicad-cli DRC (fault items) failed (rc=%s) on %s: %s' % (p.returncode, os.path.basename(board), (p.stderr or '')[-300:]))
        doc = json.load(open(jp, encoding='utf-8', errors='replace'))
        out = []
        for v in doc.get('violations') or []:
            t = v.get('type') or ''
            if t not in FAULT_CLASSES: continue
            items = v.get('items') or []
            if not items: continue
            xs = [float(it['pos']['x']) for it in items]; ys = [float(it['pos']['y']) for it in items]
            cand = []
            for prio, kind in ((0, ('Track', 'Via')), (1, ('Pad', 'Zone'))):
                for it in items:
                    d = str(it.get('description', ''))
                    m = re.search(r'\[([^\]]+)\]', d)
                    if m and d.split(' ', 1)[0] in kind and m.group(1) not in cand:
                        cand.append(m.group(1))
            out.append({'type': t, 'x': round(sum(xs) / len(xs), 2), 'y': round(sum(ys) / len(ys), 2), 'nets': cand})
        return out

    def _fix_first(self, step, prev, before, after):
        # A repair that closes connections but adds copper faults used
        # to be undone at once.  Those faults are what fix_violations
        # repairs, so it gets one go at them first.  The caller then
        # judges the pair against the board from before the repair, by
        # the same rule as ever: nothing is kept that adds a fault.
        # Returns the gate of self.current, the repaired board.
        if _keep_step(after, before) or _cap_blocks(after, before, _accept_key): return after
        a, b = after.get('unconnected_total'), before.get('unconnected_total')
        if not self.cfg.get('fix_undone_repairs', True) or a is None or b is None or int(a) >= int(b): return after
        n = fault_count(after) - fault_count(before)
        if not 0 < n <= FIX_FIRST_MAX: return after
        self.log('%s closes %d connection(s) but adds %d copper fault(s): trying to fix them before undoing it' % (step, int(b) - int(a), n))
        board = self.current
        try:
            self.tool_fix_violations(base=prev, budget_s=FIX_FIRST_S)
            return self.tool_gate()
        except Exception as e:
            self.log('%s: fixing its faults failed: %s' % (step, e))
            self.current = board; self.last_gate = after
            return after

    def _trim_loose(self, g, nets=None):
        # Tracks and vias that lead nowhere since the last repair or move
        # (nudge.trim; nets None: of every net) count as faults.  They go
        # when the board is no worse without them; the gate of
        # self.current.
        spec = os.path.join(self.workdir, 'trim.json'); kept = self.current; outp = self._out('trimmed')
        with open(spec, 'w', encoding='utf-8') as f: json.dump({'nets': nets}, f)
        if not self._worker('nudge_trim', '--spec', spec, '--board', kept, '--out', outp).get('trimmed') or not os.path.exists(outp): return g
        self._sidecars(outp); self.current = outp; after = self.tool_gate()
        if _keep_step(after, g): return after
        self.current = kept; self.last_gate = g
        return g

    def _tidy_repair(self, step, before, after):
        # The engine's repair joins a pin, but its new tracks can leave
        # loose ends of the old ones and cut a copper area in two: both
        # are ours to tidy up before the repair is judged, by the same
        # rule as ever.  Only for a repair that did join something.
        # Returns the gate of self.current.
        num = lambda g, k: len(g.get(k) or ()) if k.startswith('split') else g.get(k)
        a, b = num(after, 'unconnected_total'), num(before, 'unconnected_total')
        if _cap_blocks(after, before, _accept_key) or not self.cfg.get('fix_undone_repairs', True) or a is None or b is None: return after
        if a >= b and num(after, 'split_signal_nets') >= num(before, 'split_signal_nets'): return after
        board = self.current; closed = getattr(self, '_closed_board', None)
        try:
            g = self._trim_loose(after)
            if (g.get('unconnected_total') or 0) >= b and (g.get('pour_items') or 0) > (before.get('pour_items') or 0):
                self.tool_stitch(); g = self.tool_gate()
                if (g.get('unconnected_total') or 0) >= b: self.tool_close_gaps(); g = self.tool_gate()
            return g
        except Exception as e:                       # DeadlinePassed as well: judged as far as it came
            self.log('%s: tidying up after it stopped: %s' % (step, e))
            if not os.path.exists(self.current): self.current = board; self.last_gate = after
            return self.tool_gate()
        finally: self._closed_board = closed

    def tool_fix_violations(self, base=None, budget_s=None):
        # base: the board whose faults are not ours to fix -- the run's
        # own base board, or the one from before a single repair.
        self._check_deadline('fix_violations')  # #61
        # P2.1b (#155): repair router-added copper faults on
        # already-connected nets. Diff the current board's
        # item-level DRC faults against the base board's -- a fault
        # is router-added when no base fault of the same type sits
        # within 0.5 mm. For each, the worker rips only the
        # offending net's copper within +-3 mm and re-closes with
        # the exact-checked finisher. Gate-verified like every
        # stage: the output stands only if the fault count strictly
        # drops, unconnected and splits do not grow (the tool's exit
        # terms), and the faults-first accept key does not regress.
        # A fix that trades faults is reverted.
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        cur = self._drc_fault_items(self.current)
        base = self._drc_fault_items(base or self.base)
        # #334: base faults KiCad did not list would make current ones
        # look router-added, so a type at the limit on the base is
        # left alone.
        _n = Counter(f['type'] for f in base)
        _hidden = drc_caps.capped_types(_n)
        if _hidden: self.log('fix_violations: skipping %s -- at KiCad\'s report limit on the base board (#334)' % ', '.join(_hidden))
        added = _router_added([f for f in cur if f['type'] not in _hidden], base)
        order = {t: i for i, t in enumerate(FAULT_FIX_ORDER)}
        added.sort(key=lambda f: order.get(f['type'], 99))
        added = added[:32]
        if not added:
            r = {'status': 'no_router_faults', 'faults': 0}
            self._record('fix_violations', r)
            self.log('fix_violations: no router-added faults')
            return r
        fp = os.path.join(self.workdir, 'fix-faults.json')
        json.dump(added, open(fp, 'w'))
        outp = self._out('fixed')
        # #316: the stage gets a time budget inside the timeout
        # _worker will enforce for this call (1800 s, or the run
        # deadline + its grace when that is sooner). The reserve
        # covers the worker's final refill + SaveBoard + result
        # write, so a stage that would have been killed at the
        # timeout -- discarding every verified fix, unlabelled --
        # instead stops between faults and saves what stands.
        _rem = self._deadline_remaining()
        _wt = 1800 if _rem is None else min(1800, max(_rem, 0.0) + 300)
        if budget_s is not None: _wt = min(_wt, budget_s + 120)
        r = self._worker('fix_violations', '--board', self.current, '--out', outp, '--faults', fp,
                         '--kicad-cli', kicad_tools.kicad_cli(self.cfg.get('kicad_cli')),  # #165: the per-fault recount uses the same DRC binary as the gate
                         '--budget', str(max(1.0, _wt - 120)),  # #316: the stage budget inside the worker timeout
                         *([] if self.cfg.get('strip_existing', True) else ['--keep-widths']),  # (#321): the user's own unlocked tracks are on the board
                         *self._leg_ban_args(), *self._leg_layer_args(), *self._leg_skeleton_args(), *self._leg_domain_args())
        if r.get('budget_exhausted'):
            self.log('fix_violations: stage budget exhausted -- remaining faults not attempted, standing fixes kept (#316)')
        self._note_timeouts(r, 'fix_census')
        if r.get('fixed') and os.path.exists(outp):
            prev = self.current; self.current = outp
            after = self.tool_gate()
            # #158: fault_count is real faults only, and the
            # unconnected comparison is None-is-worst (#59) -- an
            # unknown count must never read as 0 (fully connected).
            ok = (fault_count(after) < fault_count(before)
                  and (10 ** 9 if after.get('unconnected_total') is None else int(after['unconnected_total'])) <= (10 ** 9 if before.get('unconnected_total') is None else int(before['unconnected_total']))
                  and len(after.get('split_nets') or []) <= len(before.get('split_nets') or [])
                  and _keep_step(after, before))
            if not ok:
                self.current = prev; self.last_gate = before
                r = dict(r); r['status'] = 'reverted'
                if r.get('fault_outcomes'):
                    # #316 (review F14): the delivered board does not
                    # contain these fixes, so the per-fault outcomes
                    # must not keep claiming them. The attempts keep
                    # their worker-side record (each fix did stand at
                    # its per-fault census); the headline outcome is
                    # the delivered truth.
                    r['fault_outcomes'] = [dict(o, outcome='reverted') if o.get('outcome') == 'fixed' else o for o in r['fault_outcomes']]
                self.log('fix_violations reverted: faults %d -> %d, unconnected %s -> %s' % (
                    fault_count(before), fault_count(after), before.get('unconnected_total'), after.get('unconnected_total')))
                self._note_cap('fix_violations', r, after, before)
            else:
                r = dict(r); r['status'] = 'fixed'
        self._record('fix_violations', r)
        self.log('fix_violations: %s (%d fixed, %d failed of %d router-added)' % (
            r.get('status'), len(r.get('fixed') or []), len(r.get('failed') or []), len(added)))
        return r

    def tool_reroute_window(self, net, margin=6.0):
        self._check_deadline('reroute_window')  # #61
        # v1.9 (Phase 1.5): windowed engine re-route. Lock all copper
        # outside a window around the net's stuck connection, let
        # TraceMaker --reroute rip and re-route the window, keep the
        # result only if the lexicographic key improves.
        before = self.last_gate or self.tool_gate()
        kb = _accept_key(before)
        locked = self._out('locked')
        args = ['--board', self.current, '--out', locked, '--net', net, '--margin', str(margin)]
        _stuck = getattr(self, 'last_stuck', None) or {}
        if getattr(self, 'last_stuck_board', None) != self.current:
            _stuck = {}  # v1.9.6 (#38): corridor was measured on another board state -- fall back to the net window
        for u in _stuck.get('unrouted') or []:
            if u.get('net') == net: break
        else:
            u = None
        if u and u.get('region_mm'):
            r = u['region_mm']
            args += ['--fx', str(r[0]), '--fy', str(r[1]), '--tx', str(r[2]), '--ty', str(r[3])]
        res = self._worker('lock_window', *args)
        if res.get('status') != 'locked':
            self._record('reroute_window', {'net': net, 'status': 'lock_failed', 'detail': res})
            return {'status': 'lock_failed', 'net': net}
        outp = self._out('rerouted')
        advice = os.path.join(self.workdir, 'advice-rw-%d.json' % self._oseq)
        with open(advice, 'w') as f: json.dump({'version': 1, 'first_nets': [net]}, f)  # v1.9.6 (#38): protect the target net
        if getattr(self, '_copper_layers', None) is None:
            try: self._copper_layers = self._worker('summary', '--board', self.current).get('copper_layers') or []
            except Exception: self._copper_layers = []
        banned = self._banned_for(self.current)  # v1.10.1 (#49)
        einp, view = self._engine_view(locked, outp)
        if view: view.to_engine(advice)
        cmdline = [self.cfg['tracemaker_path'], 'route', einp, '-o', outp, '--reroute',
                   '--json', os.path.join(self.workdir, 'route-rw-%d.json' % self._oseq),
                   '--stuck-report', os.path.join(self.workdir, 'stuck-rw-%d.json' % self._oseq),
                   '--advice', advice, '--soft-zones', '--keep-vias-off-pads',
                   '--diff-pairs', '--si-rules', '--critical-auto', '--cut-report']
        cmdline += self._length_flags(view)
        if banned: cmdline += ['--no-tracks-on', ','.join(banned)]
        _cost = self._layer_cost_spec(self.current)  # v1.11 (#73)
        if _cost: cmdline += ['--layer-cost', _cost]
        _ign = []
        cmdline += engine_run.route_flags(self.cfg, self.cfg.get('work', 40000000), 1800, open_only=False, ignored_out=_ign)  # v1.12.2 (#170/#171): --route-open-only does not apply to a --reroute call
        self._note_engine_flags_ignored(_ign)
        log_path = os.path.join(self.workdir, 'tm-rw-%d.log' % self._oseq)
        _oom_base = oom_probe.oom_kill_count()  # (#311): baseline for engine_error SIGKILL wording below
        _rc = None
        _t0 = time.time()
        try:
            with open(log_path, 'w') as lf:
                _rc = _run(cmdline, stdout=lf, stderr=subprocess.STDOUT, timeout=engine_run.scaled_timeout(1900, self.cfg.get('work', 40000000)), **child_registry.spawn_kwargs()).returncode  # v1.12.2 (#176)
            self._engine_restore(view, outp, [os.path.join(self.workdir, '%s-rw-%d.json' % (x, self._oseq)) for x in ('route', 'stuck')], [log_path])
        except subprocess.TimeoutExpired as e:
            # #317: the reroute's own wall clock decided this
            # attempt; it records as an error and the run moves
            # on -- previously unlabelled.
            self._mark_nondeterministic('engine_reroute_timeout')
            self._note_memory(engine_run.memory_state(self.cfg, None, _t0))
            self._record('reroute_window', {'net': net, 'status': 'error', 'detail': str(e)[:200]})
            return {'status': 'error', 'net': net}
        except Exception as e:
            self._record('reroute_window', {'net': net, 'status': 'error', 'detail': str(e)[:200]})
            return {'status': 'error', 'net': net}
        if not os.path.exists(outp):
            self._note_memory(engine_run.memory_state(self.cfg, None, _t0))
            self._record('reroute_window', {'net': net, 'status': 'no_output'})
            return {'status': 'no_output', 'net': net}
        # (#193): the return code used to be discarded and the
        # route JSON never read -- a failed --reroute that wrote a
        # board proceeded to gate + accept on gate numbers alone.
        _rwj = {}
        try: _rwj = json.load(open(os.path.join(self.workdir, 'route-rw-%d.json' % self._oseq), encoding='utf-8', errors='replace'))
        except Exception: pass
        _mem = self._note_memory(engine_run.memory_state(self.cfg, _rwj.get('kb_used'), _t0))
        _err = engine_run.engine_error(_rc, _rwj, oom_baseline=_oom_base)
        if _err:
            if (_rc == -9 or _rwj.get('exit_code') == -9) and oom_probe.oom_confirmed(_oom_base):
                self._mark_nondeterministic('engine_oom')  # #317: confirmed OOM kill of the engine leg (comment 7431283258)
            _tail = ''
            try: _tail = open(log_path, encoding='utf-8', errors='replace').read().strip().splitlines()[-1][:200]
            except Exception: pass
            self.log('reroute_window %s: %s: %s (see %s)' % (net, _err, _tail, log_path))
            self._record('reroute_window', {'net': net, 'status': 'engine_failed', 'detail': _err, 'exit_reason': _rwj.get('exit_reason')})  # Phase 1 item 3 Step 2: the reroute leg's exit_reason rides its records too
            return {'status': 'engine_failed', 'net': net}
        if _rwj.get('time_limited') or _rwj.get('stopped_by') == 'time': self._mark_nondeterministic('engine_time_limited')
        try: self._worker('refill', '--board', outp, '--out', outp)
        except Exception: pass
        if res.get('locks_file'):  # v1.10.1 (#50): restore the original lock flags before this board can be delivered
            try: self._worker('restore_locks', '--board', outp, '--out', outp, '--locks', res['locks_file'])
            except Exception as e:
                # v1.11.5 (#124): a failed restore is a FAILED
                # ATTEMPT, not a warning. The old code carried on to
                # gate/accept, so a board whose user locks were never
                # restored could be delivered -- its items silently
                # unprotected against later strip/prune (#119).
                # Discard the re-route; the pre-reroute board stays
                # current.
                self.log('lock restore FAILED (%s); re-route discarded' % e)
                self._record('reroute_window', {'net': net, 'status': 'lock_restore_failed', 'detail': str(e)[:200]})
                return {'status': 'lock_restore_failed', 'net': net}
        self._sidecars(outp)
        after = self.tool_gate(outp)
        if str(self.cfg.get('reroute_accept', _CFG_DEFAULTS.get('reroute_accept', 'connectivity'))) == 'connectivity':
            ck = _conn_key
            kb, ka = ck(before), ck(after)
        else:
            ck = _accept_key
            ka = _accept_key(after)
        _blocked = _cap_blocks(after, before, ck)  # #334
        if _blocked: self.log('reroute_window: %s at KiCad\'s report limit, so the result cannot be judged -- keeping the current board (#334)' % ', '.join(_deciding_caps(after)))
        if ka < kb and not _blocked:
            self.current = outp; self.last_gate = after
            st = 'accepted'
        else:
            self.last_gate = before
            st = 'reverted'
        self._record('reroute_window', {'net': net, 'status': st, 'key_before': kb, 'key_after': ka, 'window': res.get('window'), 'exit_reason': _rwj.get('exit_reason'), 'engine_memory': _mem, 'accept': str(self.cfg.get('reroute_accept', _CFG_DEFAULTS.get('reroute_accept', 'connectivity')))})
        self.log('reroute_window %s: %s (key %s -> %s)' % (net, st, kb, ka))
        return {'status': st, 'net': net, 'gate': after}

    def tool_engine_repair(self, focused=False):
        # The engine's own repair windows (TraceMaker docs/05-routing.md
        # section 75) on the finished board: every track is fixed copper
        # except near a connection that is still open, where the
        # neighbours are lifted and routed again, all or nothing.  Its
        # passes start from a bare board, where the engine leaves this
        # off, so AUTO never had it.  Only on a board whose copper is
        # ours: it may lift any unlocked track.
        # focused: the engine's --route-open-only, the last step of
        # AUTO.  All of the budget goes to the open connections, each
        # with several variants of the window, so it finds some that
        # the plain repair does not (docs/programme-plan.md, Phase 4).
        step = 'engine_finish' if focused else 'engine_repair'
        self._check_deadline(step)  # #61
        if self.cfg.get('route_open_only') or not self.cfg.get('strip_existing', True):
            self._record(step, {'status': 'skipped_existing_copper'})
            return {'status': 'skipped_existing_copper'}
        done = '_focused_board' if focused else '_repaired_board'
        if getattr(self, done, None) == self.current:
            return {'status': 'same_board'}                          # the engine had this very board: the same answer again
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        kb = _accept_key(before)
        outp = self._out('repaired'); n = self._oseq
        jp, sp, log_path = [os.path.join(self.workdir, x % n) for x in ('route-er-%d.json', 'stuck-er-%d.json', 'tm-er-%d.log')]
        banned = self._banned_for(self.current)
        einp, view = self._engine_view(self.current, outp)
        cmdline = [self.cfg['tracemaker_path'], 'route', einp, '-o', outp, '--json', jp, '--stuck-report', sp,
                   '--soft-zones', '--keep-vias-off-pads', '--diff-pairs', '--si-rules', '--critical-auto']
        cmdline += self._length_flags(view)
        if banned: cmdline += ['--no-tracks-on', ','.join(banned)]
        _cost = self._layer_cost_spec(self.current)
        if _cost: cmdline += ['--layer-cost', _cost]
        cap = FOCUSED_WORK if focused else ENGINE_REPAIR_WORK
        work = min(cap, int(self.cfg.get('work') or cap))
        _rem = self._deadline_remaining(); _ign = []
        cmdline += engine_run.route_flags(self.cfg, work, ENGINE_REPAIR_S if _rem is None else max(1, min(ENGINE_REPAIR_S, int(_rem))), ignored_out=_ign)
        if focused: cmdline.append('--route-open-only')
        self._note_engine_flags_ignored(_ign)
        _oom_base = oom_probe.oom_kill_count(); _t0 = time.time(); rj = {}
        try:
            with open(log_path, 'w') as lf:
                rc = _run(cmdline, stdout=lf, stderr=subprocess.STDOUT, timeout=ENGINE_REPAIR_S + 900, **child_registry.spawn_kwargs()).returncode
            self._engine_restore(view, outp, [jp, sp], [log_path])
        except Exception as e:
            if isinstance(e, subprocess.TimeoutExpired): self._mark_nondeterministic(step + '_timeout')
            self._note_memory(engine_run.memory_state(self.cfg, None, _t0))
            self._record(step, {'status': 'error', 'detail': str(e)[:200]}); self.log('%s failed: %s' % (step, str(e)[:200]))
            return {'status': 'error'}
        try: rj = json.load(open(jp, encoding='utf-8', errors='replace'))
        except Exception: pass
        _mem = self._note_memory(engine_run.memory_state(self.cfg, rj.get('kb_used'), _t0))
        _err = engine_run.engine_error(rc, rj, oom_baseline=_oom_base) or (None if os.path.exists(outp) else 'the engine wrote no board')
        if _err:
            if (rc == -9 or rj.get('exit_code') == -9) and oom_probe.oom_confirmed(_oom_base): self._mark_nondeterministic('engine_oom')
            self._record(step, {'status': 'engine_failed', 'detail': _err, 'engine_memory': _mem}); self.log('%s: %s (see %s)' % (step, _err, log_path))
            return {'status': 'engine_failed'}
        if rj.get('time_limited') or rj.get('stopped_by') == 'time': self._mark_nondeterministic('engine_time_limited')
        try: self._worker('refill', '--board', outp, '--out', outp)
        except Exception as e: self.log('WARNING: refill after %s failed (%s); the gate refills before measuring' % (step, e))
        self._sidecars(outp)
        prev = self.current; self.current = outp
        after = self.tool_gate()
        if not _keep_step(after, before): after = self._tidy_repair(step, before, after)
        after = self._fix_first(step, prev, before, after)
        ka = _accept_key(after); ok = ka < kb and _keep_step(after, before)
        if not ok:
            self.current = prev; self.last_gate = before
        setattr(self, done, self.current)
        r = {'status': 'accepted' if ok else 'reverted', 'key_before': kb, 'key_after': ka, 'exit_reason': rj.get('exit_reason'), 'engine_memory': _mem}
        if not ok: self._note_cap(step, r, after, before)
        self._record(step, r)
        self.log('%s: %s, open connections %s -> %s' % (step, r['status'], before.get('unconnected_total'), after.get('unconnected_total')))
        return r

    def nudge_final(self, final, movable):
        # tool_nudge on the board a run delivered: {moves, open, copper,
        # routed}.
        self.tool_gate(); start = self._out('nudge-start'); shutil.copyfile(final, start); self._sidecars(start)
        self.current = start; self.last_gate = None; r = self.tool_nudge(movable)
        if not r['moves']: return {'moves': [], 'open': r['open'], 'copper': None, 'routed': final}
        out = self.finalize(); g = self.tool_gate(out)
        return {'moves': r['moves'], 'open': g.get('unconnected_total'), 'copper': g.get('copper_violations'), 'routed': out}

    def move_parts(self, board, out, moves):
        # The same moves on another copy of the board.
        shutil.copyfile(board, out); spec = os.path.join(self.workdir, 'nudge.json')
        for m in moves:
            with open(spec, 'w', encoding='utf-8') as f: json.dump(m, f)
            r = self._worker('nudge_move', '--spec', spec, '--board', out, '--out', out)
            if r.get('status') != 'moved': raise PipelineError('%s could not be moved: %s' % (m['ref'], r.get('detail') or r.get('status')))

    def _finish_open(self, g, before):
        # What the engine left open next to a moved part, unless the move
        # made things worse: the signals one by one, then the ground.
        if not 0 < (g.get('unconnected_total') or 0) <= before['unconnected_total']: return g
        pour = set(g.get('pour_nets') or [])
        for net in sorted(g.get('split_nets') or [], key=lambda n: (n in pour, n)):
            if self.deadline_passed(): return g
            self.tool_finish_leg(net); g = self.tool_gate()
        for step in (self.tool_stitch, self.tool_heal):
            if g.get('unconnected_total') and g.get('pour_items') and not self.deadline_passed(): step(); g = self.tool_gate()
        return g

    def tool_nudge(self, movable, tries=NUDGE_TRIES, budget_s=NUDGE_S):
        # The last few connections of an automatic placement: a small
        # part beside the open end is moved or turned a little (nudge.py),
        # the engine routes what that opened, and the pair stands only
        # with fewer connections open and no worse by the acceptance
        # key.  Never part of a
        # normal run: the parts are only ours to move while the board is
        # being placed (place/flow.py).
        t0 = time.time(); before = self.tool_gate(); done = []; n = 0
        spec = os.path.join(self.workdir, 'nudge.json')
        def ask(cmd, q, *a):
            with open(spec, 'w', encoding='utf-8') as f: json.dump(q, f)
            return self._worker(cmd, '--spec', spec, *a)
        while before.get('unconnected_total') and before['unconnected_total'] <= NUDGE_OPEN and n < tries:
            plan = ask('nudge_plan', {'movable': sorted(movable)}, '--board', self.current); better = False
            for m in plan.get('moves') or []:
                if n >= tries: break
                if time.time() - t0 > budget_s: self._mark_nondeterministic('nudge_budget'); break
                if self.deadline_passed(): break
                n += 1; prev = self.current; outp = self._out('nudged')
                r = ask('nudge_move', m, '--board', prev, '--out', outp)
                if r.get('status') != 'moved' or not os.path.exists(outp): continue
                self._sidecars(outp); self.current = outp; self.last_gate = None; g = self.tool_gate()
                try:
                    if g.get('unconnected_total') and not self.deadline_passed(): self.tool_engine_repair(focused=True); g = self._finish_open(self.tool_gate(), before)
                except DeadlinePassed: g = self.tool_gate()      # what is there counts; moves kept before stay
                if g.get('unconnected_total') is not None and g['unconnected_total'] < before['unconnected_total'] and r.get('nets'):
                    g = self._trim_loose(g, r['nets'])       # the old route may have left a loose end, which counts as a fault
                better = g.get('unconnected_total') is not None and g['unconnected_total'] < before['unconnected_total'] and _keep_step(g, before)
                self._record('nudge', dict(m, status='accepted' if better else 'reverted', key_before=_accept_key(before), key_after=_accept_key(g)))
                self.log('nudge %s by %g, %g mm, %d degrees: %s, open connections %s -> %s' % (m['ref'], m['dx'], m['dy'], m['rot'], 'kept' if better else 'undone', before.get('unconnected_total'), g.get('unconnected_total')))
                if better: before = g; done.append({k: m[k] for k in ('ref', 'dx', 'dy', 'rot')}); break
                self.current = prev; self.last_gate = before
            if not better: break
        return {'status': 'accepted' if done else 'nothing_found', 'moves': done, 'tried': n, 'open': before.get('unconnected_total'), 'seconds': round(time.time() - t0)}

    def tool_close_gaps(self):
        # The engine's `close` (TraceMaker docs/05-routing.md section
        # 88): each open connection is searched near its ends on a very
        # fine lattice, and other nets' tracks are moved aside up to
        # 0.1 mm where that is all a way misses.  Seconds, where the
        # finishers below plan on 0.1 mm with 0.03 mm to spare and
        # cannot see such a way at all.
        self._check_deadline('close_gaps')  # #61
        if not engine_run.engine_has_command(self.cfg.get('tracemaker_path'), 'close'):
            self._record('close_gaps', {'status': 'not_supported'})
            return {'status': 'not_supported'}
        if getattr(self, '_closed_board', None) == self.current:
            return {'status': 'same_board'}
        before = first = self.last_gate if self.last_gate is not None else self.tool_gate()
        # the user's own copper is never moved
        slack = 0 if self.cfg.get('route_open_only') or not self.cfg.get('strip_existing', True) else CLOSE_SLACK_UM
        banned = self._banned_for(self.current)
        todo = [None]; closed = []; refused = []; status = 'nothing_closed'
        while todo:
            only = todo.pop(0)
            outp = self._out('closed'); n = self._oseq
            jp, log_path = [os.path.join(self.workdir, x % n) for x in ('close-%d.json', 'tm-close-%d.log')]
            einp, view = self._engine_view(self.current, outp)
            cmdline = [self.cfg['tracemaker_path'], 'close', einp, '-o', outp, '--json', jp, '--slack-um', str(slack)]
            if banned: cmdline += ['--no-tracks-on', ','.join(banned)]
            if only: cmdline += ['--net', view.names.get(only, only) if view else only]
            try:
                with open(log_path, 'w') as lf:
                    rc = _run(cmdline, stdout=lf, stderr=subprocess.STDOUT, timeout=CLOSE_S, **child_registry.spawn_kwargs()).returncode
                self._engine_restore(view, outp, [jp], [log_path])
                cj = json.load(open(jp, encoding='utf-8', errors='replace'))
                if rc or not os.path.exists(outp): raise RuntimeError('the engine ended with code %s' % rc)
            except Exception as e:
                if isinstance(e, subprocess.TimeoutExpired): self._mark_nondeterministic('close_gaps_timeout')
                self.log('close_gaps failed: %s (see %s)' % (str(e)[:200], log_path))
                if status != 'accepted': status = 'error'
                break
            nets = sorted({s['net'] for s in cj.get('steps') or [] if s.get('closed')})
            if not nets: continue
            try: self._worker('refill', '--board', outp, '--out', outp)
            except Exception as e: self.log('WARNING: refill after close_gaps failed (%s); the gate refills before measuring' % e)
            self._sidecars(outp)
            prev = self.current; self.current = outp
            after = self.tool_gate()
            # a signal closed by cutting a pour in two is no gain here
            fewer = (after.get('unconnected_total') if after.get('unconnected_total') is not None else 10**9) < (before.get('unconnected_total') or 0)
            if fewer and _accept_key(after) < _accept_key(before) and _keep_step(after, before):
                closed += nets; before = after; status = 'accepted'
                continue
            self.current = prev; self.last_gate = before
            refused += nets
            if status != 'accepted': status = 'reverted'
            # one of them spoiled the lot (a pour cut in two, say): each on its own
            if only is None and len(nets) > 1: todo = list(nets[:CLOSE_ALONE_CAP]); refused = []
        self._closed_board = self.current
        r = {'status': status, 'closed': closed, 'refused': refused, 'key_before': _accept_key(first), 'key_after': _accept_key(before)}
        self._record('close_gaps', r)
        self.log('close_gaps: %s, open connections %s -> %s' % (status, first.get('unconnected_total'), before.get('unconnected_total')))
        return r

    def _leg_domain_args(self):
        # #80: the finisher/repair legs receive the domain spec so
        # their Grids can enforce HV/quiet spacing net-selectively.
        p = getattr(self, '_domains_path', None)
        return ['--domains', p] if p else []

    def _note_cap(self, step, r, after, before):
        # #334: say when a step was rejected because its fault counts
        # could not be trusted, not because they were seen to be worse.
        if _cap_blocks(after, before, _accept_key):
            r['capped'] = _deciding_caps(after)
            self.log('%s: %s at KiCad\'s report limit, so the result cannot be judged -- keeping the current board (#334)' % (step, ', '.join(r['capped'])))

    def tool_finish_leg(self, net):
        self._check_deadline('finish_leg')  # #61
        outp = self._out('finish-' + re.sub(r'[^A-Za-z0-9_+-]', '_', net))
        # The finisher self-verifies connectivity only; its grid planner
        # can still introduce copper faults (a via 0.18 mm from a track
        # it displaced around, a leg through a keepout). Gate-verify:
        # a finish that adds shorts/clearance/keepout faults is worse
        # than the split net it fixed, so revert it.
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        kb = _accept_key(before)
        extra = ['--attempt-select'] if self.cfg.get('attempt_select') else []
        r = self._worker('finish_leg', '--board', self.current, '--out', outp, '--net', net, '--tabu-file', os.path.join(self.workdir, 'attempt-tabu.json'), *self._leg_ban_args(), *extra, *self._leg_layer_args(), *self._leg_skeleton_args(), *self._leg_domain_args())  # #262: tabu file shared with ilp_repair for this run
        self._note_timeouts(r, 'finish_attempt')
        if r.get('status') in ('routed', 'already_connected') and os.path.exists(outp):
            prev = self.current
            self.current = outp
            after = self.tool_gate()
            after = self._fix_first('finish_leg', prev, before, after)
            if not _keep_step(after, before):
                self.current = prev
                self.last_gate = before
                r = dict(r); r['status'] = 'reverted_faults'
                self.log('finish_leg %s reverted: accept key %s -> %s' % (net, kb, _accept_key(after)))
                self._note_cap('finish_leg', r, after, before)
        self._record('finish_leg', r)
        self.log('finish_leg %s: %s' % (net, r.get('status')))
        return r

    def tool_long_finish(self, net):
        self._check_deadline('long_finish')  # #61
        # v1.4 phase (c) Stage B-0: large-window hard-A* finish for
        # far-apart split signal nets. Same gate-verify discipline as
        # tool_finish_leg: a long leg that adds copper faults is
        # reverted, however good its connectivity looks.
        outp = self._out('longfinish-' + re.sub(r'[^A-Za-z0-9_+-]', '_', net))
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        kb = _accept_key(before)
        r = self._worker('long_leg', '--board', self.current, '--out', outp, '--net', net, *self._leg_ban_args(), *self._leg_layer_args(), *self._leg_skeleton_args(), *self._leg_domain_args())
        self._note_timeouts(r, 'long_attempt')
        if r.get('status') in ('routed', 'already_connected') and os.path.exists(outp):
            prev = self.current
            self.current = outp
            after = self.tool_gate()
            after = self._fix_first('long_finish', prev, before, after)
            if not _keep_step(after, before):
                self.current = prev
                self.last_gate = before
                r = dict(r); r['status'] = 'reverted_faults'
                self.log('long_finish %s reverted: accept key %s -> %s' % (net, kb, _accept_key(after)))
                self._note_cap('long_finish', r, after, before)
        self._record('long_finish', r)
        self.log('long_finish %s: %s' % (net, r.get('status')))
        return r

    def tool_ilp_repair(self, nets):
        self._check_deadline('ilp_repair')  # #61
        # v1.5 phase (c) Stage B: joint 0-1 ILP candidate selection
        # across co-windowed split signal nets (worker prices each
        # net's victim-set candidates, builds the exact conflict
        # graph, solves, and executes the chosen legs). Gate-verified
        # as a unit: if the combined repair adds copper faults, the
        # whole stage reverts.
        nets = [n for n in (nets or []) if n]
        if not nets: return {'status': 'no_nets'}
        outp = self._out('ilprepair')
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        kb = _accept_key(before)
        r = self._worker('ilp_repair', '--board', self.current, '--out', outp, '--nets', ','.join(nets), '--tabu-file', os.path.join(self.workdir, 'attempt-tabu.json'), *self._leg_ban_args(), *self._leg_layer_args(), *self._leg_skeleton_args(), *self._leg_domain_args())  # #262: tabu file shared with finish_leg for this run
        self._note_timeouts(r, 'finish_attempt')
        if r.get('routed') and os.path.exists(outp):
            prev = self.current
            self.current = outp
            after = self.tool_gate()
            if not _keep_step(after, before):
                self.current = prev
                self.last_gate = before
                r = dict(r); r['status'] = 'reverted_faults'
                self.log('ilp_repair reverted: accept key %s -> %s' % (kb, _accept_key(after)))
                self._note_cap('ilp_repair', r, after, before)
        self._record('ilp_repair', r)
        self.log('ilp_repair %s: routed %s (solver %s)' % (','.join(nets), r.get('routed'), r.get('solver')))
        return r

    def tool_heal(self):
        self._check_deadline('heal')  # #61
        # v1.2.2: per-net invocation. v1.2 called heal once for all
        # pour nets and the gate-verdict reverted EVERY net's bridges
        # if one net added a fault; now each split pour net is healed
        # and gated separately, so a bad bridge costs only its own net.
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        pour = set(before.get('pour_nets') or [])
        cands = list(before.get('split_pour_nets') or [n for n in (before.get('split_nets') or []) if n in pour]) or [None]
        agg = {'status': 'ok', 'bridges': 0, 'healed': [], 'failed': [], 'per_net': {}}
        cur_gate = before
        for net in cands:
            outp = self._out('healed')
            kb = _accept_key(cur_gate)
            args = ['--board', self.current, '--out', outp, *self._leg_ban_args()]
            args += self._leg_layer_args()  # v1.11 (#73): heal routes bridges on the grid
            args += self._leg_skeleton_args()  # v1.12 (#63)
            args += self._leg_domain_args()
            if net: args += ['--nets', net]
            r = self._worker('heal', *args)
            if r.get('timeout_hit'):
                agg['timeout_hit'] = True
                self._note_timeouts(r, 'heal_attempt')
            agg['per_net'][net or '*'] = r.get('status')
            if r.get('bridges') and os.path.exists(outp):
                prev = self.current
                self.current = outp
                after = self.tool_gate()
                after = self._fix_first('heal', prev, cur_gate, after)
                if not _keep_step(after, cur_gate):
                    self.current = prev
                    self.last_gate = cur_gate
                    r = dict(r); r['status'] = 'reverted_faults'
                    agg['per_net'][net or '*'] = 'reverted_faults'
                    self.log('heal[%s] reverted: accept key %s -> %s' % (net, kb, _accept_key(after)))
                    self._note_cap('heal', r, after, cur_gate)
                else:
                    cur_gate = after
                    agg['bridges'] += r.get('bridges', 0)
                    agg['healed'] += r.get('healed') or []
            agg['failed'] += r.get('failed') or []
            self._record('heal', r)
        if agg['bridges'] == 0 and agg['failed']: agg['status'] = 'partial'
        self.log('heal: %d bridges, healed %s, failed %s' % (agg['bridges'], agg['healed'], agg['failed']))
        return agg

    def tool_stitch(self):
        self._check_deadline('stitch')  # #61
        # v1.3.2: gate-verified like finish/heal -- stitch used to
        # accept its output board unconditionally.
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        kb = _accept_key(before)
        outp = self._out('stitched')
        r = self._worker('stitch', '--board', self.current, '--out', outp, *self._leg_ban_args(), *self._leg_layer_args(), *self._leg_skeleton_args(), *self._leg_domain_args())  # v1.11.2 (#102): stitch DOES route -- _bridge_island draws track bridges (<=8 mm, <=2 vias) on the Grid; the v1.11.0 'vias only' exclusion rationale was wrong
        if os.path.exists(outp):
            prev = self.current
            self.current = outp
            after = self.tool_gate()
            after = self._fix_first('stitch', prev, before, after)
            if not _keep_step(after, before):
                self.current = prev
                self.last_gate = before
                r = dict(r); r['status'] = 'reverted_faults'
                self.log('stitch reverted: accept key %s -> %s' % (kb, _accept_key(after)))
                self._note_cap('stitch', r, after, before)
        self._record('stitch', r)
        self.log('stitch: %d clusters stitched, %d failed' % (len(r.get('stitched', [])), len(r.get('failed', []))))
        return r

    def tool_prune(self):
        self._check_deadline('prune')  # #61
        if self.cfg.get('route_open_only'):
            # v1.12.2 (#174): prune's whole diet is unlocked,
            # pad-less, zone-less copper -- under Finish-this-board
            # that describes the user's unfinished stubs and fanouts,
            # not router debris. The stage does not run in this mode.
            self._record('prune', {'pruned': 0, 'status': 'skipped_route_open_only'})
            self.log('prune: skipped -- route_open_only keeps all existing copper')
            return {'pruned': 0, 'status': 'skipped_route_open_only'}
        # v1.8.2 (#16): prune is gated like every other step -- before
        # it accepted its output unconditionally, so a prune that
        # disconnected live copper was invisible to the run.
        before = self.last_gate if self.last_gate is not None else self.tool_gate()
        kb = _accept_key(before)
        outp = self._out('pruned')
        r = self._worker('prune', '--board', self.current, '--out', outp)
        if r.get('pruned') and os.path.exists(outp):
            prev = self.current
            self.current = outp
            after = self.tool_gate()
            if not _keep_step(after, before):
                self.current = prev
                self.last_gate = before
                r = dict(r); r['status'] = 'reverted_worse'
                self.log('prune reverted: accept key %s -> %s' % (kb, _accept_key(after)))
                self._note_cap('prune', r, after, before)
        self._record('prune', r)
        self.log('prune: %s dead copper items removed' % r.get('pruned'))
        return r

    def finalize(self):
        final = os.path.join(self.workdir, 'final.kicad_pcb')
        # v1.9.6 (#39): record what the final refill does to the fault
        # count -- the caller gates the delivered file, but a refill-
        # introduced delta was previously invisible in the ledger.
        pre = self.last_gate if (self.last_gate and self.last_gate.get('board') == self.current) else None
        self._worker('refill', '--board', self.current, '--out', final)
        if getattr(self, '_locks_protected', False) and getattr(self, '_locks_file', None):
            # v1.12.2 (#174): hand the delivered board its ORIGINAL
            # lock flags back (items added during the run keep the
            # state they were created with), then reset the census
            # reference to the input for the caller's final gate.
            self._worker('restore_locks', '--board', final, '--out', final, '--locks', self._locks_file)
            self._locks_protected = False
            self._input_census = None
            self._record('lock_restore', {'locks_file': self._locks_file})
        if self._intent is not None:
            try:
                n = _kicad_writer.finish_route(final, self._intent)
                if n:
                    self.log('Design intent: %d vias in pads marked with their protection' % n)
                    self._record('intent_vias', {'marked': n})
            except Exception as e:
                self.log('Design intent: vias in pads could not be marked (%s)' % e)
                self._record('intent_vias', {'error': str(e)})
        pro = os.path.join(self.workdir, 'input.kicad_pro')
        if os.path.exists(pro):
            shutil.copy(pro, os.path.join(self.workdir, 'final.kicad_pro'))
        self._sidecars(final)  # v1.8.2 (#17): also final.kicad_dru when present
        rec = {'final': final}
        if pre is not None:
            after = self.tool_gate(final)
            rec['invariance'] = after.get('invariance')  # v1.11.5 (#119): the delivered board's lock/free-via census vs the input
            rec['fault_delta'] = fault_count(after) - fault_count(pre)
            if rec['fault_delta']:
                self.log('finalize: refill changed the fault count by %+d' % rec['fault_delta'])
        self._record('finalize', rec)
        return final
