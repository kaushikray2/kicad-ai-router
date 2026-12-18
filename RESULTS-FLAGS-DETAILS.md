# Phase 1 item 3 - B0 / B1 / B2 detail pass (RESULTS-FLAGS-DETAILS)

Records-only answers to the owner's detail questions of 2026-12-18, read from the existing records and ledgers. No new routing runs were started and no code was changed for this pass. Every number below cites its record and the KiCad version it was judged under.

Sources: RESULTS-WIDEAB.md (KiCad 10.0.8, image ai-router-backend:1.12.5-p3, plugin aada014), RESULTS-WIDEAB-ANALYSIS.md (10.0.8), RESULTS-FLAGS-B0B1B2.md (KiCad 10.0.9, image ai-router-backend:356-kicad-10.0.9, plugin 370b329), flags/harvest.json, flags/census.json, flags/progress.log, harvest.json, census.json, progress.log, the delivered jobs' ledger.json and route.json files under runs/ and flags/runs/, and - for juniper's 10.0.8 rows only - RESULTS-ITEM3-STEP1.md with the phase1-item3 harvest.json / census.json (KiCad 10.0.8). All on the ML350 at agent-runs/phase1-item3-wideab/ (Step 1 artefacts at agent-runs/phase1-item3/).

## Corrections to earlier figures

1. **"Every run rc=0" is wrong.** RESULTS-FLAGS-B0B1B2.md (Setup) says "69 series runs + 3 smoke runs, every run rc=0", and the summary sent to the owner repeated "all rc=0". flags/progress.log and flags/harvest.json show: 66 of the 69 series runs have driver rc=0; the three Singularity runs (B0, B1, B2) have driver **rc=124** - the driver's own `timeout 21600` wrapper in scripts/run_flags.sh - at walls of 44,848 s (B0), 44,608 s (B1) and 44,754 s (B2). All 3 smoke runs are rc=0. Each Singularity run still delivered a complete job: its run.log carries the RESULT final_board line, the delivered job's ledger runs through the final gate, and the census in flags/census.json was taken on the delivered board; the gate triples those runs report are complete-job results, not partials. Why the wrapper returned 124 at ~44.7 ks rather than at its 21,600 s timeout, and whether anything after delivery was cut off, is **not recorded**. The same pattern exists in the wideab series: Singularity arm A rc=124 at 41,991 s and arm B rc=124 at 43,095 s (progress.log). RESULTS-WIDEAB.md makes no rc claim, so nothing there needs correcting.
2. **Clarification, not an error:** every row of the FLAGS totals table (B0, B1, B2 and the wideab arm-B row) covers the same 22 boards; juniper is in none of them (see section 1). The summary table sent to the owner did not state the board set per row.

3. **Attribution correction (owner, 2026-12-18).** Wherever this record (or RESULTS-FLAGS-B0B1B2.md) frames the 10.0.8 -> 10.0.9 differences as a KiCad-bump question, that framing is confounded and is corrected in place below: RESULTS-WIDEAB ran plugin aada014 under KiCad 10.0.8 and the flags series ran plugin 370b329 under KiCad 10.0.9, with #315 (tabu key, yield retry) and #316 (per-fault census, connectivity guard, stage budget) among the plugin commits between them. The splits change (60 -> 67) cannot be assigned to the KiCad bump; the plugin changes are an equally open cause. Two linked corrections: B0 and B1 delivered identical triples on all 23 boards and B1 was a no-op, which is close to a repeat and argues against run-to-run noise; and the jamesturton "run-to-run variation, evidenced" verdict (section 3, as first written) is too strong - B0 and B1 were byte-identical on that board and it moved only under B2, where the flag also changed.

## 1. Which boards and runs are in the totals

**The 22 wideab boards** (RESULTS-WIDEAB.md board set; prepared inputs identical across every series): ANYB0DYTH3R3_OnBoard__4, RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0, SK21_TemperatureMonitor__0, Seborah_FF1__0, SpaceTeam_EDU_RASPI_HATS__0, ThePurpleOne_volumer__1, dbeinder_han-mosquito__1, e3w2q_Kasumigasane-keypad__0, gabrielpgagne_imu-geolocator-hw__0, harmalkar_satellite-prototype__2, homerow-ca_Contra__0, jamesturton_bose-qc35-usb-c__0, mathias_swept-crkbd__1, mlab-modules_PROGLOG01__0, ondras12345_CNC__0, screwbreaker_ScartPCB__0, sfast_ovc__7, spectrumero_filestick__0, the-flame-trench_Singularity__3, wyager_vumeter__0, zl2brg_ZLPLL__0, znuh_co2mon__0.

