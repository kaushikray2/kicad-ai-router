# Phase 1 Item 3 — Wider Engine Adoption A/B (measurement lane)

Lane: measurement only (no AI Router code changes, no production changes).
Date: 2026-12-05 (runs below). Host: ML350 (192.168.1.192), one run at a
time, serial. Production backends (ML350 :8731, zorinbox-1 :8732) untouched.
Held-out exam boards not touched: every board below is split=train in
dataset-v3/split.json, selected beyond the copper-tally / Step 1 set of 7.

Driver: identical shape to Step 1 (RESULTS-ITEM3-STEP1.md, whose ADOPT
conclusion this lane tests on a wider sample): plugin worktree at
origin/main aada014, run_headless.py BOARD auto, container
ai-router-backend:1.12.5-p3 (KiCad 10.0.8 / pcbnew). Per-arm HOME configs
contain ONLY the arm engine path; every other setting = shipped defaults
(work 40,000,000 for both arms — Step 1's calibration finding: the shipped
40M was already v2-calibrated, so B@40M is the reach-equivalent arm; no
recalibration). Prepared inputs produced by bench_harness prep (the
pipeline's own worker strip), cached by source hash and staged once;
both arms of a board route the byte-identical prepared input (sha256 in
the board table). Gate = the delivered job's final pipeline gate;
census = independent kicad-cli DRC (--refill-zones, FAULT classes only)
plus a pcbnew via count on the delivered board. Peak memory = the run
container's cgroup v2 memory.peak, polled every 1 s while the container
runs (the cgroup is destroyed when the container exits; memory.peak is
a cumulative maximum, so the in-life samples capture the peak of the
whole container: server + worker + engine children; the idle container
baseline is ~40 MB).

Timing integrity: the #313 implementation lane shares this host. Before
every timed run the driver waits for a quiet window (bounded polling,
60 s interval, 3600 s cap): no running container other than the standing
services and this lane's own, no pytest process visible on the host,
and 1-minute load average < 2.0. QUIET lines in progress.log record the
waited time for every run; load at each run start is logged as in Step 1.

## Pin hash check

TraceMaker tag phase-4-end = commit a013f365683a14db9162172552e0315bb930fece.
Arm B binary (engines/tracemaker-phase4end, the Step 1 copy) sha256
17bd40107b51d084dd4aa338d05133ff3097d77d5a3c9bba22d5b6e3214974b2 — exactly
the tasked pin hash, verified before any run: PASS.
Arm A binary (engines/tracemaker-phase2end) sha256
58cbaa3eeb7049b0c9a7be2da7d7909948bb1d6310e5b5096651e40efd6d933b — the
phase-2-end pin of Step 1 and of the current plugin pin.

## Board set (22 train boards beyond the tally 7)

Selection rule: dataset-v3 train split only; the tally 7 (lc-clock,
STM32-RF, piano, juniper, mengxyz, pocket-reform, bitaxe) excluded;
strata spread (10 A / 1 B / 11 C — stratum B has only two train boards,
one of them a 4.8 MB outlier left out on wall-time risk); source sizes
0.22-2.0 MB, plus e3w2q_Kasumigasane-keypad__0 (10.1 MB, the largest
board ever submitted to the production backend) included deliberately
as the peak-memory probe and run last. Run order = table order
(arm A then arm B per board).

| # | board | stratum | source bytes | prepared sha256 |
|---|---|---|---|---|

| 1 | Seborah_FF1__0 | C | 223398 | bee1ada97cf85bc3d1d8e98417e6872095612980c9ab00ec444e85dee6997e99 |
| 2 | jamesturton_bose-qc35-usb-c__0 | A | 344983 | 06900267bcafe5403f64d98c945318af36cbfb49971684568250c94864e4aab8 |
| 3 | RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0 | C | 324649 | e5ea7cb32325c6e5085d84a977b13c2ae3476fe9b2315752ad8ea62818c12774 |
| 4 | dbeinder_han-mosquito__1 | A | 386410 | 3f38624a5777cad9fe10719d289abe296d5a6f949919e0c4c0d7d141c632cc62 |
| 5 | SK21_TemperatureMonitor__0 | C | 382027 | 705065a45c1a7999e4141042dd89410f5fa565701fa733fb392b867ee94fd6fc |
| 6 | gabrielpgagne_imu-geolocator-hw__0 | A | 417876 | a0d2ac40fff8d1b96d94f301cb0344903719d03f415dd9b390b12e6f67e2bb81 |
| 7 | wyager_vumeter__0 | C | 438067 | fcb0466f9cab43015c0d5fbef00c329528ba0b43ecc60967f7660d22103a93be |
| 8 | screwbreaker_ScartPCB__0 | A | 505508 | ed1a111c7342015f1178a7938c9587b8f0a981c93d5fbd913621d2db83a969cf |
| 9 | homerow-ca_Contra__0 | C | 523724 | ae1ca64ae1d0cc1683ef969c217800a3e1d36b0c7d3892d58c14675292344fb4 |
| 10 | ondras12345_CNC__0 | C | 536787 | d4fede909ace6401e51287255a416da0cc55e8c6a83401a0ad61ae717edd8828 |
| 11 | zl2brg_ZLPLL__0 | A | 566412 | c1bc2b3def98c3d61024bd3fb7ea12b8f1160ec2f838b2ed2ecf3f17301fa771 |
| 12 | sfast_ovc__7 | A | 584666 | fbd30b46d8eeaa8bfb741d6721901f9168f7db6c2801e9d5e562e6ca15ab8287 |
| 13 | mlab-modules_PROGLOG01__0 | C | 623143 | c755af00689512f75ce72e0b77a07852724463733d7593046aa738589872dc9a |
| 14 | ThePurpleOne_volumer__1 | A | 653660 | 1598b89063a90018b85784d341af9ceed580f9d26fe7b145e6d11ee38fa474fd |
| 15 | SpaceTeam_EDU_RASPI_HATS__0 | A | 686107 | 76e9da9e43234abbe7a3b58e578d9131dc27d5e426672cad2fe0bcef173c488d |
| 16 | mathias_swept-crkbd__1 | C | 695240 | 0fe1e8c9c36adf01598ccfb2799f6a245bb7b7152956fe24be3784f6ea1e204b |
| 17 | the-flame-trench_Singularity__3 | B | 958985 | 722eed9e046a57ffbf138865b6205ce66c3f50629c741ca06a5a51531ad60384 |
| 18 | harmalkar_satellite-prototype__2 | A | 1009514 | 4b8c2709eb0d12e8c668aa6d8048995098e7ca1e74077467d354f0322e0168d5 |
| 19 | znuh_co2mon__0 | C | 1232374 | ecbf166157d141e2b25b1804213eb20d8e369014b79cee0a4f5f4ffda565ffb3 |
| 20 | ANYB0DYTH3R3_OnBoard__4 | C | 1396210 | 310e9a91f0365ffc7ecc28654e4f478274ec69d6f928c960f76f38ee9e1e1e16 |
| 21 | spectrumero_filestick__0 | A | 2009183 | 61b1131aef85a1a3cded02b9e1909eb0e2b68433d222041a75f3f2897d59300b |
| 22 | e3w2q_Kasumigasane-keypad__0 | C | 10113374 | a8a8e4601f084a02f1ddf7f8d7f93b88797e904f5b9831b78abff4ee99a0205f |

## Driver validation (not part of the set)

- mapone arm A: gate 0/0/0, census vias 6, wall 42s — Step 1 gave 0/0/0 in both arms (6 vias A, 4 vias B).
- mapone arm B: gate 0/0/0, census vias 4, wall 44s — Step 1 gave 0/0/0 in both arms (6 vias A, 4 vias B).

## Per-board results

Gate = unconnected / splits / copper from the delivered job's final gate; census = independent kicad-cli DRC (FAULT total / unconnected items) on the zone-refilled delivered board; vias = pcbnew via count on the delivered board; peak = container cgroup memory.peak. Completion % per board = 100 x (1 - final unc / base unc).

| board | arm | base unc | final unc | splits | copper (gate) | census DRC | census unc | completion % | vias | wall s | peak GiB | work.total | engine exit_reason |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Seborah_FF1__0 | A | 52 | 0 | 0 | 0 | 0 | 0 | 100.00 | 30 | 64 | 2.34 | 19162581 | — |
| Seborah_FF1__0 | B | 52 | 0 | 0 | 0 | 0 | 0 | 100.00 | 30 | 51 | 2.32 | 17145064 | complete |
| jamesturton_bose-qc35-usb-c__0 | A | 55 | 8 | 8 | 34 | 34 | 8 | 85.45 | 25 | 5609 | 1.51 | 939153687 | — |
| jamesturton_bose-qc35-usb-c__0 | B | 55 | 8 | 8 | 34 | 34 | 8 | 85.45 | 27 | 5659 | 1.56 | 577704792 | open_connections |
| RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0 | A | 214 | 12 | 10 | 38 | 38 | 12 | 94.39 | 400 | 3447 | 4.63 | 595519982 | — |
| RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0 | B | 214 | 12 | 10 | 38 | 38 | 12 | 94.39 | 400 | 3472 | 4.24 | 595519982 | open_connections |
| dbeinder_han-mosquito__1 | A | 106 | 7 | 6 | 143 | 143 | 7 | 93.40 | 130 | 7773 | 2.14 | 807102792 | — |
| dbeinder_han-mosquito__1 | B | 106 | 7 | 6 | 143 | 143 | 7 | 93.40 | 130 | 7724 | 2.00 | 807103005 | open_connections |
| SK21_TemperatureMonitor__0 | A | 106 | 0 | 0 | 16 | 16 | 0 | 100.00 | 63 | 58 | 2.70 | 13001007 | — |
| SK21_TemperatureMonitor__0 | B | 106 | 0 | 0 | 15 | 15 | 0 | 100.00 | 59 | 58 | 2.91 | 15756463 | complete |
| gabrielpgagne_imu-geolocator-hw__0 | A | 85 | 0 | 0 | 31 | 31 | 0 | 100.00 | 89 | 250 | 1.95 | 35490578 | — |
| gabrielpgagne_imu-geolocator-hw__0 | B | 85 | 0 | 0 | 31 | 31 | 0 | 100.00 | 87 | 365 | 1.80 | 31208799 | unconnected_after_refill |
| wyager_vumeter__0 | A | 71 | 0 | 0 | 26 | 26 | 0 | 100.00 | 29 | 199 | 2.30 | 37561253 | — |
| wyager_vumeter__0 | B | 71 | 0 | 0 | 27 | 27 | 0 | 100.00 | 27 | 165 | 2.36 | 35989598 | complete |
| screwbreaker_ScartPCB__0 | A | 66 | 0 | 0 | 4 | 4 | 0 | 100.00 | 53 | 106 | 0.96 | 2253397 | — |
| screwbreaker_ScartPCB__0 | B | 66 | 0 | 0 | 4 | 4 | 0 | 100.00 | 53 | 106 | 0.94 | 2166256 | unconnected_after_refill |
| homerow-ca_Contra__0 | A | 154 | 0 | 0 | 155 | 155 | 0 | 100.00 | 7 | 76 | 5.00 | 60771772 | — |
| homerow-ca_Contra__0 | B | 154 | 0 | 0 | 155 | 155 | 0 | 100.00 | 7 | 74 | 5.77 | 7292823 | complete |
| ondras12345_CNC__0 | A | 249 | 0 | 0 | 0 | 0 | 0 | 100.00 | 24 | 61 | 2.16 | 59762292 | — |
| ondras12345_CNC__0 | B | 249 | 0 | 0 | 0 | 0 | 0 | 100.00 | 21 | 62 | 2.30 | 31129190 | complete |
| zl2brg_ZLPLL__0 | A | 146 | 1 | 1 | 78 | 78 | 1 | 99.32 | 323 | 4312 | 4.07 | 230232289 | — |
| zl2brg_ZLPLL__0 | B | 146 | 1 | 1 | 78 | 78 | 1 | 99.32 | 323 | 4230 | 4.25 | 230232289 | open_connections |
| sfast_ovc__7 | A | 198 | 0 | 0 | 210 | 210 | 0 | 100.00 | 208 | 601 | 5.43 | 23033366 | — |
| sfast_ovc__7 | B | 198 | 0 | 0 | 213 | 213 | 0 | 100.00 | 204 | 537 | 5.51 | 20464333 | unconnected_after_refill |
| mlab-modules_PROGLOG01__0 | A | 126 | 0 | 0 | 114 | 114 | 0 | 100.00 | 69 | 1316 | 2.54 | 86801696 | — |
| mlab-modules_PROGLOG01__0 | B | 126 | 0 | 0 | 116 | 116 | 0 | 100.00 | 70 | 1303 | 2.51 | 86596475 | unconnected_after_refill |
| ThePurpleOne_volumer__1 | A | 84 | 2 | 2 | 16 | 16 | 2 | 97.62 | 83 | 10744 | 6.78 | 375747635 | — |
| ThePurpleOne_volumer__1 | B | 84 | 3 | 3 | 16 | 16 | 3 | 96.43 | 65 | 12080 | 6.48 | 768448389 | open_connections |
| SpaceTeam_EDU_RASPI_HATS__0 | A | 64 | 1 | 1 | 27 | 27 | 1 | 98.44 | 30 | 2438 | 2.60 | 840410065 | — |
| SpaceTeam_EDU_RASPI_HATS__0 | B | 64 | 1 | 1 | 27 | 27 | 1 | 98.44 | 30 | 2412 | 2.64 | 856211619 | open_connections |
| mathias_swept-crkbd__1 | A | 194 | 0 | 0 | 30 | 30 | 0 | 100.00 | 35 | 82 | 6.66 | 59699586 | — |
| mathias_swept-crkbd__1 | B | 194 | 0 | 0 | 30 | 30 | 0 | 100.00 | 32 | 84 | 4.61 | 15473138 | complete |
| the-flame-trench_Singularity__3 | A | 486 | 44 | 30 | 495 | 495 | 44 | 90.95 | 588 | 41991 | 5.22 | 110399784 | — |
| the-flame-trench_Singularity__3 | B | 486 | 44 | 30 | 495 | 495 | 44 | 90.95 | 588 | 43095 | 5.20 | 110399784 | open_connections |
| harmalkar_satellite-prototype__2 | A | 164 | 2 | 2 | 286 | 286 | 2 | 98.78 | 242 | 11243 | 2.99 | 205179721 | — |
| harmalkar_satellite-prototype__2 | B | 164 | 1 | 1 | 291 | 291 | 1 | 99.39 | 225 | 14293 | 3.13 | 291885000 | open_connections |
| znuh_co2mon__0 | A | 98 | 0 | 0 | 7 | 7 | 0 | 100.00 | 211 | 204 | 1.93 | 48446960 | — |
| znuh_co2mon__0 | B | 98 | 0 | 0 | 7 | 7 | 0 | 100.00 | 210 | 204 | 1.97 | 43396477 | complete |
| ANYB0DYTH3R3_OnBoard__4 | A | 266 | 0 | 0 | 64 | 64 | 0 | 100.00 | 226 | 130 | 9.89 | 52959518 | — |
| ANYB0DYTH3R3_OnBoard__4 | B | 266 | 0 | 0 | 64 | 64 | 0 | 100.00 | 215 | 132 | 9.80 | 54623596 | complete |
| spectrumero_filestick__0 | A | 147 | 0 | 0 | 3 | 3 | 0 | 100.00 | 38 | 1859 | 5.99 | 18359635 | — |
| spectrumero_filestick__0 | B | 147 | 0 | 0 | 4 | 4 | 0 | 100.00 | 31 | 494 | 5.90 | 15023768 | unconnected_after_refill |
| e3w2q_Kasumigasane-keypad__0 | A | 99 | 0 | 0 | 199 | 199 | 0 | 100.00 | 43 | 277 | 20.48 | 47119818 | — |
| e3w2q_Kasumigasane-keypad__0 | B | 99 | 0 | 0 | 199 | 199 | 0 | 100.00 | 46 | 277 | 17.29 | 35707914 | complete |

## Set totals

| arm | unc | splits | copper | vias | wall s | completion % |
|---|---|---|---|---|---|---|
| A (phase-2-end @ 40M) | 77 | 60 | 1976 | 2946 | 92840 | 97.62 |
| B (phase-4-end @ 40M) | 77 | 60 | 1987 | 2880 | 96877 | 97.62 |

Step 1's tally-7 totals for reference: A 14 unc / 10 splits / 355 copper / 849 vias / 10,722 s / 98.13% completion; B 10 / 9 / 355 / 846 / 11,248 s / 98.66%.

## Cross-validation

The independent census agrees with the pipeline final gates exactly on all 44 delivered boards (every copper count and every unconnected count).

## Boards that get WORSE under B (named, with reasons)

- **jamesturton_bose-qc35-usb-c__0** — vias 27 vs A 25 (+2) with the gate otherwise not better
- **wyager_vumeter__0** — copper +1 (census class deltas B-A: track_dangling +1)
- **sfast_ovc__7** — copper +3, accounted for by extra dangling vias (census class deltas: via_dangling +3)
- **mlab-modules_PROGLOG01__0** — copper +2 (census class deltas B-A: solder_mask_bridge +2); vias 70 vs A 69 (+1) with the gate otherwise not better
- **ThePurpleOne_volumer__1** — unconnected regression (final unc 3 vs A 2); engine-leg completion A 92.94 / B 97.65, exit_reasons A None / B open_connections — see the delivered jobs' ledgers; splits 3 vs A 2 (new split pour nets ['GND']; new split signal nets ['/SWCLK', '/rp2040/QSPI_CLK'])
- **harmalkar_satellite-prototype__2** — copper +5, accounted for by extra dangling vias (census class deltas: via_dangling +7, drill_out_of_range -1, via_diameter -1)
- **spectrumero_filestick__0** — copper +1, accounted for by extra dangling vias (census class deltas: via_dangling +1)
- **e3w2q_Kasumigasane-keypad__0** — vias 46 vs A 43 (+3) with the gate otherwise not better

Wall-time regressions without gate regressions (cost, not correctness):

- gabrielpgagne_imu-geolocator-hw__0: wall 365s vs A 250s (+46%), gate triple and vias not worse

## Peak memory

Method: the run container's cgroup v2 memory.peak, polled every 1 s while the container runs (idle container baseline ~40 MB, included). Per arm over the 22 boards:

- Arm A: max 20.48 GiB, median 2.84 GiB, min 0.96 GiB
- Arm B: max 17.29 GiB, median 3.02 GiB, min 0.94 GiB
- Largest single job: e3w2q_Kasumigasane-keypad__0 (arm A) at 20.48 GiB.

## Timing integrity record

Quiet-window gate waited a total of 7680 s across 48 run starts (per-run QUIET lines in progress.log); every run start logged its load average. No timed run was started while a foreign container or a pytest process was active.

## Proposal

Step 1's exit criterion (B gate triples equal or better than A on set totals) is NOT met on this wider 22-board sample (unc 77 vs 77, splits 60 vs 60, copper 1987 vs 1976; completion 97.62% vs 97.62%). The wider sample therefore does NOT confirm Step 1's ADOPT conclusion as it stands; the named per-board regressions above are the evidence the owner needs for the production decision after Step 2.

## Caveats

- One run per arm per board (the protocol is deterministic: fixed prepared inputs; Step 1's arm A reproduced the tally finals exactly on 6/6 boards as the repeatability evidence).
- #70 caveat (nothing-to-route boards): any board whose base unconnected is 0 had nothing to route; its stitch counts are not reconciled against the output board, per the phase-4-end handoff note.
- Charged-work sums (work.total) cover the delivered job's route.json files, the tally/Step 1 convention; arm A emits no work_accounting_version key, arm B emits 2.
