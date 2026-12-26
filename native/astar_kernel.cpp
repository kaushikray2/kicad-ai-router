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
//
// #259: the search state no longer pays per-call O(cells)
// allocation/initialisation. dist/prev live in a thread_local,
// grow-only workspace validated by generation stamps, one stamp
// per 64-cell block: a call bumps the generation, and a block's
// dist/prev slice is initialised lazily the first time the call
// touches the block, so untouched regions cost nothing. (Per-cell
// stamps — in parallel arrays or interleaved in the cell record —
// measurably slowed the neighbour-probe path; the block stamp
// array is 64x smaller and stays cache-resident.) The goal set
// collapses to a uint64 layer mask when it is a single XY across
// layers (the only shape Grid.astar produces); multi-XY goal
// sets use per-cell generation stamps on a goal array. The open
// list's buffer is reused across calls via raw push_heap/pop_heap
// — the exact operations std::priority_queue performs — so the
// pop sequence is unchanged. None of this alters the semantics
// above; the identity battery is the proof.

#include <algorithm>
#include <climits>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace {

struct Entry {
    double f;
    double g;
    int l, j, i;
};

// The open list is a binary heap ordered so the front is the
// lexicographic MINIMUM of (f, g, l, j, i): with std::push_heap /
// std::pop_heap (and std::priority_queue, which performs exactly
// those operations) the front is the element no other element is
// "smaller" than per this comparator, i.e. the one for which
// comp(other, front) is never true — the minimum under the
// (f, g, l, j, i) order defined by the field comparisons below.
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

// ---- generation-stamped workspace (#259) ----
// Grow-only, thread_local. g_bstamp[b] == the current call's
// generation means block b's slice of g_dist/g_prev has been
// initialised by this call and its values are live; any other
// block reads as the Python search's defaults (dist 1e18, no
// prev). g_gstamp does the same job per-cell for the goal set on
// the multi-XY fallback path. g_heap is the open list's storage,
// cleared (not freed) at the start of every call.
constexpr std::size_t kBlockShift = 6;  // 64 cells per stamp
thread_local std::vector<double> g_dist;
thread_local std::vector<std::int32_t> g_prev;
thread_local std::vector<std::uint32_t> g_bstamp;
thread_local std::vector<std::uint32_t> g_gstamp;
thread_local std::uint32_t g_gen = 0;
thread_local std::vector<Entry> g_heap;
// Cells every workspace array is known to hold (#318). Set only
// after all of them have grown: a resize that throws part-way
// leaves the arrays at different sizes, and testing one array's
// size would then let the next call write past the others.
thread_local std::size_t g_ws_cells = 0;
constexpr std::size_t kKeepCells = std::size_t(1) << 23;  // ~8.4 M cells, ~135 MB

// Path of the most recent search on this thread: triples (l, j, i),
// start -> goal. Valid only when air_astar returned 1.
thread_local std::vector<int> g_path;

// Grow the workspace to `cells` if needed and hand out the fresh
// generation for a new call. Generation 0 is never handed out (it
// means "unstamped"); on the practically unreachable wraparound
// the stamp arrays are zeroed and counting restarts at 1, so a
// stale stamp can never alias the new call.
inline void ws_release() {
    g_ws_cells = 0;
    std::vector<double>().swap(g_dist);
    std::vector<std::int32_t>().swap(g_prev);
    std::vector<std::uint32_t>().swap(g_bstamp);
    std::vector<std::uint32_t>().swap(g_gstamp);
    std::vector<Entry>().swap(g_heap);
}

