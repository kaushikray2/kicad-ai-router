# Phase 1 item 3 — wider A/B follow-up analysis (owner request, 2026-12-08)

Measurement lane only. No plugin code changes, no production touches, held-out
boards untouched. Sources: the series record RESULTS-WIDEAB.md (sha256
6806f25f...), harvest.json, census.json and the delivered job ledgers under
runs/ in this directory; the #315 record (agent-runs/fix-315/RESULTS-315.md);
and six new arm-B repeat runs (item 3) under repeats/ with their census under
repeats-census/ (repeats-census.json). All numbers below are read from those
records; the only new runs are the item 3 repeats.

## Item 1 — the copper +11, broken down

Per-board copper deltas (B minus A, independent kicad-cli census of the
delivered boards; census totals reconcile exactly with the series record:
A 1,976, B 1,987, +11):

| board | A | B | delta |
|---|---|---|---|
| ANYB0DYTH3R3_OnBoard__4 | 64 | 64 | 0 |
| RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0 | 38 | 38 | 0 |
| SK21_TemperatureMonitor__0 | 16 | 15 | -1 |
| Seborah_FF1__0 | 0 | 0 | 0 |
| SpaceTeam_EDU_RASPI_HATS__0 | 27 | 27 | 0 |
| ThePurpleOne_volumer__1 | 16 | 16 | 0 |
| dbeinder_han-mosquito__1 | 143 | 143 | 0 |
| e3w2q_Kasumigasane-keypad__0 | 199 | 199 | 0 |
| gabrielpgagne_imu-geolocator-hw__0 | 31 | 31 | 0 |
| harmalkar_satellite-prototype__2 | 286 | 291 | +5 |
| homerow-ca_Contra__0 | 155 | 155 | 0 |
| jamesturton_bose-qc35-usb-c__0 | 34 | 34 | 0 |
| mathias_swept-crkbd__1 | 30 | 30 | 0 |
| mlab-modules_PROGLOG01__0 | 114 | 116 | +2 |
| ondras12345_CNC__0 | 0 | 0 | 0 |
| screwbreaker_ScartPCB__0 | 4 | 4 | 0 |
| sfast_ovc__7 | 210 | 213 | +3 |
| spectrumero_filestick__0 | 3 | 4 | +1 |
| the-flame-trench_Singularity__3 | 495 | 495 | 0 |
| wyager_vumeter__0 | 26 | 27 | +1 |
| zl2brg_ZLPLL__0 | 78 | 78 | 0 |
| znuh_co2mon__0 | 7 | 7 | 0 |
| **total** | **1,976** | **1,987** | **+11** |

Split by DRC violation type (series totals, B minus A):

| type | A | B | delta |
|---|---|---|---|
| via_dangling | 243 | 253 | +10 |
| solder_mask_bridge | 388 | 390 | +2 |
| track_dangling | 0 | 1 | +1 |
| drill_out_of_range | 373 | 372 | -1 |
| via_diameter | 364 | 363 | -1 |
| annular_width | 108 | 108 | 0 |
| clearance | 183 | 183 | 0 |
| copper_edge_clearance | 239 | 239 | 0 |
| hole_clearance | 17 | 17 | 0 |
| hole_to_hole | 61 | 61 | 0 |

Per-board, per-type (only nonzero entries): harmalkar via_dangling +7,
drill_out_of_range -1, via_diameter -1 (net +5); sfast_ovc__7 via_dangling
+3; mlab-modules_PROGLOG01__0 solder_mask_bridge +2; spectrumero_filestick__0
via_dangling +1; wyager_vumeter__0 track_dangling +1; SK21 via_dangling -1.

**Verdict: concentrated, not spread.** 16 of 22 boards have a copper delta of
exactly zero. One violation type, via_dangling, carries +10 of the +11; two
boards (harmalkar +7 and sfast_ovc__7 +3) carry all of that gross positive
via_dangling delta. The remainder is +2 solder_mask_bridge on a single board
(mlab), +1 track_dangling on vumeter, +1 via_dangling on spectrumero, offset
by -1 on SK21 and -1/-1 drill/diameter on harmalkar. In words: under
phase-4-end the delivered boards keep a few more dangling vias, on two boards
in particular; every clearance-class type is flat.

