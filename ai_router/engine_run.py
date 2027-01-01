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

"""TraceMaker Phase 2 run contracts (v1.12.2, #170/#171).

Pure helpers for the engine's structured run surface: the route
command-line tail (work budget, --deterministic, --route-open-only),
the structured exit-code mapping, stopped_by wording and the
why_open plain-language lines. No pcbnew -- unit-testable
anywhere. The one bounded exception to no-I/O is the engine
capability probe below (Step 2 hold round): one `route --help`
invocation per binary, cached, so the opt-in flags are only ever
offered to an engine that actually has them.

Verified against the binary built at fork tag phase-2-end (commit
598c4e51c2938eaf784a433afc2451a432652399), 2026-11-25:

- exit 0 = routed, 3 = open remain (a normal partial result),
  1 = failed -- the binary ALSO returns 1 for validation refusals
  (a bad --reroute-window value, --deterministic without a work
  budget), each with a specific message in the log; the engine's
  context document says those are exit 2, the binary says 1, and
  the binary wins. 1 and 2 are therefore both fatal to a pass and
  the engine's own message is what gets surfaced.
- --deterministic with a work budget reproduces the output board
  byte-for-byte; the mode refuses to run without a work budget,
  and a --time bound is never passed in this mode (if a clock
  bound ever binds, the engine reports deterministic: false).
"""

import hashlib, os, re, subprocess

try:
    from . import oom_probe
except Exception:
    import oom_probe


# Phase 1 item 3 Step 2 (hold round): the opt-in flags exist only
# on the phase-4-end engine generation. Both generations report
# version 0.12.1, so the version string CANNOT tell them apart --
# and the phase-2-end binary REJECTS an unknown flag outright
# (exit 2, 'The following argument was not expected:
# --finish-rip-walls', no board written; measured 2026-12-14 on
# the phase-2-end binary, sha256 58cbaa3e...). phase-2-end was
# the shipped pin until the phase-4-end adoption of
# 2026-12-18; it remains a possible user-supplied engine, which
# is why the probe (not the pin) decides flag support.
# Support is therefore probed from the binary itself: one
# `route --help` run, searched for the flag strings, cached by
# (absolute path, sha256 of the binary) -- a replaced binary at
# the same path re-probes. The sha is memoised by (path, mtime,
# size) so repeat calls do not re-hash a ~200 MB binary.
# --finish-rip-walls was the second one until Phase 4: it does nothing
# without the engine's --finish, which was never sent.
_OPT_IN_FLAGS = (('pair_negotiate', '--pair-negotiate'),)
_flag_probe_cache = {}   # (abspath, sha256) -> the text of `route --help`, or None
_flag_sha_memo = {}      # (abspath, mtime_ns, size) -> sha256 hexdigest


def _binary_sha256(path):
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size)
    sha = _flag_sha_memo.get(key)
    if sha is None:
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        sha = h.hexdigest()
        _flag_sha_memo[key] = sha
    return sha


def _route_help(engine_path):
    """The engine's `route --help`, or None when it cannot be asked."""
    if not engine_path or not os.path.isfile(engine_path):
        return None
    path = os.path.abspath(engine_path)
    try:
        sha = _binary_sha256(path)
    except OSError:
        return None
    key = (path, sha)
    if key not in _flag_probe_cache:
        out = None
        try:
            p = subprocess.run([path, 'route', '--help'], capture_output=True, encoding='utf-8', errors='replace', timeout=30)
            out = (p.stdout or '') + (p.stderr or '') or None
        except Exception:
            pass
        _flag_probe_cache[key] = out
    return _flag_probe_cache[key]


def engine_flag_support(engine_path):
    """The opt-in flags the engine at engine_path supports, as a
    frozenset of '--flag' strings -- or None when support cannot
    be determined (no path configured, the binary is missing, or
    `route --help` produced nothing usable). None is NOT a "no":
    callers treat only a definite empty/missing entry as
    unsupported, so an unprobeable engine keeps the historical
    behaviour and the run's own spawn errors stay the failure
    surface. Never consults the version string."""
    out = _route_help(engine_path)
    return None if out is None else frozenset(flag for _k, flag in _OPT_IN_FLAGS if flag in out)


