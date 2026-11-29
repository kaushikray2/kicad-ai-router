<!--
Copyright (C) 2026 SiliconBrane Inc.

This file is part of KiCad AI Router.

KiCad AI Router is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

KiCad AI Router is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with KiCad AI Router. If not, see <https://www.gnu.org/licenses/>.

SPDX-License-Identifier: GPL-3.0-or-later
-->

# Third-party notices — backend web UI (docker/web/vendor/)

Every file below is vendored into this repository and served by the
backend itself: the web UI makes no external network requests at
runtime (no CDN, no web fonts; the system font stack is used). All
licenses are MIT, compatible with GPL-3.0-or-later. Each library's
LICENSE file is kept beside the code under `vendor/<lib>/`.

## Bootstrap — 5.3.8 — MIT

- Upstream: https://github.com/twbs/bootstrap/releases/tag/v5.3.8
  (release asset `bootstrap-5.3.8-dist.zip`,
  sha256 3258c873cbcb1e2d81f4374afea2ea6437d9eee9077041073fd81dd579c5ba6b)
- `vendor/bootstrap/css/bootstrap.min.css`
  sha256 d85327d99c7a3ee1f9b5d0500d1370acea3ad2db39c163c2f51f232baedbdede
- `vendor/bootstrap/js/bootstrap.bundle.min.js`
  sha256 e4fd49181388c48ec5040bd3fe66f57c29c8e67fcd8502b3354b96ec7ab47cc7
- `vendor/bootstrap/LICENSE` (from the v5.3.8 tag)
  sha256 4620c84ad5ce8602ff65640ed6b7c8b78ebb9e036584f0ebc1ccc88206a4bb51

## Bootstrap Icons — 1.13.1 — MIT

- Upstream: https://github.com/twbs/icons/releases/tag/v1.13.1
  (release asset `bootstrap-icons-1.13.1.zip`,
  sha256 999021e12fab5c9ede5e4e7072eb176122be798b2f99195acf5dda47aef8fc93)
- Only the individual SVG files the UI uses are vendored (under
  `vendor/bootstrap-icons/svg/`); the icon font is NOT used, so the
  UI ships no web fonts at all. Each file is byte-identical to the
  same-named file in the release zip.
- `vendor/bootstrap-icons/LICENSE` (from the v1.13.1 tag)
  sha256 0fb3e11bd57e896c5a512afd64864d28a37de45d19835016c87ca1ad19ead969

