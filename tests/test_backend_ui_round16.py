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


def test_281_no_inline_styles_anywhere_in_index_html():
    # The page's own CSP is style-src 'self': inline style
    # attributes and Alpine :style bindings are refused by the
    # browser, so the elements they target render unstyled.
    import re
    html = re.sub(r'<!--.*?-->', '', _read('docker/web/index.html'), flags=re.S)
    assert 'style="' not in html
    assert ':style' not in html
    css = _read('docker/web/app.css')
    assert '.air-auth-card' in css  # the forced-change card width lives in the stylesheet now
    assert '<progress' in html and 'diskPct()' in html  # the disk bar is a native progress element


def test_282_users_table_formats_epoch_timestamps():
    html = _read('docker/web/index.html')
    assert 'x-text="fmtEpoch(u.created)"' in html
    assert "u.last_login ? fmtEpoch(u.last_login) : 'never'" in html
    assert 'x-text="u.created ||' not in html and 'x-text="u.last_login ||' not in html  # the raw bindings are gone


def test_283_bundle_jobs_template_security_toggles_prov_loadconfig():
    import re
    html = _read('docker/web/index.html'); js = _read('docker/web/app.js')
    # (a) the jobs x-for template has ONE root row; the error rides inside it
    m = re.search(r'<template x-for="r in pagedJobs\(\)"[^>]*>(.*?)</template>', html, re.S)
    assert m, 'jobs template missing'
    assert m.group(1).count('<tr') == 1 and 'x-text="r.error"' in m.group(1), m.group(1)[:160]
    # (b) the Security access card exposes the trust_proxy / cookie_secure toggles
    assert 'id="sec_proxy"' in html and 'x-model="proxyChoice"' in html
    assert 'id="sec_cookie"' in html and 'x-model="cookieChoice"' in html
    assert 'trust_proxy: this.proxyChoice' in js and 'cookie_secure: this.cookieChoice' in js
    assert 'this.proxyChoice = !!' in js and 'this.cookieChoice = !!' in js
    # (c) prov() joins lines WITHOUT escaping (its bindings are x-text; esc double-escapes)
    pm = re.search(r'function prov\(s\)\{[^}]+\}', js)
    assert pm and "' | '" in pm.group(0) and 'esc(' not in pm.group(0), pm.group(0) if pm else None
    # (d) loadConfig reads the defaulted rt object, never c.routing.* directly
    assert js.count('c.routing') == 1, js.count('c.routing')
    assert 'rt.layer_cost' in js and 'rt.deterministic' in js and 'rt.route_open_only' in js


def test_289_secload_fetches_in_parallel():
    import re
    js = _read('docker/web/app.js')
    m = re.search(r'async secLoad\(\) \{(.*?)\n    \},', js, re.S)
    assert m, 'secLoad not found'
    assert 'Promise.all' in m.group(1)  # the four independent fetches must not serialize

if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    for fn in fns:
        fn(); print('ok', fn.__name__)
    print('PASS test_backend_ui_round16 (%d tests)' % len(fns))
