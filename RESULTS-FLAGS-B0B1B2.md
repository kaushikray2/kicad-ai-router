# Phase 1 item 3 - flag measurement B0 / B1 / B2 (RESULTS-FLAGS-B0B1B2)

Measurement only; no product code changes. Run on the ML350 (192.168.1.192), serial, one run at a time behind the harness quiet gate. Question set by the owner after Step 2 merged: with the phase-4-end engine held fixed, what do the two opt-in engine flags --finish-rip-walls and --pair-negotiate buy, measured on the wideab board set under KiCad 10.0.9 - and did the move from the 10.0.8 series (plugin aada014) to the 10.0.9 series (plugin 370b329) move the B0 baseline?

## Errata (2026-12-18, owner-directed)

Applied the same day on the records-b0b1b2 branch; the agent-runs original carries identical text.

1. **Run return codes.** The Setup section as first written said "every run rc=0". Wrong: 66 of the 69 series runs have driver rc=0; the three Singularity runs (B0, B1, B2) have driver rc=124 - the `timeout 21600` wrapper in scripts/run_flags.sh - at walls of 44,848 / 44,608 / 44,754 s. Each still delivered a complete job (final gate and census on the delivered board), so the triples are complete-job results. Why the wrapper fired at ~44.7 ks rather than 21,600 s, and whether anything after delivery was cut off, is not recorded. Full treatment: RESULTS-FLAGS-DETAILS.md, correction 1. The Setup line is corrected in place.
2. **Attribution.** The comparison section below originally framed the B0-vs-10.0.8 differences as a KiCad-bump question. The two series differ in plugin as well as KiCad: RESULTS-WIDEAB ran plugin aada014 under KiCad 10.0.8; this series ran plugin 370b329 under KiCad 10.0.9; #315 (tabu key, yield retry) and #316 (per-fault census, connectivity guard, stage budget) are among the plugin commits between them. The splits change (60 -> 67) cannot be assigned to the KiCad bump - the plugin changes are an equally open cause. Also, per the owner: B0 and B1 delivered identical triples on all 23 boards and B1 was a no-op, which is close to a repeat and argues against run-to-run noise; and the jamesturton movement is not established run-to-run variation (B0/B1 byte-identical there; it moved only under B2, where the flag also changed). The affected verdicts are rewritten in that sense.

## Setup (all verified before the series started)