| File | sha256 |
|---|---|
| svg/arrow-clockwise.svg | 63a5cf9bd5c8e6b73ce6030a1c812a09ab97be8b1ff5aa0d5b33751bc415170c |
| svg/box-arrow-right.svg | a1ec3378190a414029563bd1326d8de6d3c587326cd506b78d30c5c059cb9107 |
| svg/check-circle-fill.svg | f6f5d971091787219c4226c5bf68a6ebd4d976c91bd90fc52ba3b422589b2dc8 |
| svg/clipboard2-check.svg | 337b9628f35bbd9fa1a7a50e45cd255e7329b67cb53cfeb9a5707b86f4deadcf |
| svg/cpu.svg | 28ccf2342246d2d5e28b8f637bebcb801165c4cb43770aaf6ee6672cb6c941ce |
| svg/download.svg | ef82782835351c43f0e41025888b00459268a767113d33524d4f8fbfe8008c16 |
| svg/exclamation-triangle-fill.svg | 3677ae9c1f8e2fc3d95f71384bf417d9dc3af79007e363f3e0ccef2218fff290 |
| svg/floppy.svg | ed367911d2b6318d540aa51e77fb2b88f5b849a6d014908ef651277663611258 |
| svg/gear.svg | 0f480fcb1400c05fe3eb44006e3effd5d4c6c35402b045f8fa5529afc033b62a |
| svg/house.svg | 81a689b3f1b0722f5168e97041dbe9b7da8cb61024c7b850dfc9f0683820fc19 |
| svg/info-circle.svg | 94836458bf63431ff37c41dedc6818270fd7ec72a9fb2da917ef2d00968f97ca |
| svg/key.svg | e5868b2fe51cd7f673effd5248e36f89b07b6b6d2d116f6c97b7a36e75dfebde |
| svg/list-ul.svg | 9934cbd5cc63ece4b6536cb80e0ddf8c7e768787a4f1f6948b9e636900e9b865 |
| svg/lock.svg | fdc28b9250b7220b36bc267c65c49d3cbdbee78b8758052c20379742179cfe50 |
| svg/moon-stars.svg | a0f0b6e4ff0a84c4375716afc0975bf8a518956676eeabc485b5092f93e2b858 |
| svg/person-circle.svg | a485181163a8c91cd1c387d5ae73fe8fd3f84d9c8c5f43c291847f31bb89ee53 |
| svg/play-fill.svg | ae8baa815c8aa11eed60d41beb8e62b9a51cab620d3264707979e118ca576498 |
| svg/search.svg | dd6f471f48724227dfde72d6253a98023d4b734d06b90a3d932cf698e3aaa1c9 |
| svg/shield-lock.svg | 324147b00dff65505f7b65b671a31656216158f7111f1d59feaf34f2dd9b489d |
| svg/speedometer2.svg | aa49f93d592c5938b9395ea8bae7a56d313f4333634daa9d9b4fc6428546f73a |
| svg/sun.svg | 72be1ffbedea58a5cf68b136627439b42c26643765f230fc807496998ed2141d |
| svg/x-circle-fill.svg | d3dc741f18531d0973ec7346a855e36989d3f908c938bfb04f4cf0d212be1e72 |
| svg/x-lg.svg | 5ac6965c9989afaad195dc0fe739bd7443a7e94e52f8530b9b7d664d20c5d9e5 |

## Alpine.js (CSP build) — 3.17.5 — MIT

- Upstream: https://registry.npmjs.org/@alpinejs/csp/-/csp-3.17.5.tgz
  (npm package `@alpinejs/csp` 3.17.5,
  sha256 42256e7e7bc4226fac5b97f41e65fc0fcb0a657a70fd503aad8165470761af4c)
- `vendor/alpinejs/alpine.min.js` (= the tarball's `package/dist/cdn.min.js`)
  sha256 48c170c92032e527cbae71b8ce75cf1f96ca06fa869a6120ef0fe438d8e92c36
- `vendor/alpinejs/LICENSE` (from the alpinejs/alpine v3.17.5 tag;
  the `@alpinejs/csp` tarball ships no LICENSE file)
  sha256 08b7502da6e7aa1d0bbdc97d220fbf669b9366c61bd0f072238283c89bc4773a
- Why the CSP build: the standard Alpine.js build compiles template
  expressions with `new Function` (eval), which the UI's own
  Content-Security-Policy (`script-src 'self'`, no `'unsafe-eval'`)
  forbids — in a real browser the app could not evaluate a single
  binding (found by the Phase 4 Playwright e2e: every data-driven
  scenario failed while the API-level tests stayed green). The CSP
  build parses expressions instead of evaluating them, so the
  strict policy stands unchanged. Template expressions must stay
  inside the CSP parser's grammar: no `??` operator and no globals
  such as `Object`/`JSON` — those live in `app.js` component
  methods (`nn()`, `ovCount()`, `ledgerJson()`).

## Chart.js — 4.4.7 — MIT

- Upstream: https://registry.npmjs.org/chart.js/-/chart.js-4.4.7.tgz
  (npm package `chart.js` 4.4.7,
  sha256 af01b7afdbb70017c079b0dc78ef883f860d28fa2644ed78906a39090d07134f)
- `vendor/chartjs/chart.umd.js` (= the tarball's `package/dist/chart.umd.js`;
  the 4.x npm tarball ships no separate minified UMD build)
  sha256 2812cb8825fdc57469eb2f7bb055e9429244e599920511ee477e828499b632cb
- `vendor/chartjs/LICENSE` (the tarball's `package/LICENSE.md`)
  sha256 41a84aa2caba645f966a18d9c2056b73e6d3a81d80bc0046bc0011a2634d4cce