def bus_flags(engine_path, groups, pad_nets, names=None, pairs=()):
    """(flags, left_out): the length groups of the markings as the
    engine's named groups, so that it matches their lengths itself.

    groups: length_groups entries, each with its 'nets'.  pad_nets: the
    nets with a pad on the board, by their real names; the engine refuses
    the whole run for a group with fewer than two.  names: real name ->
    the name on the board the engine gets.  pairs: [(net, net)] routed as
    differential pairs, which the engine does not split into lanes.
    left_out: [(group, why)].

    The limit is the board's own skew rule (the design intent writes one
    for each group); --bus-skew-mm is for a board without.  A group with a
    length or a delay to reach, not just to match, is not one of these."""
    if not groups:
        return [], []
    out = _route_help(engine_path)
    if out is None or not re.search(r'--bus(?![\w-])', out):
        return [], [(g.get('name'), 'the engine does not know named groups') for g in groups]
    names = names or {}
    paired = {n for p in pairs for n in p}
    flags, left, taken, used, tols = [], [], set(), set(), []
    for g in groups:
        why, nets = None, [n for n in g.get('nets') or [] if n in pad_nets]
        if g.get('target_mode', 'longest') != 'longest': why = 'has a target length, not only a match'
        elif not (g.get('tolerance_mm') or 0) > 0: why = 'has no tolerance in mm'
        elif len(nets) < 2: why = 'fewer than two of its nets have pads'
        elif paired & set(nets): why = 'holds a differential pair'
        elif taken & set(nets): why = 'shares a net with another group'
        if why:
            left.append((g.get('name'), why))
            continue
        label = base = re.sub(r'[^A-Za-z0-9_.-]', '_', str(g.get('name') or '')) or 'group'
        k = 2
        while label in used:
            label, k = '%s_%d' % (base, k), k + 1
        used.add(label)
        taken |= set(nets)
        tols.append(float(g['tolerance_mm']))
        # exact names: the engine takes a pattern as wildcards or as one
        # whole regular expression
        one = [re.sub(r'([\\^$.|?*+()\[\]{}])', r'\\\1', names.get(n, n)) for n in nets]
        flags += ['--bus', '%s=(%s)' % (label, '|'.join(one))]
    if tols:
        flags += ['--bus-skew-mm', '%g' % min(tols)]
    return flags, left


_command_cache = {}   # (abspath, sha256, command) -> bool


def engine_has_command(engine_path, command):
    """True when the engine at engine_path knows the subcommand (the
    engine's `--help` lists it).  An engine that cannot be asked has
    not got it: the caller's step is an extra one."""
    if not engine_path or not os.path.isfile(engine_path): return False
    path = os.path.abspath(engine_path)
    try: key = (path, _binary_sha256(path), command)
    except OSError: return False
    if key not in _command_cache:
        try:
            p = subprocess.run([path, '--help'], capture_output=True, encoding='utf-8', errors='replace', timeout=30)
            _command_cache[key] = any(l.split()[:1] == [command] for l in ((p.stdout or '') + (p.stderr or '')).splitlines())
        except Exception: return False   # not remembered: the next run asks again
    return _command_cache[key]


def memory_on(cfg):
    """Is the engine's memory of earlier runs wanted (#368)?"""
    return bool(cfg.get('engine_memory')) and not cfg.get('deterministic')


def memory_path():
    # the engine's KnowledgeBase::default_path
    base = os.environ.get('XDG_DATA_HOME') or os.path.join(os.environ.get('HOME') or '.', '.local', 'share')
    return os.path.join(base, 'tracemaker', 'kb.sqlite')


