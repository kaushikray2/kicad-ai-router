# KiCad AI Router — Pivot Plan (programme of record from the pivot tag)

**Owner:** kaushikray2. **Drafted:** 2026-11-29. **Pivot base:** `main` @ `29ae8db`.
**Supersedes:** the open sequence of `plan.md` (P2.2–P2.17 and Phase 3 candidates). The Done history stays in `plan.md` as the record. The master-plan Docmost page is retired in favour of this file plus `tracemaker-pivot-plan.md`.

## Product statement
The AI Router is **the product**. It is a KiCad plugin plus a backend that takes a schematic-complete project to a production-ready board:
1. Capture design intent.
2. Auto-place.
3. Human review.
4. Route to completion.
5. Pours and stitching.
6. Sign-off and release package.

TraceMaker is a pinned engine the AI Router drives through a versioned CLI/JSON contract (see `tracemaker-pivot-plan.md`).

**Decision rule for every capability:** the AI Router owns the workflow, the policy, the constraints, the verification and the user experience. TraceMaker is used for heavy geometry only where it already has a measured, better implementation. The AI Router decides which engine call to make, judges the result with its own gate, and can swap or fall back.

## Programme rules
1. **Measure the premise first.** Before any workstream builds, a cheap measurement on dev/train boards must show the problem is big enough to matter: a cause tally, an oracle ceiling or a baseline.
2. **One active implementation lane at a time**, plus one measurement lane. A lane merges or is killed within about 2 weeks.
3. **Audits on release candidates only.** HIGH findings are fixed before release; the rest are batched into the next release.
4. **Weight effort toward the product.** At least half of each phase's effort goes to items whose exit criterion is completion, clean pass or a user-visible workflow step — not to reports or hygiene.
5. **Gates stay as they are.** kicad-cli DRC on zone-refilled boards is the judge. Byte-identity holds for kernel/finisher changes. The held-out guard stays. hbridge stays raw-record only.
6. **KiCad-native first.** Any constraint KiCad 10 can express is written as a KiCad object. The sidecar holds only the rest.

---

## Phase 0 — Pivot freeze & feature preservation (1–2 days)

**Goal:** nothing implemented so far can be lost, and every branch tip is reachable by tag forever.

### 0.1 Push anything local-only (owner, from the zorinbox / ML350 clones)
- The e2e workflow commit `678d88f` (`.github/workflows/e2e.yml`, on `backend-ui`, never pushed: the token lacks `workflow` scope). Push it from your own client.
- Check that no other local-only branches exist:
  ```
  git for-each-ref --format='%(refname:short) %(upstream:track)' refs/heads
  ```
- Check `agent-runs/` records: copy them into a dated archive, or commit them under `bench/records/`, so the evidence behind every verdict survives.

### 0.2 Backfill missing release tags
The remote has tags only up to `v1.11.6`. Create annotated tags on the release commits:

| Tag | Commit |
|---|---|
| v1.7.0 | 50e9582 |
| v1.12.0 | 50e419c |
| v1.12.1 | 4d629f3 |
| v1.12.2 | fe310fe |
| v1.12.3 | 328e62f |
| v1.12.4 | d653e6e |
| v1.12.5 | 90ed3f6 |

v1.8.0–v1.9.6 are optional: 50f47aa, f0cdb28, 4f187a6, bddacf1, bf5cf41, 4553a1c.

### 0.3 Pivot and archive tags (annotated, pushed)
```
git tag -a pivot-2026-11-29 29ae8db -m "AI Router pivot: main before the pivot plan"
git tag -a archive/backend-ui            48f3cdf -m "backend web UI + accounts, PR #271 (35 commits), pre-pivot tip"
git tag -a archive/engineered-nets-gui   51b8ef6 -m "engineered nets P2.8-P2.12 + #42 + GUI (167 commits), pre-pivot tip"
git tag -a archive/engineered-nets       57848bc -m "engineered nets block, pre-GUI tip (contained in engineered-nets-gui)"
git tag -a archive/phase2e-item4         ec8a75b -m "#64/#65 KILL record (A/B RESULTS-AB6), kept by design"
git push origin --tags
```
- Delete `sweep-nets` after tagging. It is the same commit as `engineered-nets` (57848bc).
- Keep `engineered-nets-gui` and `backend-ui` as live branches; they merge in Phases 1 and 2.
- Keep `phase2e-item4` deleted-or-not at the owner's call; the tag preserves it.

### 0.4 Offline backup
```
git bundle create ai-router-pivot-2026-11-29.bundle --all
sha256sum ai-router-pivot-2026-11-29.bundle
```
Store it off-host. Record the sha in this file.

### 0.5 Feature preservation inventory
Commit this table into `docs/pivot-inventory.md`. Every implemented feature is mapped to the phase where it lands.

