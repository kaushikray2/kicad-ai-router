// Copyright (C) 2026 SiliconBrane Inc.
//
// This file is part of KiCad AI Router.
//
// KiCad AI Router is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// KiCad AI Router is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
// GNU General Public License for more details.
//
// You should have received a copy of the GNU General Public License
// along with KiCad AI Router. If not, see <https://www.gnu.org/licenses/>.
//
// SPDX-License-Identifier: GPL-3.0-or-later
//
// P2.7b (#248): native 3D grid A* replicating ai_router worker
// Grid.astar's semantics EXACTLY — same pop order, same costs, same
// path out for the same grid in. The Python implementation remains
// the reference and the fallback; this kernel is a pure accelerator.
//
// Semantics replicated (see agent notes / worker.py Grid.astar):
//  - nodes (layer, j, i); octile heuristic with the truncated
//    constants 1.41421356 / 0.41421356 (NOT sqrt(2));
//  - open-list entries ordered lexicographically by (f, g, li, j, i),
//    matching heapq on (f, g, node) tuples — entries are pairwise
//    distinct, so the pop sequence is the unique multiset minimum;
//  - pops counted on every pop; max_pops abort checked before the
//    staleness and goal tests, returning "no path" like Python;
//  - 8 planar neighbours in Python's fixed order, diagonal
//    corner-cut guard, source-layer cost factor, via cost 25.0 to
//    any allowed layer at the same (j, i) when via_block is clear;
//  - relaxation only on strict improvement (nd < dist, default
//    dist 1e18), prev recorded at relaxation time.
// All arithmetic is IEEE double in Python's operation order; build
// with -ffp-contract=off and no fast-math (see native/build.sh).

#include <climits>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <queue>
#include <vector>

namespace {

struct Entry {
    double f;
    double g;
    int l, j, i;
};

// std::priority_queue puts the "largest" (per Compare) on top; this
// comparator makes top() the lexicographic MINIMUM of (f, g, l, j, i).
struct EntryMin {
    bool operator()(const Entry& a, const Entry& b) const {
        if (a.f != b.f) return a.f > b.f;
        if (a.g != b.g) return a.g > b.g;
        if (a.l != b.l) return a.l > b.l;
        if (a.j != b.j) return a.j > b.j;
        return a.i > b.i;
    }
};

inline double heur(int j, int i, int gj, int gi) {
    int dx = i > gi ? i - gi : gi - i;
    int dy = j > gj ? j - gj : gj - j;
    int mx = dx > dy ? dx : dy;
    int mn = dx > dy ? dy : dx;
    return (double)mx + 0.41421356 * (double)mn;
}

// Path of the most recent search on this thread: triples (l, j, i),
// start -> goal. Valid only when air_astar returned 1.
thread_local std::vector<int> g_path;

}  // namespace

