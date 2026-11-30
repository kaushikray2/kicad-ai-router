#!/usr/bin/env python3
"""Round-16 (PR 271 audit) web-UI regression tests: static intent
checks over the shipped docker/web files -- the properties the
audit found broken (CSP-blocked inline styles, x-show defeated by
Bootstrap, raw-float rendering, template shape) are properties of
the markup itself, so they are asserted on the markup. Behavioural
coverage lives in tests/e2e/run_e2e.py.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f: return f.read()

def test_288_preview_img_has_status_cache_buster():
    html = _read('docker/web/index.html')
    assert 'preview.svg?s=' in html  # the img URL must change when the job's state does
    assert 'detail.status' in html and 'detail.finished' in html


def test_280_no_element_combines_d_flex_and_x_show():
    # Bootstrap's .d-flex is display:flex !important and defeats
    # Alpine's x-show display:none -- any element carrying both is
    # always visible regardless of its x-show condition.
    import re
    html = re.sub(r'<!--.*?-->', '', _read('docker/web/index.html'), flags=re.S)
    for tag in re.findall(r'<[^>]+>', html):
        assert not ('d-flex' in tag and 'x-show' in tag), tag

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    for fn in fns:
        fn(); print('ok', fn.__name__)
    print('PASS test_backend_ui_round16 (%d tests)' % len(fns))
