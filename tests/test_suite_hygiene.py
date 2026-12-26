# SPDX-License-Identifier: GPL-3.0-or-later
"""#320: every test file must hold tests pytest can collect, and no
test may report a skip by printing and returning, which counts as a
pass. The strict-skip rule CI uses (tests/conftest.py) is checked on
a throwaway suite. Run: python3 tests/test_suite_hygiene.py"""
import ast, glob, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def _is_test(n): return isinstance(n, ast.FunctionDef) and n.name.startswith('test')


def _tests(tree):
    # Module level (also under try/if) and Test classes; not nested functions.
    out, todo = [], list(tree.body)
    while todo:
        n = todo.pop()
        if _is_test(n): out.append(n)
        elif isinstance(n, ast.ClassDef) and n.name.startswith('Test'): out += [m for m in n.body if _is_test(m)]
        elif isinstance(n, (ast.If, ast.Try)):
            todo += n.body + n.orelse + getattr(n, 'finalbody', []) + [x for h in getattr(n, 'handlers', []) for x in h.body]
    return out


def _printed_skips(fn):
    """Lines where a printed skip is followed by a return, with no real skip before it."""
    bad = []
    for n in ast.walk(fn):
        for body in (getattr(n, 'body', None), getattr(n, 'orelse', None)):
            if not isinstance(body, list): continue
            for a, b in zip(body, body[1:]):
                if isinstance(b, ast.Return) and re.match(r"print\(['\"]skip", ast.unparse(a), re.I) \
                        and '.skip(' not in ''.join(ast.unparse(x) for x in body[:body.index(a)]):
                    bad.append(a.lineno)
    return bad


def _problems(src):
    fns = _tests(ast.parse(src))
    return ([] if fns else ['no collectable test']) + ['line %d prints a skip and returns' % n for f in fns for n in _printed_skips(f)]


def test_every_file_holds_real_tests():
    bad = {}
    for p in sorted(glob.glob(os.path.join(HERE, 'test_*.py'))):
        with open(p, encoding='utf-8') as f: found = _problems(f.read())
        if found: bad[os.path.basename(p)] = found
    assert not bad, bad


def test_the_check_catches_both_shapes():
    assert _problems('assert 1 == 1\n') == ['no collectable test']
    assert _problems("def test_a():\n    if 1:\n        print('SKIP: no pcbnew'); return\n") == ['line 3 prints a skip and returns']
    assert _problems("def test_a():\n    if 1:\n        pytest.skip('x')\n") == []


def test_strict_mode_fails_on_an_unlisted_skip():
    d = tempfile.mkdtemp(prefix='air-strict-')
    shutil.copy(os.path.join(HERE, 'conftest.py'), d)
    cases = {'unlisted': ("import pytest\ndef test_a(): pytest.skip('kernel unavailable')\ndef test_b(): pass\n", 1),
             'module': ("import pytest\npytest.importorskip('no_such_module_320')\ndef test_a(): pass\n", 1),
             'listed': ("import pytest\ndef test_a(): pytest.skip('Nomad fixture not present on this machine')\ndef test_b(): pass\n", 0)}
    for name, (src, want) in cases.items():
        p = os.path.join(d, 'test_%s.py' % name)
        with open(p, 'w', encoding='utf-8') as f: f.write(src + "\ndef test_ok(): pass\n")
        for strict, code in (('1', want), ('0', 0)):
            keep = os.path.join(d, 'test_keep.py')
            with open(keep, 'w') as f: f.write('def test_k(): pass\n')
            r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', p, keep], cwd=d, capture_output=True,
                               encoding='utf-8', errors='replace', env=dict(os.environ, AIR_TESTS_STRICT=strict))
            assert r.returncode == code, (name, strict, r.returncode, r.stdout[-600:])
            assert ('not allowed here' in r.stdout) == bool(code), (name, strict, r.stdout[-600:])


if __name__ == '__main__':
    test_every_file_holds_real_tests(); test_the_check_catches_both_shapes(); test_strict_mode_fails_on_an_unlisted_skip()
    print('PASS test_suite_hygiene')
