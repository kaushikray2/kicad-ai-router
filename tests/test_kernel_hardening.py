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
"""refs #318: the native kernel must fail safely, and say when it is
not in use. Out of memory falls back to Python without corrupting the
next search; a library that gives a wrong answer is refused at load;
unusual inputs behave as the Python code does.
Run: python3 tests/test_kernel_hardening.py"""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
sys.path[:0] = [os.path.join(ROOT, 'ai_router'), HERE]
IMAGE_LIB = '/opt/ai-router/ai_router/_astar_kernel.so'

def _kernel():
    import astar_kernel as ak
    import test_astar_kernel as t
    if not t._ensure_kernel(ak): t._skip('native kernel: no g++'); return None, t
    return ak, t

# Out of memory is staged with an address-space limit: at each limit
# some of the workspace arrays grow and a later one doesn't. The next
# search is bigger than the arrays that failed and smaller than the
# ones that grew.
_OOM = r'''
import resource, sys
sys.path[:0] = sys.argv[1:3]
import numpy as np, astar_kernel as ak
assert ak.available(), ak.status()
def find(n):
    b = np.zeros((1, n, n), dtype=np.uint8); v = np.ones((n, n), dtype=np.uint8)
    return ak.try_search(b, v, [(0, n - 1, 0)], [(0, n - 1, n - 1)], n - 1, n - 1, [1.0], {0}, None)
small = find(50); mid_n = 2500; big_n = 5000
big_b = np.zeros((1, big_n, big_n), dtype=np.uint8); big_v = np.ones((big_n, big_n), dtype=np.uint8)
soft, hard = resource.getrlimit(resource.RLIMIT_AS); refused = 0
for extra_mb in range(20, 460, 20):
    vm = int(open('/proc/self/statm').read().split()[0]) * resource.getpagesize()
    resource.setrlimit(resource.RLIMIT_AS, (vm + (extra_mb << 20), hard))
    r = ak.try_search(big_b, big_v, [(0, 0, 0)], [(0, 0, 9)], 0, 9, [1.0], {0}, None)
    resource.setrlimit(resource.RLIMIT_AS, (soft, hard))
    refused += r is None
    path, dist = find(mid_n)
    assert dist == mid_n - 1 and len(path) == mid_n, (extra_mb, dist)
    assert find(50) == small, extra_mb
    ak._LIB.air_astar.restype  # still loaded
print('REFUSED', refused)
'''