**The 23rd board is juniper** (juniper-garden_twig_temp_humidity_sensor__1), one of the Step 1 tally-7 boards, added to the flags series as a named case in all three configurations. Its staged input is the Step 1 prepared input (sha256 c83f4b7c..., verified by the driver's assert mode; RESULTS-FLAGS-B0B1B2.md, Setup). It is not one of the 22 and it is in no totals row.

**69 vs 72:** 69 series runs = 23 boards x 3 configurations. 72 = the 69 plus the 3 smoke runs (mapone x B0/B1/B2, run before the series; all three delivered the known phase-4-end mapone board, sha256 2bb6cbd0...). The flag-reach audit's "all 72 runs" covers series + smoke.

**Repeated, discarded or restarted runs:**
- Flags series: none. flags/progress.log holds exactly 69 START/END pairs for the series and 3 for smoke, no duplicate (config, board) END, and no PREFLIGHT-FAIL, ABORT or QUIET-TIMEOUT lines. One SKIP line exists: at 04:31 UTC the smoke driver was invoked again and found b0/mapone already complete from the 04:21 invocation, so it skipped it and ran b1 and b2 - a smoke-phase driver restart, not a re-run; b0/mapone ran exactly once.
- The three Singularity rc=124 runs (Corrections, item 1) were not restarted and not discarded; their deliveries are the recorded results.
- Wideab series (behind the 10.0.8 columns): the 44 set runs each ran once. The mapone driver-validation smoke ran twice per arm (progress.log pairs at 01:37-01:39 and 02:02-02:03 UTC); the first pair's PEAK lines have empty peak_bytes, and RESULTS-WIDEAB.md's validation numbers (wall 42 s arm A / 44 s arm B, gate 0/0/0) match the second pair. The reason for the re-run is **not recorded**; the only visible defect in the first pair is the empty peak capture. Separately, RESULTS-WIDEAB-ANALYSIS.md item 3 ran 6 deliberate arm-B repeats (sfast_ovc__7, SK21_TemperatureMonitor__0, homerow-ca_Contra__0, two each) for the noise-floor question, logged in repeats.log with their own census; they are not part of the 44 and none of their results replaced a series result.

**Board set per totals row:** B0, B1, B2 (RESULTS-FLAGS-B0B1B2.md totals table) and the wideab arm-B row printed beside them all cover the same 22 wideab boards; the record's separate 23-board totals add juniper. No row covers a different set, so no restatement is needed.

## 2. Per-board table (the CSV on branch records-b0b1b2)

One row per board per configuration: 115 rows (23 boards x 5). Field notes:
- completion_pct per board = 100 x (1 - final unconnected / base unconnected), base from the delivered job's first gate record - the formula of both series records.
- unconnected / splits_signal / splits_pour / copper are the delivered job's final gate record (harvest.json / flags/harvest.json); copper equals the independent census fault total on every run of both series (cross-validated in both records).
- via_dangling and other_copper_by_type are the census fault_by_type on the delivered board (census.json / flags/census.json); vias_census is the census board via count.
- wall_s is the driver END wall (progress.log); engine_s is the sum of the delivered job's route.json "seconds" (the ANALYSIS item 4 convention).
- peak_mem_gib: flags rows from flags/progress.log PEAK lines; wideab rows from progress.log PEAK lines (the values RESULTS-WIDEAB.md tabulates); juniper's 10.0.8 rows are **not recorded** (the Step 1 record carries no peak column).
- exit_reason_delivered_leg is the delivered job's route.json exit_reason. The phase-2-end engine emits no exit_reason key, so its rows read **not recorded** (RESULTS-WIDEAB.md shows the same as an em dash).
- nondeterministic_label: for the 10.0.9 rows, read from the delivered job's ledger nondeterministic records (the #317 wiring). Only harmalkar and Singularity carry one, in all three configurations, source engine_time_limited. For the 10.0.8 rows the label is **not recorded**: that ledger step did not exist in the wideab / Step 1 plugin trees (verified - no nondeterministic record in the delivered ledgers); the route.json deterministic / time_limited fields are the only signal there, and section 5 uses them for harmalkar.

```csv
board,config,kicad_version,completion_pct,unconnected,splits_signal,splits_pour,splits_total,copper,via_dangling,other_copper_by_type,vias_census,wall_s,engine_s,peak_mem_gib,exit_reason_delivered_leg,nondeterministic_label,delivered_board_sha256
ANYB0DYTH3R3_OnBoard__4,phase-2-end,10.0.8,100.0,0,0,0,0,64,62,copper_edge_clearance:2,226,130,105.6,9.89,not recorded,not recorded,c53a12d2518a4892581b7556604879d0dd76cad6892223a31ca116bec89ec34e
ANYB0DYTH3R3_OnBoard__4,phase-4-end,10.0.8,100.0,0,0,0,0,64,62,copper_edge_clearance:2,215,132,108.3,9.8,complete,not recorded,8486922131c80ef5385439e14d815e8dd7c49bb703b94c71941a998cec60bd78
ANYB0DYTH3R3_OnBoard__4,B0,10.0.9,100.0,0,0,0,0,64,62,copper_edge_clearance:2,215,124,101.0,9.83,complete,no,8486922131c80ef5385439e14d815e8dd7c49bb703b94c71941a998cec60bd78
ANYB0DYTH3R3_OnBoard__4,B1,10.0.9,100.0,0,0,0,0,64,62,copper_edge_clearance:2,215,124,99.9,9.92,complete,no,8486922131c80ef5385439e14d815e8dd7c49bb703b94c71941a998cec60bd78
ANYB0DYTH3R3_OnBoard__4,B2,10.0.9,100.0,0,0,0,0,64,62,copper_edge_clearance:2,215,123,99.3,9.82,complete,no,8486922131c80ef5385439e14d815e8dd7c49bb703b94c71941a998cec60bd78
RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0,phase-2-end,10.0.8,94.39,12,10,0,10,38,0,copper_edge_clearance:38,400,3447,1514.2,4.63,not recorded,not recorded,e4c76a5a76d65554dca8d7306374fe663e56887831f5bf5459455a808052b06d
RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0,phase-4-end,10.0.8,94.39,12,10,0,10,38,0,copper_edge_clearance:38,400,3472,1524.5,4.24,open_connections,not recorded,fd348c1f41711297145c6da5f558d4204a4758ab073ee81dcf71360dabc39b96
RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0,B0,10.0.9,93.93,13,11,0,11,38,0,copper_edge_clearance:38,409,3572,1515.9,4.23,open_connections,no,d17dc6573b573440353140dd288873dfa957f5f92b7c71256f551f6aa116b98b
RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0,B1,10.0.9,93.93,13,11,0,11,38,0,copper_edge_clearance:38,409,3577,1521.6,4.16,open_connections,no,b307b2da02d27d573261e38d0e67797a3a72511702dec808a1d667cad1a5003f
RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0,B2,10.0.9,93.93,13,11,0,11,38,0,copper_edge_clearance:38,409,3568,1526.4,4.11,open_connections,no,df24586cc4a9f06c790874976f26d14aff952f17fca7b793a404a2212303b3c2
SK21_TemperatureMonitor__0,phase-2-end,10.0.8,100.0,0,0,0,0,16,16,,63,58,37.9,2.7,not recorded,not recorded,4c9d20d410008bfe4285089febe4bcfdf2c7b4636babe6ddeaf773c37dcdd7ff
SK21_TemperatureMonitor__0,phase-4-end,10.0.8,100.0,0,0,0,0,15,15,,59,58,38.1,2.91,complete,not recorded,d8b0732ecebfdd6aba39a4eb5b343c4ffcfab5a713cca9a689b1bf0d1c30a1d4
SK21_TemperatureMonitor__0,B0,10.0.9,100.0,0,0,0,0,15,15,,59,60,39.1,3.11,complete,no,d8b0732ecebfdd6aba39a4eb5b343c4ffcfab5a713cca9a689b1bf0d1c30a1d4
SK21_TemperatureMonitor__0,B1,10.0.9,100.0,0,0,0,0,15,15,,59,59,38.6,2.88,complete,no,d8b0732ecebfdd6aba39a4eb5b343c4ffcfab5a713cca9a689b1bf0d1c30a1d4
SK21_TemperatureMonitor__0,B2,10.0.9,100.0,0,0,0,0,15,15,,59,60,38.4,2.91,complete,no,d8b0732ecebfdd6aba39a4eb5b343c4ffcfab5a713cca9a689b1bf0d1c30a1d4
Seborah_FF1__0,phase-2-end,10.0.8,100.0,0,0,0,0,0,0,,30,64,49.7,2.34,not recorded,not recorded,02e3c35ca6de8bb44db185d729d90e75d0d5bed46c7a416336239882d36c4bd1
Seborah_FF1__0,phase-4-end,10.0.8,100.0,0,0,0,0,0,0,,30,51,37.1,2.32,complete,not recorded,c2facb07c0d0f0df6e42df49f8da2361212073435cf835b0ad1ebd3d79d2a6f4
Seborah_FF1__0,B0,10.0.9,100.0,0,0,0,0,0,0,,30,52,38.9,2.15,complete,no,c2facb07c0d0f0df6e42df49f8da2361212073435cf835b0ad1ebd3d79d2a6f4
Seborah_FF1__0,B1,10.0.9,100.0,0,0,0,0,0,0,,30,53,37.3,2.15,complete,no,c2facb07c0d0f0df6e42df49f8da2361212073435cf835b0ad1ebd3d79d2a6f4
Seborah_FF1__0,B2,10.0.9,100.0,0,0,0,0,0,0,,30,51,36.7,2.15,complete,no,c2facb07c0d0f0df6e42df49f8da2361212073435cf835b0ad1ebd3d79d2a6f4
SpaceTeam_EDU_RASPI_HATS__0,phase-2-end,10.0.8,98.44,1,1,0,1,27,0,clearance:11;drill_out_of_range:8;via_diameter:8,30,2438,1811.0,2.6,not recorded,not recorded,ceb2fd40ff9115a6235e09fce59dde7587feb1c1dc54abea1cb9ccccaad19b1e
SpaceTeam_EDU_RASPI_HATS__0,phase-4-end,10.0.8,98.44,1,1,0,1,27,0,clearance:11;drill_out_of_range:8;via_diameter:8,30,2412,1788.9,2.64,open_connections,not recorded,19220c0d42fefb923b7cbd5fb4907509eab2f8bbdafbf86e72b09fc481c62184
SpaceTeam_EDU_RASPI_HATS__0,B0,10.0.9,98.44,1,1,0,1,27,0,clearance:11;drill_out_of_range:8;via_diameter:8,30,2383,1764.9,2.7,open_connections,no,cdb83f800de73b8fa0bde94f5761cfe10d51a737f12cba6213dbf69719c27101
SpaceTeam_EDU_RASPI_HATS__0,B1,10.0.9,98.44,1,1,0,1,27,0,clearance:11;drill_out_of_range:8;via_diameter:8,30,2392,1773.5,2.57,open_connections,no,601059523994ecce2a5aa607950ce38665faa1038d06d446b6f12e02a0c0981c
SpaceTeam_EDU_RASPI_HATS__0,B2,10.0.9,98.44,1,1,0,1,27,0,clearance:11;drill_out_of_range:8;via_diameter:8,30,2392,1771.1,2.65,open_connections,no,602fcd54cc2f5450190bfb73352004c359bf5ebda0709fe8aee1169f2c7dad02
ThePurpleOne_volumer__1,phase-2-end,10.0.8,97.62,2,1,1,2,16,11,clearance:1;hole_clearance:4,83,10744,1264.6,6.78,not recorded,not recorded,51d6911239798285ffcf5d25c653d3d6283c722d0fce775e2d47d016563afb01
ThePurpleOne_volumer__1,phase-4-end,10.0.8,96.43,3,2,1,3,16,11,clearance:1;hole_clearance:4,65,12080,1402.3,6.48,open_connections,not recorded,86e8ffcf2a20ed1675afbb7fbf7e32f67122f4385353f6fd60fe417f815768d3
ThePurpleOne_volumer__1,B0,10.0.9,96.43,3,3,0,3,17,12,clearance:1;hole_clearance:4,73,10965,1397.7,6.48,open_connections,no,9fc6d2b106b0d7eaba0bc3a4eb9356c44bbfe1eb6635a291a623cac7ea1aa649
ThePurpleOne_volumer__1,B1,10.0.9,96.43,3,3,0,3,17,12,clearance:1;hole_clearance:4,73,10955,1396.2,6.4,open_connections,no,6d90d028b150a8f88f46d4a261f5277668dbb5ebb65cb2b5726403c319075dd6
ThePurpleOne_volumer__1,B2,10.0.9,96.43,3,3,0,3,17,12,clearance:1;hole_clearance:4,73,10945,1390.3,6.46,open_connections,no,fc9f2df50708227a93be9bb96f9fa4e94ed3a7aab211d3719b695dbc2898cb42
dbeinder_han-mosquito__1,phase-2-end,10.0.8,93.4,7,5,1,6,143,11,clearance:14;copper_edge_clearance:20;drill_out_of_range:49;via_diameter:49,130,7773,1806.4,2.14,not recorded,not recorded,10e4da6a43ad88bf3a46d8eeaa2fcb12ddfe794d3630b74ccb899e1e29713a64
dbeinder_han-mosquito__1,phase-4-end,10.0.8,93.4,7,5,1,6,143,11,clearance:14;copper_edge_clearance:20;drill_out_of_range:49;via_diameter:49,130,7724,1790.8,2.0,open_connections,not recorded,f1857e0db6c39dc4c1f990d60da93ee9e985a305bbf6ff9407644d9c17355c4f
dbeinder_han-mosquito__1,B0,10.0.9,94.34,6,5,0,5,143,11,clearance:14;copper_edge_clearance:20;drill_out_of_range:49;via_diameter:49,128,6594,1726.4,2.07,open_connections,no,62a34c3aa4ca53e62193826947fd31323fef81be2c88e943f4a2180d9ed1b45a
dbeinder_han-mosquito__1,B1,10.0.9,94.34,6,5,0,5,143,11,clearance:14;copper_edge_clearance:20;drill_out_of_range:49;via_diameter:49,128,6605,1731.4,2.12,open_connections,no,4bbb52e56f54bb37978a9cb9d05c57b0027337b14e59654c65d1c5749b87d00c
dbeinder_han-mosquito__1,B2,10.0.9,94.34,6,5,0,5,143,11,clearance:14;copper_edge_clearance:20;drill_out_of_range:49;via_diameter:49,128,6711,1704.0,1.99,open_connections,no,834c100121488b3e4b98463ea6f033513f1c4bb3e056e125cd89fbc79de19ed1
e3w2q_Kasumigasane-keypad__0,phase-2-end,10.0.8,100.0,0,0,0,0,199,0,clearance:32;copper_edge_clearance:84;hole_clearance:8;hole_to_hole:10;solder_mask_bridge:65,43,277,149.2,20.48,not recorded,not recorded,688c985ccd9fb9c4dbef1b1ba26ff314dbe0bd20963cf2f03f77095a4e2bffbf
e3w2q_Kasumigasane-keypad__0,phase-4-end,10.0.8,100.0,0,0,0,0,199,0,clearance:32;copper_edge_clearance:84;hole_clearance:8;hole_to_hole:10;solder_mask_bridge:65,46,277,148.9,17.29,complete,not recorded,6d43949028ce08c8c4542c6724674b2575599cc204d1d46d4dad15dd49655a71
e3w2q_Kasumigasane-keypad__0,B0,10.0.9,100.0,0,0,0,0,199,0,clearance:32;copper_edge_clearance:84;hole_clearance:8;hole_to_hole:10;solder_mask_bridge:65,46,273,142.7,17.31,complete,no,b96e7d6b7f059a94f2accd0eb846b6d72225a36befa36efee9450fdaa3ed5a43
e3w2q_Kasumigasane-keypad__0,B1,10.0.9,100.0,0,0,0,0,199,0,clearance:32;copper_edge_clearance:84;hole_clearance:8;hole_to_hole:10;solder_mask_bridge:65,46,270,138.9,17.31,complete,no,b96e7d6b7f059a94f2accd0eb846b6d72225a36befa36efee9450fdaa3ed5a43
e3w2q_Kasumigasane-keypad__0,B2,10.0.9,100.0,0,0,0,0,199,0,clearance:32;copper_edge_clearance:84;hole_clearance:8;hole_to_hole:10;solder_mask_bridge:65,46,278,145.0,17.31,complete,no,b96e7d6b7f059a94f2accd0eb846b6d72225a36befa36efee9450fdaa3ed5a43
gabrielpgagne_imu-geolocator-hw__0,phase-2-end,10.0.8,100.0,0,0,0,0,31,14,clearance:17,89,250,228.1,1.95,not recorded,not recorded,5488a765f9d2c2e9434833dc943be81f3ba8acfefd0708f18f79c9435f171db3
gabrielpgagne_imu-geolocator-hw__0,phase-4-end,10.0.8,100.0,0,0,0,0,31,14,clearance:17,87,365,203.3,1.8,unconnected_after_refill,not recorded,5e59e4b5de29d635348369256691a099756dc6845428afb6857a80e1ee2f7b55
gabrielpgagne_imu-geolocator-hw__0,B0,10.0.9,100.0,0,0,0,0,31,14,clearance:17,87,363,203.3,1.77,unconnected_after_refill,no,de91d85352045ed650ac007f94738ea42e227d93e7ac7e729741516636b7ea90
gabrielpgagne_imu-geolocator-hw__0,B1,10.0.9,100.0,0,0,0,0,31,14,clearance:17,87,364,203.9,1.79,unconnected_after_refill,no,ef201e2e8aa9541ff903db89d1d5a0d978606cebca7b3b6448f03899cda414af
gabrielpgagne_imu-geolocator-hw__0,B2,10.0.9,100.0,0,0,0,0,31,14,clearance:17,87,362,200.4,1.81,unconnected_after_refill,no,c008e6f2121bfbc18605b8586195413a941833cc5907d8801e424f08b9bc6588
harmalkar_satellite-prototype__2,phase-2-end,10.0.8,98.78,2,2,0,2,286,54,copper_edge_clearance:7;drill_out_of_range:117;via_diameter:108,242,11243,2027.3,2.99,not recorded,not recorded,24f7c71e47ebd4d9763cf2ebd9a28dccb776dd1895c53c47656e6883040c9332
harmalkar_satellite-prototype__2,phase-4-end,10.0.8,99.39,1,1,0,1,291,61,copper_edge_clearance:7;drill_out_of_range:116;via_diameter:107,225,14293,2184.2,3.13,open_connections,not recorded,827c1b007df5e8709a994d0f4d4393c7d8405beb2072cbb8a6fcdffe6ee3e9ab
harmalkar_satellite-prototype__2,B0,10.0.9,99.39,1,1,0,1,291,61,copper_edge_clearance:7;drill_out_of_range:116;via_diameter:107,225,11524,2259.3,3.0,open_connections,yes: engine_time_limited,5a2345cf0f2f990ff63fe09f4266dc9ff68b2f194086800a220700fe241ee8a1
harmalkar_satellite-prototype__2,B1,10.0.9,99.39,1,1,0,1,291,61,copper_edge_clearance:7;drill_out_of_range:116;via_diameter:107,225,11600,2273.0,3.01,open_connections,yes: engine_time_limited,6fc629d47c3b17123d3b0f42644513b126fed5d3620f90571b143d3e5866daca
harmalkar_satellite-prototype__2,B2,10.0.9,99.39,1,1,0,1,291,61,copper_edge_clearance:7;drill_out_of_range:116;via_diameter:107,225,11591,2267.1,2.99,open_connections,yes: engine_time_limited,5769da60449ee934641ce86b0f6206ce7002646cc8f29fd3db530a7d70d0a222
homerow-ca_Contra__0,phase-2-end,10.0.8,100.0,0,0,0,0,155,0,annular_width:98;hole_clearance:4;hole_to_hole:51;solder_mask_bridge:2,7,76,58.1,5.0,not recorded,not recorded,c40d3acc5b61a1e38d0fca97f5806df0224f4247b456585c9bdd2494b489eddb
homerow-ca_Contra__0,phase-4-end,10.0.8,100.0,0,0,0,0,155,0,annular_width:98;hole_clearance:4;hole_to_hole:51;solder_mask_bridge:2,7,74,56.8,5.77,complete,not recorded,153d64eedd620261fd101c6fbc7d54f45d08e30f028959d7b1b93185185e4b6b
homerow-ca_Contra__0,B0,10.0.9,100.0,0,0,0,0,155,0,annular_width:98;hole_clearance:4;hole_to_hole:51;solder_mask_bridge:2,7,74,55.6,5.58,complete,no,153d64eedd620261fd101c6fbc7d54f45d08e30f028959d7b1b93185185e4b6b
homerow-ca_Contra__0,B1,10.0.9,100.0,0,0,0,0,155,0,annular_width:98;hole_clearance:4;hole_to_hole:51;solder_mask_bridge:2,7,79,59.3,5.75,complete,no,153d64eedd620261fd101c6fbc7d54f45d08e30f028959d7b1b93185185e4b6b
homerow-ca_Contra__0,B2,10.0.9,100.0,0,0,0,0,155,0,annular_width:98;hole_clearance:4;hole_to_hole:51;solder_mask_bridge:2,7,76,56.4,5.79,complete,no,153d64eedd620261fd101c6fbc7d54f45d08e30f028959d7b1b93185185e4b6b
jamesturton_bose-qc35-usb-c__0,phase-2-end,10.0.8,85.45,8,8,0,8,34,0,clearance:10;copper_edge_clearance:24,25,5609,1543.3,1.51,not recorded,not recorded,eb26bbd40654a1d63d6727cefb072b0613cc85f15b2724b809ea73b8bec9ba8d
jamesturton_bose-qc35-usb-c__0,phase-4-end,10.0.8,85.45,8,8,0,8,34,0,clearance:10;copper_edge_clearance:24,27,5659,1648.1,1.56,open_connections,not recorded,d69de114f8324e86ca50ac8908dab8ded2cbfaedb23830ce5090d252793c7478
jamesturton_bose-qc35-usb-c__0,B0,10.0.9,83.64,9,8,1,9,34,0,clearance:10;copper_edge_clearance:24,27,5711,1516.0,1.45,open_connections,no,ed54a3e311bf46b144934374c090c46e0811d6353393fab59de6dca5124a9c57
jamesturton_bose-qc35-usb-c__0,B1,10.0.9,83.64,9,8,1,9,34,0,clearance:10;copper_edge_clearance:24,27,5694,1500.7,1.51,open_connections,no,ed54a3e311bf46b144934374c090c46e0811d6353393fab59de6dca5124a9c57
jamesturton_bose-qc35-usb-c__0,B2,10.0.9,85.45,8,8,0,8,34,0,clearance:10;copper_edge_clearance:24,23,5562,1529.1,1.53,open_connections,no,4e722f97cab56b2afc7679e975c58e914240fba30c37577bc6bb9e47b463f767
juniper-garden_twig_temp_humidity_sensor__1,phase-2-end,10.0.8,100.0,0,0,0,0,32,1,annular_width:4;copper_edge_clearance:27,128,220,92.4,not recorded,not recorded,not recorded,9f0721382500ee3b4aba5d3855aad216c4add105c850ebb9f068ff83609e4a26
juniper-garden_twig_temp_humidity_sensor__1,phase-4-end,10.0.8,98.94,1,0,1,1,33,2,annular_width:4;copper_edge_clearance:27,127,311,96.3,not recorded,unconnected_after_refill,not recorded,976a154241c89a5ab3157295868bc5e37b83b0bfe50e75b5c1c52a90fd8c27b0
juniper-garden_twig_temp_humidity_sensor__1,B0,10.0.9,98.94,1,0,1,1,33,2,annular_width:4;copper_edge_clearance:27,127,313,95.0,1.22,unconnected_after_refill,no,661a57eec4bb2085e23fd3718f435a29dccddebb640e19b3a585e12a1dfa0a5b
juniper-garden_twig_temp_humidity_sensor__1,B1,10.0.9,98.94,1,0,1,1,33,2,annular_width:4;copper_edge_clearance:27,127,318,96.2,1.22,unconnected_after_refill,no,71fe0326487ac462ce33bcc44d7e2ff33bc9c13405f48e9d80ca6935309810b7
juniper-garden_twig_temp_humidity_sensor__1,B2,10.0.9,98.94,1,0,1,1,33,2,annular_width:4;copper_edge_clearance:27,130,645,101.1,1.24,unconnected_after_refill,no,2f99a1c4ea5cc0bde054ed8ba2532d78823b183ccab2b70e55a2eb6f71dba9d2
mathias_swept-crkbd__1,phase-2-end,10.0.8,100.0,0,0,0,0,30,0,copper_edge_clearance:30,35,82,66.2,6.66,not recorded,not recorded,bb2560f9ed0f1681394e7fc9f8f35eb09ce642702f28d04145d0d74b195f6e2e
mathias_swept-crkbd__1,phase-4-end,10.0.8,100.0,0,0,0,0,30,0,copper_edge_clearance:30,32,84,68.3,4.61,complete,not recorded,e5dbdefbf04bd7366890453eb4dfe49f7e578b0c44af50aac3c080d4c694ad4b
mathias_swept-crkbd__1,B0,10.0.9,100.0,0,0,0,0,30,0,copper_edge_clearance:30,32,85,67.3,4.6,complete,no,e5dbdefbf04bd7366890453eb4dfe49f7e578b0c44af50aac3c080d4c694ad4b
mathias_swept-crkbd__1,B1,10.0.9,100.0,0,0,0,0,30,0,copper_edge_clearance:30,32,83,65.9,4.61,complete,no,e5dbdefbf04bd7366890453eb4dfe49f7e578b0c44af50aac3c080d4c694ad4b
mathias_swept-crkbd__1,B2,10.0.9,100.0,0,0,0,0,30,0,copper_edge_clearance:30,32,84,67.4,4.61,complete,no,e5dbdefbf04bd7366890453eb4dfe49f7e578b0c44af50aac3c080d4c694ad4b
mlab-modules_PROGLOG01__0,phase-2-end,10.0.8,100.0,0,0,0,0,114,0,solder_mask_bridge:114,69,1316,242.7,2.54,not recorded,not recorded,c7763ae534a7458750c545dd9bb8187759ba02c32920e241ea65d538ba985c97
mlab-modules_PROGLOG01__0,phase-4-end,10.0.8,100.0,0,0,0,0,116,0,solder_mask_bridge:116,70,1303,224.1,2.51,unconnected_after_refill,not recorded,a147d5be1017b093fd64ed5b57befeb2f27137d7eb3b0ac557efc36535872156
mlab-modules_PROGLOG01__0,B0,10.0.9,100.0,0,0,0,0,114,0,solder_mask_bridge:114,64,1043,225.0,2.38,unconnected_after_refill,no,b19cceb57fd02ccc24d7606610ba3729536ee855cbfe34b66c1d3d3852b4992d
mlab-modules_PROGLOG01__0,B1,10.0.9,100.0,0,0,0,0,114,0,solder_mask_bridge:114,64,1041,224.7,2.43,unconnected_after_refill,no,6542e4e4d91dc2f622d14ba4e259f4ed3f0e1b9c095b6ef42d6b4933b226564f
mlab-modules_PROGLOG01__0,B2,10.0.9,100.0,0,0,0,0,114,0,solder_mask_bridge:114,64,1043,223.3,2.4,unconnected_after_refill,no,58406e1946c427b54251f11c18e05b7550c9cb172680a9095334ec2e09955c2b
ondras12345_CNC__0,phase-2-end,10.0.8,100.0,0,0,0,0,0,0,,24,61,44.6,2.16,not recorded,not recorded,a349d203055181428a5fb0a43e531224f04b91c5f53289308f7c5717c3f57fb0
ondras12345_CNC__0,phase-4-end,10.0.8,100.0,0,0,0,0,0,0,,21,62,46.4,2.3,complete,not recorded,25b48f4219cfd3030a748f2ab250b32ccc9f38ef4d86985705178fede31b590d
ondras12345_CNC__0,B0,10.0.9,100.0,0,0,0,0,0,0,,21,61,43.8,2.29,complete,no,25b48f4219cfd3030a748f2ab250b32ccc9f38ef4d86985705178fede31b590d
ondras12345_CNC__0,B1,10.0.9,100.0,0,0,0,0,0,0,,21,61,43.6,2.27,complete,no,25b48f4219cfd3030a748f2ab250b32ccc9f38ef4d86985705178fede31b590d
ondras12345_CNC__0,B2,10.0.9,100.0,0,0,0,0,0,0,,21,63,43.6,2.25,complete,no,25b48f4219cfd3030a748f2ab250b32ccc9f38ef4d86985705178fede31b590d
screwbreaker_ScartPCB__0,phase-2-end,10.0.8,100.0,0,0,0,0,4,3,copper_edge_clearance:1,53,106,17.0,0.96,not recorded,not recorded,ca1c85e3dba260bf303f72289666955f873757fac3027b761d2c810cdc55890b
screwbreaker_ScartPCB__0,phase-4-end,10.0.8,100.0,0,0,0,0,4,3,copper_edge_clearance:1,53,106,15.8,0.94,unconnected_after_refill,not recorded,6ec2e276c6ea5e367b27d5785943bc75ede462fbb193b4cb4225bb501b5435da
screwbreaker_ScartPCB__0,B0,10.0.9,100.0,0,0,0,0,4,3,copper_edge_clearance:1,53,107,16.4,0.92,unconnected_after_refill,no,75ccd7445b837352f7f60b424d811906547384cc72343c507f69a6ad9bdb94d5
screwbreaker_ScartPCB__0,B1,10.0.9,100.0,0,0,0,0,4,3,copper_edge_clearance:1,53,107,15.9,0.95,unconnected_after_refill,no,668e47ff26ea0a6e6fc65a4508d818694f09857bbd9c3245e087836eafa1c8ab
screwbreaker_ScartPCB__0,B2,10.0.9,100.0,0,0,0,0,4,3,copper_edge_clearance:1,53,105,16.5,0.97,unconnected_after_refill,no,c427f9050e59d27c35b953730b44440ac4457816bb274544dd72b65d55e9eb53
sfast_ovc__7,phase-2-end,10.0.8,100.0,0,0,0,0,210,42,clearance:8;solder_mask_bridge:160,208,601,255.6,5.43,not recorded,not recorded,2f90d4903e0a6b54c2b94f1e099fcf912d28d8d41c771e3a635bed5d67c2ebfc
sfast_ovc__7,phase-4-end,10.0.8,100.0,0,0,0,0,213,45,clearance:8;solder_mask_bridge:160,204,537,166.6,5.51,unconnected_after_refill,not recorded,1db713fffdd39dff334fbed4d4dd3fc4bc4098501a993132907938c03302cf7a
sfast_ovc__7,B0,10.0.9,100.0,0,0,0,0,213,45,clearance:8;solder_mask_bridge:160,204,445,166.0,5.5,unconnected_after_refill,no,281602c05d2302330de08cfe14746e33d1927eecf254cb418ebc9f8d8d6d769b
sfast_ovc__7,B1,10.0.9,100.0,0,0,0,0,213,45,clearance:8;solder_mask_bridge:160,204,531,165.4,5.49,unconnected_after_refill,no,a441f1f4d6092c5fda7729db362e42cc942929fcaf1f39f07175dd3341e06f7a
sfast_ovc__7,B2,10.0.9,100.0,0,0,0,0,213,45,clearance:8;solder_mask_bridge:160,204,449,167.6,5.54,unconnected_after_refill,no,9a2c391dc31b422e728627e88aaa5181268076099ffaf54bac6f140179126dba
spectrumero_filestick__0,phase-2-end,10.0.8,100.0,0,0,0,0,3,3,,38,1859,146.2,5.99,not recorded,not recorded,859f5c5bccc2e2db9dae12e38b3cb184eb2e897c8583e865b0ae4424e727ad1c
spectrumero_filestick__0,phase-4-end,10.0.8,100.0,0,0,0,0,4,4,,31,494,157.2,5.9,unconnected_after_refill,not recorded,0e46306ae2105b7c8c20d58ee1b19ba08de4a689a34011887e126042712075c0
spectrumero_filestick__0,B0,10.0.9,100.0,0,0,0,0,4,4,,31,486,152.5,5.93,unconnected_after_refill,no,39a54654750295a770733db53fcc9b6fb1c5831299219ea57d1efc669072ec29
spectrumero_filestick__0,B1,10.0.9,100.0,0,0,0,0,4,4,,31,484,149.8,5.93,unconnected_after_refill,no,13ba849e2f818d333e38414100b63fa57d92663494f605de49b8ccc14b416b0c
spectrumero_filestick__0,B2,10.0.9,100.0,0,0,0,0,4,4,,31,484,151.3,6.0,unconnected_after_refill,no,7c0b5d09f6d515ff5990a227c34d337e30a660ace063638bd9d30606ac0f2ff9
the-flame-trench_Singularity__3,phase-2-end,10.0.8,90.95,44,28,2,30,495,25,clearance:71;drill_out_of_range:199;hole_clearance:1;via_diameter:199,588,41991,3826.5,5.22,not recorded,not recorded,52d0bc1d58424018436c2447c55c9064d9ab103f9aa78ff8ec1838ca399e817f
the-flame-trench_Singularity__3,phase-4-end,10.0.8,90.95,44,28,2,30,495,25,clearance:71;drill_out_of_range:199;hole_clearance:1;via_diameter:199,588,43095,3826.9,5.2,open_connections,not recorded,be0eb8230b51264f39160ba5941cefa4b8559b7c84cb6740fa5893c0305aded4
the-flame-trench_Singularity__3,B0,10.0.9,91.36,42,33,3,36,498,32,clearance:68;drill_out_of_range:199;via_diameter:199,592,44848,3882.6,5.26,open_connections,yes: engine_time_limited,4c161334edc7d710e028b16643e7de0ae9427ea947fc54f1cae1cdb0b034bfe4
the-flame-trench_Singularity__3,B1,10.0.9,91.36,42,33,3,36,498,32,clearance:68;drill_out_of_range:199;via_diameter:199,592,44608,3900.5,5.21,open_connections,yes: engine_time_limited,a38430eeaa6f18b9dbedcd1c9cb71da8ef1fd15f81c0568319a44782c37ac167
the-flame-trench_Singularity__3,B2,10.0.9,91.36,42,33,3,36,498,32,clearance:68;drill_out_of_range:199;via_diameter:199,592,44754,3889.5,5.25,open_connections,yes: engine_time_limited,e12d0b0226f2b5cd2161d210232798eb02eae0f6fba57356f1de839f797fec9e
wyager_vumeter__0,phase-2-end,10.0.8,100.0,0,0,0,0,26,2,annular_width:10;copper_edge_clearance:10;solder_mask_bridge:4,29,199,72.2,2.3,not recorded,not recorded,3e43c5fc24d358d70043e5cbcdea04c49b1e762a761fcb94993ceb1a0b4cad2e
wyager_vumeter__0,phase-4-end,10.0.8,100.0,0,0,0,0,27,2,annular_width:10;copper_edge_clearance:10;solder_mask_bridge:4;track_dangling:1,27,165,68.2,2.36,complete,not recorded,ac44a7cda609b341dadb970841a0a66b4799c0787ff238f070672c404abc4da0
wyager_vumeter__0,B0,10.0.9,100.0,0,0,0,0,27,2,annular_width:10;copper_edge_clearance:10;solder_mask_bridge:4;track_dangling:1,27,167,70.6,2.35,complete,no,ac44a7cda609b341dadb970841a0a66b4799c0787ff238f070672c404abc4da0
wyager_vumeter__0,B1,10.0.9,100.0,0,0,0,0,27,2,annular_width:10;copper_edge_clearance:10;solder_mask_bridge:4;track_dangling:1,27,170,69.2,2.36,complete,no,ac44a7cda609b341dadb970841a0a66b4799c0787ff238f070672c404abc4da0
wyager_vumeter__0,B2,10.0.9,100.0,0,0,0,0,27,2,annular_width:10;copper_edge_clearance:10;solder_mask_bridge:4;track_dangling:1,27,167,68.9,2.36,complete,no,ac44a7cda609b341dadb970841a0a66b4799c0787ff238f070672c404abc4da0
zl2brg_ZLPLL__0,phase-2-end,10.0.8,99.32,1,1,0,1,78,0,clearance:19;copper_edge_clearance:16;solder_mask_bridge:43,323,4312,1621.1,4.07,not recorded,not recorded,36b89703dfc0d68b1c456cfcd69f907814f80d94e8acdb18262fd8701e07932e
zl2brg_ZLPLL__0,phase-4-end,10.0.8,99.32,1,1,0,1,78,0,clearance:19;copper_edge_clearance:16;solder_mask_bridge:43,323,4230,1588.5,4.25,open_connections,not recorded,36b89703dfc0d68b1c456cfcd69f907814f80d94e8acdb18262fd8701e07932e
zl2brg_ZLPLL__0,B0,10.0.9,99.32,1,1,0,1,78,0,clearance:19;copper_edge_clearance:16;solder_mask_bridge:43,323,4228,1577.3,4.28,open_connections,no,36b89703dfc0d68b1c456cfcd69f907814f80d94e8acdb18262fd8701e07932e
zl2brg_ZLPLL__0,B1,10.0.9,99.32,1,1,0,1,78,0,clearance:19;copper_edge_clearance:16;solder_mask_bridge:43,323,4248,1585.6,4.02,open_connections,no,36b89703dfc0d68b1c456cfcd69f907814f80d94e8acdb18262fd8701e07932e
zl2brg_ZLPLL__0,B2,10.0.9,99.32,1,1,0,1,78,0,clearance:19;copper_edge_clearance:16;solder_mask_bridge:43,323,4242,1577.1,4.02,open_connections,no,36b89703dfc0d68b1c456cfcd69f907814f80d94e8acdb18262fd8701e07932e
znuh_co2mon__0,phase-2-end,10.0.8,100.0,0,0,0,0,7,0,copper_edge_clearance:7,211,204,164.0,1.93,not recorded,not recorded,ef6b1ced3fd162645556a618bd85ed703afd9ee3cbf1ffc2b3bccb130591bfba
znuh_co2mon__0,phase-4-end,10.0.8,100.0,0,0,0,0,7,0,copper_edge_clearance:7,210,204,164.0,1.97,complete,not recorded,2848441d7ddfa0642a0baebe6bea640e665e38e1b4eaa04305d798f86836c363
znuh_co2mon__0,B0,10.0.9,100.0,0,0,0,0,7,0,copper_edge_clearance:7,210,199,159.2,2.0,complete,no,2848441d7ddfa0642a0baebe6bea640e665e38e1b4eaa04305d798f86836c363
znuh_co2mon__0,B1,10.0.9,100.0,0,0,0,0,7,0,copper_edge_clearance:7,210,200,160.1,1.95,complete,no,2848441d7ddfa0642a0baebe6bea640e665e38e1b4eaa04305d798f86836c363
znuh_co2mon__0,B2,10.0.9,100.0,0,0,0,0,7,0,copper_edge_clearance:7,210,200,159.7,1.97,complete,no,2848441d7ddfa0642a0baebe6bea640e665e38e1b4eaa04305d798f86836c363
```

## 3. What changed between 10.0.8 and 10.0.9 (phase-4-end arm B against B0)

First: **the extra board explains none of it** - both rows cover the same 22 boards; juniper is in neither. Second: **the two rows differ in plugin as well as KiCad** (aada014 at 10.0.8, 370b329 at 10.0.9; #315 and #316 sit between them), so nothing in this section is attributable to the KiCad bump alone - see correction 3 above.

**Splits 60 -> 67 (+7), per board** (splits_signal / splits_pour, RESULTS-WIDEAB.md + harvest.json for 10.0.8; RESULTS-FLAGS-B0B1B2.md + flags/harvest.json for 10.0.9):
- the-flame-trench_Singularity__3: **+6** (28/2 -> 33/3)
- RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0: **+1** (10/0 -> 11/0)
- jamesturton_bose-qc35-usb-c__0: **+1** (8/0 -> 8/1)
- dbeinder_han-mosquito__1: **-1** (5/1 -> 5/0)
- All other boards: 0. Net +7.

**via_dangling 253 -> 261 (+8), per board** (census.json set-b rows for 10.0.8; flags/census.json b0 rows for 10.0.9):
- the-flame-trench_Singularity__3: **+7** (25 -> 32)
- ThePurpleOne_volumer__1: **+1** (11 -> 12)
- All other boards: 0. Net +8.

**The six boards whose gate triples are not identical** (unconnected / splits / copper), 10.0.8 arm B -> B0:
- the-flame-trench_Singularity__3: (44, 30, 495) -> (42, 36, 498)
- RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0: (12, 10, 38) -> (13, 11, 38)
- jamesturton_bose-qc35-usb-c__0: (8, 8, 34) -> (9, 9, 34)
- dbeinder_han-mosquito__1: (7, 6, 143) -> (6, 5, 143)
- ThePurpleOne_volumer__1: (3, 3, 16) -> (3, 3, 17) - same unconnected and splits totals; the composition changed (the GND pour split out, a QSPI_SD0 signal split in) and copper rose by 1
- mlab-modules_PROGLOG01__0: (0, 0, 116) -> (0, 0, 114)
The other 16 boards have identical triples across the version change.

**Cause, per board:**
- jamesturton_bose-qc35-usb-c__0: **attribution corrected (owner, 2026-12-18).** As first written this bullet called the movement run-to-run variation, evidenced; that is too strong. B0 and B1 delivered byte-identical boards here, and the one differing item (the R13 pad 1 GND connection, section 4) moved only under B2, where --pair-negotiate also changed - so within 10.0.9 the movement is associated with the flag configuration, not with run noise. Against the single 10.0.8 run its cause stays unassigned among KiCad version, plugin change (aada014 -> 370b329) and variance.
- the-flame-trench_Singularity__3, RWeick, dbeinder_han-mosquito__1: **unproven.** Their 10.0.9 triples are identical across B0, B1 and B2 (three runs each), so the 10.0.9 side is reproducible; the 10.0.8 side rests on a single run per board, so a KiCad-version effect, the plugin change (aada014 -> 370b329, including #315 and #316) and run-to-run variance cannot be separated from these records. The run that would answer it: arm-B repeats of these boards under KiCad 10.0.8 (the repeats protocol of RESULTS-WIDEAB-ANALYSIS.md item 3, which covered only sfast, SK21 and homerow). Separating the KiCad effect from the plugin effect strictly needs one plugin held across both KiCad versions (or both plugins on one version) - no such run exists.
- ThePurpleOne_volumer__1 (via_dangling +1) and mlab-modules_PROGLOG01__0 (copper -2): **unproven**, same reason - a single 10.0.8 run each. (mlab's B0 copper, 114, equals its phase-2-end value under 10.0.8.)

## 4. The flags

**B1 - byte-identical or only equal in totals?** Both kinds exist. 11 of the 23 delivered boards are **byte-identical** to B0 (flags/harvest.json board_sha256): ANYB0DYTH3R3_OnBoard__4, SK21_TemperatureMonitor__0, Seborah_FF1__0, e3w2q_Kasumigasane-keypad__0, homerow-ca_Contra__0, jamesturton_bose-qc35-usb-c__0, mathias_swept-crkbd__1, ondras12345_CNC__0, wyager_vumeter__0, zl2brg_ZLPLL__0, znuh_co2mon__0. The other 12 differ in bytes only: on all 23 boards the gate triple, the census fault total, the fault-by-type profile and the via count are identical between B0 and B1 (flags/census.json) - the known byte-level nondeterminism, with zero outcome difference.

**Did --finish-rip-walls ever trigger inside the engine?** **Not recorded.** The engine reports no counter or log line for this flag: no ledger anywhere in the B1 tree mentions rip_walls, and no route.json key names it (all 29 B1 route.jsons scanned). The only rip-related fields are the generic work-accounting rip counters (work.total.rips, all of it under negotiation), and those are **identical between B0 and B1 in the delivered route.json of all 23 boards**. So the records show no instance of the flag acting, and no internal trace either way; its measured effect on outcomes is zero.

**B2 - every board that differs from B0 in any column:** exactly two.
- jamesturton_bose-qc35-usb-c__0: unconnected 9 -> 8, splits_pour 1 -> 0, vias 27 -> 23, completion 83.64% -> 85.45%, wall 5,711 -> 5,562 s. The closed item is the census missing connection between pad 1 [GND] of R13 on B.Cu and the GND zone (flags/census b0 vs b2 drc data, via RESULTS-FLAGS-B0B1B2.md). Caveat from the same record: the identical item was also absent from the 10.0.8 arm-B final for this board, so it is a knife-edge item and the closure cannot be credited to --pair-negotiate with confidence.
- juniper-garden_twig_temp_humidity_sensor__1: vias 127 -> 130, wall 313 -> 645 s; every outcome term unchanged.
All other 21 boards are identical to B0 on unconnected, splits, copper, via_dangling, every other fault type, vias and completion; they differ only in wall time, peak memory and delivered bytes.

**juniper under B2 - the reconciliation.** juniper is **not** in the 22-board totals. On the 22 boards, B2's vias 2,889 against B0's 2,893 (-4) is entirely jamesturton (27 -> 23), and B2's wall 93,310 s against B0's 93,364 s (-54 s) is the 22-board sum. juniper's +3 vias and +332 s wall appear only in the record's 23-board totals, where they reconcile exactly: vias 3,020 (B0) -> 3,019 (B2) = -4 + 3; wall 93,677 s (B0) -> 93,955 s (B2) = -54 + 332 = +278 s. The two statements in the report were about different board sets; there is no contradiction.

**Leg counts - 29 against 77.** They count different things, both per configuration, both over all 23 boards (harvest_flags.py audit of the run dirs):
- **77** = ledger records with step "route" across **all** job dirs in each run dir - 39 job dirs per configuration (23 delivered jobs + 16 internal candidate jobs) - classified by the exit_reason the Step 2 wiring recorded on each: complete x9, open_connections x56, unconnected_after_refill x12. (B0 split: 54 of the 77 sit in delivered jobs, 23 in candidate jobs. Example: harmalkar B0's delivered job holds 3 route records - the engine record plus two per-pass records - against 1 route.json file.)
- **29** = route.json files across the same 39 job dirs - one per engine invocation that wrote one. The flag-reach audit counted these files: B1 29/29 carry --finish-rip-walls in run.options, B2 29/29 carry --pair-negotiate, B0 0 of 29 carry either.
- A third number for scale: the delivered jobs alone hold 23 route.json files per configuration, exactly one per board.

## 5. The named cases

### ThePurpleOne_volumer__1

Full results (unconnected / splits_signal / splits_pour / copper; vias; via_dangling):
- phase-2-end (10.0.8, RESULTS-WIDEAB.md): 2 / 1 / 1 / 16; vias 83; via_dangling 11
- phase-4-end (10.0.8, RESULTS-WIDEAB.md): 3 / 2 / 1 / 16; vias 65; via_dangling 11
- B0 (10.0.9): 3 / 3 / 0 / 17; vias 73; via_dangling 12
- B1 (10.0.9): 3 / 3 / 0 / 17; vias 73; via_dangling 12
- B2 (10.0.9): 3 / 3 / 0 / 17; vias 73; via_dangling 12

Open items, from the census drc.json of each delivered board (kicad_version field 10.0.8 / 10.0.9 respectively):
- phase-2-end leaves 2: **+3V3** (U2 pad 44 to U2 pad 43 - a pour split) and **/SWD** (U2 pad 25 to J1 pad 1).
- phase-4-end leaves 3: **GND** (USB1 pad 12 to the GND zone - the named island), **/rp2040/QSPI_CLK** (U1 pad 6 to U2 pad 52) and **/SWCLK** (U2 pad 24 to J2 pad 1).
- B0, B1 and B2 leave the same 3, item-identical in all three configs: **/rp2040/QSPI_SD0** (U1 pad 5 to U2 pad 53), **/SWD** (U2 pad 25 to J1 pad 1) and **/RE1_A** (U2 pad 2 to a track stub). No GND item and no USB1 item appears in any 10.0.9 config.

Which items phase-2-end did connect: all three that phase-4-end left open (GND, QSPI_CLK, SWCLK). In the other direction, phase-4-end connected both items phase-2-end left open (+3V3, /SWD) - the +1/-1 arithmetic of RESULTS-WIDEAB-ANALYSIS.md item 2.

**What shows the KiCad version settled the USB1.12 island? Nothing in the records proves that - it is unproven.** What the records do show: the island is a refill-stage GND pour split that forms under **both** versions. In the 10.0.8 arm-B delivered job it is present from gate-002 and still present at the final gate (gate-008), the finisher having reconnected four of the five stranded pads (RESULTS-WIDEAB-ANALYSIS.md item 2). In the 10.0.9 delivered jobs it is likewise present at intermediate gates - GND sits in split_pour_nets at 10 of the 16 gate records in B0, and 9 of 16 in B1 and in B2 - and absent from the final gate in all three: a finishing stage closed it during those runs. So the mechanism (island forms at refill) did not change with the version; the finisher's outcome on this board did. With one 10.0.8 run against three 10.0.9 runs, three candidate causes cannot be separated: "the KiCad version changed the finisher result", "the plugin change changed it" (aada014 -> 370b329; the finisher is plugin code, and #316 changed its per-fault census and stage budget) and "run-to-run variation". The run that would answer it: arm-B repeats of ThePurpleOne under KiCad 10.0.8 (the repeats protocol) - if the island survives every 10.0.8 repeat while closing in every 10.0.9 run, the version is implicated; a single 10.0.8 repeat that closes it would show variance.

### juniper-garden_twig_temp_humidity_sensor__1

Triples (unconnected / splits_signal / splits_pour / copper), vias, via_dangling, wall:
- phase-2-end (10.0.8, RESULTS-ITEM3-STEP1.md): 0 / 0 / 0 / 32; vias 128; via_dangling 1; wall 220 s
- phase-4-end (10.0.8, RESULTS-ITEM3-STEP1.md): 1 / 0 / 1 / 33; vias 127; via_dangling 2; wall 311 s
- B0 (10.0.9): 1 / 0 / 1 / 33; vias 127; via_dangling 2; wall 313 s
- B1 (10.0.9): 1 / 0 / 1 / 33; vias 127; via_dangling 2; wall 318 s
- B2 (10.0.9): 1 / 0 / 1 / 33; vias 130; via_dangling 2; wall 645 s

The split that remains, in every phase-4-end configuration: **GND** - the census item reads "Zone [GND] on F.Cu, priority 0" against "Pad 3 [GND] of U6 on F.Cu" (flags/census b0 drc.json, kicad_version 10.0.9): after zone refill, U6 pad 3's GND pour island on F.Cu reaches no part of the GND zone fill. It is the Step 1 regression exactly (phase-2-end delivers 0 unconnected on this board; phase-4-end leaves this one item in all four of its measured configurations). Neither flag changes it; B2 only makes the same outcome cost more (+3 vias, 2.1x wall).

### harmalkar_satellite-prototype__2

Results (unconnected / splits_signal / splits_pour / copper; vias; via_dangling; wall; peak):
- phase-2-end (10.0.8): 2 / 2 / 0 / 286; vias 242; via_dangling 54; wall 11,243 s; peak 2.99 GiB
- phase-4-end (10.0.8): 1 / 1 / 0 / 291; vias 225; via_dangling 61; wall 14,293 s; peak 3.13 GiB
- B0 (10.0.9): 1 / 1 / 0 / 291; vias 225; via_dangling 61; wall 11,524 s; peak 3.00 GiB
- B1 (10.0.9): 1 / 1 / 0 / 291; vias 225; via_dangling 61; wall 11,600 s; peak 3.01 GiB
- B2 (10.0.9): 1 / 1 / 0 / 291; vias 225; via_dangling 61; wall 11,591 s; peak 2.99 GiB

Its +7 via_dangling step (54 -> 61, the largest single share of the wider A/B copper gap) appears under phase-4-end at 10.0.8 and is unchanged across the series change (KiCad bump and plugin change together) and by either flag (61 in B0, B1 and B2).

**Were its legs time-limited? Yes - in every configuration.** The delivered job's route.json records time_limited=true, stopped_by="time" and deterministic=false in both 10.0.8 arms and in B0, B1 and B2 (read directly from the route.json files). Under 10.0.9 the delivered job ledgers also carry the nondeterministic record with source engine_time_limited (all three configs). The delivered leg's exit_reason is open_connections under phase-4-end and in B0/B1/B2; phase-2-end emits no exit_reason (not recorded). RESULTS-WIDEAB-ANALYSIS.md item 3 already flags the consequence: harmalkar was not repeated (its ~4 h wall), and its numbers are the least repeatable in the set precisely because its legs run to the time limit.

## 6. Phase-4-end against phase-2-end (the comparison adoption rests on)

**Is there any phase-2-end result on these boards under KiCad 10.0.9? No.** Neither series ran phase-2-end under 10.0.9 on any of the 22 boards (or on juniper). The only phase-2-end results under 10.0.9 anywhere in the records are the #356 gate check (agent-runs/fix-356/RESULTS-356.md): gate dicts re-judged with the packaged phase-2-end binary on the selftest boards mapone, hbridge, co2mon and vumeter - fixture boards, not this set (the set's znuh_co2mon__0 and wyager_vumeter__0 are dataset boards, not those fixtures), and gate re-judgements of staged boards, not AUTO runs. They say nothing about phase-2-end's outcomes on the 22.

**Wall-time estimate for the missing run (ESTIMATE, not a measurement; not started):** about **92,840 s (~25.8 h)** of serial ML350 wall for phase-2-end on the same 22 boards under 10.0.9. Basis: the measured arm-A wall on the identical boards and prepared inputs under 10.0.8 is 92,840 s (RESULTS-WIDEAB.md). The only measured wall effect of the KiCad bump is arm B's -3.6% (96,877 s -> 93,364 s); if arm A moved the same way, the figure would be ~89,500 s. The estimate is the 10.0.8 figure, with that adjustment noted.

**B0 against phase-2-end under 10.0.8, per board** (triples are unconnected / splits / copper; phase-2-end judged under KiCad 10.0.8, B0 under 10.0.9 - a cross-version comparison, see the note below):
- **B0 worse (6):** RWeick_G0-022M6-Pelican-Monster-Brain-for-GBC__0 (12, 10, 38) -> (13, 11, 38); ThePurpleOne_volumer__1 (2, 2, 16) -> (3, 3, 17); jamesturton_bose-qc35-usb-c__0 (8, 8, 34) -> (9, 9, 34); sfast_ovc__7 (0, 0, 210) -> (0, 0, 213); spectrumero_filestick__0 (0, 0, 3) -> (0, 0, 4); wyager_vumeter__0 (0, 0, 26) -> (0, 0, 27)
- **B0 better (2):** SK21_TemperatureMonitor__0 (0, 0, 16) -> (0, 0, 15); dbeinder_han-mosquito__1 (7, 6, 143) -> (6, 5, 143)
- **Mixed (2):** harmalkar_satellite-prototype__2 (2, 2, 286) -> (1, 1, 291) - unconnected and splits better, copper +5 worse; the-flame-trench_Singularity__3 (44, 30, 495) -> (42, 36, 498) - unconnected -2 better, splits +6 and copper +3 worse
- **Identical triples (12):** ANYB0DYTH3R3_OnBoard__4, Seborah_FF1__0, SpaceTeam_EDU_RASPI_HATS__0, e3w2q_Kasumigasane-keypad__0, gabrielpgagne_imu-geolocator-hw__0, homerow-ca_Contra__0, mathias_swept-crkbd__1, mlab-modules_PROGLOG01__0, ondras12345_CNC__0, screwbreaker_ScartPCB__0, zl2brg_ZLPLL__0, znuh_co2mon__0
- **Totals:** phase-2-end 77 / 60 / 1,976, vias 2,946, wall 92,840 s (10.0.8) against B0 76 / 67 / 1,989, vias 2,893, wall 93,364 s (10.0.9). Unconnected -1 and vias -53 favour B0; splits +7 and copper +13 count against it. Note that section 3 attributes most of the splits movement to boards where the cause (KiCad version, plugin change, or variance) is unproven, so this table folds possible KiCad-version and plugin-change effects into the engine comparison.

## 7. Proposal, restated after the details

**What supports adopting phase-4-end over phase-2-end:**
- On Step 1's tally-7 set under 10.0.8 (RESULTS-ITEM3-STEP1.md), phase-4-end was the better engine: totals 10 unconnected / 9 splits / 355 copper against phase-2-end's 14 / 10 / 355, and on the Nomad fixture 0/0/13 in 502 s against 1/1/13 in 1,314 s.
- On the wider 22 at the same version (10.0.8), completion ties (97.62% both arms) with fewer vias (2,880 against 2,946) and a lower peak-memory maximum (17.29 GiB against 20.48 GiB) - the two structural wins survive the wider sample.
- Under 10.0.9, B0 re-baselines arm B with no systematic damage across the combined series change (KiCad 10.0.8 -> 10.0.9 AND plugin aada014 -> 370b329; section 3: 16 of 22 triples identical, and the B0/B1 near-repeat argues the deltas are not noise - but which of the two changes caused them is unassigned), so the 10.0.8 comparison is not invalidated by the series change - it is just not re-proven under 10.0.9 either.

**What counts against it:**
- The wider set does not meet Step 1's exit criterion ("gate triples equal or better"): at 10.0.8 copper is 1,987 against 1,976. RESULTS-WIDEAB-ANALYSIS.md item 3 shows the +11 is real, not noise, and concentrated - via_dangling +10 of it, on harmalkar (+7) and sfast (+3) - and neither opt-in flag touches that population (261 under B0, B1 and B2 alike).
- Wall time: +4.3% at 10.0.8 (92,840 s -> 96,877 s), and ANALYSIS item 4 shows the growth is plugin-side gate DRC time on the boards phase-4-end produces, not engine search.
- Named per-board regressions at 10.0.8 (RESULTS-WIDEAB.md): 8 boards worse under phase-4-end on some term, including ThePurpleOne unconnected 2 -> 3 and - outside the 22 - juniper unconnected 0 -> 1, a GND pour split that phase-2-end does not produce and that persists in every phase-4-end configuration measured since (section 5).

**What is still unproven:**
- The deciding comparison at the current KiCad: phase-2-end has never run on these boards under 10.0.9 (section 6; estimate only).
- Version-vs-variance on the section 3 boards (Singularity, RWeick, dbeinder, ThePurpleOne, mlab): the 10.0.8 side is one run deep.
- Whether --finish-rip-walls does anything at all inside the engine: it leaves no trace in any record (section 4). --pair-negotiate's only outcome change is a knife-edge item that also closed without it.
- harmalkar-class boards: their legs are time-limited in every configuration, so their contribution to any total is the least repeatable part of the evidence.

**Proposal:** unchanged from RESULTS-FLAGS-B0B1B2.md on the flags, and stated plainly on the engine. Adopt **B0** as the configuration - phase-4-end at 40M with both flags off by default; B1 buys literally nothing on 23 boards and B2 nets to zero with its one gain uncreditable and its one cost directly observed. On the engine itself: the records support phase-4-end as no worse overall and structurally better on vias and peak memory, at a real cost in copper (+11 at 10.0.8, all in dangling vias) and wall (+4.3%), with one standing functional regression (juniper's GND split) that phase-2-end does not have. That is a trade the evidence frames but does not settle; the comparison that would settle it - phase-2-end on the same 22 under KiCad 10.0.9, ~92,840 s estimated - has not been run. Production stays on 1.10.2 either way until the owner rules.
