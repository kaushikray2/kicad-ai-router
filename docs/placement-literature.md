# Placement: what the published work says, and what it changes here

Checked 2026-12-27 for Phase 3. "Read" means the full paper was read; anything else is marked.

## Published work

| Work | Method | What it reports | Weak points for our use |
|---|---|---|---|
| NS-Place, ASP-DAC 2022 (read) [1] | Gradient placement that keeps the areas of different nets apart, then exact legalisation | 14 boards, FreeRouting: about 80 % fewer rule violations plus unrouted nets than the manual layouts, 20 % less estimated wire length | Loses on its fullest small board (PCB2, 0.79 full). Two later papers that re-ran it got poor routing |
| Cypress, ISPD 2025 (read) [2] | GPU gradient placement: wire length, density, crossings of pin-to-pin lines, rotation | 10 small boards cut out of commercial designs, FreeRouting, two layers: 100 % routed. Best of 30 parameter trials per board | Human layouts route 98.5 % or more on nine of the ten, so the set is easy. Argues with an example that RUDY misjudges boards. No escape room round chips, no part heights |
| HiePlace, TCAD 2026 (read) [3] | The parts that belong to a chip's outer pins are placed round it first, in an order that avoids crossings, then the rest | 19 boards, lower wire length and fewer crossings than two baselines | Nothing is routed; the authors name a routing check as the main missing piece |
| OmniLayout, 2026 preprint (main results read) [4] | Independent comparison on real open-hardware boards, routed with FreeRouting | Nets routed: human 100 %, Quilter 84 %, Chen et al. 62 %, Cypress 33 %, SA-PCB 25 %, NS-Place 23 % | Made to test language models; the placers were run by the authors of the comparison |
| Chen et al., DAC 2025 (abstract only) [5] | Global placement with real pad-to-pad clearances | Second-best placer in [4] | Not read in full |
| RL_PCB, DATE 2024 (abstract only) [6] | Reinforcement learning | 17 to 21 % less routed wire than simulated annealing | Wire length only |
| GRADPlace, 2026 preprint (introduction read) [7] | Chip placement that follows the router's own routes | 2.6 to 3.4 times fewer violations than two recent placers | Chips, not boards |

Three points hold across them:

1. No paper shows an automatic placer matching human layouts on real, whole boards under an independent test. Our exit asks for more than has been published.
2. Wire length, crossings and congestion are stand-ins. The papers disagree on which one is right, and the results of [1] and [2] did not carry over to the boards of [4].
3. In [4] the placer that did best, Quilter, has a router in its loop. [7] moves chips the same way, and [3] names it as the next step.

## Our own numbers

Dev boards, KiCad 10.0.9, router phase-4-end, 600 s test route, one try, placer settings before any tuning, plugin 1df6568 (records: ML350 `agent-runs/phase3-place`, `cross.json`). The same 21 boards on both sides:

| | Human | Ours |
|---|--:|--:|
| Crossings of the signal airwires | 2913 | 2392 |
| Signal airwire length | 25.6 m | 21.9 m |
| Signal connections routed | 97.9 % | 95.2 % |

- **Ours is better on both estimates and still routes worse.** Where the two sides differ, fewer crossings goes with fewer open connections on 7 boards and with more on 7.
- **Seven settings of the estimates gave no clear winner** on six hard boards. Taking the best of the seven by routing left 99 open against 213 for the average setting (240 s routes). This is what choosing by routing is worth before any part is moved for it.
- The engine's `closure` mode, which moves parts next to failed connections and keeps what routes more, cut 58 open to 32 on 14 human-placed boards at equal route effort (TraceMaker `docs/04-placement.md` section 11). On our automatic placements it did little: 106 open before, 102 after, over six hard boards, most of it on one board (about 20 minutes a board on one core). It is not built into the flow.

### What the failures were (2026-12-27)

Most open connections on the hard boards ended at one main chip. On four of the six, parts stood within 2 mm straight in front of its signal pins: 0 to 5 pins in the human layouts, 10 to 21 in ours. The free space round a big chip had left out the chip's whole group of parts, and connector pins coming through from the other side were not seen.

Now only the parts tied to a chip's supply pins may come near, and they keep a distance too. Connections left open by the 600 s test route, six hard boards (mlab, juniper, harmalkar, zl2brg, ThePurple, RWeick), KiCad 10.0.9, router phase-4-end:

| Placement | Open, one number per try |
|---|---|
| Human | 42 |
| Before | 128, 117, 114, 107, 106 |
| Clear zone x 1, own parts 1.2 mm away | 90, 92 |
| Clear zone x 2, own parts 1.2 mm away | 105, 84 |
| Clear zone x 2, own parts 2 mm away (**the default now**) | 79, 87 |

The spread between tries is wide, so the last three rows are close to each other; all three are better than before. On most of these boards the capacitors end up about as far from their chip as in the human layouts. RWeick (four chips on shared address and data buses) did not improve: 31 and 36 open against 18.

## What stays and what changes

- **Stays:** grouping parts with their chip, distances and rooms as constraints, simulated annealing with crossings in the cost, the audit and DRC gate, and the benchmark against human layouts.
- **Changes:** no more tuning of estimate weights; routing chooses among more candidates and then drives the moves. The Python annealer is no longer the automatic fallback.
- **Done:** the way out of a chip's pins is kept clear (above), the simple form of [3]. Ordering a chip's own parts by its pins stays in reserve.

## Sources

1. C.-K. Cheng, C.-T. Ho, C. Holtz, "Net Separation-Oriented Printed Circuit Board Placement via Margin Maximization", ASP-DAC 2022. <https://arxiv.org/abs/2210.14259>
2. N. Zhang et al., "Cypress: VLSI-Inspired PCB Placement with GPU Acceleration", ISPD 2025. <https://doi.org/10.1145/3698364.3705346>
3. S. Li et al., "HiePlace: Efficient Hierarchical PCB Placement", IEEE TCAD 45(1), 2026. <https://doi.org/10.1109/TCAD.2025.3580511>
4. T. Lu et al., "OmniLayout: A Schematic-Coupled Multimodal Benchmark for Constraint-Aware Geometric Reasoning in PCB Layout", 2026. <https://arxiv.org/abs/2607.03261>
5. Y.-J. Chen et al., "Clearance-Constrained PCB Global Placement with Heterogeneous Components", DAC 2025.
6. L. Vassallo, J. Bajada, "Learning Circuit Placement Techniques Through Reinforcement Learning with Adaptive Rewards", DATE 2024. <https://github.com/LukeVassallo/RL_PCB>
7. X. Shen et al., "GRADPlace: Geometry-Based Routing-Augmented Differentiable Placement for Routability Optimization", 2026. <https://arxiv.org/abs/2611.27287>