def test_01_out_of_memory_is_survived():
    ak, t = _kernel()
    if ak is None: return
    if not sys.platform.startswith('linux'): t._skip('needs RLIMIT_AS'); return
    p = subprocess.run([sys.executable, '-c', _OOM, os.path.join(ROOT, 'ai_router'), HERE], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, (p.returncode, p.stderr[-600:])
    assert int(p.stdout.split('REFUSED')[1]) >= 3, p.stdout  # the limit really bit
    assert p.stderr.count('out of memory') == 1, p.stderr[-400:]  # said once per process

def test_02_budgets_match_the_python_search():
    ak, t = _kernel()
    if ak is None: return
    import numpy as np
    b = np.zeros((1, 12, 12), dtype=bool); v = np.zeros((12, 12), dtype=bool); S, G = [(0, 1, 1)], [(0, 9, 7)]
    for mp in (None, -5, -1, 0, 1, 8, 9, 10, 40, 2 ** 31, 2 ** 63 - 1, 2 ** 63, 2 ** 64, 2 ** 64 + 1, 2 ** 80):
        want = t._ref_search(np, b, v, S, G, 9, 7, [1.0], {0}, mp)
        assert ak.try_search(b, v, S, G, 9, 7, [1.0], {0}, mp) == want, mp

def test_03_wrong_library_is_refused():
    # Built so every step costs double: it loads and binds, and only
    # the self-check can tell.
    ak, t = _kernel()
    if ak is None: return
    import tempfile
    src = open(t._CPP, encoding='utf-8').read(); assert src.count('step * fac') >= 1
    d = tempfile.mkdtemp(prefix='air-badk-'); cpp = os.path.join(d, 'k.cpp'); out = os.path.join(d, '_astar_kernel.so')
    open(cpp, 'w', encoding='utf-8').write(src.replace('cur.g + step * fac', 'cur.g + 2 * step * fac'))
    subprocess.run(['g++', '-O1', '-std=c++17', '-fPIC', '-shared', *t.STATIC, cpp, '-o', out], check=True, capture_output=True, timeout=120)
    saved = os.environ.get('AIR_ASTAR_KERNEL_SO')
    try:
        os.environ['AIR_ASTAR_KERNEL_SO'] = out; ak.reset_for_tests()
        st = ak.status(); assert st['search'] == st['stamp'] == 'python' and 'self-check' in st['reason'], st
    finally:
        os.environ.pop('AIR_ASTAR_KERNEL_SO') if saved is None else os.environ.__setitem__('AIR_ASTAR_KERNEL_SO', saved)
        ak.reset_for_tests()

def test_04_status_says_why():
    import astar_kernel as ak
    saved = {k: os.environ.pop(k, None) for k in ('AIR_ASTAR_KERNEL', 'AIR_ASTAR_KERNEL_SO')}
    try:
        os.environ['AIR_ASTAR_KERNEL_SO'] = '/nonexistent/k.so'; ak.reset_for_tests()
        assert ak.status() == {'search': 'python', 'stamp': 'python', 'reason': 'library not found'}
        os.environ['AIR_ASTAR_KERNEL_SO'] = __file__; ak.reset_for_tests()
        assert 'load failed' in ak.status()['reason'], ak.status()
        os.environ['AIR_ASTAR_KERNEL'] = '0'
        assert 'switched off' in ak.status()['reason'], ak.status()
    finally:
        for k, v in saved.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        ak.reset_for_tests()

def test_05_bad_coordinates_go_to_python():
    ak, t = _kernel()
    if ak is None: return
    import types
    import numpy as np
    saved = os.environ.get('AIR_STAMP_KERNEL'); os.environ['AIR_STAMP_KERNEL'] = '1'
    def grid(**kw):
        g = dict(nl=1, NX=9, NY=9, X0=0.0, Y0=0.0, gx=np.arange(9) * .1, gy=np.arange(9) * .1, inf=.1, via_r=.1, clr_plan=.1, segs=[], vias=[], pads=[], keepouts=[], skeletons=[])
        g.update(kw); return types.SimpleNamespace(**g)
    try:
        assert ak.try_stamp(grid(vias=[('A', .4, .4, .1)]), set(), None, False, .1) is not None
        for x in (float('nan'), float('inf'), 1e300, -1e12):
            for g in (grid(vias=[('A', x, .4, .1)]), grid(segs=[('A', 0, 0, 0, x, 0, .1)]), grid(X0=x),
                      grid(pads=[('A', [0], x, 0, 'disc', .1, .1, 0, 0)]), grid(keepouts=[([(0, 0), (x, 0), (0, 1)], {0}, True, True)])):
                assert ak.try_stamp(g, set(), None, False, .1) is None, x
        assert ak.try_stamp(grid(), set(), None, False, 0.0) is None
    finally:
        os.environ.pop('AIR_STAMP_KERNEL') if saved is None else os.environ.__setitem__('AIR_STAMP_KERNEL', saved)

def test_06_the_run_says_once_what_it_used():
    import pipeline
    p = pipeline.Pipeline.__new__(pipeline.Pipeline); rec, logs = [], []
    p._record = lambda k, d: rec.append((k, d)); p.log = logs.append
    off = {'search': 'python', 'stamp': 'python', 'reason': 'library not found'}
    p._note_kernel(None); assert not rec
    p._note_kernel(off); p._note_kernel(off)
    assert rec == [('native_kernel', off)] and p.native_kernel == off and len(logs) == 1 and 'library not found' in logs[0]
    q = pipeline.Pipeline.__new__(pipeline.Pipeline); q._record = lambda *a: None; q.log = logs.append
    q._note_kernel({'search': 'native', 'stamp': 'native'}); assert len(logs) == 1

def test_07_the_shipped_library_is_in_use():
    # The one the image was built with, not a copy built by a test.
    import test_astar_kernel as t
    if not os.path.isdir(os.path.dirname(IMAGE_LIB)): t._skip('not in the backend image'); return
    env = {k: v for k, v in os.environ.items() if k not in ('AIR_ASTAR_KERNEL', 'AIR_ASTAR_KERNEL_SO', 'AIR_STAMP_KERNEL')}
    p = subprocess.run([sys.executable, '-c', 'import json, astar_kernel; print(json.dumps(astar_kernel.status()))'], cwd=os.path.dirname(IMAGE_LIB), env=env, capture_output=True, text=True)
    assert json.loads(p.stdout) == {'search': 'native', 'stamp': 'native'}, (p.stdout, p.stderr[-300:])

def test_08_health_reports_it():
    sys.path.insert(0, os.path.join(ROOT, 'docker'))
    import server
    server._NATIVE_KERNEL = None
    st = server._native_kernel(); assert set(st) <= {'search', 'stamp', 'reason'} and st['search'] in ('native', 'python') and 'check failed' not in st.get('reason', ''), st
    assert "'native_kernel': _native_kernel()" in open(os.path.join(ROOT, 'docker', 'server.py'), encoding='utf-8').read()

if __name__ == '__main__':
    _fs = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    for _n, _f in _fs: _f(); print('ok', _n)
    print('PASS test_kernel_hardening (%d tests)' % len(_fs))
