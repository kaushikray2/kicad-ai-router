#!/bin/sh
# Copyright (C) 2026 SiliconBrane Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
#
# P2.7b (#248): build the native A* kernel next to the ai_router
# package (ai_router/_astar_kernel.so), where the ctypes binding
# looks first. The float discipline matters: the kernel must produce
# bit-identical costs to CPython doubles, so no fast-math and no
# FMA contraction of the g + step*fac accumulation.
set -e
cd "$(dirname "$0")/.."
CXX="${CXX:-g++}"
"$CXX" -O2 -std=c++17 -ffp-contract=off -fno-fast-math -fPIC -shared \
    native/astar_kernel.cpp -o ai_router/_astar_kernel.so
echo "built ai_router/_astar_kernel.so"