extern "C" {

// blocked: nl*ny*nx bytes (C-order [l][j][i]); via_block: ny*nx bytes.
// starts / goals: n*3 ints (l, j, i). costfac: nl doubles (per-layer
// step factor, extra-layer unit cost already folded in by the
// caller). allowed: nl bytes (via-transition + travel mask).
// max_pops: -1 for no budget. On return 1, *out_dist is dist[found]
// and the path is available via air_astar_path().
// Returns 1 = found, 0 = no path (incl. max_pops abort), -1 = bad args.
int air_astar(const unsigned char* blocked, const unsigned char* via_block,
              int nl, int ny, int nx,
              const int* starts, int n_starts,
              const int* goals, int n_goals,
              int goal_j, int goal_i,
              const double* costfac, const unsigned char* allowed,
              std::int64_t max_pops,
              double* out_dist) {
    if (!blocked || !via_block || !starts || !goals || !costfac || !allowed ||
        nl <= 0 || ny <= 0 || nx <= 0 || n_starts <= 0 || n_goals <= 0)
        return -1;
    const std::size_t layer_cells = (std::size_t)ny * (std::size_t)nx;
    const std::size_t cells = (std::size_t)nl * layer_cells;
    // #255(b): prev[] entries are int cell indices; a grid whose
    // cell count exceeds INT_MAX cannot be represented -- fail
    // soft (the caller falls back to the Python search).
    if (cells > (std::size_t)INT_MAX)
        return -1;
    auto idx = [&](int l, int j, int i) -> std::size_t {
        return (std::size_t)l * layer_cells + (std::size_t)j * (std::size_t)nx + (std::size_t)i;
    };
    std::vector<double> dist(cells, 1e18);
    std::vector<int> prev(cells, -1);
    std::vector<unsigned char> is_goal(cells, 0);
    for (int k = 0; k < n_goals; ++k) {
        int l = goals[3 * k], j = goals[3 * k + 1], i = goals[3 * k + 2];
        if (l < 0 || l >= nl || j < 0 || j >= ny || i < 0 || i >= nx) return -1;
        is_goal[idx(l, j, i)] = 1;
    }
    std::priority_queue<Entry, std::vector<Entry>, EntryMin> pq;
    for (int k = 0; k < n_starts; ++k) {
        int l = starts[3 * k], j = starts[3 * k + 1], i = starts[3 * k + 2];
        if (l < 0 || l >= nl || j < 0 || j >= ny || i < 0 || i >= nx) return -1;
        dist[idx(l, j, i)] = 0.0;
        pq.push(Entry{heur(j, i, goal_j, goal_i), 0.0, l, j, i});
    }
    static const int DIRS[8][2] = {{1, 0}, {-1, 0}, {0, 1}, {0, -1},
                                   {1, 1}, {1, -1}, {-1, 1}, {-1, -1}};
    std::int64_t pops = 0;
    int found = -1;
    while (!pq.empty()) {
        Entry cur = pq.top();
        pq.pop();
        ++pops;
        if (max_pops >= 0 && pops > max_pops) return 0;
        std::size_t ci = idx(cur.l, cur.j, cur.i);
        if (cur.g > dist[ci]) continue;
        if (is_goal[ci]) { found = (int)ci; break; }
        const int l = cur.l, j = cur.j, i = cur.i;
        const double fac = costfac[l];
        for (const auto& d : DIRS) {
            int nj = j + d[0], ni = i + d[1];
            if (nj < 0 || nj >= ny || ni < 0 || ni >= nx) continue;
            std::size_t ni_idx = idx(l, nj, ni);
            if (blocked[ni_idx]) continue;
            if (d[0] != 0 && d[1] != 0 &&
                (blocked[idx(l, j + d[0], i)] || blocked[idx(l, j, i + d[1])]))
                continue;
            double step = (d[0] != 0 && d[1] != 0) ? 1.41421356 : 1.0;
            double nd = cur.g + step * fac;
            if (nd < dist[ni_idx]) {
                dist[ni_idx] = nd;
                prev[ni_idx] = (int)ci;
                pq.push(Entry{nd + heur(nj, ni, goal_j, goal_i), nd, l, nj, ni});
            }
        }
        if (!via_block[(std::size_t)j * (std::size_t)nx + (std::size_t)i]) {
            for (int ol = 0; ol < nl; ++ol) {
                if (ol == l || !allowed[ol]) continue;
                std::size_t oi = idx(ol, j, i);
                if (blocked[oi]) continue;
                double nd = cur.g + 25.0;
                if (nd < dist[oi]) {
                    dist[oi] = nd;
                    prev[oi] = (int)ci;
                    pq.push(Entry{nd + heur(j, i, goal_j, goal_i), nd, ol, j, i});
                }
            }
        }
    }
    if (found < 0) return 0;
    g_path.clear();
    std::vector<int> rev;
    for (int c = found; c >= 0; c = prev[(std::size_t)c]) rev.push_back(c);
    for (auto it = rev.rbegin(); it != rev.rend(); ++it) {
        int c = *it;
        int l = (int)((std::size_t)c / layer_cells);
        int rem = (int)((std::size_t)c % layer_cells);
        g_path.push_back(l);
        g_path.push_back(rem / nx);
        g_path.push_back(rem % nx);
    }
    if (out_dist) *out_dist = dist[(std::size_t)found];
    return 1;
}

// Copies the path left by the last air_astar call (triples l, j, i)
// into out (cap triples). Returns the path length in triples, or -1
// if cap is too small / no path is stored.
int air_astar_path(int* out, int cap) {
    int n = (int)(g_path.size() / 3);
    if (!out) return n;  // length query
    if (cap < n) return -1;
    for (std::size_t k = 0; k < g_path.size(); ++k) out[k] = g_path[k];
    return n;
}

}  // extern "C"