- **KiCad 10.0.9** - image ai-router-backend:356-kicad-10.0.9 for every run and for the census DRC.
- **Plugin tree: origin/main 370b329f3b1f6acdce72d2ce8877f6df9ac99e9e** (Step 2 merged, PR #360) at phase1-item3/plugin on the ML350; git rev-parse HEAD re-checked at record time.
- **Engine: TraceMaker phase-4-end at 40M work**, binary sha256 17bd40107b51d084dd4aa338d05133ff3097d77d5a3c9bba22d5b6e3214974b2 - verified against the pin before the series and again at record time (exact match both times).
- **Boards:** the same 22 dev/train boards as RESULTS-WIDEAB, identical prepared inputs (driver assert mode: every staged input sha256 equals the series prep record), **plus juniper** (juniper-garden_twig_temp_humidity_sensor__1, staged input sha256 c83f4b7c3c9cc824e0bd190180835a5ad02cddc1d387e5909a9fda1d24a258b1, byte-identical to the Step 1 staged input) as a named case in all three configurations. The .kicad_pro sidecars were staged beside the boards, as in the wideab series. Held-out boards untouched.
- **Configurations** (separate config homes phase1-item3/home-b0, home-b1, home-b2, each a copy of the wideab arm-B home): B0 = both flags off (the shipped defaults); B1 = finish_rip_walls true only; B2 = pair_negotiate true only.
- **Pre-flight ON for every run:** through the image entrypoint, asserting the engine binary exists at the configured path and the loaded flag values match the config (b0 False/False, b1 True/False, b2 False/True); a failure aborts the run before timing. No PREFLIGHT-FAIL, ABORT or QUIET-TIMEOUT occurred anywhere in the series.
- **Quiet gate** before every timed run (no foreign run container, no pytest process, load1 below 2.0). One standing exception, recorded: the idle local registry container air-local-registry (registry:2 on 127.0.0.1:5000, about 0% CPU, about 27 MiB) sits on the driver STANDING list; the load and pytest checks still gate real compute contention.
- **Series window:** smoke 2026-12-15 04:21 UTC; series 2026-12-15 04:35 UTC to SERIES-DONE 2026-12-18 11:29 UTC (progress log clock is UTC). 69 series runs + 3 smoke runs; 66 of the 69 series runs have driver rc=0 - the three Singularity runs are rc=124 and delivered complete jobs (errata note 1 above); all 3 smoke runs are rc=0. Driver scripts/run_flags.sh with resume-skip; progress log flags/progress.log; walls and cgroup memory peaks come from that log.
- **Instruments:** final gate = last gate record in the delivered job ledger (the job named by the RESULT final_board line in run.log). Vias and fault counts = the independent census (kicad-cli DRC with zone refill on each delivered board, same image, sidecar staged; scripts/census_flags.py, results in flags/census.json). Per-run harvest in flags/harvest.json (scripts/harvest_flags.py).

## Flag-reach audit (the Step 2 validity check - PASS on all 72 runs)

For every run, every job ledger in the run dir was checked for engine_flags_ignored records, and every route.json leg for the flag names in run.options:

- engine_flags_ignored: **empty in all 72 runs** - no ledger record of that step exists anywhere in the flags tree, and no run record lists an ignored flag. Nothing was silently dropped by the capability probe.
- Series legs (29 route.jsons per configuration; most boards run one engine leg, the rest are variant/race legs):
  - B0: 29 legs, **0** with --finish-rip-walls, **0** with --pair-negotiate - both flags absent from argv, as required.
  - B1: 29 legs, **29** with --finish-rip-walls, 0 with --pair-negotiate.
  - B2: 29 legs, **29** with --pair-negotiate, 0 with --finish-rip-walls.
- Smoke (mapone x 3, run before the series): all three configs delivered the identical board sha256 2bb6cbd0cde1fe2362f7c2c9ced5931a96ae3c216aec28b1a954cf63693ba4f1 (the known phase-4-end mapone delivery), gate 0/0/0 with 4 vias; the B1 leg argv carried --finish-rip-walls, the B2 leg argv carried --pair-negotiate, B0 neither.

## Totals - 22 wideab boards (juniper excluded here; it is reported as its own case below)

| config | completion % | unconnected | splits | copper | vias (census) | via_dangling | wall s | engine s | peak max GiB | peak median GiB |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 flags off (10.0.9) | 97.65 | 76 | 67 | 1989 | 2893 | 261 | 93364 | 17122 | 17.31 | 3.05 |
| B1 --finish-rip-walls | 97.65 | 76 | 67 | 1989 | 2893 | 261 | 93305 | 17155 | 17.31 | 2.95 |
| B2 --pair-negotiate | 97.68 | 75 | 66 | 1989 | 2889 | 261 | 93310 | 17129 | 17.31 | 2.95 |
| wideab arm B (10.0.8) | 97.62 | 77 | 60 | 1987 | 2880 | 253 | 96877 | - | 17.29 | - |

23-board totals (juniper included): B0 unc 77, splits 68, copper 2022, vias 3020, via_dangling 263, wall 93677 s; B1 unc 77, splits 68, copper 2022, vias 3020, via_dangling 263, wall 93623 s; B2 unc 76, splits 67, copper 2022, vias 3019, via_dangling 263, wall 93955 s.

Census unconnected totals equal the gate unconnected totals on every one of the 69 runs (no mismatches) - the two instruments agree throughout.

## exit_reason tally (ledger route records, all job dirs in each run; Step 2 wiring)

- B0: complete x9, open_connections x56, unconnected_after_refill x12 (total 77 legs)
- B1: complete x9, open_connections x56, unconnected_after_refill x12 (total 77 legs)
- B2: complete x9, open_connections x56, unconnected_after_refill x12 (total 77 legs)

The tally is identical in all three configurations - neither flag changed how any leg ended.

## Per-board results (all 23 boards x 3 configurations)

Gate columns are unconnected / splits signal / splits pour / copper from the final gate record of the delivered job; vias and via_dangling are census counts on the delivered board; wall and peak are from the progress log.

| board | cfg | unc | splits sig | splits pour | copper | vias (census) | via_dangling | wall s | peak GiB | delivered sha256 (12) |
|---|---|---|---|---|---|---|---|---|---|---|
| ANYB0DYTH3R3_OnBoard__4 | B0 | 0 | 0 | 0 | 64 | 215 | 62 | 124 | 9.83 | 8486922131c8 |
| ANYB0DYTH3R3_OnBoard__4 | B1 | 0 | 0 | 0 | 64 | 215 | 62 | 124 | 9.92 | 8486922131c8 |
| ANYB0DYTH3R3_OnBoard__4 | B2 | 0 | 0 | 0 | 64 | 215 | 62 | 123 | 9.82 | 8486922131c8 |
| RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0 | B0 | 13 | 11 | 0 | 38 | 409 | 0 | 3572 | 4.23 | d17dc6573b57 |
| RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0 | B1 | 13 | 11 | 0 | 38 | 409 | 0 | 3577 | 4.16 | b307b2da02d2 |
| RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0 | B2 | 13 | 11 | 0 | 38 | 409 | 0 | 3568 | 4.11 | df24586cc4a9 |
| SK21_TemperatureMonitor__0 | B0 | 0 | 0 | 0 | 15 | 59 | 15 | 60 | 3.11 | d8b0732ecebf |
| SK21_TemperatureMonitor__0 | B1 | 0 | 0 | 0 | 15 | 59 | 15 | 59 | 2.88 | d8b0732ecebf |
| SK21_TemperatureMonitor__0 | B2 | 0 | 0 | 0 | 15 | 59 | 15 | 60 | 2.91 | d8b0732ecebf |
| Seborah_FF1__0 | B0 | 0 | 0 | 0 | 0 | 30 | 0 | 52 | 2.15 | c2facb07c0d0 |
| Seborah_FF1__0 | B1 | 0 | 0 | 0 | 0 | 30 | 0 | 53 | 2.15 | c2facb07c0d0 |
| Seborah_FF1__0 | B2 | 0 | 0 | 0 | 0 | 30 | 0 | 51 | 2.15 | c2facb07c0d0 |
| SpaceTeam_EDU_RASPI_HATS__0 | B0 | 1 | 1 | 0 | 27 | 30 | 0 | 2383 | 2.70 | cdb83f800de7 |
| SpaceTeam_EDU_RASPI_HATS__0 | B1 | 1 | 1 | 0 | 27 | 30 | 0 | 2392 | 2.57 | 601059523994 |
| SpaceTeam_EDU_RASPI_HATS__0 | B2 | 1 | 1 | 0 | 27 | 30 | 0 | 2392 | 2.65 | 602fcd54cc2f |
| ThePurpleOne_volumer__1 | B0 | 3 | 3 | 0 | 17 | 73 | 12 | 10965 | 6.48 | 9fc6d2b106b0 |
| ThePurpleOne_volumer__1 | B1 | 3 | 3 | 0 | 17 | 73 | 12 | 10955 | 6.40 | 6d90d028b150 |
| ThePurpleOne_volumer__1 | B2 | 3 | 3 | 0 | 17 | 73 | 12 | 10945 | 6.46 | fc9f2df50708 |
| dbeinder_han-mosquito__1 | B0 | 6 | 5 | 0 | 143 | 128 | 11 | 6594 | 2.07 | 62a34c3aa4ca |
| dbeinder_han-mosquito__1 | B1 | 6 | 5 | 0 | 143 | 128 | 11 | 6605 | 2.12 | 4bbb52e56f54 |
| dbeinder_han-mosquito__1 | B2 | 6 | 5 | 0 | 143 | 128 | 11 | 6711 | 1.99 | 834c10012148 |
| e3w2q_Kasumigasane-keypad__0 | B0 | 0 | 0 | 0 | 199 | 46 | 0 | 273 | 17.31 | b96e7d6b7f05 |
| e3w2q_Kasumigasane-keypad__0 | B1 | 0 | 0 | 0 | 199 | 46 | 0 | 270 | 17.31 | b96e7d6b7f05 |
| e3w2q_Kasumigasane-keypad__0 | B2 | 0 | 0 | 0 | 199 | 46 | 0 | 278 | 17.31 | b96e7d6b7f05 |
| gabrielpgagne_imu-geolocator-hw__0 | B0 | 0 | 0 | 0 | 31 | 87 | 14 | 363 | 1.77 | de91d8535204 |
| gabrielpgagne_imu-geolocator-hw__0 | B1 | 0 | 0 | 0 | 31 | 87 | 14 | 364 | 1.79 | ef201e2e8aa9 |
| gabrielpgagne_imu-geolocator-hw__0 | B2 | 0 | 0 | 0 | 31 | 87 | 14 | 362 | 1.81 | c008e6f2121b |
| harmalkar_satellite-prototype__2 | B0 | 1 | 1 | 0 | 291 | 225 | 61 | 11524 | 3.00 | 5a2345cf0f2f |
| harmalkar_satellite-prototype__2 | B1 | 1 | 1 | 0 | 291 | 225 | 61 | 11600 | 3.01 | 6fc629d47c3b |
| harmalkar_satellite-prototype__2 | B2 | 1 | 1 | 0 | 291 | 225 | 61 | 11591 | 2.99 | 5769da60449e |
| homerow-ca_Contra__0 | B0 | 0 | 0 | 0 | 155 | 7 | 0 | 74 | 5.58 | 153d64eedd62 |
| homerow-ca_Contra__0 | B1 | 0 | 0 | 0 | 155 | 7 | 0 | 79 | 5.75 | 153d64eedd62 |
| homerow-ca_Contra__0 | B2 | 0 | 0 | 0 | 155 | 7 | 0 | 76 | 5.79 | 153d64eedd62 |
| jamesturton_bose-qc35-usb-c__0 | B0 | 9 | 8 | 1 | 34 | 27 | 0 | 5711 | 1.45 | ed54a3e311bf |
| jamesturton_bose-qc35-usb-c__0 | B1 | 9 | 8 | 1 | 34 | 27 | 0 | 5694 | 1.51 | ed54a3e311bf |
| jamesturton_bose-qc35-usb-c__0 | B2 | 8 | 8 | 0 | 34 | 23 | 0 | 5562 | 1.53 | 4e722f97cab5 |
| juniper-garden_twig_temp_humidity_sensor__1 | B0 | 1 | 0 | 1 | 33 | 127 | 2 | 313 | 1.22 | 661a57eec4bb |
| juniper-garden_twig_temp_humidity_sensor__1 | B1 | 1 | 0 | 1 | 33 | 127 | 2 | 318 | 1.22 | 71fe0326487a |
| juniper-garden_twig_temp_humidity_sensor__1 | B2 | 1 | 0 | 1 | 33 | 130 | 2 | 645 | 1.24 | 2f99a1c4ea5c |
| mathias_swept-crkbd__1 | B0 | 0 | 0 | 0 | 30 | 32 | 0 | 85 | 4.60 | e5dbdefbf04b |
| mathias_swept-crkbd__1 | B1 | 0 | 0 | 0 | 30 | 32 | 0 | 83 | 4.61 | e5dbdefbf04b |
| mathias_swept-crkbd__1 | B2 | 0 | 0 | 0 | 30 | 32 | 0 | 84 | 4.61 | e5dbdefbf04b |
| mlab-modules_PROGLOG01__0 | B0 | 0 | 0 | 0 | 114 | 64 | 0 | 1043 | 2.38 | b19cceb57fd0 |
| mlab-modules_PROGLOG01__0 | B1 | 0 | 0 | 0 | 114 | 64 | 0 | 1041 | 2.43 | 6542e4e4d91d |
| mlab-modules_PROGLOG01__0 | B2 | 0 | 0 | 0 | 114 | 64 | 0 | 1043 | 2.40 | 58406e1946c4 |
| ondras12345_CNC__0 | B0 | 0 | 0 | 0 | 0 | 21 | 0 | 61 | 2.29 | 25b48f4219cf |
| ondras12345_CNC__0 | B1 | 0 | 0 | 0 | 0 | 21 | 0 | 61 | 2.27 | 25b48f4219cf |
| ondras12345_CNC__0 | B2 | 0 | 0 | 0 | 0 | 21 | 0 | 63 | 2.25 | 25b48f4219cf |
| screwbreaker_ScartPCB__0 | B0 | 0 | 0 | 0 | 4 | 53 | 3 | 107 | 0.92 | 75ccd7445b83 |
| screwbreaker_ScartPCB__0 | B1 | 0 | 0 | 0 | 4 | 53 | 3 | 107 | 0.95 | 668e47ff26ea |
| screwbreaker_ScartPCB__0 | B2 | 0 | 0 | 0 | 4 | 53 | 3 | 105 | 0.97 | c427f9050e59 |
| sfast_ovc__7 | B0 | 0 | 0 | 0 | 213 | 204 | 45 | 445 | 5.50 | 281602c05d23 |
| sfast_ovc__7 | B1 | 0 | 0 | 0 | 213 | 204 | 45 | 531 | 5.49 | a441f1f4d609 |
| sfast_ovc__7 | B2 | 0 | 0 | 0 | 213 | 204 | 45 | 449 | 5.54 | 9a2c391dc31b |
| spectrumero_filestick__0 | B0 | 0 | 0 | 0 | 4 | 31 | 4 | 486 | 5.93 | 39a546547502 |
| spectrumero_filestick__0 | B1 | 0 | 0 | 0 | 4 | 31 | 4 | 484 | 5.93 | 13ba849e2f81 |
| spectrumero_filestick__0 | B2 | 0 | 0 | 0 | 4 | 31 | 4 | 484 | 6.00 | 7c0b5d09f6d5 |
| the-flame-trench_Singularity__3 | B0 | 42 | 33 | 3 | 498 | 592 | 32 | 44848 | 5.26 | 4c161334edc7 |
| the-flame-trench_Singularity__3 | B1 | 42 | 33 | 3 | 498 | 592 | 32 | 44608 | 5.21 | a38430eeaa6f |
| the-flame-trench_Singularity__3 | B2 | 42 | 33 | 3 | 498 | 592 | 32 | 44754 | 5.25 | e12d0b0226f2 |
| wyager_vumeter__0 | B0 | 0 | 0 | 0 | 27 | 27 | 2 | 167 | 2.35 | ac44a7cda609 |
| wyager_vumeter__0 | B1 | 0 | 0 | 0 | 27 | 27 | 2 | 170 | 2.36 | ac44a7cda609 |
| wyager_vumeter__0 | B2 | 0 | 0 | 0 | 27 | 27 | 2 | 167 | 2.36 | ac44a7cda609 |
| zl2brg_ZLPLL__0 | B0 | 1 | 1 | 0 | 78 | 323 | 0 | 4228 | 4.28 | 36b89703dfc0 |
| zl2brg_ZLPLL__0 | B1 | 1 | 1 | 0 | 78 | 323 | 0 | 4248 | 4.02 | 36b89703dfc0 |
| zl2brg_ZLPLL__0 | B2 | 1 | 1 | 0 | 78 | 323 | 0 | 4242 | 4.02 | 36b89703dfc0 |
| znuh_co2mon__0 | B0 | 0 | 0 | 0 | 7 | 210 | 0 | 199 | 2.00 | 2848441d7ddf |
| znuh_co2mon__0 | B1 | 0 | 0 | 0 | 7 | 210 | 0 | 200 | 1.95 | 2848441d7ddf |
| znuh_co2mon__0 | B2 | 0 | 0 | 0 | 7 | 210 | 0 | 200 | 1.97 | 2848441d7ddf |

## Worse than B0, per configuration

### B1 (--finish-rip-walls): nothing is worse - and nothing is better

No board moves on any measured term. All 23 boards have identical gate triples under B1, identical census fault totals and identical fault-by-type profiles, identical board via counts, and the exit_reason tally is identical. 11 of 23 boards delivered byte-identical boards to B0; the rest differ in bytes only, with identical outcomes (the known byte-level nondeterminism). Total wall 93,305 s vs B0 93,364 s (-0.06%); the largest single-board wall move is sfast_ovc__7, 445 to 531 s, on a board already known to be byte-variable across repeats; total engine seconds move +0.2%. There is no effect here to adopt or to fear: at 40M work on this board set, --finish-rip-walls is a measured no-op.

### B2 (--pair-negotiate): one board better, one board worse, 21 unchanged

- **Better - jamesturton_bose-qc35-usb-c__0:** unconnected 9 to 8, splits_pour 1 to 0, board vias 27 to 23, wall 5,711 to 5,562 s. Item-level: the B0 census lists a missing connection between Pad 1 [GND] of R13 on B.Cu and the GND zone; under B2 that item is gone and the final gate no longer lists GND as a split pour net. **Caveat, stated plainly:** the same item was also absent from the 10.0.8 arm-B final for this board (unconnected 8, splits 8, no pour split), so this connection sits on a knife edge between runs and the B2 closure cannot be credited to --pair-negotiate with confidence. It is the only outcome difference B2 produced on any board.
- **Worse - juniper (the named case):** gate triples unchanged, but board vias 127 to 130 (+3) and wall 313 to 645 s (2.1x) for the same outcome. A real cost with no compensating gain.
- Every other board is identical to B0 on gate triples, copper, census faults and vias; remaining wall moves are within about +/-2%. Total wall 93,310 s vs B0 93,364 s.

## via_dangling, separately

**261 under B0, 261 under B1, 261 under B2** (22 boards; 263 with juniper, whose own count is 2 in all three configs). The per-board distribution is identical across the three configurations - top carriers: ANYB0DYTH3R3_OnBoard__4 62, harmalkar_satellite-prototype__2 61, sfast_ovc__7 45, the-flame-trench_Singularity__3 32, SK21_TemperatureMonitor__0 15. Neither flag touches the dangling-via population that carried the copper gap in the wider A/B. (Against 10.0.8 arm B at 253: the +8 sits on Singularity, 25 to 32, and ThePurpleOne, 11 to 12 - see the series comparison below.)

## Named case 1: ThePurpleOne_volumer__1 - the GND / USB1 pad 12 island

**Verdict: unchanged by either flag - and the named island is already absent at B0 under 10.0.9.**

- All three configurations land on the same outcome: unconnected 3, splits_signal 3, splits_pour 0, copper 17, board vias 73, via_dangling 12. Delivered board shas differ; the outcomes do not.
- The 3 residual unconnected items are item-identical in all three configs (census): net /rp2040/QSPI_SD0, U1 pad 5 to U2 pad 53; net /SWD, U2 pad 25 to J1 pad 1; net /RE1_A, U2 pad 2 to a track stub. **No GND item and no USB1 item appears in any config.**
- Against the 10.0.8 arm-B final (unconnected 3, splits_signal 2, splits_pour 1 - the GND split holding the USB1 pad 12 island - copper 16, vias 65): the GND pour split is not present in any 10.0.9 final; a third signal split (QSPI_SD0) stands open instead, and net unconnected is unchanged at 3. So the island case reads closed at B0 under 10.0.9 - a series-change (KiCad and/or plugin) or run outcome on a knife-edge board, not a flag effect: B1 and B2 add exactly nothing on this board. Which cause is unproven (RESULTS-FLAGS-DETAILS.md section 5).

## Named case 2: juniper - the refill GND split

**Verdict: unchanged by either flag; not closed.**

All three configurations reproduce the Step 1 arm-B state exactly: unconnected 1, splits_pour 1 with split_pour_nets [GND], copper 33, board vias 127 (B0 and B1), via_dangling 2. The refill GND split survives --finish-rip-walls and --pair-negotiate alike. B2 additionally costs +3 vias (130) and 2.1x wall (645 s vs 313 s) for that same outcome; B1 wall is 318 s. Neither flag is a juniper fix; the case stays with the F6 line, where it was already named.

## B0 against the 10.0.8 arm-B column - what moved between the two series?

**Verdict: nothing systematic at scale - and none of the differences can be assigned to the KiCad bump alone (errata note 2: the plugin changed too, aada014 -> 370b329).**

- Totals: completion 97.65% vs 97.62%; unconnected 76 vs 77; copper 1,989 vs 1,987; wall 93,364 s vs 96,877 s (-3.6%); peak memory max 17.31 vs 17.29 GiB.
- 16 of 22 boards have identical gate triples across the version change, and 19 of 22 have an identical census fault-by-type profile.
- The movement sits exactly on the boards already known to be outcome-variable, and it is mixed in sign: Singularity (splits 30 to 36, via_dangling 25 to 32, unconnected 44 to 42, copper 495 to 498, vias 588 to 592), RWeick (unconnected 12 to 13, vias 400 to 409), jamesturton (unconnected 8 to 9 - the knife-edge GND item above), ThePurpleOne (GND pour split out, QSPI_SD0 split in, copper +1, vias 65 to 73), offset by dbeinder (unconnected 7 to 6, splits 6 to 5) and mlab (copper 116 to 114, vias 70 to 64).
- One honest limit, widened by errata note 2: the two series differ in BOTH KiCad version (10.0.8 -> 10.0.9) and plugin (aada014 -> 370b329, including #315 and #316), so no per-board difference can be assigned to either cause from these records, and run variance is a third open cause on boards with a single 10.0.8 run. Against pure noise: B0 and B1 - effectively a repeat, since B1 changed no outcome anywhere - delivered identical triples on all 23 boards. On the stable boards the combined effect is exactly zero. B0 under 10.0.9 (plugin 370b329) is a sound re-baseline of arm B; what it is not is an isolated KiCad-bump measurement.

## Proposal

**Adopt B0 - both flags stay off by default.** B1 (--finish-rip-walls) is a measured no-op on all 23 boards: not one gate term, fault count, via count or leg outcome moved, so there is nothing to buy. B2 (--pair-negotiate) nets to zero: its single outcome change (the jamesturton GND closure) is an item that also closed without the flag in the 10.0.8 run, so it cannot be credited to the flag, while its single cost (juniper +3 vias at 2.1x wall) is directly observed with the flag in argv; and neither flag closes either named case - ThePurpleOne is settled at B0 already (which of the series changes settled it is unproven), and juniper GND split survives both. Keep both flags as the opt-ins Step 2 shipped (they cost nothing when off and the probe machinery is proven), keep production on 1.10.2 as ruled, and do not spend more measurement on these two flags unless a future board set shows a rip-wall or pair-negotiation-shaped failure they plausibly address.

## Artefacts

- flags/progress.log - series log (START/END/PEAK per run, SERIES-DONE).
- flags/harvest.json - per-run harvest (final gate, route legs, flag-reach audit, walls, peaks) for 69 series + 3 smoke runs.
- flags/census.json + flags/census/<cfg>-<board>/drc.json - census fault counts, via counts and item-level DRC for all 69 delivered boards.
- scripts/run_flags.sh, scripts/harvest_flags.py, scripts/census_flags.py, scripts/gen_flags_record.py - driver and analysis.
- This record on the ML350 at agent-runs/phase1-item3-wideab/RESULTS-FLAGS-B0B1B2.md, mirrored byte-identical to the zorinbox at the same path.
