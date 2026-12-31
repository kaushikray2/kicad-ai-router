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
"""Runs the programs a placement needs (placer, router, KiCad) and stops
the one that is running when the user stops the placement."""
import subprocess

from .. import child_registry
from ..child_registry import Cancelled, stopping


def run(cmd, timeout, env=None):
    """subprocess.run with the output captured as text."""
    return child_registry.run(cmd, timeout, capture_output=True, stdin=subprocess.DEVNULL, encoding='utf-8', errors='replace', env=env, **child_registry.spawn_kwargs())
