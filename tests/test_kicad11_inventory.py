# SPDX-License-Identifier: GPL-3.0-or-later
"""docs/kicad11-readiness.md lists every use of pcbnew, which KiCad 11
removes.  A new use, or one that is gone, has to change that page."""
import ast, glob, os, re
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
USES = {'worker.py', 'ai_router_plugin.py', 'markings_dialog.py'}


def _imports(path):
    with open(path, encoding='utf-8') as f: tree = ast.parse(f.read())
    return any(isinstance(n, ast.Import) and any(a.name.split('.')[0] == 'pcbnew' for a in n.names) or isinstance(n, ast.ImportFrom) and (n.module or '').split('.')[0] == 'pcbnew' for n in ast.walk(tree))


def test_modules_that_use_pcbnew():
    assert {os.path.basename(p) for p in glob.glob(os.path.join(ROOT, 'ai_router', '**', '*.py'), recursive=True) if _imports(p)} == USES


def test_every_worker_command_is_listed():
    with open(os.path.join(ROOT, 'ai_router', 'worker.py'), encoding='utf-8') as f: cmds = set(re.findall(r"a\.cmd == '(\w+)'", f.read()))
    with open(os.path.join(ROOT, 'docs', 'kicad11-readiness.md'), encoding='utf-8') as f: page = set(re.findall(r'`(\w+)`', f.read()))
    assert len(cmds) > 30 and not cmds - page