def memory_state(cfg, kb_used, started, path=None):
    """'off', 'used' or 'not_confirmed' for one engine run that began
    at `started` (epoch).  The engine's kb_used only says the file was
    opened; it is true for one that cannot be read or written (#368).
    A run that really used it leaves a row, so the row is the proof."""
    if not memory_on(cfg):
        return 'off'
    if kb_used is False:
        return 'not_confirmed'   # wanted, but the engine could not open it
    try:
        import sqlite3
        from urllib.request import pathname2url
        db = sqlite3.connect('file:%s?mode=ro' % pathname2url(path or memory_path()), uri=True, timeout=2)
        try:
            last = db.execute("SELECT MAX(CAST(strftime('%s', created) AS INTEGER)) FROM runs").fetchone()[0]
        finally:
            db.close()
        return 'used' if last is not None and last >= int(started) else 'not_confirmed'
    except Exception:
        return 'not_confirmed'


# every portfolio leg of AUTO, and the placement's trial route, runs with these
VARIANT_FLAGS = ['--soft-zones', '--keep-vias-off-pads', '--diff-pairs', '--si-rules', '--critical-auto']


def route_flags(cfg, work, time_s=3600, open_only=True, relax=False, ignored_out=None):
    """The work/mode tail of an engine route command line.

    A default config is ['--work', W, '--no-kb', '--time', T]:
    --no-kb unless engine_memory is on (#368; older engines have
    the flag too). A deterministic line does not need it: the
    engine leaves its memory alone there by itself. route_open_only appends
    '--route-open-only' (suppressed for the --reroute call, where
    the mode does not apply). deterministic appends
    '--deterministic' and drops '--time': the run is bounded by
    the work budget alone.

    relax=True marks a --relax leg (#184, #52): the engine budgets
    a relax run by rounds, not by --work (its cli.md: '--work does
    not limit it'), and its deterministic gate counts a relax run
    as work-bounded only via --round-work/--rounds -- a
    deterministic relax leg carrying --work alone is refused
    outright. The configured budget is therefore translated into
    rounds of the engine's own 20M round quantum (the split its
    rescue path derives from a work budget), keeping the same
    total budget. #184 applied the translation under deterministic
    only; #52 extends it to every mode. Default mode keeps
    --time as the backstop limit the rounds are chosen to finish
    well inside: the item-3 probes (2026-11-27) found that with
    --time absent the engine caps the tournament itself
    (~120 s on Nomad whatever the work flags say -- the leg
    stops at ~52% completion), while at the floored budget a
    relax leg reaches its natural stop well inside the limit
    (Nomad 627 s of 1800 s, time_limited False, work identical
    to the unbounded run). The leg's ledger record carries the
    rounds budget, the seconds and the engine's time_limited
    flag, so which bound ended a leg is provable per run. An
    unusable budget keeps the historical --work + --time line
    in default mode (and the engine's refusal under
    deterministic).
    """
    flags = ['--work', str(work)]
    if not cfg.get('engine_memory') and not cfg.get('deterministic'):
        flags.append('--no-kb')
    if open_only and cfg.get('route_open_only'):
        flags.append('--route-open-only')
    _rb = relax_round_budget(work) if relax else None
    if _rb:
        flags += ['--round-work', str(_rb[0]), '--rounds', str(_rb[1])]
    if cfg.get('deterministic'):
        flags.append('--deterministic')
    else:
        flags += ['--time', str(time_s)]
    # Phase 1 item 3 Step 2: the two opt-in engine behaviours.
    # Off (the shipped default) the flags are absent from the
    # line entirely, so a default config's command line -- and
    # the board it produces -- is unchanged. On, a flag is
    # appended only when the capability probe does not positively
    # report the configured engine lacks it (engine_flag_support):
    # the phase-2-end engine rejects both flags with exit 2, which
    # would fail every leg of the run. An omitted flag is appended
    # to ignored_out (when given) so the caller can log and record
    # it; an unprobeable engine (support None) keeps the
    # historical append, since nothing has been proven about it.
    for _key, _flag in _OPT_IN_FLAGS:
        if cfg.get(_key):
            _sup = engine_flag_support(cfg.get('tracemaker_path'))
            if _sup is None or _flag in _sup:
                flags.append(_flag)
            elif ignored_out is not None:
                ignored_out.append(_flag)
    return flags