## Item 2 — ThePurpleOne_volumer__1, named case

Final unconnected items (census DRC on the delivered boards):

- Arm A (2): +3V3 (U2 pad 44 to pad 43, a pour split) and /SWD (U2.25 to J1.1).
- Arm B (3): GND (USB1 pad 12 to the GND zone), /rp2040/QSPI_CLK (U1.6 to
  U2.52), /SWCLK (U2.24 to J2.1).

The extra split under B is the **GND pour split at USB1 pad 12**: the pad
sits on a FRONT pour island that reaches no part of the GND zone fill (the
census item pairs "Pad 12 [GND] of USB1" against "Zone [GND] on FRONT, BACK
and GND, priority 0").

Engine-vs-finisher attribution (arm B delivered job ai-route-20261206-134453):
the engine leg's route.json reports 83/85 connections routed with exactly two
open connections, /rp2040/QSPI_CLK (out_of_budget) and /SWCLK (boxed_in).
GND is not among them — the engine counted every GND connection as routed.
Yet the first gate run on the engine's own output board, after zone refill
(gate-002), already shows a five-pad GND cluster stranded from the zone:
U3 pad C, C14.2, U6 pad C, C21.2 and USB1.12. The finishing stages reconnected
four of the five; USB1.12 was still stranded at the final gate (gate-008) and
in the delivered board. This is the juniper class exactly: the engine leg
routes the net, the refill geometry leaves a pad island split from the pour,
and the finisher does not close it. It is not an engine open, and no finishing
stage removed copper to cause it.

The other two B opens are engine-attributable and were never recovered by the
finisher (QSPI_CLK, SWCLK). The +1 net arithmetic for B: +1 GND (pour split,
this case), +1 QSPI_CLK (A's engine routed it; B's left it out_of_budget),
+1 SWCLK (both engines left it boxed_in; A's finisher closed it, B's did
not), -1 +3V3 and -1 /SWD (A left both open; B closed both). Carried as a
named case next to juniper. No routing change.

## Item 3 — noise floor: is the +11 real or run-to-run noise?

Existing evidence first. (a) The #315 record's main-vs-main control on
wyager_vumeter__0 (one of the 22 boards): two runs of identical code produced
different delivered bytes (9f83ecc5... vs 157c8502...) with identical gate
triples — copper 26 on every run. Bytes vary; triples did not. (b) The series
data itself contains no same-arm repeats: the extra ai-route job dirs inside
several run dirs are the pipeline's internal layer-law candidate jobs of a
single run (verified on harmalkar arm B, where the run log shows candidate
keys A (4, 3, 297, ...) vs B (1, 1, 291, ...) with B kept) — not independent
repeats.

New evidence: two repeats of arm B on three of the 22 boards, same protocol,
staging, container and HOME configuration as the series, serial on the ML350
(scripts/run_repeats.sh; repeats.log). Boards chosen to span the delta:
sfast_ovc__7 (B-worse on copper, +3), SK21_TemperatureMonitor__0 (B-better,
-1), homerow-ca_Contra__0 (tied, 0). Results (final board sha256; census
copper by the same kicad-cli method as the series census):

| board | series B | repeat r1 | repeat r2 | copper (series/r1/r2) |
|---|---|---|---|
| SK21_TemperatureMonitor__0 | d8b0732e... | d8b0732e... | d8b0732e... | 15 / 15 / 15 |
| homerow-ca_Contra__0 | 153d64ee... | 153d64ee... | 153d64ee... | 155 / 155 / 155 |
| sfast_ovc__7 | 1db713ff... | e3dbe4c6... | fc99bf57... | 213 / 213 / 213 |

SK21 and homerow reproduce byte-identically across all three runs. sfast
produces three different byte strings across the three runs, but identical
gate triples and an identical census in every run (copper 213, of which
via_dangling 45, unconnected 0, vias 204) — the same byte-level
nondeterminism class as the vumeter control, with zero count variation.

**Verdict: the +11 is a real difference, not noise, on this evidence.** The
measured noise floor for copper counts is zero on every probed board,
including sfast, whose +3 is part of the +11: each arm-B copper count
reproduced exactly in three independent runs. Byte-identity is not the
pipeline's invariant (sfast, vumeter), but gate triples and copper counts
are what the A/B compares, and those reproduced. One caveat, stated plainly:
harmalkar, the largest single contributor (+5, of which via_dangling +7),
was not repeated — its ~4-hour wall time put it outside this pass, and its
engine legs self-report time_limited with deterministic=false. The other
via_dangling carrier probed (sfast, +3 of the +10 type total) reproduced
exactly; nothing in the repeat evidence suggests a per-board copper noise
of the size needed (±11 series-wide) to explain the delta away.

## Item 4 — wall time: engine vs plugin (+4,037 s, +4.3%)

From the existing ledgers only. Method: engine time is the sum of the
delivered jobs' route.json "seconds" in harvest.json; charged work is the
same jobs' sum_work_total_exp. Wall is the series wall per run invocation,
which also covers the pipeline's internal candidate jobs and all finishing
stages, so wall minus delivered-engine time is the plugin-side remainder
(finishing stages, gate DRC runs, candidate jobs, workers).

| | A (phase-2-end) | B (phase-4-end) | delta |
|---|---|---|---|
| wall (s) | 92,840 | 96,877 | +4,037 |
| engine seconds, delivered jobs (s) | 17,051 | 17,257 | +206 (+1.2%) |
| charged work (expansions) | 4,668,169,414 | 4,649,478,754 | -0.4% |
| plugin-side remainder (s) | 75,789 | 79,620 | +3,831 (+5.1%) |

**The +4.3% is not spent inside the engine.** Engine seconds rise only
+206 s (5% of the wall delta) and charged work is flat (-0.4%): the two
engines did the same amount of search. 95% of the delta is on the plugin
side. Inside the delivered jobs' ledgers (per-step intervals between ledger
entries; coverage is partial — ledger sums are 47,693 s of A's wall and
54,339 s of B's), the gate step (kicad-cli DRC gate evaluations) is the
largest timed component and grows the most: A 35,488 s over 324 gate calls,
B 41,242 s over 326 calls, +5,754 s — more than the whole plugin-side delta,
with the other ledger steps netting negative (route step +685 s, heal
+199 s, finish_leg -15 s). So the growth sits in gate DRC evaluations on
the boards B produces, partly offset by small savings elsewhere.

Boards where the split is unusual:

- harmalkar_satellite-prototype__2: wall +3,050 s, of which engine +157 s;
  its ledger gate time grows +2,742 s. This one board is 76% of the series
  wall delta.
- ThePurpleOne_volumer__1: wall +1,336 s, engine +138 s; ledger gate time
  +2,301 s (other steps net negative) — B's extra split net kept the
  finishing stages, and their gates, working longer.
- the-flame-trench_Singularity__3: wall +1,104 s with engine +0 s; gate
  +665 s, heal +199 s, finish_leg +85 s.
- spectrumero_filestick__0 runs the other way: wall -1,365 s with engine
  +11 s — arm A's invocation spent far longer outside its delivered job's
  engine leg (internal candidates and finishing), a reminder that the
  plugin-side remainder is board- and run-specific, not a uniform tax.

## Provenance

- Series record: RESULTS-WIDEAB.md in this directory, sha256
  6806f25fb039694c651a4dbad0665f8232197779b7d23d373795d6ed284f610a.
- Repeat runs: repeats/ and repeats-census.json in this directory;
  driver scripts/run_repeats.sh, census scripts/census_repeats.py.
- Plan update: PR #354 (branch plan-item3-wideab) adds the wider A/B status
  entry to docs/programme-plan.md; held for the owner's merge word.
