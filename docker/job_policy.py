#!/usr/bin/env python3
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

"""What a submitted job may override (#335). stdlib only.

A job's overrides arrive from any operator or from the plugin's
shared token, and used to be merged unchecked over the admin's
routing config. This module is the one list of what is allowed:
server.py refuses everything else at POST /api/runs, and run_job.py
applies the same list again to the record it reads from disk."""

# What the plugin dialog sends (ai_router/ui_model.py OVERRIDE_KEYS;
# tests/test_job_override_allowlist.py keeps the two in step) plus
# time_limit_s, documented in the README as a per-job override. The
# web UI's run form is a free JSON box held to this same list.
# Every numeric key here needs a range in run_job.CLAMPS.
OVERRIDE_KEYS = ('mode', 'max_passes', 'no_tracks_on', 'layer_cost',
                 'strip_existing', 'max_tool_calls',
                 'deterministic', 'route_open_only',
                 'pair_negotiate', 'engine_memory',
                 'engineered_nets',
                 'time_limit_s')
# Settings that do nothing any more.  Plugins up to 1.13.0 send
# finish_rip_walls with every job: taken without a word, then dropped.
RETIRED_KEYS = ('finish_rip_walls',)
MODES = ('auto', 'llm')
LLM_REFUSED = ("LLM mode is not allowed on this backend -- use AUTO, or ask an admin "
               "to turn on 'Allow LLM jobs' (routing.allow_llm_jobs)")

def mode_ok(mode):
    return isinstance(mode, str) and mode in MODES

def llm_allowed(routing):
    # Exactly true: a hand-edited "no" or 1 must not count as consent.
    return routing.get('allow_llm_jobs') is True

def check_overrides(overrides, routing):
    """(http status, field, message) for the first problem, or None.
    The mode checked is the one the job would run with, so a job that
    names no mode is held to the saved default."""
    for k in overrides:
        if k not in OVERRIDE_KEYS and k not in RETIRED_KEYS:
            name = k if len(k) <= 64 else k[:64] + '...'
            return (400, 'overrides.' + name, 'override %r is not allowed; allowed keys: %s' % (name, ', '.join(OVERRIDE_KEYS)))
    if 'mode' in overrides and not mode_ok(overrides['mode']):
        return (400, 'overrides.mode', "overrides.mode must be 'auto' or 'llm'")
    if overrides.get('mode', routing.get('mode')) == 'llm' and not llm_allowed(routing):
        return (403, 'overrides.mode', LLM_REFUSED)
    return None

# What POST /api/place takes in "options" (Phase 3): the references that
# stay, a new placement or a better one from where the parts are, how
# many tries, the number of the first (a new number, a new placement),
# for how many minutes the best tries are routed fully (0: not at all),
# whether small parts may go to the other side, and what becomes of parts
# that fail the parts check: repaired where that can be done, left out by
# name, given the size of their body, or, without any, no placement.
PLACE_TRIES = (1, 24)

def _is_size(v):
    return isinstance(v, list) and len(v) in (2, 4) and all(isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) <= 1000 for x in v) and min(v[:2]) >= 0.1

def check_place_options(o):
    """(http status, field, message) for the first problem, or None."""
    for k in o:
        if k not in ('keep', 'scratch', 'tries', 'seed', 'both_sides', 'fix_parts', 'leave_out', 'sizes', 'full_min'): return (400, 'options.' + k[:64], 'option %r is not allowed; allowed: both_sides, fix_parts, full_min, keep, leave_out, scratch, seed, sizes, tries' % k[:64])
    for k in ('keep', 'leave_out'):
        v = o.get(k, [])
        if not isinstance(v, list) or len(v) > 20000 or not all(isinstance(r, str) and 0 < len(r) <= 100 for r in v):
            return (400, 'options.' + k, 'options.%s must be a list of part references' % k)
    v = o.get('sizes', {})
    if not isinstance(v, dict) or len(v) > 20000 or not all(0 < len(r) <= 100 and _is_size(s) for r, s in v.items()):
        return (400, 'options.sizes', 'options.sizes must give part references their [width, height] or [width, height, x, y] in mm, from 0.1 to 1000')
    if not isinstance(o.get('fix_parts', False), bool): return (400, 'options.fix_parts', 'options.fix_parts must be true or false')
    if not isinstance(o.get('scratch', True), bool): return (400, 'options.scratch', 'options.scratch must be true or false')
    if not isinstance(o.get('both_sides', False), bool): return (400, 'options.both_sides', 'options.both_sides must be true or false')
    n = o.get('tries', 1)
    if isinstance(n, bool) or not isinstance(n, int) or not PLACE_TRIES[0] <= n <= PLACE_TRIES[1]:
        return (400, 'options.tries', 'options.tries must be a whole number from %d to %d' % PLACE_TRIES)
    m = o.get('full_min', 0)
    if isinstance(m, bool) or not isinstance(m, int) or not 0 <= m <= 1440: return (400, 'options.full_min', 'options.full_min must be a whole number of minutes from 0 (off) to 1440')
    s = o.get('seed', 1)
    if isinstance(s, bool) or not isinstance(s, int) or not 1 <= s <= 1000000: return (400, 'options.seed', 'options.seed must be a whole number from 1 to 1000000')
    return None

def accepted_overrides(overrides):
    if not isinstance(overrides, dict): return {}
    return {k: v for k, v in overrides.items() if k in OVERRIDE_KEYS}

def checked_mode(routing):
    """The mode of the merged routing config; ValueError if it may
    not run."""
    mode = routing.get('mode', 'auto')
    if not mode_ok(mode): raise ValueError("routing mode must be 'auto' or 'llm'")
    if mode == 'llm' and not llm_allowed(routing): raise ValueError(LLM_REFUSED)
    return mode