inline std::uint32_t ws_begin(std::size_t cells) {
    // Don't hold a huge window's memory through later small searches.
    if (g_ws_cells > kKeepCells && cells < g_ws_cells / 8) ws_release();
    if (cells > g_ws_cells) {
        g_dist.resize(cells);
        g_prev.resize(cells);
        g_bstamp.resize((cells + 63) >> kBlockShift, 0);
        g_gstamp.resize(cells, 0);
        g_ws_cells = cells;
    }
    if (g_gen == 0xFFFFFFFFu) {
        std::fill(g_bstamp.begin(), g_bstamp.end(), 0u);
        std::fill(g_gstamp.begin(), g_gstamp.end(), 0u);
        g_gen = 1;
    } else {
        ++g_gen;
    }
    return g_gen;
}

// dist_at / prev_at / touch are per-call lambdas inside air_astar
// over raw pointers bound on entry: reaching the thread_local
// vectors through the globals on every neighbour probe measurably
// slows the search (TLS + pointer reloads in the hot loop).

// blocked: nl*ny*nx bytes (C-order [l][j][i]); via_block: ny*nx bytes.
// starts / goals: n*3 ints (l, j, i). costfac: nl doubles (per-layer
// step factor, extra-layer unit cost already folded in by the
// caller). allowed: nl bytes (via-transition + travel mask).
// max_pops: -1 for no budget. On return 1, *out_dist is dist[found]
// and the path is available via air_astar_path().
// Returns 1 = found, 0 = no path (incl. max_pops abort), -1 = bad args.
int astar_impl(const unsigned char* blocked, const unsigned char* via_block,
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
    // Validate the goals and pick the goal representation (#259):
    // a single XY across layers (the only shape Grid.astar
    // produces) collapses to a layer mask on that XY; anything
    // else is stamped into the goal array below. Either way the
    // goal TEST is exactly "cell is in the caller's goal list".
    const int gj0 = goals[1], gi0 = goals[2];
    bool single_xy = true;
    for (int k = 0; k < n_goals; ++k) {
        int l = goals[3 * k], j = goals[3 * k + 1], i = goals[3 * k + 2];
        if (l < 0 || l >= nl || j < 0 || j >= ny || i < 0 || i >= nx) return -1;
        if (j != gj0 || i != gi0) single_xy = false;
    }
    const bool use_mask = single_xy && nl <= 64;
    std::uint64_t goal_mask = 0;
    if (use_mask) {
        for (int k = 0; k < n_goals; ++k)
            goal_mask |= std::uint64_t(1) << goals[3 * k];
    }
    const std::uint32_t gen = ws_begin(cells);
    double* dist = g_dist.data();
    std::int32_t* prev = g_prev.data();
    std::uint32_t* bstamp = g_bstamp.data();
    std::uint32_t* gstamp = g_gstamp.data();
    std::vector<Entry>& heap = g_heap;
    auto dist_at = [&](std::size_t c) -> double {
        return bstamp[c >> kBlockShift] == gen ? dist[c] : 1e18;
    };
    auto prev_at = [&](std::size_t c) -> std::int32_t {
        return bstamp[c >> kBlockShift] == gen ? prev[c] : -1;
    };
    // Make cell c writable by this call: if its block has not been
    // stamped with this call's generation yet, stamp it and
    // initialise the block's dist/prev slice to the defaults.
    // Cells already stamped by this call are untouched.
    auto touch = [&](std::size_t c) {
        std::size_t b = c >> kBlockShift;
        if (bstamp[b] == gen) return;
        bstamp[b] = gen;
        std::size_t lo = b << kBlockShift;
        std::size_t hi = lo + (std::size_t(1) << kBlockShift);
        if (hi > cells) hi = cells;
        std::fill(dist + lo, dist + hi, 1e18);
        std::fill(prev + lo, prev + hi, -1);
    };
    if (!use_mask) {
        for (int k = 0; k < n_goals; ++k)
            gstamp[idx(goals[3 * k], goals[3 * k + 1], goals[3 * k + 2])] = gen;
    }
    auto is_goal = [&](int l, int j, int i, std::size_t c) -> bool {
        if (use_mask)
            return j == gj0 && i == gi0 && ((goal_mask >> l) & std::uint64_t(1));
        return gstamp[c] == gen;
    };
    // Open list over the reused buffer. push_heap/pop_heap with
    // EntryMin are the operations std::priority_queue performs, so
    // the arrangement — and with distinct entries the pop sequence
    // — is identical to the fresh-queue version.
    heap.clear();
    auto heap_push = [&](const Entry& e) {
        heap.push_back(e);
        std::push_heap(heap.begin(), heap.end(), EntryMin());
    };
    for (int k = 0; k < n_starts; ++k) {
        int l = starts[3 * k], j = starts[3 * k + 1], i = starts[3 * k + 2];
        if (l < 0 || l >= nl || j < 0 || j >= ny || i < 0 || i >= nx) return -1;
        std::size_t c = idx(l, j, i);
        touch(c);
        dist[c] = 0.0;
        prev[c] = -1;  // a start ends every path reconstruction
        heap_push(Entry{heur(j, i, goal_j, goal_i), 0.0, l, j, i});
    }
    static const int DIRS[8][2] = {{1, 0}, {-1, 0}, {0, 1}, {0, -1},
                                   {1, 1}, {1, -1}, {-1, 1}, {-1, -1}};
    std::int64_t pops = 0;
    int found = -1;
    while (!heap.empty()) {
        std::pop_heap(heap.begin(), heap.end(), EntryMin());
        Entry cur = heap.back();
        heap.pop_back();
        ++pops;
        if (max_pops >= 0 && pops > max_pops) return 0;
        std::size_t ci = idx(cur.l, cur.j, cur.i);
        if (cur.g > dist_at(ci)) continue;
        if (is_goal(cur.l, cur.j, cur.i, ci)) { found = (int)ci; break; }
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
            if (nd < dist_at(ni_idx)) {
                touch(ni_idx);
                dist[ni_idx] = nd;
                prev[ni_idx] = (std::int32_t)ci;
                heap_push(Entry{nd + heur(nj, ni, goal_j, goal_i), nd, l, nj, ni});
            }
        }
        if (!via_block[(std::size_t)j * (std::size_t)nx + (std::size_t)i]) {
            for (int ol = 0; ol < nl; ++ol) {
                if (ol == l || !allowed[ol]) continue;
                std::size_t oi = idx(ol, j, i);
                if (blocked[oi]) continue;
                double nd = cur.g + 25.0;
                if (nd < dist_at(oi)) {
                    touch(oi);
                    dist[oi] = nd;
                    prev[oi] = (std::int32_t)ci;
                    heap_push(Entry{nd + heur(j, i, goal_j, goal_i), nd, ol, j, i});
                }
            }
        }
    }
    if (found < 0) return 0;
    g_path.clear();
    std::vector<int> rev;
    // Every cell on the chain was seeded or relaxed by THIS call
    // (its block carries this call's generation and its prev was
    // written by the call); the chain ends at a start, whose prev
    // is -1. prev_at's generation check is belt-and-braces: it
    // keeps a hypothetical broken chain from wandering into a
    // previous call's leftovers.
    for (int c = found; c >= 0; c = (int)prev_at((std::size_t)c))
        rev.push_back(c);
    for (auto it = rev.rbegin(); it != rev.rend(); ++it) {
        int c = *it;
        int l = (int)((std::size_t)c / layer_cells);
        int rem = (int)((std::size_t)c % layer_cells);
        g_path.push_back(l);
        g_path.push_back(rem / nx);
        g_path.push_back(rem % nx);
    }
    if (out_dist) *out_dist = dist_at((std::size_t)found);
    return 1;
}

}  // namespace