| Source | Feature (implemented) | Lands in |
|---|---|---|
| main | Portfolio racing, gate + verdict cache, best-so-far / deadline, bench harness + held-out guard, A* kernel + stamper, Section B diagnostics, RepeatGuard, Suggest detector, ilp taxonomy, layer cost, layer law, pour toolkit (stitch/heal/fix_violations/skeleton), Add server, PCM packaging | Kept as-is (base of every phase) |
| backend-ui | Web UI (Bootstrap/Alpine CSP build), accounts/roles/CSRF/sessions/audit, job detail + log streaming + SVG preview, browser job submit, Security/About pages, Caddy HTTPS profile, contract + compat tests, Playwright e2e | **Phase 1** (merge) |
| engineered-nets-gui: markings, markings_model, markings_dialog | Sidecar store + editor GUI (6 sections), verdict bar + Report dialog, Locate | **Phase 2** → becomes the Design Intent wizard |
| engineered-nets-gui: tlcalc | Z0 / Zdiff solver (multi-ply, mask, Cohn validity) | **Phase 2** (calculator of record for the wizard; cross-checked against engine crules) |
| engineered-nets-gui: rfcheck, rfgeom treatments | RF GATE/WARN checks, return vias, fencing, arc smoothing (`cmd_smooth`) | **Phase 2** (checks) / **Phase 5** (fence generation) |
| engineered-nets-gui: powertree, powerplan, wcca, kbclient | Power tree, worst-case current, per-segment sizing, power_widen / power_vias, KB estimation | **Phase 2** (intent) / **Phase 5** (widening) / **Phase 6** (IR-drop report) |
| engineered-nets-gui: lengthmatch, `cmd_meander` | Length/delay groups, chamfered meanders under the exact checker | **Phase 2** (groups) / **Phase 4** (tuning) |
| engineered-nets-gui: hvdomains | IPC-2221B + IEC Tier 1 creepage/clearance, AI-HV netclasses, domain keepouts | **Phase 2** |
| engineered-nets-gui: quietnets | Quiet profiles, isolation keepouts | **Phase 2** |
| engineered-nets-gui: placement_audit, library_rules, board_index (#42, parked) | AIRule* library-rule extraction + placement audit | **Phase 3** (unparked as the placement checker) |
| engineered-nets-gui: backend parity | Sidecar + netlist upload, server/run_job placement | **Phase 2** |
| phase2e-item4 | #64/#65 mechanisms (KILL) | Archive only. Do not port |
| local docs | `autoplacement_plan.md` | **Phase 3** (Stage 1 + §5 kept; solver stages run behind an adapter, see Phase 3) |

**Exit:** all tags pushed and verified with `git ls-remote --tags`, the bundle sha recorded, the inventory committed.

**Status (2026-11-29): DONE.** 18 annotated tags pushed and ls-remote verified (pivot-2026-11-29, archive/* x4, release backfill v1.7.0-v1.12.5; every release commit version-checked in build_package.py + docker/server.py, zero mismatches). Inventory committed in 6fde731. Bundle `ai-router-pivot-2026-11-29.bundle` sha256 62c661544e7926fd559f5b30cf35f90dc1404be2dec20b8047dd5a9a0f95e5d4 (zorinbox agent-runs/pivot-2026-11-29/; owner copies off-host).

---

## Phase 1 — Baseline, consolidation & engine adoption (2 weeks)

**Goal:** one honest number, one plan, the current engine, and the finished UI merged.

1. **Final exam on `pivot-2026-11-29`.**
   - The 49 held-out dataset-v3 boards, Phase 2 stack vs the v1.9.6 stack, on the #62 harness, both numbers reported.
   - This is the baseline every later phase is judged against.
   - Then the engineered-nets merge gate (#131) is satisfied by its own definition.
   - **Status (2026-11-30): DONE.** Both stacks fully terminal on the ML350 (A: 2026-11-30 03:01-11:27 UTC; B: 11:27-15:06 UTC; same driver, 12 concurrent, no re-runs anywhere). Headline over all 49, errors as failures -- stack A (pivot 29ae8db, backend 1.12.5, engine phase-2-end, work 40M shipped): 43 done / 6 errors, 28 complete boards, 5 clean, completion 84.44%, sums (done boards) 177 unconnected / 127 splits / 2,388 copper. Stack B (v1.9.6, engine 0.12.1 release, work 20M shipped): 49 done / 0 errors, 28 complete, 11 clean, completion 95.67%, sums 304 / 246 / 1,507. The headline gap is A's six crash failures (872 base items scored zero-routed). Secondary over the 43 boards both stacks completed: A completion 96.99% (sums 177/127/2,388, 5 clean) vs B 96.23% (232/181/1,389, 10 clean) -- tied on completion, B markedly cleaner. Errors itemised: stack B none; stack A six, all ROUTER, none re-run, all the identical PipelineError at worker.py:233 _copper_endpoint (refs #301): daglem_reDIP-RIOT__0, dotcypress_klaptik-fx__0, gb-archive_gb-hardware__10, suzan-works_XIAO_CH32X035__1, tjclement_bolt__0, EricYufengWu_ME-0193__1. For five, routing had not begun (ledger holds only setup); EricYufengWu's routing had completed twice over (both variants routed; the crash hit the post-route gate summary) -- it still stands as a failure under the error policy. The #301 crash does NOT hit stack B: B completed all six boards, so the secondary set is 43 solely because of A's crashes (absent them it would be 49). Work accounting: neither engine binary emits a literal work_accounting_version (checked in route-JSON keys, binary strings, version output); both populate the same work schema, and matched probes show identical per-search expansion counts -- per-invocation charged-work ratios A/B of 2.73x / 1.96x / 4.12x on the three single-JSON boards support the shipped caps (40M v2 vs 20M v1) as roughly equivalent budgets; B saved no route JSON for 16 boards, so B work figures are lower bounds. Record: agent-runs/final-exam/RESULTS-EXAM.md (sha256 76aa51d7...), with aggregate-final.json and per-board work files beside it on the ML350. Caveat (owner, 2026-11-30): the measured A/B charged-work ratios (2.73x / 1.96x / 4.12x on the three single-JSON boards; B figures are lower bounds on 16 boards) mean stack A may have had up to ~2-4x stack B's compute, so the secondary-set completion tie is NOT an equal-compute result.
2. **Merge `backend-ui` (PR #271).**
   - Its contract and compat tests prove the plugin's API is unchanged.
   - Owner pushes `678d88f`. CI is green.
   - **Status (2026-11-29): DONE.** PR #271 merged as ae0fff8 (parents 6fde731 + 48f3cdf); PR CI green (tests + package, run 46330776457); round-16 issues #272-#290 closed on the merge. Still outstanding: the owner push of `678d88f` (.github/workflows/e2e.yml) from his own client.
3. **Engine adoption: phase-3-end or phase-4-end, whichever TraceMaker tags first** (TraceMaker plan T1).
   - Scratch backend first, then production on the owner's word.
   - Recalibrate the work defaults for `work_accounting_version`.
   - Wire `exit_reason`, `--finish-rip-walls` (opt-in) and `--pair-negotiate` (opt-in).
   - A/B on dev boards: equal or better gate triples.
   - **Status (2026-12-01): IN PROGRESS — Step 1 (A/B measurement) DONE, proposal ADOPT.** Pin under test: TraceMaker phase-4-end (commit a013f365, binary sha256 17bd4010...), pin hash verified before any run. Calibration finding: the shipped 40M work default was calibrated under the v2-style accounting (the plugin recalibration against the Phase 2 engine), so phase-4-end at 40M is the reach-equivalent arm and no work-default recalibration is required; a B@20M probe on the Nomad fixture was outcome-identical (the cap never bound). Dev set (copper-tally 7) plus smoke (hbridge, mapone, Nomad fixture), ML350, serial, identical prepared inputs per arm: set totals A (phase-2-end @ 40M) 14 unconnected / 10 splits / 355 copper, completion 98.13%, vs B (phase-4-end @ 40M) 10 / 9 / 355, completion 98.66% — the equal-or-better criterion is met on totals. Named regressions under B: juniper +1 unconnected (GND pour split at refill; its engine leg routed 100%), STM32-RF +1 copper, pocket-reform +1 copper (delivered unconnected equal). An independent kicad-cli census agrees with the pipeline gates on all 21 delivered boards. Step 2 (exit_reason, --finish-rip-walls and --pair-negotiate wiring) stays queued after Wave 1; production adoption on the owner's word. Record: agent-runs/phase1-item3/RESULTS-ITEM3-STEP1.md (ML350, mirrored on the zorinbox; sha256 45f044d1...).
   - **Owner ruling (2026-12-02): Step 1 ACCEPTED.** The phase-4-end pin and the 40M work default stand; no recalibration. Scratch backend keeps phase-4-end; production stays on 1.10.2 -- no production decision yet. Before a production decision (after Step 2 merges): one wider A/B on at least 20 dev/train boards beyond the copper-tally 7, same two arms at 40M, serial on the ML350, gate triples + vias + wall time + peak memory, every worse board named with its reason; the held-out set stays consumed. Vias note: the engine's -6.4% via saving does not reach delivered boards (849 -> 846 across the dev set) -- the plugin's finishing stages own the delivered via count. juniper's GND split after refill (U6.3 stranded from the C1.2 island, not closed by the finisher) is carried into the copper-tally F6 measurement as a named case; no separate issue, no routing change for it now. Step 2 stays queued behind Wave 1.
   - **Wider A/B (2026-12-08): DONE -- production adoption HOLD pending Step 2.** 22 dev/train boards beyond the copper-tally 7, same two arms at 40M, serial on the ML350, identical prepared inputs per arm. Totals: completion 97.62% on both arms; A (phase-2-end) 77 unconnected / 60 splits / 1,976 copper, 2,946 vias, wall 92,840 s, peak memory max 20.48 GiB; B (phase-4-end) 77 / 60 / 1,987 copper, 2,880 vias, wall 96,877 s, peak memory max 17.29 GiB. The equal-or-better exit criterion is not met on copper across this sample (B +11, +0.6%); vias -2.2% and worst-case memory -16% favour B, wall +4.3% against. Worse under B (8): jamesturton_bose-qc35-usb-c__0 (vias +2), wyager_vumeter__0 (copper +1), sfast_ovc__7 (copper +3), mlab-modules_PROGLOG01__0 (copper +2, vias +1), ThePurpleOne_volumer__1 (unconnected 2 -> 3, splits 2 -> 3; the only outcome regression), harmalkar_satellite-prototype__2 (copper +5), spectrumero_filestick__0 (copper +1), e3w2q_Kasumigasane-keypad__0 (vias +3). Owner ruling (2026-12-08): phase-4-end is neutral, not a win, on the 22 fresh boards; production adoption HOLD pending Step 2 -- production stays on 1.10.2, scratch keeps phase-4-end, and the production question returns after Step 2 merges, with the opt-in flags measured on the same 22 boards. Record: agent-runs/phase1-item3-wideab/RESULTS-WIDEAB.md (ML350, mirrored on the zorinbox; sha256 6806f25f...).
   - **Step 2 (wiring) (2026-12-14): IN PROGRESS -- delivered on branch item3-step2-wiring (PR #360), held for the owner's merge word.** exit_reason is read from route.json into the run record and the ledger for every engine pass, variant and race leg (absent recorded as absent -- the phase-2-end engine does not emit it; the phase-4-end engine emits 'complete' / 'open_connections' / 'unconnected_after_refill'). --finish-rip-walls and --pair-negotiate are opt-in config settings (plugin dialog + both backend config UIs), off by default everywhere including the backend's shipped default config, and reach the engine only when on. With both off, mapone / hbridge / co2mon AUTO under KiCad 10.0.9 are byte-identical to the Step 1 arm-B (phase-4-end) deliveries (mapone 2bb6cbd0..., hbridge f281e8b5..., co2mon 2848441d...; fix_violations recorded no_router_faults on all runs). The b406ff0d... mapone sha quoted in some earlier lane records is the phase-2-end arm-A / packaged-binary delivery, not arm B's -- see the record for the evidence. The 40M work default stands. Harness fix (no product change): the measurement harnesses now also stage the engine config home at /home/airuser and pre-flight-abort when the configured engine path is missing inside the container (the #313 privilege drop had silently discarded the staged HOME; the #356 and #317 lanes each lost runs to engine-less series). Next per the 2026-12-08 ruling: the B0/B1/B2 flag measurement on the same 22 boards after this merges. Record: agent-runs/phase1-item3/RESULTS-ITEM3-STEP2.md (ML350, mirrored on the zorinbox; sha256 2d60d8fd...).
   - **Adoption (2026-12-18): IN PROGRESS -- owner ruling: phase-4-end is the pinned engine for the next release.** Step 2 merged (PR #360 at 370b329, hold round at bea1f6a). The B0/B1/B2 flag measurement (22 wideab boards + juniper, arm B @ 40M, KiCad 10.0.9, plugin 370b329; records agent-runs/phase1-item3-wideab/RESULTS-FLAGS-B0B1B2.md, sha256 ea5841ef... as corrected 2026-12-18, and RESULTS-FLAGS-DETAILS.md, sha256 c53a0b29...) found: B1 (--finish-rip-walls) a measured no-op -- identical outcome terms on all 23 boards; B2 (--pair-negotiate) net zero -- jamesturton unc 9 -> 8 (a knife-edge item that also closed without the flag under 10.0.8) against juniper +3 vias at 2.1x wall for the same outcome; via_dangling 261 under all three configs; neither flag closes juniper. Both flags stay OFF by default. The pin move is this PR (branch item3-adopt-phase4, base 7076d0b): docker/Dockerfile pins TRACEMAKER_REF=phase-4-end, TRACEMAKER_COMMIT=a013f365683a14db9162172552e0315bb930fece, TRACEMAKER_PINNED_SHA256=3e28f5fa9b15924d93cd8a4b8dc16c3958cf3a8e250d5ca72e3d3a1c363c9c51 (the release tarball's sha256 -- not the binary's 17bd4010...). The adoption is an explicit EXCEPTION to this item's 'equal or better gate triples' exit criterion, accepted by the owner: on the 22 wider boards under KiCad 10.0.8 (plugin aada014) copper is 1,976 -> 1,987 (+11, nearly all via_dangling), against vias 2,946 -> 2,880 (-2.2%), peak memory max 20.48 -> 17.29 GiB (-16%), wall +4.3%, and the Step 1 set improving 14/10/355 -> 10/9/355. Carried regressions: ThePurpleOne_volumer__1 (2/2 -> 3/3 unconnected/splits) and juniper (GND refill split 0/0 -> 1/1; stays with F6); harmalkar_satellite-prototype__2 improved 2/2 -> 1/1. Attribution correction (owner, 2026-12-18): the B0-vs-10.0.8 comparison crosses plugin aada014 -> 370b329 (refs #315, refs #316) as well as KiCad 10.0.8 -> 10.0.9, so the splits change (60 -> 67) cannot be assigned to the KiCad bump alone; the splits-cause measurement (plugin 370b329 under KiCad 10.0.8, on the boards whose connectivity changed) runs separately. The phase-4-end release tarball was packaged from the measured binary, rebuilt on 2026-12-18 to add the GPL-3.0 LICENSE text at its root, and rebuilt one final time on 2026-12-19 to add NOTICE (byte-identical to the TraceMaker repo at a013f365: the GPL section 7 CUDA-linking permission and the third-party credits) with every tar member owned by root/0 (72,599,228 bytes; PROVENANCE.txt, LICENSE and NOTICE in its root; extracted binary sha256 17bd4010...) and is kept at agent-runs/phase1-item3/release-phase4end/ on the ML350 and the zorinbox; it was published on 2026-12-26 (UTC), on the owner's approval, as a GitHub release on kaushikray2/TraceMaker at the existing tag phase-4-end (https://github.com/kaushikray2/TraceMaker/releases/download/phase-4-end/tracemaker-0.12.1-linux-x86_64.tar.gz, with THIRD-PARTY-LICENSES.txt as a separate asset). An anonymous download hashes to the pin, and a scratch backend (image built from d6bc2a6, KiCad 10.0.9, ML350) upgraded from phase-2-end through that URL with engine_pin_missing true -> false and mapone 2bb6cbd0...; record agent-runs/phase1-item3/hosted/hosted.log. Hold round on the adoption PR (2026-12-18): the tarball rebuilds moved TRACEMAKER_PINNED_SHA256 from 380190bc76b4 to 297f441339c0 (LICENSE, 2026-12-18) and then to 3e28f5fa9b15 (NOTICE + root ownership, 2026-12-19), each before anything was hosted (no consumer exists; each disclosed on the PR); neither older hash remains a current value anywhere, and the backend now warns at startup and on /health (engine_pin_missing, with a banner in both web UIs) when the pinned build is not installed, so a missed engine upgrade no longer looks like a success. Adoption stays IN PROGRESS until the adoption PR is merged and the splits-cause result is in. Production stays on 1.10.2; no deployment, no release, no tag. Record: agent-runs/phase1-item3/RESULTS-ITEM3-ADOPT.md.
   - **Splits cause (2026-12-26): RWeick answered, four boards inferred.** The plugin did not move RWeick from 12/10/38 to 13/11/38 (unconnected/splits/copper). Control run: plugin aada014, KiCad 10.0.8, engine phase-4-end (binary 17bd4010...), work 40M, knowledge base not writable -> 13/11/38, 409 vias, with final copper identical item for item to every 370b329 run (KiCad 10.0.8 and 10.0.9). The likely cause is the engine's knowledge base, which routes earlier failures first: arms A and B used it on this board, the flags and splits series could not (file ownership in the test homes). ThePurpleOne, dbeinder, jamesturton and Singularity show the same pattern in their records but were not re-run. Not proved: that restoring the knowledge base alone brings 12/10/38 back. The PLUGIN verdict in RESULTS-SPLITS-CAUSE.md is wrong for RWeick and unconfirmed for its other three boards; B0/B1/B2 against wide arms A/B crosses knowledge base on -> off. Record: agent-runs/phase1-item3-wideab/control/RESULTS-CONTROL.md.
4. **Ready-to-fix rulings:**
   - #265: `_cands_conflict` victim-net conflict, a one-condition fix.
   - #269: a probe timeout ranks *behind* a completed verdict, and deterministic runs are labelled when any wall-clock timeout fires.
   - #266 (net roles by name) is deferred to Phase 2. Markings and intent supply the roles.
   - #164/#165/#166: rule them or close them as won't-do.
   - **Status (2026-11-29): #265 and #269 DONE.** #265 fixed in c4e6e75, #269 fixed in cf38c69 (both subjects = issue titles verbatim; fail-before/pass-after regression tests for each); merged to main in 0d54c24; both issues closed. Branch suites pytest 400 / standalone 86; mapone AUTO byte-identical vs main. #164/#165/#166 RULED by the owner 2026-11-29 (comments on each issue): #165 APPROVED Option B, highest priority of the three, with snapshot-overhead reporting; #166 APPROVED for fix_violations only (stitch/heal extension gated on a dev/train ledger count); #164 APPROVED in principle, merge held until the final exam numbers are recorded, PR must name every changed board + old vs new census + re-baselined acceptance numbers. Sequence: ilp_repair disposition, then #165, #166, #164. Owner addendum on #269: the ledger must record which leg/probe timed out when a timeout sets deadline_hit. #266 deferred to Phase 2 as planned.
   - **Status (2026-11-30): #165 DONE (Option B, owner merge approval 2026-11-30).** Per-fault snapshot/rollback in cmd_fix_violations (fix commit subject = issue title verbatim; per-fault outcomes in the ledger via fault_outcomes; aggregate gate unchanged as backstop). Regression test reproduces the net-negative batch +2 case (fails on main, passes on the branch). Dev-board identity: all 8 engaged fix_violations calls across 5 dev boards replayed -- no board's result changes (outcomes + copper geometry; raw bytes differ between any two worker runs, main-vs-main control included). One named case: a Singularity level trade (501 -> 501) is kept, as on main -- the strictly-more question belongs to #166. Snapshot overhead: ~13-15 s per fault that stands (the kicad-cli DRC census per stood fix), zero added cost when nothing stands, peak memory unchanged in class. Merged d4b240f; merged-tree suites pytest 446 / standalone 98; refs #165 (issue left open for the owner's verification and closure). Record: agent-runs/fix-165/RESULTS-165.md.
   - **Status (2026-11-30): refs #306 DONE** (PR #309 merged 7b32b0c on the owner's word, 2026-11-30). Timed-out finish_attempt can no longer orphan its finish_attempt_once rungs: tree kill on timeout at both levels (rungs share the coordinator's process group), private per-rung output moved onto out_path only on a routed verdict, and one shared ladder budget inside the caller's timeout so rung timeout_hit is reachable on the AUTO path. Regression test fails on main / passes on the branch; suites pytest 446 / standalone 99; mapone AUTO byte-identical. Record: agent-runs/fix-306/RESULTS-306.md.
   - **Status (2026-11-30): refs #301 DONE** (PR #328 merged to main at dcaad6a on the owner's word after his verification; issue closure is the owner's). cmd_summary no longer dies on a pad-less fragment that touches a pour: _copper_endpoint dispatches on item type (vias by position, tracks/arcs by their ends) and zones -- which GetConnectedItems returns for pour-touching fragments and which have no GetStart/GetEnd -- contribute no segment ends. Reproduced on a synthetic board with the exact exam failure shape (worker exit 1, AttributeError at worker.py:233, no result line); regression test fails on main / passes on the branch; suites pytest 449 / standalone 99; mapone AUTO byte-identical. No held-out board was touched. Record: agent-runs/fix-301/RESULTS-301.md. Owner review F1 part 2 added on the same branch before the merge (owner-verified): cmd_summary's three report-only censuses (via_on_pad, pour_stranded, split_details) run guarded -- a census failure records {'error': '<Type>: <message>'} in the summary (the via_on_pad slot itself; pour_stranded_error / split_details_error keys for the other two), surfaces in the gate record (ledger.json), is logged once, and the summary completes with gate numbers unchanged; gate-critical counts stay unwrapped and still fail loudly. Regression test tests/test_summary_census_guard.py; evidence appended to the same record.
   - **Status (2026-11-30): refs #307 DONE** (PR #329 merged to main at 1233d28 on the owner's word after his verification; issue closure is the owner's). A failed or timed-out kicad-cli census inside fix_violations now fails only the fault being verified (rollback, outcome census_error, batch continues); a census timeout adds timeout_hit / timeout_children ['fix_census'], consumed by tool_fix_violations as nondeterministic (the #302 flag, never deadline_hit). Regression test fails on main / passes on the branch. Main was merged into the branch before the merge (merge commit d298920; no rebase, per the owner's ruling), so the merged tree carries both the #301 census guard and this change, verified identical to the branch tip's tree. Final evidence on the merged tip d298920, all arms on the ML350: collection 459 tests in 31 s; pytest pcbnew-capable 454 passed / 5 skipped; pytest pcbnew-free 352 passed / 39 skipped with the census file at exactly 3 skipped; standalone 102 pass / 0 fail; mapone AUTO pair byte-identical on that host. Record: agent-runs/fix-307/RESULTS-307.md.
   - **Status (2026-12-02): refs #310 DONE** (fourth-review programme, Wave 1; PR #330 merged at 56b280e, branch fix-310-token-scope, head 76a5510). The shared bearer token is scoped in _guard to the routes the plugin calls (/api/runs* only; /health is public) and its identity carries role operator: users, sessions, token rotate, the masked token view, audit, config, /api/system, /api/tracemaker/* and the whole self-test surface answer 403 to a bearer identity and require a user session with the matrix role. The owner's review on the PR took /api/selftest* out of the token's scope (the token had been able to record baselines) and dropped the bearer role from admin to operator. Legacy token sign-in (the air_token cookie and /login) is retired once user accounts exist: an explicit legacy_token_login: true is then ignored, and the Security settings show it unavailable with the reason; before any account exists the legacy flow is unchanged. Evidence (ML350 container): fail-before (token recorded baselines; forced-on legacy sign-in administered over existing accounts) / pass-after; collection 468, pcbnew-capable 463 passed / 5 skipped, pcbnew-free 361 / 39, standalone 104 files; mapone AUTO pair byte-identical. Records: agent-runs/fix-310/RESULTS-310.md and RESULTS-310B.md.
   - **Status (2026-12-05): refs #311 DONE** (fourth-review programme, Wave 1; PR #331 merged at fc97a49, branch fix-311-body-caps, head eea180f). Unauthenticated memory exhaustion closed: per-route body caps enforced from the headers before the body is read (64 KiB for /auth/*, /login and the JSON API; 64 MiB for authenticated POST /api/runs only, auth checked first; 413 past the cap); Transfer-Encoding refused (400 + close, the chunked decoder deleted -- the #321 framing item pulled forward); scrypt derivations bounded by a semaphore of 3; connections capped at 64 global / 16 per client IP (socket peer address) with Handler.timeout 30 s and an immediate 503 past either cap; mem_limit ${AIR_MEM_LIMIT:-24g} (measured peak RSS 22,030,303,232 bytes, about 20.5 GiB, on the largest production board, cgroup memory.peak on a scratch backend; the README documents the per-job figure, the scaling rule against max_concurrent_jobs (ceiling 64), and that AUTO can reach the finish ladder). OOM handling: the job tree is the OOM killer's preferred victim (runner oom_score_adj) and a SIGKILL death is named out-of-memory only when the cgroup oom_kill counter (ai_router/oom_probe.py) confirms it, otherwise 'killed by SIGKILL (likely out of memory)'; the package's own SIGKILL paths (worker tree-kill, race watchdog, subprocess timeouts) never read as OOM (enumeration in RESULTS-311C.md; the watchdog behaviour is pinned by test). Owner-verified at eea180f: CI green; native Windows suite 343 passed, OOM tests 3 pass / 5 clean skips; the Windows signal.SIGKILL crash in pipeline._worker is fixed (literal -9) and oom_probe.py ships in the PCM package. Evidence (ML350 container): collection 485, pcbnew-capable 480 passed / 5 skipped, pcbnew-free 378 / 39, standalone 108 files; mapone AUTO pair byte-identical. The 384 MiB degraded-'done' case is recorded on #317 as a required _mark_nondeterministic source. Records: agent-runs/fix-311/RESULTS-311.md, RESULTS-311B.md, RESULTS-311C.md.
   - **Status (2026-12-05): refs #312 DONE** (fourth-review programme, Wave 1; PR #332 merged at 4f339e8, branch fix-312-account-security, head eaab474). Account security, one commit per item, all six design calls owner-accepted as made: login usernames capped at 64 before auditing or throttle keying (over-long rejected, never truncated; expired throttle state pruned at every entry point); throttle attempts reserved atomically under the lock before the scrypt verify; the hard lock replaced by a progressive delay (15 s doubling, capped at 900 s) keyed on (username, IP) plus per-IP, with the distributed-spray trade-off recorded; llm.api_key cleared when llm.endpoint changes without a replacement key; per-user pw_epoch in users.json bumped inside set_password (the one function the web change, the admin reset and the recovery CLI all pass through; the same-password rehash deliberately does not bump) and checked in get_session; legacy-cookie state changes gained Origin / Sec-Fetch-Site / JSON-only checks scoped to the legacy identity (ruled not moot: pre-account it is the only, admin-equivalent credential; the #310 post-account retirement is untouched and pinned by test). Evidence (ML350 container): fail-before / pass-after per item; collection 500, pcbnew-capable 495 passed / 5 skipped, pcbnew-free 393 / 39, standalone 109 files; mapone AUTO pair byte-identical. Record: agent-runs/fix-312/RESULTS-312.md.
   - **Status (2026-12-07): refs #313 DONE** (fourth-review programme, Wave 1; PR #333 merged at 72d9a9c, branch fix-313-availability, head 4acd77f; issue closure is the owner’s). Availability, one commit per item: a per-job try/except in _worker_loop marks the failing job error with its reason and the worker thread survives (task_done exactly once, from a finally; a job that already reached a terminal state or was cancelled keeps it); _atomic_write creates its temp file with mkstemp in the target directory and takes a mode argument (0644 default; config.json passes 0600) so concurrent writers can no longer collide on the old per-process temp name or publish a mixed file; preview renders are bounded server-wide by a semaphore (2 concurrent; a 10 s acquire timeout answers 503) and a failed render is negatively cached for 30 s keyed by the source (name, mtime, size); /data ownership is fixed at container start -- airuser’s uid is pinned to 1001 and docker/entrypoint.py chowns only the server’s own subtrees (config, runs, logs, tracemaker, selftest) as root, then drops to uid 1001 and execs the server, so a fresh volume serves on first start with no manual step (demonstrated in the record); the user CLI drops to uid 1001 when started as root and the README recovery commands use docker exec -u airuser (owner hold round: a root-run recovery CLI had rewritten users.json root:root 0600, unreadable by the server, which fails closed); the pending-job queue is capped by the config value max_queued_per_worker (default 32) times the worker count, and POST /api/runs (and /api/selftest/run) answer 429 + Retry-After past the cap. The one unidentified failure in the first full run was named in the hold round: test_298’s concurrent-setup double-200, a test-harness race (auth_store() is created lazily with no lock and the harness never calls main(), which creates it at startup in production), tracked on #321, not production. Evidence (ML350 container, at head 4acd77f): fail-before / pass-after per item in tests/test_backend_availability.py; collection 510, pcbnew-capable 505 passed / 5 skipped, pcbnew-free 403 passed / 39 skipped, standalone 110 files; mapone AUTO pair byte-identical. Records: agent-runs/fix-313/RESULTS-313.md and RESULTS-313B.md.
   - **Status (2026-12-07): refs #314 IN PROGRESS** (fourth-review programme, Wave 1; branch fix-314-cancel-trees, head b9feea0). Cancel no longer leaves process trees running: the job runner (docker/run_job.py) points every job at a per-job registry file (ai_router/child_registry.py, env AIR_CHILD_REGISTRY, <job-dir>/child_groups.jsonl); every detached spawn site registers its process group -- the summary worker children and coordinators (worker.py _worker_child), the finish ladder KRT/Freerouting groups (_run_group) and the portfolio race legs (pipeline.py _spawn_leg) -- and on SIGTERM the runner kills every registered group (TERM, bounded poll, then KILL) before exiting 143, so a cancel takes the whole tree, grandchildren included. On Linux every child the job spawns is armed with PR_SET_PDEATHSIG via a preexec prctl (the parent pid is captured before the fork, and a child that finds itself already reparented takes the signal at once, closing the spawn race; a spawner that legitimately is pid 1 does not trip it), so the tree also dies if the runner is SIGKILLed; off Linux nothing changes. Regression pins: the #306 finish_attempt tree kill and its shared-session rungs are untouched (a rung with new_session=False registers nothing), and a cancel SIGTERM can never be named out of memory (#311: the runner exits with a plain code, never a signal death, and a -15 death carries no OOM wording at the engine or worker surfaces; the oom_probe confirmation gate is not consulted on any cancel path). Evidence (ML350 container): fail-before / pass-after per item in tests/test_cancel_process_trees.py (9 tests; the acceptance test cancels a raced portfolio job mid-run and asserts no engine or worker process survives, bounded polling only, no fixed sleeps); collection 519, pcbnew-capable 514 passed / 5 skipped, pcbnew-free 407 passed / 41 skipped / 3 failed with the 3 failures identical on main (privilege-drop tests, artefacts of the root-run pcbnew-deletion route; all pass in the standard suite), standalone 111 files (109 pass; the 2 exit-1 files are Nomad-fixture skips, identical on main); mapone AUTO pair byte-identical (result sha256 b406ff0d76e4ab130e504230bca0e9328dc125319183fe741af0da3e0b308367, gate 0 unconnected / 138 violations / 0 copper on both arms). Record: agent-runs/fix-314/RESULTS-314.md.
   - **Status (2026-12-07): refs #315 IN PROGRESS** (fourth-review programme, Wave 2; branch fix-315-tabu-yield, head 290a830). The shared attempt tabu (62b08cc) keyed on the bare (board sha, net, victims) triple, so a failure caused only by the pour-skeleton reservation was recorded against the attempt in every environment, and the _with_yield retry -- which stands the reservation down precisely so the attempt can run unreserved -- filtered the attempt out before executing it; _with_yield also dropped one run's timeout_hit/timeout_children from the returned result. Fix option (a): the tabu key carries the attempt environment (_tabu_env: the skeleton reservation state plus the no-tracks law and layer-cost spec the attempt was planned and priced under), and _with_yield merges both runs' timeout labels (timeout_hit OR, timeout_children sorted union). Evidence (ML350 container): tests/test_tabu_yield.py fail-before 7 failed / 1 passed on main, 8 passed on the branch; suites collection 520 -> 528, pcbnew-capable 513 -> 521 passed with the same 2 failures on both trees (test_ilp_leg_isolation coordinator tests, artefacts of this container route), pcbnew-free 408 passed on both with the same 3 privilege-drop failures, standalone 111 -> 112 files with the same 3 failures; mapone AUTO pair byte-identical (result sha256 b406ff0d76e4ab13..., gate 0 unconnected / 138 violations / 0 copper), hbridge and co2mon pairs byte-identical, vumeter gate-identical on every run with delivered bytes differing run-to-run on main alone (fix_violations re-close nondeterminism; named in the record). Record: agent-runs/fix-315/RESULTS-315.md.
   - **Status (2026-12-08): refs #316 IN PROGRESS** (fourth-review programme, Wave 2; branch fix-316-census-fixes, head 27f6b81 + the 2026-12-14 owner hold round). The #165 per-fault census now judges honestly. (1) Census files are staged with the source board's .kicad_pro / .kicad_dru beside them, so the recount judges under the project's own rules as the gate does -- in the new test a .kicad_dru track_width rule flips the crossing fix from standing (default rules) to rolled back (project rules). (2) A standing attempt must also not grow the census's unconnected items or pour splits, read from the same census JSON -- the per-fault form of the aggregate gate's connectivity terms; a bridge that severs another net's pour neck now rolls back per fault (with the counts and the regressed term named on the attempt) instead of sinking the whole batch at the gate. (3) The stage runs under a budget inside the worker timeout (the pipeline passes the timeout _worker will enforce, minus a 120 s reserve for the final refill + save + result write): on exhaustion it stops between faults, keeps the fixes standing, records the rest not_attempted, and labels the result budget_exhausted + timeout_hit / timeout_children ['fix_budget'] through the #307 channel (never deadline_hit, #302); each census is capped at the budget remaining, and a budget-exhausted result is not yield-retried. The budget is one end time computed once in the worker's main() for the whole worker call, so a yield retry that does run (a first call that fixed nothing without exhausting the budget) re-enters against the same end time and stops on it with the same label -- never a second full budget (owner hold on PR #355, 2026-12-14). (4) When the aggregate gate reverts the stage, fault_outcomes that said 'fixed' are rewritten 'reverted' (review F14; attempts keep their worker-side record), and the pipeline logs a budget exhaustion. Measurement (the #165 corpus replayed on the ML350: 8 engaged stage calls, 43 faults fed, base vs branch worker on identical staged inputs): worker results identical on every call and output copper geometry identical on all 5 calls with output, so no dev board's delivered result changes; the stage's 10 stood fixes were all kept by the aggregate gate in the original runs (ledger status 'fixed' on every call with fixes, zero reverts), so the kept-fix gain is 10, not zero -- the default-off recommendation the issue asked for if gain were zero is not triggered, and the stage stays on by default. The #316 checks themselves changed no dev-corpus outcome (guardrail incidence zero, as the #165 census found at its landing) and added no measurable wall: branch Σ 357.6 s vs base Σ 359.6 s across the corpus, 20 censuses (2 per stood fault, ~3.5 s each in this container). Evidence (ML350 container, image ai-router-backend:1.12.5-p3): tests/test_fix_violations_census316.py, 27 checks -- the targeted checks fail on main (project-rule recount/rollback, pour-neck rollback, budget acceptance, F14 outcomes, --budget presence), all pass here, and the no-.dru control's behavioural checks pass on both trees; suites vs re-measured base 5085509: collection 528 -> 533, pcbnew-capable 521 -> 526 passed / 5 skipped with the same 2 failures on both trees (test_ilp_leg_isolation coordinator tests, container-route artefacts), pcbnew-free 408 passed on both with the same 3 privilege-drop failures and skips 42 -> 47 (the new file skipping cleanly), standalone 112 -> 113 files with the same 4 failures on both trees (test_package_import among them passes when run on its own on both trees -- a loop-ordering artefact). Disclosed migration: the #307 census-error test's stubs take and forward the census's new timeout parameter. Record: agent-runs/fix-316/RESULTS-316.md. Owner hold round (2026-12-14, PR #355): the shared-end-time fix above, with a regression test driving the real main() / _with_yield composition; addendum record: agent-runs/fix-316/RESULTS-316B.md.
   - **Status (2026-12-14): refs #356 IN PROGRESS** (fourth-review programme, Wave 2 interlude; branch fix-356-kicad-pin, head 049c51a). The KiCad 10.0 PPA superseded 10.0.8 on 2026-12-12, so the Dockerfile pin (kicad / kicad-footprints / kicad-symbols at 10.0.8~ubuntu24.04.1) no longer installs and every CI image build failed before any test ran, main included. The pin moves to 10.0.9~ubuntu24.04.1; the ci.yml header and ai_router/naming.py version mentions and a CHANGELOG entry move with it. Gate check (ML350; the KiCad version is part of the judge): the delivered mapone, hbridge, co2mon and vumeter boards were re-gated under the old image (ai-router-backend:1.12.5-p3, KiCad 10.0.8) and a new image built from this branch (KiCad 10.0.9) with identical staged inputs (delivered board + .kicad_pro sidecar) and identical measuring code (the branch tree Pipeline.tool_gate in both containers) -- the full gate record (gate triple, per-type census, via count, board sha) is identical under both versions on all four boards: mapone 0/0/0 (138 violations, 6 vias), hbridge 0/0/0 (57, 0), co2mon 0/0/7 (96, 211), vumeter 0/0/26 (93, 29); and one mapone AUTO run end to end on the new image reproduces the 10.0.8 result byte-identically (gate 0/0/0, result sha256 b406ff0d76e4ab130e504230bca0e9328dc125319183fe741af0da3e0b308367), with an old-image control run on the same tree and staging also landing on b406ff0d. No count moved. Method note: the first new-image AUTO attempt left 72 unconnected -- an artefact, not a KiCad effect: the #313 entrypoint drops to airuser whose HOME is /home/airuser, so the harness engine config staged at the old HOME was never read and tm_relax failed on a missing engine path; with the config mounted at /home/airuser the run is byte-identical. Durability proposal (not implemented): build the backend image FROM a KiCad base image published by us (GHCR) and rebuild that base only on purpose, so a PPA supersede can never break CI again; trade-off: a manual base rebuild + re-gate (this gate check) on every deliberate KiCad bump, plus carrying the base image. Record: agent-runs/fix-356/RESULTS-356.md.
   - **Status (2026-12-14): refs #317 IN PROGRESS** (fourth-review programme, Wave 2; branch fix-317-timeout-labels, head 2dc710d). Every wall-clock timeout that can decide an outcome now labels the run non-deterministic through one helper, Pipeline._mark_nondeterministic(source): it sets the flag, appends the source to Pipeline._nondet_sources and records a 'nondeterministic' ledger entry naming the source; it never touches deadline_hit, which stays reserved for the run's own shared deadline (#302). Sources: worker_timeout (the _worker subprocess cap, 1800 s default, 3900 s for the engine-carrying commands), engine_pass_timeout, engine_variant_timeout, engine_reroute_timeout (its expiry was swallowed into a bare 'error' record), engine_time_limited (the engine's own route JSON reports time_limited or stopped_by 'time', in tool_route and in _route_variant), gate_drc_timeout (the 900 s kicad-cli cap in _drc_measure -- the JSON path's expiry was swallowed into the text fallback, both paths now mark -- and in _drc_fault_items), race_watchdog (a _race_heat leg killed with no result; labelled once per heat), and engine_oom (issue comment 7431283258: an engine leg's -9 death at the engine_error sites labels the run only when oom_probe.oom_confirmed gates it -- the #311 strict cgroup oom_kill rise across the leg; the mark lands before the error propagates, so a runner that absorbs the death into a degraded 'done' delivers that done labelled). The five finisher-child sites (fix_violations census, finish_leg, long_finish, ilp_repair, heal) route their existing deterministic-gated labelling through the helper with the worker's timeout_children as the source; firing condition and log lines unchanged. Race legs carry nondeterministic + nondet_sources back on their outcome (race_leg.py) and the parent re-marks through the helper when it polls the outcome (_poll_leg). No acceptance or selection key is touched. Evidence (ML350 container, image ai-router-backend:317-kicad-10.0.9; every number for this item is judged under KiCad 10.0.9): tests/test_timeout_labels_317.py, 12 checks -- on main e9907ad 11 fail (nine sources carried no label at all; fix_census / finish_attempt already set the flag on main and fail only the new source-record assertions; the twelfth, an unconfirmed -9 death must not label, passes on both trees and guards the #311 gate) and all 12 pass here. Suites vs re-measured base e9907ad in the same image: collection 534 -> 546, pcbnew-capable 527 -> 539 passed / 5 skipped with the same 2 failures on both trees (test_ilp_leg_isolation coordinator tests, container-route artefacts), pcbnew-free 408 -> 420 passed / 48 skipped with the same 3 failures on both trees (privilege-drop tests, artefacts of the root-run pcbnew-deletion route), standalone 113 -> 114 files, 109 -> 110 pass with the same 4 failures on both trees. Mapone AUTO pair on the ML350 byte-identical (result sha256 b406ff0d76e4ab130e504230bca0e9328dc125319183fe741af0da3e0b308367, gate 0/0/0, 138 violations, 6 vias; fix_violations does not engage on mapone). Cross-host measurement (this item's question): mapone AUTO under KiCad 10.0.9 on the ML350 (72 cores) and the zorinbox (4 cores; zorinbox-1 unreachable at measurement time), identical inputs, staging, engine binary and image -- 3 repeats per host in the default configuration plus 1 per host with the deterministic configuration engaged (leg record deterministic true), all 8 runs byte-identical b406ff0d with gate 0/0/0: same-host repeats are stable and there is no cross-host difference on this board for core-count-sensitive racing to explain (the leg record shows time_limited false / stopped_by none on both hosts -- the leg completes inside both budgets); where a clock-bounded leg does occur, the engine_time_limited source now labels it through the helper. Harness note: the #313 entrypoint rewrites HOME to /home/airuser, so the harness mounts the config home at /home/airuser as well (the #356 lane's fix); a first zorinbox series without it ran engine-less (72 unconnected) and is not used. Record: agent-runs/fix-317/RESULTS-317.md.
   - **Status (2026-12-17): refs #358 DONE** (fourth-review programme, Wave 2 interlude; PR #362 merged at c8e3bc2, branch fix-358-kicad-base, implementation head d549fe0, refs #361 folded in as db47c6e; pin-move follow-up on branch fix-358-pin-move, implementation head 055b3a2). The KiCad-bearing first layer of docker/Dockerfile is our own versioned base image: docker/Dockerfile.kicad-base (Ubuntu 24.04, the KiCad 10.0 PPA, kicad / kicad-footprints / kicad-symbols pinned at 10.0.9~ubuntu24.04.1 plus the apt and Python dependencies the old first layer installed), published to ghcr.io/kaushikray2/ai-router-kicad-base:10.0.9-1 by the workflow_dispatch-only workflow .github/workflows/kicad-base.yml, run from main on 2026-12-16 after the merge (run 49923666712, success). The package is PUBLIC under the owner ruling of 2026-12-14 and its four conditions: the pre-publish check of docker history and image inspect, layer by layer, found no secrets (the image is the Ubuntu rootfs plus the pinned apt layer and a source-note file; Env carries only PATH, DEBIAN_FRONTEND and TZ); the GPL source note naming the KiCad source repository and the PPA source packages is present as an image label, as /usr/share/doc/ai-router-kicad-base/KICAD-SOURCE.txt in the image and in the README; the fallback local build is documented in the README; and the digest pin. docker/Dockerfile builds FROM the base pinned BY DIGEST, so a PPA supersede can no longer break a build (the refs #356 failure mode); the pin-move follow-up moves the committed pin from the locally built digest (sha256:2a4224d9...) to the published digest sha256:b4787f99c623c3240bc7a328bf16241e7b6ba74255c6bebcc8bc5f810e62086d, so CI pulls the published base instead of falling back to the local bootstrap build on every run. Every run record (status.json) names the base it ran under as kicad_base_image. Pin-move verification on the ML350, judged under KiCad 10.0.9: anonymous pull by the pinned digest under a fresh empty Docker config (no credentials); both local base images removed first, then the backend built from the pin with no build-arg override — the build log resolves ghcr.io/kaushikray2/ai-router-kicad-base:10.0.9-1@sha256:b4787f99... and extracts its layers, zero launchpadcontent fetches, no bootstrap build, and the built image carries AIR_KICAD_BASE_IMAGE as the published pin; gate re-check against the refs #356 record — the entire gate dict identical on both boards (mapone 0/0/0, 138 violations, 6 vias, board sha b406ff0d...; hbridge 0/0/0, 57 violations, 0 vias); a live run_job run in the published-base image delivered mapone byte-identical (b406ff0d...) with kicad_base_image naming the published pin; suites against main c8e3bc2 in the same published-base image, zero deltas — collection 562 = 562, pcbnew-capable 555 passed / 2 failed / 5 skipped with the same failures on both trees (test_ilp_leg_isolation coordinator pair), pcbnew-free 436 passed / 3 failed / 48 skipped with the same failures on both trees (privilege-drop trio), standalone 115 files, 112 pass with the same 3 failures on both trees. refs #361 (its own commit db47c6e, in PR #362): test_route_flags_gate_on_probe builds its second fake engine only after the first block has run, so the two stubs stop sharing one probe-cache entry where both are sys.executable; assertions unchanged, no skip; verified on Linux only (16/16 in the wiring file), no native Windows result claimed. Issue closure is the owner's. Records: agent-runs/fix-358/RESULTS-358.md and agent-runs/fix-358/RESULTS-358B.md. Addendum (2026-12-18): PR #363 (the pin move) merged at 7076d0b; refs #358 and refs #361 closed by the owner.
   - **Status (2026-12-26): refs #335 DONE** (PR #366 merged at 9a189eb, branch fix-335-override-allowlist, head d0cfb56; PR CI 577 passed, 5 skipped). A job may override only the keys the plugin dialog sends plus time_limit_s (docker/job_policy.py, applied at POST /api/runs and again in run_job.py); any other key is a 400 naming it. LLM jobs need the new admin-only setting routing.allow_llm_jobs, off by default (403 without it; kept on at upgrade where the saved default mode was already llm). max_tool_calls is clamped to 1-1000. Contract impact: clients sending other keys get a 400.
   - **Status (2026-12-26): refs #334 DONE** (PR #369 merged at 65cda95, branch fix-334-drc-cap, head 549d2c9; PR CI and main CI 596 passed, 5 skipped). Owner's rulings (2026-12-26): a change judged on a DRC count at KiCad's report limit is rejected; undersized vias and holes are counted exactly from the board instead, and rejection applies where no exact count exists. Acceptance keys unchanged. Evidence: agent-runs/fix-334 (counts equal KiCad's below the limit on 22 other boards and on Singularity split into halves; Singularity replay of flags b0: no decision differs, 42 and 43 unconnected; mapone byte-identical 2bb6cbd0, KiCad 10.0.9). Singularity was replayed from its records, not re-run.
   - **Status (2026-12-27): refs #368 DONE (PR #381, main b1cf98bd)** (measurement; owner's go 2026-12-26). 22 dev boards, plugin 65cda95, KiCad 10.0.9, engine phase-4-end; arms: knowledge base off, empty, filled by an earlier run of the same board, and filled by another board (four boards). Control: with it off, the first four boards are copper-identical to flags b0. Record: agent-runs/issue368-kb. Result, total unconnected over the 22 boards: off 35, empty 34, filled 28. **Owner's ruling (2026-12-26): off by default.** Branch fix-368-engine-memory: --no-kb unless the new setting engine_memory is on, and the job record says whether it was really used. Check (agent-runs/phase2-merge/mem, KiCad 10.0.9, engine a013f365): PROGLOG01 started with a filled knowledge base gives the recorded 'off' copper with the default and the recorded 'filled' copper with the setting on, item for item.
   - **Status (2026-12-26): refs #327 IN PROGRESS** (PR #370 merged at f06ea7c; main CI 598 passed, 5 skipped). D17 and D19-D27 are done; tests/test_release_consistency.py is D26's check on the committed index and version strings. D18 (a build from main reports 1.12.5) is resolved by release v1.13.0 (2026-12-27).
   - **Status (2026-12-26): refs #318 DONE** (PR #371 merged at 6c1b919; main CI 606 passed, 5 skipped). Out of memory in the native kernel falls back to Python instead of crashing (reproduced on the old kernel: std::bad_alloc, abort); self-check at load; kernel state in the ledger, status.json and /health; kernel tests skip visibly and assert the kernel answered. Two choices differ from the issue: the stamper is off by default outside glibc rather than porting CPython's hypot, and the plugin package still ships no native library but the run record says so. Evidence: agent-runs/fix-318 (mapone byte-identical 2bb6cbd0, KiCad 10.0.9).
   - **Status (2026-12-26): refs #319 DONE** (PR #372 merged at 6ccfbbd; main CI 615 passed, 5 skipped). Desktop runs find the KiCad install's own Python, kicad-cli and PCB editor; tool output is read as UTF-8; no default TraceMaker path, and a run without one stops before any work; platform support is in the README. Verified on Windows 11 with KiCad 10.0.8's Python: strip and gate run in a folder with non-English characters, where main fails at the strip. Not verified: macOS, and the dialog's button clicks. Mapone AUTO byte-identical 2bb6cbd0 (KiCad 10.0.9).
   - **Status (2026-12-26): refs #320 DONE** (PR #373 merged at 3b73658; also refs #305; main CI: Linux 642 passed, 5 skipped, Windows 468 passed, 94 skipped). Every test file holds collected tests, printed skips are real skips, and CI fails on a skip that is not listed; a Windows CI job; CI triggers on engineered-nets-gui, which takes effect when that branch carries this ci.yml. Two backend faults found and fixed: refused requests could lose their answer, and two threads wrote one job's status.json at once. Evidence: six full Windows suites at the same time, all 456 passed, 97 skipped; Linux image (KiCad 10.0.9) 632 passed, 5 skipped, 1 failed only because that local image predates the shipped kernel library; agent-runs/fix-320.
   - **Status (2026-12-26): refs #321 DONE** (server area PR #374, merged at a5d9c51; pipeline and plugin area PR #375, merged at 43a1fcb; main CI green on both). Server area on branch fix-321-server; Transfer-Encoding and saving config.json as 0600 were already done by #311 and #313. Server area DONE (PR #374, merged at a5d9c51). Evidence: tests/test_server_small_items_321.py, 12 tests, all fail on 3b73658. Pipeline area on branch fix-321-pipeline: tests/test_pipeline_small_items_321.py, 10 tests, 9 fail without it (the tenth checks that a loss already in the base is not held against a candidate); real Freerouting candidate on Omarfayed412_STM32-RF, KiCad 10.0.9: agent-runs/fix-321p/old.txt. The one plugin item (Run refusing a URL without a port) is on the same branch, with its test in tests/test_dialog_model.py.
   - **Status (2026-12-30): refs #339 DONE** (outside contribution, PR #365 merged at 727af75, head 497a668; main CI: Linux 1,247 passed, 10 skipped, Windows 943 passed, 214 skipped; issue closed 2026-12-31 on the owner's word). A tool call read from the model's text is answered with a user message, not an orphan tool message; tool arguments that are not an object become {} and are logged. Follow-up PR #384 merged at a17bd08 (head 23d1f8e; main CI: Linux 1,249 passed, 10 skipped, Windows 945 passed, 214 skipped): empty or null arguments are not logged as invalid, a tool name that is not text is answered as an unknown tool instead of stopping the run, changelog entry added.
   - **Status (2026-11-30): addendum DONE; audit rounds 17-19 closed out.** The #269 addendum landed via round 17: worker results carry timeout_children and the ledger records them. Round 17 (#291-#300, external review of the post-pivot code): all ten proven, fixed, merged in 22d16c3; the owner's native Windows verification closed nine (2026-11-30). Round 18: #302 (the #269 fix's own deadline_hit overload -- split into Pipeline.nondeterministic, escalation gate unchanged) and #303 (pcbnew collection guard) fixed and merged in 59dceff, suites pytest 424 / standalone 90. The #297 queue-window residual and #304 (invalid Content-Length left the connection keep-alive) were then fixed and merged in f5f0ee6 (own commits 6ddaa91 / 34ebbc3, deterministic fail-before tests), CI green; #297/#304 closed. #305 (native-Windows suite failures, pre-existing) is filed and queued.
5. **`ilp_repair` disposition (P2.2b).**
   - Child-process legs (P-D).
   - Self-verifying cutset (P-C).
   - A tabu set shared with `finish_leg`.
   - Next-candidate fallback on failure.
   - **Kill:** zero extra closures on the dev set means retiring it from AUTO; it stays as an LLM tool.
   - **Status (2026-11-30): KILLED (kill criterion fired): extra closures 0; same 3 of 61 nets routed; ilp_repair retired from AUTO (2b5df7f), kept as an LLM tool.** P-D, P-C, the shared tabu and the fallback were implemented (branch phase1-item5-ilp) and measured with the #262 12-call census protocol: the main arm reproduced the #262 census exactly; the branch arm closed every measured sink (legs no_result 13 -> 0, pricing deaths 16 -> 0, 115 offered -> 115 priced) but the candidate legs still do not complete on these states -- the binding constraint is leg completion inside finish_attempt, not selection, pricing or reliability. Merged in b48040a (single worker.py conflict resolved as the union of tabu_skips + timeout_children; three test-isolation resets for the in-process tabu, disclosed in the merge commit); merged-tree suites pytest 446 / standalone 97; mapone AUTO byte-identical vs pre-merge main (sha256 2daa45702d1d...); CI green. Disposition comment on #262. Record: agent-runs/phase1-item5/RESULTS-ITEM5.md.
6. **One plan.** This file becomes `docs/programme-plan.md`. `plan.md` gets a header pointing here.
   - **Status (2026-11-29): DONE** in Phase 0, commit 6fde731.

**Exit:** exam numbers published in this file; UI merged; new engine pinned in a scratch backend with an A/B record; #265 and #269 closed.

---

## Phase 2 — Design Intent v1: land engineered nets as the wizard (4–6 weeks)

**Goal:** the user's first step after the schematic. The plugin asks for fab, stackup and special nets, then writes them where KiCad and the router enforce them.

1. **Rebase `engineered-nets-gui` onto post-Phase-1 main.**
   - It is 136 commits behind; do a dry-run merge first.
   - **Status (2026-12-26): merged to main as PR #376 (65913645); refs #322, #323, #324, #325 DONE; refs #326 DONE (PRs #376, #377, #378; main 9a128020).** Built on branch phase2-engineered-nets, a merge of main into a new branch from 51b8ef6; the old branch is untouched. 21 conflicts in 11 files resolved. refs #322: the native stamper returned before the HV and quiet keepouts, and the finish_attempt_once step from main never got them; both fixed, and fix_violations gets them too (#326 G9). Tests: tests/test_domains_reach_every_leg.py, 3 tests, all fail without the fixes. Seven dev boards (mapone, Seborah, ondras12345, mathias, SK21, homerow-ca, screwbreaker) give the same copper as main in AUTO without markings (KiCad 10.0.9, engine memory off, agent-runs/phase2-merge/ab and ab2). refs #323 (G2, G3): every pad is judged by the pad columns for clearance and creepage, AC peaks add unless both domains declare the same phase, and the editor preview uses the checker's rule; tests/test_hv_pads_and_ac_323.py. Script-style tests now run as tests (#326 G15). refs #324 (G4, G5): plies are read in KiCad's own syntax (checked with a board saved by 10.0.9); off-centre inner layers are out of range past limits measured against an exact 2-D solution (tests/test_stripline_offset_324.py: the pair model read up to +43% high, the single-line model up to +12%). refs #325 (G6): the lowest priority number wins in KiCad 10.0.9 (kicad-cli round trip), while the pinned engine takes the first match, so engineered classes are complete, listed first and below every other priority; the claim that a Default at -1 outranks everything holds only when a pattern names Default, which mapone's project does for every net. refs #326: G7, G8, G10-G14 fixed, G9 and G15 above; for G10 the treatments that add vias or pours are not judged on skeleton intrusions, because they extend the skeleton. mapone with /V_IN marked at 40 V routes complete with 0.603 mm clearance against 0.600 and 0 violations; unmarked it equals main (KiCad 10.0.9, agent-runs/phase2-merge/mk and mk2). Suites: Linux 980 passed, 9 skipped, 1 known failure from the old test image; Windows 655 passed, 199 skipped. Lower-severity list in #326: done in PR #377 (merged at b5e72b17) are the netlist upload (now only with a power marking; tests/test_backend_netlist_parity.py) and NaN in the editor (tests/test_markings_finite_326.py); the HV preview was fixed by #323. On branch fix-326-last: #219's row, the KB cache's stale confirmation, and insulation and material group, which the editor and report now call recorded only (tests/test_reports_say_what_was_done_326.py, tests/test_engineered_quiet.py); IEC 62368-1 spacing itself is still not modelled. Routes with the other markings (2026-12-26, four dev boards, marked and unmarked, KiCad 10.0.9, plugin 42ffe5f plus column widths, engine a013f365, agent-runs/phase2-merge/mk4): all complete, and all four equal to their unmarked route, so these markings changed no copper. screwbreaker 50 ohm RED/GREEN/BLUE: solved 0.181 mm, below the board minimum of 0.2, routed 0.2 = 47.3 ohm, over a +5V plane. SK21 90 ohm USB pair: solved 2.84/2.84 mm, routed as two 0.2 mm tracks, 0% in band. ANYB0DYTH3R3 crystal: 89 intrusions, reported. ondras12345 +3V3: incomplete currents, not sized. The report passed the first two; fixed in PR #379 (main 28460219; tests/test_report_measures_copper.py). Causes: (1) the engine knows a pair only by names ending in +/- or P/N, KiCad's rule, so SK21's Net-(J5-D+)/Net-(J5-D-) gave "0 wanted"; (2) quiet keepouts were passed only to the finisher and repair legs. Both fixed in PR #380 (main 78a9547c; engineview.py: a private copy of the board for the engine; tests/test_engineview.py). Re-routed the same way (agent-runs/phase2-merge/mk6, mk7): SK21 at 150 ohm is now a coupled pair, 93% of its length within +/-10%; at 90 ohm it still fails, since 2.84 mm tracks do not fit 0.45 mm pads; ANYB0DYTH3R3 crystal intrusions 89 to 70, still complete, DRC total 245 to 246, engine search 115 s to 167 s; three unmarked boards unchanged item for item. The remaining 70 are the report's land-pattern box, which spans the whole crystal circuit, and other nets crossing the crystal tracks on the next layer away from its pads.
   - Re-run its suites: pytest 424 / standalone 112 baseline.
   - Merge behind the `engineered_nets` switch.
2. **Intent JSON v2** (`<project>.ai-router-intent.json`).
   - Versioned schema; migrates the markings sidecar.
   - **Status (2026-12-27): DONE (PR #382, main 220abcc7).** ai_router/intent.py; markings files are read and migrated, the backend gets both forms. tests/test_design_intent.py.
   - Sections: fab_profile, stackup_ref, roles, xnets, currents, hv, quiet, rf, thermal_pads, testpoints, placement{anchors, clusters, rooms, separations, decap_assign}, stitch{return, fences}.
3. **KiCad-native writer.** Writes to a working copy and is idempotent. It emits:
   - **Status (2026-12-27): DONE (PR #382, main 220abcc7).** ai_router/kicad_writer.py. Writing twice gives the same files and taking everything out gives the first board back byte for byte (five dev boards and 15 KiCad demo boards). Nothing written is weaker than the project's own limits, except the gap inside a pair that gets an impedance; clock spacing is a physical_clearance, between tracks only. A copy that was changed since is only written again after a yes, with its files kept. Length groups over a net split by a series part are checked by the report, not by KiCad.
   - netclasses with per-layer widths;
   - KiCad 10 tuning profiles and time-domain rules;
   - custom `.kicad_dru` rules (clearance, HV, quiet, 3W);
   - rule areas (keepouts, rooms);
   - groups and locks;
   - component classes;
   - IPC-4761 via protection.
4. **The wizard flow** (it evolves the markings editor):
   - **Status (2026-12-27): DONE (PR #382, main 220abcc7).** A separate agent audited the whole branch in four passes: 3 blockers and 12 major findings, all fixed; clear at 40a467d. ai_router/intent_model.py and intent_dialog.py; tests/test_intent_model.py and the window test tests/test_dialog_intent_smoke.py. refs #266: ground and power roles replace the literal names in worker.py's victim choice (tests/test_net_roles_266.py). Not covered: `footprint-check` needs a folder of reference land patterns (setting `footprint_refs`) and was not run on a real one; the AI model proposer was tested with canned answers only; ERC was not run on a real schematic, because the dev boards have none.
   1. Fab profile. JLCPCB, PCBWay, OSH Park and generic class 2/3 ship as JSON. It writes the rule minima.
   2. Stackup. Use KiCad's, or offer fab presets if missing. Impedance profiles are solved by `tlcalc` and cross-checked against `tracemaker rules`.
   3. Net-role proposals. Sources: `suggest.py`, engine `tracemaker rules --json`, and an optional LLM proposer (roles and groups only, never values or coordinates). The user confirms each one. This resolves #266 by replacing literal names with roles.
   4. Constraints per role, as forms plus a spreadsheet view (constraint-manager style).
   5. Pre-checks: engine `footprint-check`, courtyard presence, ERC, `.kicad_dru` preflight (#245).
5. **New roles** (schema + form + verification; routing enforcement in later phases):
   - **Status (2026-12-27): DONE (PR #382, main 220abcc7).** Whether a net is routed was compared with KiCad's own connectivity on 13 demo boards, whole and with 4 % of the tracks taken out: 2316 net checks, none called joined that KiCad has open. ai_router/rolecheck.py, tests/test_rolecheck.py.
   - xNet through series R/C;
   - clock/aggressor 3W;
   - Kelvin sense / net tie;
   - switching hot loop;
   - thermal-pad via array;
   - test points / DFT;
   - via-in-pad protection.

**Exit:**
- 5 dev boards round-trip through the wizard.
  - **Met (2026-12-27, KiCad 10.0.9, engine a013f365, agent-runs/phase2-merge/intent/five4, routes4, routes5, routes6; plugin 252298e to 40a467d):** SK21, ondras12345, ANYB0DYTH3R3, screwbreaker, gabrielpgagne. The source board is unchanged, the copy opens and re-saves in KiCad with its locks and groups and the same DRC totals, and undoing it gives the source text back. Without intent all five route item for item as plugin 65cda95. With test limits all five are complete (screwbreaker in routes2, before the audit's fixes); clock spacing holds, length limits are reported and not routed (Phase 4), and SK21's 90 ohm pair needs 2.47 mm tracks at 0.45 mm pads and fails.
- `kicad-cli pcb drc` enforces each native constraint type: one planted violation per type is caught.
  - **Met (2026-12-27, KiCad 10.0.9):** tests/test_kicad_writer_native.py, 18 planted cases with clean counterparts.
- Engineered-net verification reports reproduce the branch's functional proof (4 PASS / 3 FAIL / 2 CONDITIONAL fixture).
  - **Not met as written** (2026-12-26), KiCad 10.0.9 (agent-runs/phase2-merge/intent/fx3 and, after the audit, fx5). **Owner's ruling (2026-12-27): accepted; 2 PASS / 4 FAIL / 1 WARN / 2 CONDITIONAL is the reference from here on.** The fixture now gives 2 PASS / 4 FAIL / 1 WARN / 2 CONDITIONAL, the same nine rows and the same copper from the old markings file, from the intent file and from the branch's starting point b89ac18. Two rows differ from 2026-11: RF_FAIL (30 ohm, routed at 0.2 mm instead of 6.08) was a false PASS until PR #379; the CLK pair was already WARN before #379, and which earlier change did that was not traced.

**Kill:** none — this phase is foundational. If the rebase is unworkable, cherry-pick by module in this order: markings → tlcalc → hvdomains → quietnets → powertree → lengthmatch → rfcheck → GUI.

---

## Phase 3 — Placement (AI Router-owned flow, engine solver behind an adapter) (4–6 weeks)

**Status (2026-12-31): DONE, accepted by the owner although the target was missed** ("accept it and merge it"); merged from branch `phase3-round3` (PR #385, main 6001a5ea; main CI green). Last test, 20 new boards: 13 complete after AUTO, by hand 13; missed because `mikoto` had more placement faults than by hand (63 against 43). Still needed before anyone can use it with a released engine: a TraceMaker release whose placer takes `--constraints`; until then a backend answers 409 to `/api/place`. The flow, the parts check, the review window and `/api/place` are built. **The exit was missed.** Owner's decision, 2026-12-29: ship placement as an optional, experimental feature. It is off until the user turns it on; no new solver is started.

**Final measurement (2026-12-29, once, all 22 development boards):** placer TraceMaker `ea7ee0a`, plugin `1e21ab8`, KiCad 10.0.9, routing engine phase-4-end `a013f365`. "Needed" is 0.9 of the human value, rounded up.

| After AUTO routing | Ours | Human | Needed | |
|---|---|---|---|---|
| Boards complete (0 open) | 12 | 16 | 15 | miss |
| Complete, and routing added no copper fault | 10 | 13 | 12 | miss |
| 0 open and 0 copper faults | 4 | 4 | 4 | pass |
| Connections open, all boards | 150 | 29 | - | |

- **Placement faults:** 0 on 20 boards; `e3w2q` 157 and `mathias` 44, where the parts do not fit at their real size.
- **Parts left out by the parts check:** `homerow` (49 switches of unknown size, 84 of the 150 open connections) and `RWeick` (C6).
- **Without those four boards (18 boards):** complete 11 against 13, one short; complete with no fault added 9 against 10, pass; open 27 against 16.
- **Complete by hand, not by us:** `homerow`, `e3w2q`, `juniper` (1 open), `ThePurple` (2), `znuh` (1). By us, not by hand: `harmalkar`.

**With part sizes given (2026-12-30, beside the verdict, not part of it):** the two boards whose parts were left out, placed again with the size a user can now enter (plugin before 3523dd1, same placer and engine; ML350 `phase3-place`, arms `size` and `keys`). The sizes are our assumptions: 15.6 mm square for the keys (a Cherry MX housing), 6.3 mm square for C6, because the boards name no part. Placement faults of the hand layouts are counted by the same check with the same sizes.

| Board | Open after AUTO: before, now, human | Placement faults: now, human |
|---|---|---|
| `homerow`, nothing locked | 84, 0, 0 | 23, 96 |
| `homerow`, keys locked where the designer has them (c3d5ae4) | 84, 0, 0 | 61, 96 |
| `RWeick`, C6 placed too | 15, 9, 13 | 0, 7 |

**Round 3 (owner's yes, 2026-12-29): target MISSED on new boards (15 of 20, 17 needed, verdict below)**, on branch `phase3-round3`. No new solver. Target unchanged: 15 of 22 complete. Where the five boards were lost that complete by hand: `homerow` (parts of unknown size, solved by asking), `e3w2q` (the wrong try was picked), `znuh` and `juniper` (one piece of ground each), `ThePurple` (fine tracks at the main chip).

1. **Picking rule.** Where every try has placement faults, up to a quarter more of them no longer outweighs an open connection (`gate.order`). Of 65 recorded runs it changes two, both `e3w2q`, from 24 and 25 open in the test route to 0.
2. **Full routes for the best tries** (`flow.place(full=)`): where the winner's test route leaves connections open, AUTO itself routes the best few, up to the first complete one.
3. **The last pieces of ground,** and
4. **Moving a small part where the router got stuck** (`nudge.py`, `Pipeline.tool_nudge`): on a finished board with a few open connections, one part beside the open end is moved or turned a little, the engine routes what that opened, and the pair is kept only when it is better by the unchanged acceptance key.
5. **One measurement on boards never used before,** both arms with the same plugin. These 22 have been tuned on.

Results so far (KiCad 10.0.9, router phase-4-end, AUTO at plugin c4e7a8c unless said; records: ML350 `agent-runs/phase3-place/boards/<board>/<arm>`):

| Board | Before | Now | What did it |
|---|---|---|---|
| homerow | 84 open | 0 open | part sizes given (`sizes`) |
| e3w2q | 25 open | 0 open, 185 copper findings (`r3-9`; also `r3-2`) | picking rule |
| znuh | 1 open | 0 open (`r3-7`; also `r3-5`) | second-best try, routed fully |
| juniper | 1 open | 0 open, 23 copper findings, by hand 26 (`r3new`) | placer 0f35efb |

`juniper` could never have been completed: the board has an area without tracks round its antenna, and every one of the ten recorded tries had at least one connected pin in it. The placer only knew areas that forbid footprints. It now keeps such pins out (TraceMaker branch `t3-pins-off-no-track-areas`), and the plugin reports one as a broken rule.

That makes 16 of 22, as many as by hand, put together from separate runs on boards this was tuned on: no verdict. Moving a part (step 4) closed `juniper`'s old layout as well, once the loose end of the old route was taken out.

Not gained: `SpaceTeam` 1 open again (`r3-7`), `han-mosquito` 5 (`r3-10`).

**Step 5, the test on new boards: rule fixed before any run (2026-12-30).** No download was needed: 68 boards of the train set had never been used for placement. Copy of ML350 `agent-runs/phase3-place/NEW-RULE.txt`:

```
Written 2026-12-30, before any placement or routing of these boards.
Boards: the dataset-v3 train boards that placement never used, minus other versions of a used or exam project, one per project,
30 to 201 footprints, at most 4 copper layers, in the order of the sha256 of their names (54 boards, newb-pool.json). From the top,
the first 20 the plugin's own parts check accepts without typed-in sizes and that have a closed outline (newb.json).
Passed over on the way, for that reason only: piit79_rev57lp (57 parts of unknown size), MaxKiv_kibo (24), JQIamo (no outline), ZachWWalden (1).
Exam boards are not touched.
Software: placer-18 (TraceMaker 0f35efb), plugin cd1976a (plugin-r8), KiCad 10.0.9, engine phase-4-end a013f365, 8 threads a board.
Arms, each once: human = the hand layout, copper off, one AUTO. ours = the parts beside the board, then the product's flow with full routing
of up to 4 of its layouts within 2 hours (flowr8.py, full=4, full_s=7200); where its test route already ends with 0 open, one AUTO on that layout.
Pass (EXIT-RULE.txt unchanged): ours >= 0.9 x human on 1 complete, 2 complete and routing added no copper fault, 3 raw clean; and 0 placement faults.
Both arms are scored by newscore.py from kicad-cli DRC --refill-zones on the final board.
Beside it, never instead of it: total open; our first choice with one AUTO only (the fair single-run comparison); placement faults no more than the
hand layout has by the same check; the count with the four boards passed over taken as misses.
A run that breaks for a technical reason (container, disk) may be started again and is listed; a bad result is not repeated.
```

The 20 boards: `Omarfayed412_STM32-RF__0`, `myriadrf_lc-clock__1`, `microchip-pic-avr-examples_pic16f56q71-audio-light-show-mplab-mcc__0`, `mayermakes_00Keyboard__0`, `mengxyz_esp32_S2_breadboard__0`, `SvenHaedrich_kicad_dali_usb_lpc__0`, `will127534_RPI5-CFE-Hat__0`, `LStranc_WeatherStation__0`, `xtreme8000_picoAVE__1`, `ezod_rc2014-cv-megacart-ram__0`, `GLGPrograms_tinyDiskII__0`, `walclu_smartReflow__0`, `MS71_RTK1010Board__0`, `JWehle_polaroid-trigger__0`, `pierre-girbon_BigFoot__1`, `ryanshappell_12AU7-Amplifier__0`, `Salty-Fanta_PandaPad_OLD_ARDUINO__0`, `solhuebner_LEDBrickHome__0`, `upsidedownlabs_DIY-Muscle-BioAmp-Shield__0`, `chl33_Garage133__0`.

**Verdict of step 5 (2026-12-30): MISSED.** Records: ML350 `agent-runs/phase3-place/VERDICT-new.txt`, `newscore.json`, `newb/<board>/`. KiCad 10.0.9, plugin cd1976a, TraceMaker placer 0f35efb. All 40 runs ended normally, none was started again.

| 20 new boards | By hand | Ours | Needed |
|---|---|---|---|
| Complete | 18 | 15 | 17, missed |
| Complete, and routing added no copper fault | 16 | 14 | 15, missed |
| Raw clean | 3 | 3 | 3, reached |
| Placement faults | 38 on 9 boards | 59 on 1 board | 0, missed |

Beside it: 22 connections open by hand, 18 ours. Our first choice with one AUTO only: 14 complete, 19 open. No more placement faults than the hand layout: 19 of 20 boards. With the four boards passed over as misses: 15 of 24. The two arms did not get the same time: by hand one AUTO, ours up to four within two hours; the first-choice line is the comparison with one each.

The boards that were not completed (open connections in the final board):

| Board | By hand | Ours | Our full routes |
|---|---|---|---|
| `mengxyz_esp32_S2_breadboard__0` | 0 | 2 | 2, 4, 4 |
| `ezod_rc2014-cv-megacart-ram__0` | 0 | 2 | 2, 21 |
| `walclu_smartReflow__0` | 0 | 3 | 3 |
| `LStranc_WeatherStation__0` | 5 | 5 | 5 |
| `xtreme8000_picoAVE__1` | 17 | 6 | 6, 15 |

1. **Moving parts (step 4) was never tried in this test.** It shares the two hours with the full routes, and on all five boards those used them up (on two of them with a single layout). The test therefore says nothing about step 4.
2. **All 59 faults of `MS71_RTK1010Board__0` are parts inside the courtyard of one module, `XA1`,** which covers most of the board. The hand layout has 20 faults by the same check. The board was completed.
3. These 20 boards are now used up for a verdict.

**After the verdict, and not part of it (2026-12-30):** moving parts, run by itself on our five unfinished boards (up to 40 minutes each, limit raised from 4 to 6 open connections for the last two; ML350 `nudge/new-<board>.log`, plugin cd1976a).

| Board | Open before, after | Move kept | Time |
|---|---|---|---|
| `ezod` | 2, 0 (copper findings 4, 1; no placement fault) | C12 by 1.3 mm | 352 s |
| `walclu` | 3, 2 | R3 by 1.3 mm | 2,410 s |
| `xtreme8000` | 6, 5 | C8 by 0.4 mm | 2,519 s |
| `mengxyz` | 2, 2 (17 tried) | none | 1,906 s |
| `LStranc` | 5, 5 (5 tried) | none | 2,894 s |

With it `ezod` would have been the 16th complete board: still one short of 17.

What is left open there is mostly at the pins of one fine-pitch chip per board. On `mengxyz` the router proved that pin U1.7 has no way out as placed: its neighbour pins and the parts C2 and R1 shut it in. No step of the placement flow looks for that; `gate.shut_in` only knows areas without tracks. `LStranc` stays open at the same five pins of U4 with the hand layout, where the board breaks its own clearance rule already (22 findings in both arms), so probably no placement completes it.

**One last round (owner's yes, 2026-12-30): test DONE, MISSED by one board, verdict below; accepted by the owner 2026-12-31.** Two changes (b12c202), the solver unchanged:

1. **Moving parts has its own time,** up to 40 minutes after the full routes, and goes on with the next best try when the best gains nothing.
2. **Shut-in pins.** A pin that the parts round it shut in counts as a broken rule (`gate.walled`), so a try without one is preferred. It is the router's own proof (`why_open`), read from the test route's report. In 1,079 saved reports it is there in 56, always the same few pins on 6 boards; `tracemaker walled` on the bare layout named the same pins in all 36 cases it finished within 40 seconds. Expect little from it.

Then one more test on boards never used before, after which Phase 3's present method is to be closed whatever it shows. The owner is told the result first; Phase 3 is not marked closed before that (owner, 2026-12-30). Rule fixed before any run; copy of ML350 `agent-runs/phase3-place/LAST-RULE.txt`:

```
Written 2026-12-30, before any placement or routing of these boards. The last test of Phase 3's present method, whatever it shows.
Boards: newb-pool.json (NEW-RULE.txt) goes on where the first new-board test stopped. From its 25th board on, the first 20 the plugin's own
parts check accepts without typed-in sizes and that have a closed outline (newc.json). Passed over on the way, for that reason only:
JaraGuillen_OnBoard-pcbMAINWROnotapi__15 (6 parts of unknown size). Exam boards are not touched.
Software: placer-18 (TraceMaker 0f35efb), plugin b12c202 (plugin-r9), KiCad 10.0.9, engine phase-4-end a013f365, 8 threads a board.
Arms, each once: human = the hand layout, copper off, one AUTO. ours = the parts beside the board, then the product's flow with full routing
of up to 4 of its layouts within 2 hours and then moving parts for up to 40 minutes (flowr9.py, full=4, full_s=7200, pipeline.NUDGE_S);
where its test route already ends with 0 open, one AUTO on that layout.
Pass (EXIT-RULE.txt unchanged): ours >= 0.9 x human on 1 complete, 2 complete and routing added no copper fault, 3 raw clean; and 0 placement faults.
The owner has been asked whether 4 should read "no more placement faults than the hand layout has by the same check". Both are reported; the
wording counts that the owner chose before the first score was read, else the one above.
Both arms are scored by newscore.py from kicad-cli DRC --refill-zones on the final board, after the last run ends.
Beside it, never instead of it: total open; our first choice with one AUTO only; what moving parts added; layouts passed over for a shut-in pin;
the count with the board passed over taken as a miss; both new-board tests together.
A run that breaks for a technical reason (container, disk) may be started again and is listed; a bad result is not repeated.
Owner, 2026-12-30, before any score was read: 4 reads "no more placement faults than the hand layout has by the same check", on each of the 20 boards.
The count with 0 faults is reported beside it.
Amended 2026-12-30, 18:30 UTC, before any run of our side and before any score of either arm was read: a review of the code found faults, which were fixed.
Our side therefore runs plugin eb96ca8 (plugin-r10) in place of b12c202; placer, KiCad, engine, options, boards and pass rule are unchanged. The automatic
routing itself is the same in both, so the hand arms, run with b12c202, stay as they are. What can change our result: of the fully routed tries the one
with fewer placement faults is taken first, then the one with fewer open connections. bench/flowr9.py keeps its name because the running runner calls it.
Amended again 2026-12-30, 19:25 UTC, still before any run of our side and before any score was read: a second review found faults, which were fixed.
Our side runs plugin 94c860f (plugin-r11). What can change our result against b12c202 besides the order named above: moves of small parts that cost a
rule or a placement fault are not kept, and an unrouted result is handed to AUTO with its zones not filled. Everything else stays as written.
```

**Code review (2026-12-30): DONE.** A cold review of all Phase 3 code found ten faults, all fixed in 037a337 and eb96ca8 with tests (`tests/test_place_review.py`): placement faults missed where KiCad words its report otherwise (seen with KiCad 10 in French and Japanese); the fully routed tries ranked without their placement faults; full routing without the design intent; a timed-out step losing the run; the placer not found on Windows; a kept part without a net and a part in two areas stopping the run; left-out parts locked for good; Stop leaving the backend job running; the backend's time limit without effect. Suites at eb96ca8: Windows all pass; Linux 1,393 pass, 3 fail for reasons of the test container.

**Second code review (2026-12-30): DONE.** No blocker; three major and eight minor findings, fixed in 09b3586 and 94c860f with tests, but one that does no harm (the parts check makes KiCad write a missing `.kicad_prl`). Major: teardrops and the old zone fill stayed on the new board where the pads used to be, and a check with refill hides that; parts the placer never moves were not named, even when they lay beside the board; moves of small parts were kept when they cost a rule. The test boards were not touched by the first two: `prep.py` takes small copper areas off and locks what the placer does not move in its place. Suites at 94c860f: Windows all pass; Linux 1,402 pass, the same 3 fail.

**Verdict of the last test (scored 2026-12-31, after the last of 40 runs ended): MISSED, by one board.** Three of the four conditions are met. No run broke or was repeated. Plugin 94c860f (ours) and b12c202 (hand arms), KiCad 10.0.9, engine a013f365; records on the ML350: `newc/score.txt`, `newc/score.json`, `LAST-VERDICT.txt`.

| Condition | By hand | Ours | Needed | |
|---|---|---|---|---|
| 1. Complete (0 open) | 13 of 20 | 13 of 20 | 12 | met |
| 2. Complete, routing added no copper fault | 12 | 12 | 11 | met |
| 3. No copper fault at all | 5 | 6 | 5 | met |
| 4. No more placement faults than by hand, each board | | 19 of 20 boards | 20 | **missed** |

- **The board that misses** is `mechistanbul_mikoto__1`, a keyboard controller so full that its courtyards cannot all be kept apart: 63 overlaps, 43 by hand. All ten tries had 55 to 71. The run says so itself (`packed`). It is not complete with either layout (36 open, 33 by hand).
- **Boards with 0 placement faults:** 19, by hand 12. The rule's first wording (0 faults) misses on the same board.
- **Complete with one layout only:** `cristi-zz` with ours (1 open by hand), `owntech-foundation_SPIN` by hand (13 open with ours; also `packed`).
- **Open connections in all:** 110, by hand 75. The unfinished boards are left further from done: `gmh5225` 34 v 20, `SPIN` 13 v 0, `capitaneanu` 10 v 5, `mikoto` 36 v 33, `Kennystflr` 4 v 3, `wdouglass` 3 v 2, `Leyden_Jar` 10 v 11.
- **Moving parts** made one board complete (`Manawyrm`, C1 by 0.8 mm, 1 to 0) and closed one connection on `wdouglass`. Without it, or with the first choice and one AUTO only: 12 complete.
- **Shut-in pins:** no layout was passed over for one.
- **JaraGuillen counted as a miss:** 13 of 21.
- **Both new-board tests together:** 28 of 40, by hand 31 (27.9 needed). Not a verdict: the first ran an older version and missed on its own.
- **Checked:** every final board has the same parts, pad nets and outline as the hand board, and no pad off the board that was on it. Each arm ran once, so a board more or less is within what a repeat can change.

After the verdict the owner first said to keep Phase 3 open (2026-12-31) and later that day accepted it as it is, to be merged. The verdict itself stands: missed.

**Outside review (2026-12-31): verified, FIXED in ccf201c.** Eleven findings (F1 to F11); each was checked with real KiCad 10.0.9 on plugin 94c860f. All eleven have a real fault behind them, some in part only, and one more was found on the way. Tests: `tests/test_place_findings.py`; they fail on the code before.

| | Fault | Now |
|---|---|---|
| F1 | The test route used the layers AUTO keeps free (6 to 40 % of its tracks on 14 boards), no `layer_cost`, no design intent. The first choice differs on 9 of the 14. | As AUTO's first run. Measured below: kept, but no clear gain. |
| F2 | A fully routed result came with the user's old project and rules, without the net classes and limits of the design intent it was routed by. | The routed board's own, in the plugin, the saved board and the backend. |
| F3 | "Place the rest again" started from the routed board: old keepout areas and zone fills. | Starts from the placement without what routing added (`unrouted`). |
| own | The user's old zone fill was in the first round too; the engine goes round it. | Taken off first. |
| F4 | Faults the user excluded counted as "there before", so faults added by routing could be hidden. Warnings were counted alike on both sides, unlike the review says. | Not counted; the number before routing is AUTO's own. |
| F5 | Stop had no effect during KiCad's electrical check, nor in a full route until its next log line; a killed backend job could leave the placer running. | Ends the running program and what it started. |
| F6 | A through-hole pin counted as shut in though an inner layer was open. The review's two other points do not happen in KiCad. | All copper layers count. |
| F7 | A locked part of unknown size that is let go was not asked for its size. | Asked. |
| F8 | Backend: the placer from a zip could not run; a single installed version was not found; the job page could show the record of another try. | Fixed, all three. |
| F9 | A text on the courtyard layer counted as a courtyard. | Only drawings do. |
| F10 | Parts without a reference were taken for one part. | Told apart by their id. |
| F11 | No test that the package has `place/`; a conflict in CHANGELOG.md with main. | Tested; main merged. |

Not taken over: always routing fully when the test route already completes. In both new-board tests AUTO completed all 22 such boards. Suites at ccf201c: Windows all pass; Linux 1,439 pass, the same 3 fail for reasons of the test container.

**F1 measured (2026-12-31): kept by the rule written before the runs, but no clear gain.** 24 four-layer boards of the two new-board tests, already used, so not a new verdict. Each once with the closed layers in the test route (new) and without (old); plugin ccf201c, placer 0f35efb, engine a013f365, KiCad 10.0.9 (ML350 `F1-RULE.txt`, `newf1/`).

| | new | old |
|---|---|---|
| Boards complete | 17 | 17 (the same ones) |
| Connections open on the other 7 | 84 | 87 |
| Boards where routing added a copper fault, of those complete | 0 | 0 |
| Placement faults (all on `mikoto`) | 68 | 63 |
| Boards the test route completes by itself | 8 | 12 |
| Time for the 17 complete boards | 12.4 h | 10.6 h |

- The rule: keep it when it completes at least as many boards and, where equal, leaves no more open. Both hold, the second by 3 connections: `bitaxe` 11 v 16, `mikoto` 34 v 37, `SPIN` 18 v 14, `Leyden_Jar` 10 v 9, three equal. One run each; that is within the spread seen between runs (`mikoto` with the old test route: 36 and 37).
- The chosen layout differs on 15 of the 24, and it did not matter for completing. So the layers the test route uses were not what kept boards from completing.
- The price is time, 17 % more on the complete boards, and more boards on which the test route leaves something open that the full route then completes (9 of 16, before 5 of 12). With "Full routing, minutes" off the user sees those as open.

**Second outside review (2026-12-31): checked.** Three bugs and a list of causes and improvements; checked on plugin 918ef2d with KiCad 10.0.9 and engine a013f365 (scripts: ML350 `bench/b1.py`, `b2.py`, `m2.py`, `m3.py`, `m5.py`, `m6.py`).

- **B1** (test route loses the net classes and rules of the design intent): does not happen; `Pipeline._engine_view` puts them beside the board first. Seen with high voltage, impedance, roles and fab profile. One case was real: with `engineered_nets` and `placement_audit` both off the user's own `.kicad_dru` was missing. Fixed in 6bfb7a2.
- **B2** (Stop can miss a program that starts the next one): real, 1 of 12 tries took 7 s. Fixed in 6bfb7a2, then 0 of 36.
- **B3** (the window's folder goes under the running thread): does not happen; the thread keeps it until it ends.
- **`mikoto`, the board the last test missed, is not too full.** Its movable parts take 27 % of the board. U4, a locked frame of 26 pins without a courtyard, counted as one solid block over 90 % of the board, because its pads fill 23 % of its box and the placer's limit for a hollow frame was 20 %. No part had a legal place, and 49 of 50 gave up their courtyard. The review saw the lost courtyards but not the cause, and its own 20 % limit would have missed it. Placer with the rule corrected (a frame over more than half of the board is solid only when its pads fill half of it; TraceMaker da19b3a on `t3-pins-off-no-track-areas`, not released): 0 placement faults on the first try, before 63, by hand 43. Measured with placer-19 on the ML350, where the limit was still a quarter of the board; no other test board has a part the final rule changes, but `SPIN`'s frame J1, which comes out as before. 39 new test boards and 19 of the 22 development boards were byte for byte as before (short search; the other three did not finish in 100 s). **It routes worse for it.** Full flow with plugin 6bfb7a2 and placer-19 (KiCad 10.0.9, `mk19/flow.json`): 0 faults, 52 connections open. The placer before the fix: 36 open in the last test, 34 and 37 in the two runs of the F1 measurement, with 63 to 68 faults; by hand 33 open, 43 faults. All ten tries were worse in the first short test route too (71 to 96 open, before 58 to 77). Without overlaps the parts sit further from what they connect to: straight-line length of the signal nets 548 to 617 mm on four tries, before 464 to 472 mm, by hand 501 mm (`bench/mkwhy.py`). So the fix turns 63 overlapping parts into none and costs about 16 connections on this board; neither layout is complete. Whether a legal layout with shorter connections exists here is not known. It does not change the verdict: this board is used up.
- **Causes that do not hold on our boards:** chips with a row of pins against the board edge (4 of 1,802 signal pins within 2 mm in 40 layouts, by hand 0; within 5 mm 33 against 27); USB-C and QFN-16 left out of the exit rule (it counts all surface-mount pads, 12 or more; chips with 4 to 11 fine pads are left out); `SPIN` losing courtyards (none did, 0 faults); sizes from KiCad's library (none of the 139 parts of unknown size on six boards is a KiCad footprint); more than 4 open connections for moving parts (tried at 6: `xtreme8000` 6 to 5, `LStranc` nothing).
- **Parts on both sides** (three tries each, test route 60 s, 4 threads; `bench/flipt.py`, placer 0f35efb, plugin 6bfb7a2). An option today, off by default; the review wants it for resistors and capacitors only.

| Board | Sides kept: faults, open | R and C may change | All small parts may change (today's option) |
|---|---|---|---|
| `mikoto` | 63, 58, 67 faults; 66, 80, 68 open | 15, 14, 12; 79, 65, 83 | 1, 0, 1; 68, 64, 65 |
| `SPIN` | 0, 0, 0; 96, 87, 88 | 0, 0, 0; 73, 55, 79 | 0, 0, 0; 78, 83, 72 |

- **Causes that hold:** `MS71`'s 59 faults all lie in module XA1, whose courtyard covers 82 % of the board; parts tied to a chip for any reason, not only at supply pins, may come into its clear zone; moving parts moves one at a time (tried with two, no gain, below); buses have no bit order.

Open, for after the last test: the placer does not move parts with a keepout of their own (229 footprints of KiCad's library, among them the ESP32 modules), so the user has to place these by hand.

The 20 boards: `gmh5225_gbinterceptor__0`, `reljamar_singlePhaseInverter__0`, `shimo8810_spectrum-analyzer__0`, `dominicmason555_lightweatherv3__0`, `eric-wood_kicad_lib__0`, `pratapkaronde_ESP32Board__0`, `Kennystflr_Lightning-speaker__1`, `nfproc_SawareruSys__1`, `mymakercorner_Leyden_Jar__0`, `jkominek_piano-conversion__2`, `wdouglass_pocket-reform__11`, `cristi-zz_ha-pcb__0`, `capitaneanu_bitaxe__0`, `jrtaylor71_smart-thermostat__1`, `sunnyhaibin_raccoon__0`, `ematkkona_zdbrg__0`, `mechistanbul_mikoto__1`, `owntech-foundation_SPIN__0`, `Manawyrm_IrDA_RS232__0`, `m1geo_Pi5_PCIe__1`.

If 1 to 4 do not reach 15 of 22, stop and report which boards miss and why; another placement method is then the owner's decision.

**Moving two parts together (owner's choice, 2026-12-31): measured, no gain, KILLED (owner, 2026-12-31).** Built on branch `two-part-moves`, not part of `phase3-round3`.

- On 12 layouts of the new-board tests with 1 to 4 connections open (36 open ends) the way out of a stuck pin was measured with things taken away: without the small parts none gets a usable way out, without the tracks most do (ML350 `bench/pairwhy.py`). The stuck pins are boxed in by tracks. So the planner, which offers a pair only where two parts give more room than one, offers none on any of the 12. That `mengxyz` U1.7 is shut in by C2 and R1 does not hold up: one part gives as much room there as two.
- Tried all the same, with every pair allowed, against moves of one part from the same 11 layouts (24 tries and 40 minutes each; rule `PAIR-RULE.txt` written first; plugin-r14, engine a013f365, KiCad 10.0.9): one part leaves 28 connections open and completes `ezod`, pairs leave 30 and complete none. Pairs are better on no layout.
- On the way: the planner gave two different plans for the same board from run to run (pads in the order of a set). Fixed.

**Repairs that were thrown away (2026-12-31): fixed, DONE; the whole runs pass their rule.** The engine's repair (`engine_repair`, `engine_finish`) lifts the tracks round a stuck pin and routes the spot again. Its result was judged as it came: one loose end of an old track counts as a fault, and a ground area cut in two as open connections, so the freed pin was undone with it. In 479 recorded runs 123 repairs joined something and were refused; 424 were kept.

- `Pipeline._tidy_repair` takes out the loose ends first and, where a copper area was cut, stitches it and lets the engine's `close` try; then the same acceptance key judges. Nothing is kept that adds a fault.
- Replayed on 55 of the refused repairs, 16 boards, with the engine's recorded answer (`bench/replay.py`, engine without `close`): 51 kept, before 0. Four of them leave nothing open (`PROGLOG01`, `lightweatherv3`, `Manawyrm` twice). 58 minutes in all, before 108. Of the 4 still refused, 3 stay worse connected and `ezod` keeps added faults; on one of `mengxyz`'s the newer engine's `close` makes it pass (4 open to 3).
- This acts in every automatic routing run, with or without placement. Whole runs on 17 layouts where it had happened, new against old, by `TIDY-RULE.txt` (written first; plugin-r15, KiCad 10.0.9, engine a013f365; ML350 `bench/tidyauto.log`): **passed, kept.** 104 connections open with it and 119 without, 4 layouts complete against 3, 573 copper faults each, 27.6 hours of run time against 28.3. Fewer open on 8 layouts, the same on 9, more on none. Each arm ran once, and the engine's own route differs from run to run: `Manawyrm`, the layout that completes only with it, started its repair from 4 open with and 7 without; its one copper fault was there before the repair. The layouts were chosen because it had happened there, so this is not the gain over all boards.

**Left to do:** an engine release whose placer takes `--constraints` (TraceMaker branch `t3-close-gaps`), then merge. Until then a backend answers 409 to `/api/place`.

**Goal:** "Place" from a schematic-updated board, then a human review loop.

1. **The placement flow is AI Router code** (`ai_router/place/`):
   - **Stage 1 of `autoplacement_plan.md`:** clustering, escape moats, the constraint spec. Built from Intent v2 plus the netlist and schematic sheets.
   - **Solver adapter.** The default backend is `tracemaker-place` (`routable --scratch`, K seeds, optional `closure`), fed the constraint spec through `--intent`. The interface is (board, intent, seed, budget) → placed board + report.
   - **Changed 2026-12-27 (literature check, `docs/placement-literature.md`): routing drives the placement, not only the last choice.** The build so far used `--mode full` and compared three finished tries. It becomes:
     1. several different placements (seeds and settings), each judged by a fast route;
     2. the best few improved by moving parts next to the connections that fail, a change being kept only when more connections route (engine `closure`, constraints still applied);
     3. the full route and the gate below on what is left.
     The fast route must first be shown to rank placements as the full route does; if it does not, step 1 uses a longer route and fewer candidates.
   - **Stage 4 selection gate:** the #42 placement audit (unparked) plus a routing probe (fast engine route) plus kicad-cli DRC. Candidates are ranked lexicographically, as in the autoplacement plan.
   - **Benchmark:** the re-placement protocol of `autoplacement_plan.md` §5 (human vs unclustered vs full) on dev/train boards only.
2. **Review panel (S3):**
   - findings with Locate;
   - a heatmap (RUDY / escape / walled) on a temporary layer;
   - "lock what I like" → "re-place unlocked" (engine `refine` / `eco`);
   - Apply writes only after confirmation, never to the open board directly.
3. **Backend:** a `/api/place` job type in the web UI, with the same job/ledger/report machinery.

**Exit:**
- On the dev set, intent-aware placement reaches ≥ 0.9× the human placement's clean pass after AUTO routing.
- 0 placement DRC faults.
- Intent constraints satisfied: decap distance, cluster radius, separations.

**Kill / pivot (changed 2026-12-27):**
- Tuning round 1 was the weights of the estimates (congestion, escape moat). Round 2 is the routing-driven flow above.
- If round 2 misses the exit, report which boards miss and why, and ask the owner before starting another solver.
- `autoplacement_plan.md` A1 (the Python reference SA) is no longer the automatic next step: it would optimise the same estimates, on which the engine placer already beats the human layouts while routing worse. A2 (C++) and A4 (GPU) stay closed with it.

---

## Phase 4 — Routing to completion (ongoing; AI Router strategy, engine primitives)

1. **Finisher strategy stays in the AI Router.** Portfolio, gate, best-so-far and acceptance keys are unchanged.
2. **Engine-finisher A/B** (P1 from the review):
   - Python `finish_leg` / `long_finish` / `ilp` vs engine `--route-open-only` + `--finish-rip-walls` + `--reroute-window`, called by the AI Router.
   - Keep whichever wins per stage. The loser stays as fallback.
   - **Status (2026-12-30): IN PROGRESS** on branch `phase4-finishers`; not merged. The Python steps stay, and the engine's focused mode (`--route-open-only`) is added as AUTO's last step, `engine_finish`. Acceptance keys unchanged.

   Boards saved by 66 AUTO runs of the Phase 3 comparison (dev boards, placed by hand and by the placer), each step judged by the plugin's own gate (KiCad 10.0.9, engine phase-4-end a013f365, plugin 3523dd1; ML350 `phase3-place`, `ab/s1` and `ab/f`):

   | 33 boards, after the engine's repair, before the Python steps | Connections closed | Boards helped | Minutes |
   |---|---|---|---|
   | Python steps (`finish_leg`, `long_finish`, `stitch`) | 21 | 14 | 232 |
   | Engine, focused, budget 10M | 11 | 8 | 133 |
   | The better of the two on each board | 27 | 19 | |

   | 33 finished boards with open connections | Connections closed | Boards helped | Minutes |
   |---|---|---|---|
   | Engine, focused, budget 10M | 5 | 5 | 120 |
   | Engine, focused, budget 3M (**adopted**) | 6 | 5 | 71 |
   | Engine, focused, budget 1M | 6 | 5 | 67 |
   | `--finish --finish-rip-walls` | 1 | 1 | 188 |

   No arm of the second table made a board worse, and none completed one. With 10M, 11 of the 33 ran into the 300 s limit; with 3M, 2.
   - `--finish-rip-walls` without `--finish` does nothing, and the plugin never sent `--finish`: the "Rip walls" setting of v1.13.0 had no effect. It is removed; saved settings and jobs that carry it stay valid.
   - `--reroute-window` around each open connection is not adopted: over the first 25 boards it closed 1 connection and cost 5 on another (the acceptance key puts a copper fault before a connection).
3. If the Python finisher is kept for any stage:
   - **P2.2** (top-K cut-sets, probed pricing, label-cap measurement);
   - **P2.4** (45° staircase collapse);
   - the **windowed negotiated reroute** (P2.3) built on the A* kernel's new `extra_cost` entry point with its own identity battery.
   
   Otherwise P2.3 is requested from TraceMaker (T3) and called through `--reroute-window`.

   **Status (2027-01-01): DONE, on branch `phase4-determinism`, not merged. None of the three is worth building; looking into them uncovered a crash, which is fixed.** Measured on the 33 saved boards of item 2 (KiCad 10.0.9, engine phase-4-end a013f365, old = plugin 1de9bbd, fixed = 1edeea0; ML350 `phase4-item3`):
   - **P2.2 KILLED.** Of 134 open nets, 30 have no way through even with every other signal track near them lifted, and for 22 no set of blockers is found. For the rest up to five sets were tried instead of one: 0 nets more.
   - **P2.4 dropped.** The finisher's paths are already the shortest 45 degree paths. Collapsing staircases would only take out corners, not copper or open connections.
   - **P2.3 KILLED**, engine `--reroute-window` with 8 mm around each open connection (item 2 had tried 3 mm):

     | 32 boards | Connections open, before and after | Time |
     |---|---|---|
     | Python steps, old | 217 to 198 | 3.3 h |
     | Python steps, fixed | 217 to **197** | 3.5 h |
     | Window reroute, 8 mm | 217 to 212 | 6.7 h |

     The 33rd board (sfast_ovc) is left out: with the fix its one `finish_leg` ran into the 1,800 s limit of the step and the measuring script stopped; AUTO logs that and goes on. The old code needed 1,490 s there and closed nothing either.
   - **The crash:** in KiCad 10 `board.Remove(item)` gives the item to Python, and when Python frees it the binding can break for the rest of the process. 28 finishing attempts on these boards died that way, mostly attempts that move two nets; they were reported as plain failures. `board.RemoveNative(item)` does not do this and is now used throughout `worker.py`. 4 of the 28 attempts route now, which closes one connection more.
4. **Engineered-net routing order:** marked nets first, pairs via `--pair-negotiate`, length/delay tuning (`cmd_meander` vs engine tuning A/B; keep the winner).
   - **Status (2027-01-01): IN PROGRESS.** Marked nets already go first (`_engineered_first_nets`). `--pair-negotiate` stays opt-in; not measured here.
   - **Length matching: the engine wins, by its `--bus NAME=PATTERN` option with the groups named.** Two Phase 2 intent boards with 2 mm groups, same base board, KiCad 10.0.9 DRC, TraceMaker 1.0.0+3ce029b, `--deterministic --work 3000000 --seed 1`; ML350 `tm-release/skew`:

     | Length violations (`skew_out_of_range`) | ondras12345 | ANYB0DYTH3R3 |
     |---|---|---|
     | Engine as the plugin calls it | 15 | 18 |
     | Then the plugin's `cmd_meander` (AUTO runs of 2026-12-26/27, `phase2-merge/intent/routes*`) | 15 (0 of 15 tries kept) | 18 (0 of 18 kept) |
     | Engine, `--buses` (finds groups by name) | 7 | 18 |
     | Engine, groups named with `--bus` | **3** | **0** |

     Nothing open and no other copper fault more in any engine run, and no longer run time. Only two boards, and straight engine runs, not AUTO.
   - Why `cmd_meander` never helps: its lobes are 45 degree ramps, which need about 3 mm of straight track for each mm added, all in one segment. All six nets asked again on the finished boards gave "span too short".
   - **Built (2027-01-01, branch `phase4-determinism`, not merged):** AUTO gives each length group of the intent to the engine as a `--bus` (config `engine_length_groups`, on by default); `cmd_meander` stays as the fallback. Group lengths now count via height, as KiCad's check does, and a meander that adds a KiCad fault is undone.
   - **Whole AUTO runs, groups off and on**, 14 boards with an intent file, one run each, KiCad 10.0.9 DRC, engine phase-4-end a013f365; ML350 `phase4-len/runs` (plugin ce0baba) and `phase4-len/again` (1de9bbd):

     | 14 boards | Length violations | Connections open | Other DRC errors | Run time |
     |---|---|---|---|---|
     | Groups off | 112 | 12 | 823 | 7.4 h |
     | Groups on (ce0baba) | 30 | 15 | 835 | 9.2 h |
     | Groups on, connections first (1de9bbd) | **43** | **11** | 820 | 12.4 h |

     In the last row six boards are the ce0baba runs: nothing was open after their first stage, so the change does not touch them. No board has more connections open or more length violations than with the groups off.
   - Why connections first: with the groups always on, mengxyz and mlab each ended with 2 connections open that they close without them. The engine keeps matched tracks in place, so later repair has less room. Now, when the first stage leaves something open, it runs once more without the groups and the run goes on with whichever left fewer open; a tie keeps the groups. mengxyz and mlab are back to 0 open, with the length violations they had before (29 and 4). zl2brg also gives its groups up: 3 length violations where 0 was possible at the same 1 open.
   - The price is time: a second first stage, 2 to 32 minutes for each layer variant on these boards. Only boards with marked length groups and something open after the first stage pay it. The runs are limited by time, so single numbers can move between runs.
5. **Determinism labels:**
   - every wall-clock timeout marks a run non-deterministic (#269 follow-up);
   - adopt the engine's deterministic gate protocol for engine A/Bs.
   - **Status (2027-01-01): labels built** on branch `phase4-determinism`, not merged. Labels only: no step is accepted, refused or run differently.
     - The five worker steps (`finish_leg`, `long_finish`, `ilp_repair`, `heal`, `fix_violations`) labelled only a run with the Reproducible setting. Now every run is labelled.
     - Newly labelled: a window reroute the engine ended on time, Freerouting and KRT stopped by their limits, the exact size count inside `fix_violations`, the schematic netlist export, the time budget of `tool_nudge`.
     - A placement says which limits decided it (`time_limits` in `place.json`, `nondeterministic` in the job): test route, full route, moving parts, the placer, and a step that timed out. Before, only the job's own time limit counted.
     - Not labelled: the setup checks of the intent wizard and of the HV report, which decide no routing.
   - **Protocol for comparing two engines:** one worker container, the same input files, `--deterministic --no-kb --seed 1 --work N` without `--time`, the plugin's own flags for each mode; compare the written boards byte for byte, and count a run only when both engines ended with code 0 or 3. Without that last check two engines that refuse the same flags look identical: in the 1.0.0 comparison `--repair off` with `--route-open-only` did so on 39 of 71 boards.

**Exit:** dev-set completion and clean pass improve on the Phase 1 exam baseline at equal wall time, without regression on the 7-board set.

---

## Phase 5 — Production finishing: pours, stitching, power, RF (4–6 weeks)

1. **Pour toolkit A/B.**
   - AI Router stitch/heal/fix_violations/skeleton vs engine `--pour` / `--stitch-vias` / refill repair, both driven by the AI Router.
   - Measures: split pours, starved thermals, stranded pads, routing-caused DRC.
   - The AI Router keeps its toolkit as primary unless the engine wins on all three.
2. **New finishing features** (AI Router decides; geometry via whichever side measured better):
   - RF via fences (rfcheck treatment generalised);
   - thermal via arrays under exposed pads;
   - return-path stitching from intent (`--stitch-return`);
   - pair-transition stitching (engine, already built);
   - teardrops (KiCad-native zones, preserved through every stage);
   - power widening from WCCA targets (`power_widen`, or engine `--widen-net`).
3. **Re-gate after every pass** (existing machinery).

**Exit:** the dev set ends with 0 split pour nets and no added starved thermals, and every finishing pass is gate-proven nothing-worse.

---

## Phase 6 — Sign-off & release (3–4 weeks)

1. **DFM module** (`ai_router/signoff/`): checks beyond KiCad DRC, per fab profile:
   - acid-trap angle;
   - copper slivers;
   - drill aspect ratio;
   - copper balance;
   - via-in-pad vs IPC-4761;
   - silk to pad.
2. **DC IR-drop report:** a scipy.sparse resistive mesh over power/ground copper, loads from WCCA. Report only, plus feedback of widening targets.
3. **Release package via kicad-cli:**
   - Gerber X2, drill + map;
   - IPC-2581, ODB++, IPC-D-356;
   - position, BOM, STEP;
   - fab/assembly PDF and stackup table;
   - all in one versioned folder.
4. **One HTML sign-off report:** DRC, DFM, engineered nets, IR drop, test coverage, provenance (plugin version, engine sha, intent hash). Viewable in the web UI.

**Exit:** 5 dev boards produce release folders that a fab's online DFM accepts with no tool-attributable errors.

---

## Phase 7 — KiCad 11 readiness (start no later than Phase 4; done before KiCad 11 GA, expected ~Feb 2027)

- The UI becomes an IPC-API plugin (kicad-python).
- **Headless backend work:** KiCad 11's kicad-cli headless IPC and exports, plus engine file I/O, for anything `worker.py` does with SWIG today.
- **Inventory first:** list every `pcbnew` call in `worker.py`, `pipeline.py` and `dialog.py`; classify each as port / delegate to the engine / delegate to kicad-cli / retire.

**Exit:** S1–S6 run on a KiCad 11 RC with no `import pcbnew`.

---

## Engine features from upstream: bring them into the plugin (owner, 2027-01-01)

**Status (2027-01-01): PLANNED.** Upstream TraceMaker added these after our fork point (d34cbd0). All of its 49 commits (without merges), up to 22b9eeea, are in our engine on branch `upstream-merge` (TraceMaker pull request 105, not merged). Checked by comparing both trees: none of upstream's 56 new options, 6 new commands or new files is missing, and no side branch of upstream holds a feature that its main branch lacks. Nothing below reaches a user before an engine release and a new pin.

"Tried" means real boards, judged by KiCad 10.0.9, engine build of a6ed7f5d. Numbers are in the engine's doc 05 §90; those for guides, pin swapping, the DDR bus, the neck limit, the global planner and `build` are in ML350 `tm-upstream/demo`, `f5`, `f6_2`, `f6_3` and `bld` (2027-01-01). Names in brackets are the engine's options.

**Step 1: with the next engine release.** No new choice for the user, or one checkbox each. Each needs an A/B in whole AUTO runs before it is on by default.

| Feature | Tried | In the plugin | Phase |
|---|---|---|---|
| Speed-ups, router bug fixes, lower memory | a third of the time, same totals | comes with the pin | 4 |
| Antenna modules are placed, others stay clear of the antenna | 7 of 7 modules | comes with the pin, in automatic placement | 3 |
| Tracks may start from existing copper pieces; saved fills do not block | upstream's tests | comes with the pin | 4 |
| Vias that tie cut-off ground pieces (`--stitch-vias islands`) | 66 to 61 open, no board worse | AUTO step beside `stitch` | 5 |
| Ground vias at decoupling capacitors (`--decap-vias`) | 66 to 64 open, no board worse | checkbox | 5 |
| Vias under thermal pads (`--thermal-vias`) | 66 to 65 open, no board worse | checkbox; vias in a pad may need filling | 5 |
| Length matching through series resistors, xSignals (`--xsignals`, `--xsignal-group`) | USB on juniper 1.74 to 0.20 mm; DDR on upstream's demo 0.25 mm | from "Net through series parts" and the length groups of the intent, which only report today | 4 |
| Layout check with 11 rules, board maker limits (`layout-audit`, `dfm`) | 22 boards | part of the sign-off report | 6 |
| Labels moved off pads and the board edge (`silk`) | 69 silkscreen findings fewer, no board worse | last step, checkbox | 6 |
| Part library with 8,731 parts | fills in missing pin names and limits | input for the intent wizard and the checks before placement | 3, 6 |

**Step 2: needs something from the user.**

| Feature | Tried | In the plugin | Phase |
|---|---|---|---|
| Route guides drawn in KiCad on a user layer (`--route-guides`) | upstream's demo: 61 % of the bus inside the corridor without, 87 % with, 94 % with `:hard` | on when the board holds a `guide:` text; the setup check lists the guides it found | 4 |
| Capacitor tied to a chosen pin (`bind`) | 28 of 31 came nearer | field in the intent wizard | 3 |
| Track width and vias for a current (`--net-current`, `--widen-power`, `--power-vias`) | 4 boards, no new error | from the currents of the intent, against the plugin's own `power_widen` | 5 |
| How long a track may stay narrow (`--max-neck-mm`) | sfast_ovc: 93 tracks wider again, 148 mm, no new error; the other boards have no such tracks | setting | 5 |
| Presets of board makers (`--fab-preset`) | keeps the limits, 3 connections more open | list in the settings | 6 |
| Return paths, crosstalk (`--return-paths`, `--crosstalk-audit`) | run, report only | sign-off report | 6 |
| Vias along the board edge (`--edge-via-fence`) | no error, no gain in connections | checkbox; compare with `rf_fence` | 5 |

**Step 3: changes the schematic.** Only after a preview and a clear yes, with a backup of the schematic.

| Feature | Tried | In the plugin | Phase |
|---|---|---|---|
| Pin swapping (`--swap-pins`) with write-back (`backannotate`) | upstream's demo: the swapped bus goes from 5 vias to 0 | pins that may swap are marked in the intent wizard | 4 |
| Flipping resistors and capacitors (`--auto-swap-passives`) | 66 to 53 open, 4 boards better, 2 worse | checkbox, off | 4 |

**Measure first, then decide.** `--router-mode=global-congestion` (21 boards, seeds 1, 2 and 3: 66 to 59, 67 to 57 and 68 to 58 open, no board worse, but all of it on one very full board, RWeick, with about 75 vias more), `--thermal-lanes` (42 against 47 open on 18 boards, but two to three times as slow), `--pour-after` (2 boards better, 2 worse), `--island-repair`, RF nets (`--rf-nets`: no board has an RF class), repeated channels (`--replicate-channels`: no board had any effect), `build` (from parked parts to a checked board in one command: Seborah clean, juniper routed with the faults of its own footprints, mathias could not be placed).

**Kept in the engine, not planned for the plugin.**
- The corridor modes of the global planner (`--router-mode=global`, `global-confine`): worse over 21 boards, 73 and 76 open against 66.
- `--decap-hold` moves capacitors away from their pins. `--gloss` changed nothing. Neither did `--centerline-stubs`, but it looks with a grid of 0 mm unless `--pitch-um` is set and so finds almost no pad; worth one measured run with the real grid.
- Upstream's own KiCad plugin (route the selected area, settings window) and the live viewer with playback. Routing only a selected area may be worth having in our plugin later.

**Skipped, abandoned in our fork:** GPU, Metal, macOS.

**Later upstream work (owner, 2027-01-01).** Once a month the upstream repository is checked for work worth taking. The tag `upstream-synced-2027-01-01` in our TraceMaker repository marks the upstream commit taken so far (`22b9eeea`); `git log --no-merges <newest upstream-synced tag>..<upstream main>` is what is new. Each upstream merge gets a new dated tag, old ones are not moved. The check only reports: porting and merging wait for the owner. Merge upstream with a merge commit, never squashed, so that git knows what is already in.

**Step 4: the engine as a Windows program, without Docker or WSL (owner, 2027-01-01: "Add Windows").** Status: PLANNED, after steps 1 to 3. The plugin can already run on the desktop without a backend (#319), but on Windows it lacks the engine: releases are Linux builds. Upstream's Windows port is in our tree (presets `windows-cpu` and `windows-dist`, MSYS2 UCRT64), but it has never been built here.
1. Build router and placer on Windows and run the engine's test suite there. This needs MSYS2 installed on the owner's PC or a CI machine.
2. Same boards, same `--deterministic --seed 1 --work N` on Windows and Linux: the written boards must be the same, or every difference explained. Compare the time too.
3. A Windows job in the engine's CI, and a Windows zip in its release, built and tested like the Linux one. Both change workflow files.
4. Plugin: find the engine on Windows, check its version and checksum against the pin as the Docker image does, and say clearly when it is missing. Whether the engine ships inside the plugin package or as a separate download is decided then (size, and the licence text that must go with it).
5. Whole AUTO runs in KiCad on Windows without Docker, on development boards, against the same runs on a backend. Steps that need Linux today are listed and either ported or reported as not available.

**Exit of step 4:** a user with KiCad 10 on Windows and no Docker routes a development board with AUTO, with the same result as on a backend at the same budget. macOS stays out.

**Exit:** every row of steps 1 to 3 is in the plugin with its A/B recorded, or KILLED with a reason.

---

## Parallel (non-blocking)
- **Native kernel distribution** for desktop PCM installs (P2.7b open question).
- **Windows native verification pass** for each release (owner).
- **External scoreboard:** reuse TraceMaker's `pcbworld_d3`, with a sha cross-check against the held-out set.

## Tracking
Each phase gets one GitHub milestone. Items are issues. Status lives in this file, updated in the same commit that changes it.
