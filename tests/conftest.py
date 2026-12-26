# SPDX-License-Identifier: GPL-3.0-or-later
"""With AIR_TESTS_STRICT=1 (set in CI, whose image has KiCad, the
native kernel and a compiler) a skipped test fails the run unless its
reason is listed here (#320). A test that needs KiCad may skip on a
desk without it, but must not go quiet in the one place that has it."""
import os

ALLOWED_SKIPS = (
    'Nomad fixture not present on this machine',   # private board, not in the repository
    'no DISPLAY and no xvfb-run',                  # the image has no display server
)
_unexpected = []


def _note(report):
    if not report.skipped or hasattr(report, 'wasxfail'): return
    why = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
    if not any(a in why for a in ALLOWED_SKIPS): _unexpected.append('%s: %s' % (report.nodeid, why))


def pytest_runtest_logreport(report): _note(report)
def pytest_collectreport(report): _note(report)


def pytest_sessionfinish(session):
    if os.environ.get('AIR_TESTS_STRICT') == '1' and _unexpected and session.exitstatus == 0:
        session.exitstatus = 1


def pytest_terminal_summary(terminalreporter):
    if os.environ.get('AIR_TESTS_STRICT') == '1' and _unexpected:
        terminalreporter.section('skips that are not allowed here (AIR_TESTS_STRICT)', red=True)
        for line in _unexpected: terminalreporter.line(line)
