# SPDX-License-Identifier: GPL-3.0-or-later

"""Boards of KiCad 11 for a backend on KiCad 10.

The backend and TraceMaker read KiCad 10 files. KiCad 11 converts a
board itself (kicad-cli pcb downgrade) and refuses when something would
be lost; so do we, with its reasons. The user's file is never touched.
See docs/kicad11-readiness.md.
"""
import os, re, subprocess, tempfile
try:
    from . import kicad_tools
except ImportError:
    import kicad_tools

KICAD10_FILE = 20260206   # the file version KiCad 10 writes, and the newest it opens


class CannotConvert(RuntimeError):
    pass


def file_version(head):
    """The version in the first bytes of a board file, 0 when not there."""
    m = re.match(rb'\s*\(kicad_pcb\s*\(version\s+"?(\d+)', head[:4096])
    return int(m.group(1)) if m else 0


def is_newer(path):
    with open(path, 'rb') as f: return file_version(f.read(4096)) > KICAD10_FILE


def board_bytes(path, cli=None):
    """The board as KiCad 10 can read it: the file itself, or a copy
    converted by the KiCad 11 on this computer."""
    if not is_newer(path):
        with open(path, 'rb') as f: return f.read()
    exe = kicad_tools.kicad_cli(cli)
    with tempfile.TemporaryDirectory(prefix='air-k11-') as d:
        out = os.path.join(d, 'board.kicad_pcb')
        try:
            r = subprocess.run([exe, 'pcb', 'downgrade', '--target', '10.0', '--output', out, os.path.abspath(path)],
                               capture_output=True, encoding='utf-8', errors='replace', timeout=300)
        except FileNotFoundError:
            raise CannotConvert('This board was saved by a newer KiCad than 10 and has to be converted for the router. KiCad 11 does that, but its kicad-cli was not found.') from None
        except subprocess.TimeoutExpired:
            raise CannotConvert('KiCad did not finish converting the board for the router within 5 minutes.') from None
        said = (r.stdout + '\n' + r.stderr).strip()
        if r.returncode == 0 and os.path.isfile(out):
            with open(out, 'rb') as f: data = f.read()
            if 0 < file_version(data) <= KICAD10_FILE: return data
        why = [l.strip().split('] ', 1)[-1] for l in said.splitlines() if re.match(r'\s*\[\w+\] ', l)]
        if why: raise CannotConvert('This board uses things the router cannot handle yet, because they are new in KiCad 11: ' + ' '.join(why))
        raise CannotConvert('KiCad could not convert the board for the router (%s).' % (' '.join(said.split())[:300] or 'no message'))