def relax_round_budget(work):
    """The round budget a --relax leg runs under (#52): rounds of
    the engine's 20M round quantum, floored at 50 and capped at
    the engine's 200 maximum. The configured work budget never
    bounded a relax leg (the engine ignores --work for relax), so
    the floor -- not the work number -- is the operative size;
    it is set from measured saturation (Phase 2E item-3 probes,
    2026-11-27): juniper's tournament reaches its natural stop
    by 10 rounds, STM32's by 50, and on Nomad a 50-round budget
    consumes exactly the unbounded run's work (94,830,888
    expansions, time_limited False) while a 2-round budget
    binds and degrades the candidate (juniper completion
    80.85%, time_limited True). Returns (round_work, rounds),
    or None for an unusable budget (zero, negative,
    non-numeric), where route_flags keeps the historical line.
    One budget for every mode, so a leg's budget reads the
    same in the ledger whichever mode ran it."""
    try:
        _w = int(work)
    except (TypeError, ValueError):
        return None
    if _w <= 0:
        return None
    _rounds = max(50, min(200, -(-_w // 20000000)))
    return (20000000, _rounds)


def scaled_timeout(base_seconds, work, ref_work=20000000):
    """Wall-clock timeout for an engine leg, scaled by work budget.

    v1.12.2 (#176): the leg constants (3900 / 2400 / 1900 s) were
    tuned at the 20M work budget; a leg's runtime grows with the
    budget it is given, so a recalibrated budget would let a
    healthy leg outgrow a fixed timeout and be killed mid-run.
    Linear in work, floored at 1x -- at or below the tuning budget
    the historical values hold exactly. An unusable budget value
    falls back to the tuned constant.
    """
    try:
        w = float(work)
    except (TypeError, ValueError):
        w = float(ref_work)
    if w <= 0:
        w = float(ref_work)
    return int(round(base_seconds * max(1.0, w / float(ref_work))))


def engine_error(rc, summary=None, oom_baseline=None):
    """Error text when an engine route run failed, else None.

    The summary JSON's exit_code wins over the process return
    code when both exist. 0 and 3 are results, not errors.
    oom_baseline is the caller's oom_probe.oom_kill_count() from
    before the run; it gates the SIGKILL wording (see oom_probe).
    """
    code = None
    if isinstance(summary, dict):
        code = summary.get('exit_code')
    if code is None:
        code = rc
    if code in (0, 3):
        return None
    if code == 2:
        return 'TraceMaker refused the run (usage error, exit 2)'
    if code == 1:
        return 'TraceMaker run failed (exit 1)'
    if code == -9:
        # (#311): -9 is a SIGKILLed engine. The confirmed
        # out-of-memory wording prints only when the cgroup
        # oom_kill counter rose across the run (oom_probe;
        # baseline passed by the caller) -- our own timeout
        # and watchdog kills say "likely" instead.
        return oom_probe.killed_by_sigkill_text('TraceMaker', oom_baseline)
    return 'TraceMaker exited with unexpected code %r' % (code,)


_STOPPED_BY = {
    'work': 'the work budget was spent',
    'time': 'the time limit was reached',
    'rounds': 'the round limit was reached',
}


def stopped_by_text(stopped_by):
    """Plain wording for the summary's stopped_by field."""
    if not stopped_by:
        return None
    return _STOPPED_BY.get(stopped_by, 'stopped_by=%s' % (stopped_by,))


def why_open_lines(summary, cap=20):
    """Plain-language log lines for a partial run's why_open block.

    proved[] entries become 'Why open: ...' lines and next[]
    entries become 'Engine suggests: ...' lines, capped so a bad
    board cannot flood the job log; the full block stays in the
    route JSON.
    """
    if not isinstance(summary, dict):
        return []
    wo = summary.get('why_open')
    if not isinstance(wo, dict):
        return []
    lines = []
    proved = wo.get('proved') or []
    for entry in proved[:cap]:
        text = entry.get('text') if isinstance(entry, dict) else None
        if text:
            lines.append('Why open: %s' % text)
    if len(proved) > cap:
        lines.append('Why open: ... and %d more proofs (see the route JSON)' % (len(proved) - cap))
    for nxt in (wo.get('next') or [])[:4]:
        if isinstance(nxt, str) and nxt:
            lines.append('Engine suggests: %s' % nxt)
    return lines
