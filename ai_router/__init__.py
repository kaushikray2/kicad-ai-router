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

# #140 (B14): importing this package for its modules (backend
# jobs, tests, tooling) must not run the GUI plugin registration
# -- in a headless context the plugin import can fail outright
# (no wx), which used to take every engineered module down with
# it.  Under KiCad's plugin loader the registration below runs
# exactly as before.
# KiCad 11 starts ipc/main.py instead, and there is nothing to register.
import os

if not os.environ.get('AIR_IPC'):
    try:
        from .ai_router_plugin import AIRouterPlugin
        import wx
        _plugin = AIRouterPlugin()
        # #260: register only while a wx application is running.
        # Inside KiCad's PCB Editor (the ActionPlugin host) that is
        # KiCad's own app and register() is safe. In KiCad's
        # standalone headless Python (CLI scripts, the Windows test
        # interpreter) pcbnew/wx import fine -- no ImportError --
        # but no app exists, and register() hits KiCad's PgmOrNull()
        # assert in register_action(): stderr text on wxGTK, a
        # modal dialog that hangs the process on wxMSW. The wx
        # import sits inside this try so a missing wx still lands
        # in the ImportError path below; GetApp() is a plain getter
        # and cannot throw once wx imported. Construction stays
        # unconditional: defaults() only sets attributes (assert-
        # free headless), and the LoadPlugins harness behaviour
        # the PCM entrypoint test asserts is unchanged.
        if wx.GetApp() is not None:
            _plugin.register()
    except Exception as e:
        # v1.11.1 (#76): outside KiCad's Python (unit tests, CI, backend
        # tooling) pcbnew/wx are absent -- the package's pure-Python
        # modules must stay importable. Inside KiCad the import succeeds
        # and the plugin registers exactly as before.
        # v1.11.5 (#123): but SAY so -- a genuinely missing module (e.g.
        # a PCM zip that does not ship one) used to make the plugin
        # vanish from the toolbar with no message anywhere.
        print('ai_router: plugin not registered (%r)' % (e,))