extern "C" {

// The exported entry point (#318): no C++ exception may cross into
// ctypes. Out of memory returns -2 with the workspace freed, and the
// caller runs the Python search.
int air_astar(const unsigned char* blocked, const unsigned char* via_block,
              int nl, int ny, int nx,
              const int* starts, int n_starts,
              const int* goals, int n_goals,
              int goal_j, int goal_i,
              const double* costfac, const unsigned char* allowed,
              std::int64_t max_pops,
              double* out_dist) {
    try {
        return astar_impl(blocked, via_block, nl, ny, nx, starts, n_starts,
                          goals, n_goals, goal_j, goal_i, costfac, allowed,
                          max_pops, out_dist);
    } catch (...) {
        ws_release();
        return -2;
    }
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

// ---- #259 phase 2: air_stamp_grid ----
// Rasterises a Grid's copper into blocked / via_block, replicating
// worker.Grid.build's stamp loops EXACTLY — same window arithmetic
// (int() truncation toward zero, same clamp order), same distance
// expressions in the same operation order, same strict < tests.
// Every stamp only SETS cells, so the output is the union over
// items and item order does not matter. All arithmetic is IEEE
// double with the build's float discipline (-ffp-contract=off, no
// fast-math). std::hypot / std::cos / std::sin agree with CPython's
// math module on glibc; elsewhere they can differ on exact ties, so
// the binding uses this stamper by default on glibc only (#318).

namespace {

struct StampCtx {
    int nx, ny, nl;
    double x0, y0, pitch, inf, via_r, clr_plan;
    const double* gx;
    const double* gy;
    unsigned char* blocked;  // nl*ny*nx
    unsigned char* via;      // ny*nx
};

inline double seg_pt(double px, double py, double x1, double y1, double x2, double y2) {
    double dx = x2 - x1, dy = y2 - y1;
    double L2 = dx * dx + dy * dy;
    if (L2 == 0) return std::hypot(px - x1, py - y1);
    double u = ((px - x1) * dx + (py - y1) * dy) / L2;
    u = std::max(0.0, std::min(1.0, u));
    return std::hypot(px - (x1 + u * dx), py - (y1 + u * dy));
}

// Window bounds exactly as the Python loops compute them:
// max(0, int((lo - X0) / PITCH)) .. min(N-1, int((hi - X0) / PITCH) + 1).
inline void stamp_window(const StampCtx& c, double lo_x, double hi_x, double lo_y, double hi_y,
                         int& i0, int& i1, int& j0, int& j1) {
    i0 = std::max(0, (int)((lo_x - c.x0) / c.pitch));
    i1 = std::min(c.nx - 1, (int)((hi_x - c.x0) / c.pitch) + 1);
    j0 = std::max(0, (int)((lo_y - c.y0) / c.pitch));
    j1 = std::min(c.ny - 1, (int)((hi_y - c.y0) / c.pitch) + 1);
}

inline void stamp_seg(const StampCtx& c, int li, double x1, double y1, double x2, double y2, double hr) {
    double rad = hr + c.inf;
    int i0, i1, j0, j1;
    stamp_window(c, std::min(x1, x2) - rad, std::max(x1, x2) + rad,
                    std::min(y1, y2) - rad, std::max(y1, y2) + rad, i0, i1, j0, j1);
    double radv = c.via_r + hr + c.clr_plan;
    std::size_t layer_off = (std::size_t)li * (std::size_t)c.ny * (std::size_t)c.nx;
    for (int j = j0; j <= j1; ++j) {
        for (int i = i0; i <= i1; ++i) {
            double d = seg_pt(c.gx[i], c.gy[j], x1, y1, x2, y2);
            if (d < rad) c.blocked[layer_off + (std::size_t)j * (std::size_t)c.nx + (std::size_t)i] = 1;
            if (d < radv) c.via[(std::size_t)j * (std::size_t)c.nx + (std::size_t)i] = 1;
        }
    }
}

inline void stamp_disc(const StampCtx& c, std::uint64_t mask, double cx, double cy, double r) {
    double rad = r + c.inf;
    double radv = r + c.via_r + c.clr_plan;
    double R = std::max(rad, radv);
    int i0, i1, j0, j1;
    stamp_window(c, cx - R, cx + R, cy - R, cy + R, i0, i1, j0, j1);
    for (int j = j0; j <= j1; ++j) {
        for (int i = i0; i <= i1; ++i) {
            double dd = std::hypot(c.gx[i] - cx, c.gy[j] - cy);
            if (dd < rad) {
                for (int li = 0; li < c.nl; ++li)
                    if ((mask >> li) & std::uint64_t(1))
                        c.blocked[((std::size_t)li * (std::size_t)c.ny + (std::size_t)j) * (std::size_t)c.nx + (std::size_t)i] = 1;
            }
            if (dd < radv) c.via[(std::size_t)j * (std::size_t)c.nx + (std::size_t)i] = 1;
        }
    }
}

inline bool in_poly(double px, double py, const double* pts, int n) {
    bool inside = false;
    for (int k = 0; k < n; ++k) {
        double x1 = pts[2 * k], y1 = pts[2 * k + 1];
        double x2 = pts[2 * ((k + 1) % n)], y2 = pts[2 * ((k + 1) % n) + 1];
        if ((y1 > py) != (y2 > py)) {
            if (px < x1 + (py - y1) * (x2 - x1) / (y2 - y1)) inside = !inside;
        }
    }
    return inside;
}

inline void stamp_poly(const StampCtx& c, const double* pts, int n, std::uint64_t mask,
                       bool no_tracks, bool no_vias) {
    if (n <= 0) return;
    double mnx = pts[0], mxx = pts[0], mny = pts[1], mxy = pts[1];
    for (int k = 1; k < n; ++k) {
        mnx = std::min(mnx, pts[2 * k]); mxx = std::max(mxx, pts[2 * k]);
        mny = std::min(mny, pts[2 * k + 1]); mxy = std::max(mxy, pts[2 * k + 1]);
    }
    int i0, i1, j0, j1;
    stamp_window(c, mnx, mxx, mny, mxy, i0, i1, j0, j1);
    for (int j = j0; j <= j1; ++j) {
        for (int i = i0; i <= i1; ++i) {
            if (!in_poly(c.gx[i], c.gy[j], pts, n)) continue;
            if (no_tracks) {
                for (int li = 0; li < c.nl; ++li)
                    if ((mask >> li) & std::uint64_t(1))
                        c.blocked[((std::size_t)li * (std::size_t)c.ny + (std::size_t)j) * (std::size_t)c.nx + (std::size_t)i] = 1;
            }
            if (no_vias) c.via[(std::size_t)j * (std::size_t)c.nx + (std::size_t)i] = 1;
        }
    }
}

inline void stamp_pad(const StampCtx& c, std::uint64_t mask, double cx, double cy, int kind,
                      double a, double bb, double rot, double cr) {
    double ext = std::hypot(a, bb);
    double rad = ext + c.inf;
    double radv = ext + c.via_r + c.clr_plan;
    double R = std::max(rad, radv);
    int i0, i1, j0, j1;
    stamp_window(c, cx - R, cx + R, cy - R, cy + R, i0, i1, j0, j1);
    double co = std::cos(rot), si = std::sin(rot);
    double vrad = c.via_r + c.clr_plan;
    for (int j = j0; j <= j1; ++j) {
        for (int i = i0; i <= i1; ++i) {
            double dx = c.gx[i] - cx, dy = c.gy[j] - cy;
            double lx = co * dx + si * dy;
            double ly = -si * dx + co * dy;
            double d;
            if (kind == 0) {
                d = std::hypot(lx, ly) - a;
            } else if (kind == 1) {
                if (a >= bb) d = std::hypot(std::max(std::fabs(lx) - (a - bb), 0.0), ly) - bb;
                else d = std::hypot(lx, std::max(std::fabs(ly) - (bb - a), 0.0)) - a;
            } else {
                double qx = std::fabs(lx) - (a - cr), qy = std::fabs(ly) - (bb - cr);
                d = std::hypot(std::max(qx, 0.0), std::max(qy, 0.0)) + std::min(std::max(qx, qy), 0.0) - cr;
            }
            if (d < c.inf) {
                for (int li = 0; li < c.nl; ++li)
                    if ((mask >> li) & std::uint64_t(1))
                        c.blocked[((std::size_t)li * (std::size_t)c.ny + (std::size_t)j) * (std::size_t)c.nx + (std::size_t)i] = 1;
            }
            if (d < vrad) c.via[(std::size_t)j * (std::size_t)c.nx + (std::size_t)i] = 1;
        }
    }
}

}  // namespace

extern "C" {

// #259 phase 2: rasterise one Grid.build item set into caller-
// owned, zero-initialised out_blocked (nl*ny*nx bytes) and
// out_via (ny*nx bytes). The caller (ai_router/astar_kernel.py)
// applies Grid.build's net filtering while flattening, so every
// item passed here is stamped unconditionally:
//   segs:  n_segs x (x1, y1, x2, y2, hr) doubles + per-seg layer
//   discs: n_discs x (cx, cy, r) doubles + per-disc layer mask
//   pads:  n_pads x (cx, cy, a, b, rot, cr) doubles + per-pad
//          kind (0 disc, 1 oval, 2 rect) + layer mask
//   polys: flat (x, y) point array + per-poly first/count/layer
//          mask/flags (bit0 = no_tracks, bit1 = no_vias)
// gx/gy are the grid's own coordinate arrays (the window bounds
// still use x0/y0/pitch, exactly as the Python loops do).
// Returns 1 on success, -1 on bad args.
int air_stamp_grid(int nx, int ny, int nl, double x0, double y0, double pitch,
                   double inf, double via_r, double clr_plan,
                   const double* gx, const double* gy,
                   const double* segs, const int* seg_layer, int n_segs,
                   const double* discs, const std::uint64_t* disc_mask, int n_discs,
                   const double* pads, const int* pad_kind, const std::uint64_t* pad_mask, int n_pads,
                   const double* poly_pts, const int* poly_first, const int* poly_count,
                   const std::uint64_t* poly_mask, const unsigned char* poly_flags, int n_polys,
                   unsigned char* out_blocked, unsigned char* out_via) {
    if (nx <= 0 || ny <= 0 || nl <= 0 || nl > 64 || !gx || !gy ||
        !out_blocked || !out_via)
        return -1;
    if ((n_segs > 0 && (!segs || !seg_layer)) ||
        (n_discs > 0 && (!discs || !disc_mask)) ||
        (n_pads > 0 && (!pads || !pad_kind || !pad_mask)) ||
        (n_polys > 0 && (!poly_pts || !poly_first || !poly_count || !poly_mask || !poly_flags)))
        return -1;
    StampCtx c{nx, ny, nl, x0, y0, pitch, inf, via_r, clr_plan, gx, gy, out_blocked, out_via};
    for (int k = 0; k < n_polys; ++k)
        stamp_poly(c, poly_pts + 2 * (std::size_t)poly_first[k], poly_count[k], poly_mask[k],
                   (poly_flags[k] & 1) != 0, (poly_flags[k] & 2) != 0);
    for (int k = 0; k < n_pads; ++k) {
        const double* p = pads + 6 * (std::size_t)k;
        stamp_pad(c, pad_mask[k], p[0], p[1], pad_kind[k], p[2], p[3], p[4], p[5]);
    }
    for (int k = 0; k < n_discs; ++k) {
        const double* d = discs + 3 * (std::size_t)k;
        stamp_disc(c, disc_mask[k], d[0], d[1], d[2]);
    }
    for (int k = 0; k < n_segs; ++k) {
        const double* s = segs + 5 * (std::size_t)k;
        stamp_seg(c, seg_layer[k], s[0], s[1], s[2], s[3], s[4]);
    }
    return 1;
}

}  // extern "C"
