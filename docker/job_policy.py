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
                 'finish_rip_walls', 'pair_negotiate', 'engine_memory',
                 'engineered_nets',
                 'time_limit_s')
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
        if k not in OVERRIDE_KEYS:
            name = k if len(k) <= 64 else k[:64] + '...'
            return (400, 'overrides.' + name, 'override %r is not allowed; allowed keys: %s' % (name, ', '.join(OVERRIDE_KEYS)))
    if 'mode' in overrides and not mode_ok(overrides['mode']):
        return (400, 'overrides.mode', "overrides.mode must be 'auto' or 'llm'")
    if overrides.get('mode', routing.get('mode')) == 'llm' and not llm_allowed(routing):
        return (403, 'overrides.mode', LLM_REFUSED)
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
