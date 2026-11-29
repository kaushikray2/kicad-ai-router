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

# Backend web UI — end-to-end tests (dev only)

`run_e2e.py` drives the real backend web UI in headless Chromium
against real `docker/server.py` subprocesses on temporary data
dirs: first-run setup, sign-in/out, login lockout, the settings
interlocks and save round-trip, role enforcement for viewer and
operator accounts, the jobs list and job detail (gate summary,
overrides, ledger, chunked log streaming, board preview), the
result download, the theme toggle, and the dashboard gate-trend
chart. Every run also refreshes the screenshots in
`docs/ui-screenshots/` (light + dark for every main view).

Playwright is a **development-only** dependency (Apache-2.0): it is
not in the shipped backend image, and the backend stays Python
standard library only. This directory is deliberately not named
`test_*`, so the backend pytest suite never collects it; CI runs
it as its own job (`.github/workflows/e2e.yml`).

```bash
pip install -r tests/e2e/requirements.txt
playwright install chromium
python3 tests/e2e/run_e2e.py   # exit 0 iff every scenario passes
```

The board-preview scenario accepts either outcome by design: the
rendered SVG where `kicad-cli` is on PATH (a dev box, the backend
image), or the UI's "Preview unavailable" fallback where it is not.
