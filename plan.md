> **Pivot (2026-11-29).** This file is the pre-pivot record. The programme of record from tag `pivot-2026-11-29` is [docs/programme-plan.md](docs/programme-plan.md), which supersedes the open sequence below (P2.2-P2.17 and the Phase 3 candidates). The Done history below stays as the record. Feature preservation inventory: [docs/pivot-inventory.md](docs/pivot-inventory.md).

# Phase 2 plan — finisher upgrades

Status tracker for the Phase 2 programme. **This file is updated with
every commit that changes an item's status.** Estimates are part-time
hours, ±50%. Every workstream ships as its own release only if it wins
a same-code A/B on the standing evaluation set (the 7-board A/B set +
PCBWorld-Bench tiers + named fixtures).

Programme totals: hotfix 3–5 h; core path roughly 105–170 h; spikes
gated separately. Phase 2E (below) adds the WeaveEngine-derived
feature block, plus #63
riding as P2.1b's first step.

## Parallel lane — engineered nets (branch `engineered-nets`)

Created 2026-11-24 (owner's go) off main at c9e1223. The
engineered-nets block — P2.8, P2.9, P2.10, P2.11, P2.12 — plus
the placement audit preprocess (#42) is implemented on this
branch while main continues the finisher programme below. The
lanes run concurrently; neither waits for the other. Lane rules:

- The branch never reaches the production backends, their
  ledgers, or the self-test baselines; its runs use scratch
  backends with their own data dirs, and its A/Bs use the items'
  own fixtures — never the 49 held-out boards.
- **Merge gate:** the branch merges to main only after the final
  exam has run, or at a deliberate re-scope checkpoint that
  redefines the exam. Merging early voids the reason the branch
  exists.
- Rebase onto main after each finisher release; feature code
  stays additive (new modules, stages, report sections). A
  shared-code change a feature needs is proposed to main first
  as its own small item.
- One item in flight at a time, in this order: the persistence
  decision (P2.9 Step 0 — the owner's ruling; it blocks all
  marking), then P2.8 Step 1 (which builds the shared framework:
  marking, the stackup reader, the report), the P2.9
  schematic-extraction spike, then #42's materialisation layer
  (designed once for its three consumers: itself, P2.11, P2.12),
  then the remaining items and steps.

**Engineered-nets GUI (branch `engineered-nets-gui`, 2026-11-26):**
the Rev 3 wireframe implemented in full. Screen 1: an "Engineered
nets" group in the main dialog (enable switch bound to the
existing config key, sidecar state incl. the invalid-sidecar
banner + repair path, per-section chips with the three-tier tags
ENFORCED / POST-CHECK / CONDITIONAL and live condition status,
the honesty line). Screens 2-3: the Markings... modal editor
(By Net / By Group & Board views, per-type forms, solved-width
preview, HV pairwise preview incl. the implicit rest-of-board
row, #42 rule footprints read-only; every save goes through
markings.save_markings + markings.validate). Screen 4: the
post-run verdict bar + Report dialog fed by the pipeline's own
engineered report structures. Backend parity: backend_client
uploads the markings sidecar AND a netlist (sibling .net, else a
local kicad-cli export from the sibling .kicad_sch);
docker/server.py + run_job.py place both beside the input board;
the engineered_nets switch now travels in the dialog overrides
and gates the upload. Acceptance (the owner's functional bar,
not screenshots): a fixture sidecar authored THROUGH the editor
model (all six sections) drove a real local run -- impedance
solved and routed at the solved width (PASS), a deliberate HV
pairwise FAIL with coordinates (2.50 mm required / 1.90 mm
actual), length-group check PASS, power sized from the netlist
and recorded-only in a no-netlist rerun, quiet CONDITIONAL; the
unmarked control run shows no engineered sections; a scratch
backend (ML350, branch tree) returned identical verdict counts
(4 PASS / 3 FAIL / 0 WARN / 0 LIB GAP / 2 CONDITIONAL) with
input.net byte-identical server-side, and a switch-off backend
control returned no engineered report. Excluded per the owner:
the Suggest-candidates detector, the #200 fix, tol_pct, CTI /
material-group fields. Suites on the branch tree: pytest
341 passed, standalone 96 passed + 10 not standalone-runnable (the 8 pre-existing pytest-only files + the new pytest/xvfb GUI tests) (merged-base before
the GUI: pytest 321, standalone 94 + 8 pytest-only files).

**Round 7 audit fixes (branch `engineered-nets-gui`, 2026-11-26):**
the external audit's seven engineered-nets-GUI claims were
verified claim-by-claim against 59e52ea -- all REAL -- and fixed
as #201-#206 and #210, each in its own commit chain on this
branch: impedance round-trip field carriage (dk / layers /
loss_budget_db surfaced, tol_pct preserved verbatim) +
coplanar-without-gap refused at entry construction (#201);
power load modes round-trip + regulator/conduit table columns
aligned with the real row schemas (#202); the placement audit's
apply side gated on the engineered_nets switch for local runs,
mirroring the backend gate (#203); #182 project-stem resolution
(naming.project_sidecar_path) for the markings / netlist /
condition lookups (#204); un-applied form-edit tracking in the
editor -- Save applies a pending form first, Close and every
form switch prompt Apply/Discard/Cancel (#205); unmatched-net
preservation in all net pickers, the differential solved
preview + auto-pair pre-fill, and the HV pairwise Required
spacing column with live form reflection (#206);
fix_violations reordered to run BEFORE the engineered stages
(it re-closes ripped copper at netclass width -- a 1.00 mm rail
measured re-closed at 0.20 mm under the old order's machinery)
+ the backend job ledger persisted beside the result and wired
to the Report dialog (#210). Functional re-proof: round-trip
diffs lossless (fail-before probes at 59e52ea, pass after);
fixture parity leg -- switch OFF with a sidecar present leaves
the audit report-only, switch ON unchanged, the explicit
placement_audit apply opt-in unaffected; a 6 A fixture rail the
power stage widened to 2.80 mm measures 2.80 mm on the
delivered board after the reorder, verdict counts unchanged
(4 PASS / 3 FAIL / 0 WARN / 0 LIB GAP / 2 CONDITIONAL). Suites
after round 7: pytest 367 passed (355 at 59e52ea + 12 new),
standalone 100 passed with the same not-standalone-runnable
set as before plus the three new xvfb smokes (each verified
under xvfb-run). #200 remains parked, per the owner.

**Round 8 audit fixes (branch `engineered-nets-gui`, 2026-11-26):**
five branch claims from the round-8 review, all verified real
and fixed in their own chains -- #215 the editor view/filter
toggles now honour the pending-edits guard (Cancel restores
the radios instead of stranding the active form); #216 the
impedance schema validator checks model/gap_mm (bogus model,
gap 0/negative, coplanar-without-gap all rejected at
validate(), mirrored in the editor's entry construction);
#217 length-group report rows read the post-meander member
state ('after'), so a successfully tuned group reports PASS
with its after delta and a '(tuned +X mm)' annotation instead
of FAIL with the pre-meander delta; #218 Report -> Locate no
longer calls the nonexistent pcbnew.FocusOnLocation -- it
focuses the nearest board item (or a transient shape) via
FocusOnItem + Refresh and claims the pan only on success;
#219 quiet report rows state the keepout's materialise state
(evaluate echoes materialise; the pipeline stamps
enforced_in_domains). Record-only: a second #200
discrepancy (conductor column used for pad rects, one-sided
coating) appended to #200, still parked; #214 filed for the
LLM-mode engineered-nets half-state (remedy = the #60+#141
ruling, not implemented). Suites after round 8: pytest 379
passed (367 + 12 new), standalone 102 passed (100 at round 7 + the 2 new stub-driven files, both headless-runnable); the not-standalone-runnable set is unchanged at 13 files, verified identical at 35219c3.

**Round 9 audit fixes (branch `engineered-nets-gui`, 2026-11-26):**
the round-8 audit's three polish notes, all verified real and
fixed in their own chains -- #220 Report -> Locate no longer
focuses a long track whose end is near the marked point
(FocusOnItem centres on the item, i.e. the track midpoint);
GetTracks() now contributes only vias and segments <= 4 mm,
and a point near a long track falls through to the transient
shape centred exactly on the point; #221 the markings editor
search no longer desyncs the list from the shown form --
refresh_list re-matches the active selection at every exit
and restores _list_sel + highlight when the entry survives
the filter (a filtered-out selection is not resurrected;
no modal per keystroke); #222 the editor/locate tests load
markings_dialog.py via SourceFileLoader instead of importing
the ai_router package, whose __init__ runs plugin
registration and hangs under Windows KiCad standalone
python -- a subprocess proof test blocks any package import
behind the loader. Suites after round 9: pytest 385 passed
(379 + 6 new), standalone 102 passed with the
not-standalone-runnable set unchanged at the same 13 files.

**Round 10 audit fixes (branch `engineered-nets-gui`, 2026-11-26):**
two follow-ups to the round 9 fixes, both verified real and
fixed in their own chains -- #228 the #221 selection restore
matched a net row by entry alone, so for a multi-net entry
(differential pair / length group / HV domain) a search edit
restored the highlight to the FIRST of the entry's net rows,
not the row that was clicked; the selection now records the
net it was shown from (net-row click, entry_pick switch, and
carried across Apply) and _row_matches prefers it. #229 the
#220 Locate fix admitted tracks by endpoint (chord) distance
<= 4 mm, which for a PCB_ARC_T admits a near-closed arc whose
endpoints sit <4 mm apart while FocusOnItem centres on the
arc, far from the marked point; arcs are now excluded from
the direct-focus candidates and fall through to pads / the
transient shape at the exact point. The five main-side round
10 items (#223-#227, in the #62 bench harness and the #186
skeleton cache signature) are recorded on main's plan.md.
Round-10 closure pass LANDED 2026-11-27 (commits ad3b940..0fe2fba): #200 HV worst-pair requirement unified across the checker, materialise and netclass paths, and #214 LLM-mode engineered-epilogue parity, both fixed and closed; tol_pct wired through to GATE-13; P2.9 power-tree corrections; meander SI upgrade (arc-exact length, site-checked placement); IEC Tier 1 explicit overrides landed (Tier 2 pivoted at its kill gate -- no governing standard picked); live-fixture evidence added. Suites after the closure pass: pytest 417 passed; standalone 111 pass + 13 known not-standalone-runnable.

## Done

### Step 0 — v1.9.6 hotfix (3–5 h) — shipped 2026-11-23
Four verified defects in v1.9.5 fixed before Phase 2 measurement began:
the portfolio skip guard (passes were skipped on dirty-but-connected
winners), re-route window hygiene (stale stuck corridor; the target net
is now protected), copper_sliver counted in the fault key, and a hygiene
bundle. One finding — the deliberate faults-first / connectivity-first
key layering — was kept and documented in code and the CHANGELOG.

### P2.0 — Fault census (6–10 h) — done 2026-11-24
Decomposed 60 production run ledgers at three gates (base / routed /
final). Finding: the pipeline added **zero net copper faults** on the
bench sets — the 43 copper-only losses (416 faults) are placement
geometry in the input boards (solder_mask_bridge 221,
copper_edge_clearance 137, annular_width 56, drill_out_of_range 2).
Re-scored per board against its own base (CP_delta), the bench reads
easy 1.00, medium 1.00, hard 0.90. CP_delta is the headline metric from
here and the bench is Phase 2's regression guard. Consequences: P2.1b
re-aimed (below); P2.1's .kicad_dru item descoped (0 of 60 boards carry
one).

### P2.6-measure — engine escape modes (2–4 h) — done 2026-11-24, negative
`--escape-plan` and `--escape-flow` A/B'd on dense boards (bitaxe,
mikoto): escape-plan ties control on one board at +101 s and loses on
the other; escape-flow is a no-op. Neither earns a portfolio seat;
tm_escape stays a dormant opt-in.

### P2.1 — Exact checking (15–30 h) — shipped as v1.10.0, 2026-11-24 (issue #41)
`_new_items_clean` now tests keepouts exactly (half-width-dilated),
Edge.Cuts clearance, and drill hole / hole-to-hole clearance. Fixture
battery 9/9 (the old checker passed all four graze cases; the new one
rejects all four). A/B vs v1.9.6: reverted faults 11 → 7 across four
boards, gates equal on three, one +2-copper blemish on the 4-layer
self-test board within engine nondeterminism; wall-time ratios
0.98–1.29×.

### Off-plan — review hygiene batch, v1.10.1 + v1.10.2 (2026-11-24)
Ten findings from the fourteenth external review fixed (issues
#43–#60): backend config single-sourced from the plugin defaults,
TraceMaker install TOFU hardening, layer-law name resolution, lock-state
restore after a windowed re-route, engine process-group timeouts, a
pinned KRT binary, and the repo's first automated tests (tests/, five
files). v1.10.2 hotfixed a defect in v1.10.1's lock fix that its own
verification caught: the lock record was keyed by a SWIG proxy string
(identical for every item); it now uses `m_Uuid.AsString()`, with a
round-trip test that fails on 1.10.1. Verification (2026-11-24): all six
production self-tests PASS at unchanged baselines — hbridge and
mapone clean on both backends; the Nomad self-test at 0 unconnected /
0 splits / copper 14 on both backends, better than its {2, 2, 18}
baseline now that the portfolio actually runs on backend jobs. The
zorinbox backend container moved to a 16-CPU host the same day.

### Off-plan — layer-cost plumbing, v1.11.0 (2026-11-24)

Issue #73: graded layer pricing joins the binary ban/free layer
law. `layer_cost` (engine syntax, e.g. `In1.Cu=10,In2.Cu=10`) is
plumbed to every TraceMaker invocation and priced per cell in
the worker grids; a priced layer leaves the effective ban set,
an explicit spec disables layer-law auto escalation, and every
run records its effective layer policy in the ledger. Born of
the NAS three-way comparison, whose columns ran under unmatched
layer rules. The rerun of that column at In1.Cu=10,In2.Cu=10 on
this build is the feature's designated first benchmark — held
for the owner's separate authorization after the bug-review
pass.

### Off-plan -- layer-cost review fixes, v1.11.2 (2026-11-25)

A second external review cross-checked the v1.11.0 layer-cost
shipment claim by claim; verified against f8c2502 and fixed as
#101-#108 (gate double-summary, stitch layer-cost forwarding --
the v1.11.0 'vias only' rationale was wrong and is corrected on
#73, own-plane extra_layers pricing inversion, empty-ban-set
handling across pipeline and worker, worker CLI factor guards,
config-page layer_cost field, planner keepback parity with #75,
dead run_job loop). One finding was verified by-design and
dropped (run_auto's pre-resolution auto-escalation disable).
#109 (opt-in freerouting/krt candidates ignore layer_cost and
pay no gate penalty for priced-layer tracks) is filed and awaits
a design ruling. The NAS rerun remains held for the owner's
separate authorization.

### Off-plan -- portfolio layer_cost exclusion, v1.11.3 (2026-11-25)

#109 ruled (option 1) and fixed: while a valid layer_cost spec is
in force, tool_portfolio excludes freerouting and krt -- they
cannot honour the price, and priced layers carry no gate penalty
for them -- with each exclusion logged and recorded in the
portfolio ledger entry. Candidate sets are unchanged when
layer_cost is off. With this, every bug from the two external
reviews (#74-#109) is fixed; #80 closed the range on the
engineered-nets branch as net-selective Grid enforcement (it
carries no version of its own until the branch merges).

### Off-plan -- layer cost reaches the decision sites, v1.11.4 (2026-11-25)

#114 and #115 fixed: the v1.11.0 layer-cost feature priced every
search but no keep/discard decision consulted the price.
_accept_key and the orchestrator's _final_key now carry
cost-weighted wirelength as a lexicographic tail (tie-break only;
constant when uncosted, so uncosted runs are unchanged), the
worker gate census reports per-layer track length, and every gate
ledger record carries track_length_by_layer +
cost_weighted_wirelength_mm (null when uncosted) -- a layer-cost
run is now measurable from its own ledger. Basis: layer-cost
research report candidates 1-2 (2026-11-25).

### Third external review -- all main findings fixed, v1.11.5 (2026-11-25)

R1-R11 (#116-#126) fixed and closed with fail-before/pass-after
regression tests: CI workflow + pcbnew collection guards (#122),
strip keeps locked items and free vias with a gate invariance
census (#119), starved_thermal keyed as a base-relative delta
(#116), fractional layer-cost factors (#121), planner hole band
at the via pad radius (#117), curved Edge.Cuts tessellated in
planner and checker (#118), relative-first config imports with
reconciled fallbacks (#123), failed lock restore = failed attempt
(#124), _run_group Windows kill fallback (#125) plus the
subprocess NameError it exposed (#153, KRT/Freerouting legs
silently dead since v1.10.1), PCM v2 repository.json + rebuilt
1.11.5 package (#120), and release hygiene: backfilled tags
v1.10.0-v1.11.4, KRT binary hash pin, non-root container +
HEALTHCHECK, cached /health version (#126). On the
engineered-nets branch, the three merge blockers are fixed:
#132 (audit report-only by default), #133 (treatment key),
#150 (PCM glob + markings sidecar round-trip). Follow-ups:
the NAS layer-cost factor sweep (1.25/1.5/2/3) -- owner ruled
config (a) 2026-11-25 (In1.Cu = f, In2.Cu = 1 on the NAS board),
protocol pre-declared on #121; the sweep completed 2026-11-25
on the scratch backend (ML350:8733) on v1.11.6 -- completion
insensitive to the factor (16 unconnected at every f), In1 usage
falling monotonically to zero at f = 3 (a soft ban at the top of
the range); record: agent-runs/weaveengine-review/nas-compare/
RESULTS-NAS-LAYERCOST-R4SWEEP-2026-11-25.md, comments on #73/#121; #138's merge-time
remainder.

### Open-bug sweep (2026-11-25)

Every open issue inventoried and classified (report:
agent-runs/audit-verify/REPORT-SWEEP-2026-11-25.md). Main side:
the gate now REPORTS a via-on-pad census (#72 item 1 --
centre-in-pad split same-net vs foreign-net, plus
annulus-overlap; reported only, never in the accept key -- the
bounded policy work in #72 items 2-3 stays programme work);
the LLM config read is guarded against a non-numeric
max_tool_calls (#138 main-side item); #149's factual items
landed (D4/D5 README-vs-code corrections, D10 CHANGELOG
structure) and the README features/results sections now carry
the owner's supplied wording (D7/D8). Branch side: the
round-4 branch bugs #127/#128/#129/#130/#134-#138/#140/#142-
#148/#151/#152 fixed on engineered-nets (see the sweep
report); #144's proven validity-flag part landed, its
field-model stage remains open. Feature tickets verified
implemented were closed as such: #67-#71 + #42 (branch,
first-draft standard) and #73 (main). Addendum the same day:
#154 -- the PCM repository add failed in KiCad 10 because
repository.json's field shape diverged from the official
repository (extra schema_version/url/kicad_version fields, no
packages.update_time_utc); the generator and the served file
are aligned (owner re-add confirmation outstanding).

### Off-plan -- PCM discovery fix and repo tidy, v1.11.6 (2026-11-25)

#156: the PCM zip nested the plugin at plugins/ai_router/ with
no plugins/__init__.py, and KiCad's loader skips package
directories without one ('Skip subdir') -- PCM installs were
never discovered (owner hit this on Windows: package installed,
no toolbar button after a full restart, manual import OK).
build_package.py now writes a PCM entry point at
plugins/__init__.py importing the bundled ai_router package;
proven with KiCad's own pcbnew LoadPlugins on the extracted
install layout (1.11.5 layout skipped, 1.11.6 registers),
regression test tests/test_pcm_entrypoint.py. #157: the legacy
pcm/ folder and superseded pcm-repo/ zips (1.7.0-1.11.5) are
retired from the tree -- archived with a sha256 manifest
first; build_package.py builds the canonical zip into
pcm-repo/ (pcm/ remains, gitignored, as build output).
README carries the verified Windows install notes (Documents
3rdparty location, full-restart requirement, console
diagnostic, config path, the 1.11.5 scripting/plugins
workaround).

### Off-plan -- dialog redesign + result naming, v1.12.0 (2026-11-25)

#167: result boards are named <project>-<YYYYMMDD>-<HHMMSS>
(project = the sibling .kicad_pro stem, board stem as fallback;
generated suffixes stripped so names never compound -- the
routed-6040g-backend-backend failure; collisions take -2, -3,
never overwrite). Client-side in both modes: at the backend
download point, and as a post-run copy beside the source board
for local runs (the timestamped workdir stays as audit trail).
Server-side names unchanged.

#168: the plugin dialog is built from the open board instead of
free text. Per-layer ban checkboxes + cost preset dropdowns are
generated from the board's stackup (a layer name cannot be
mistyped; a cost spec cannot be malformed; pricing un-checks the
ban, the pipeline's own rule made structural). Smart defaults
at open: Auto mode and an Automatic layer law banning only
detected GND-plane layers; when the saved config differs on
mode/law, a one-line notice offers [Use recommended] instead of
silently inheriting a stale experiment (the mechanism behind
the owner's 59-unconnected Nomad run). A status lamp band
(colour + word + detail) reports IDLE (green) / RUNNING (red) /
DONE (green, with the final gate in the detail line -- green
never implies a clean board) / FAILED (orange-red) / CANCELLED
(grey), driven by the existing backend poll and local worker
lifecycle. Layer-law Automatic/Custom radio surfaces the
auto-escalation rule; backend URL gets presets, live validation
and a Test-connection button on the existing health() call;
the hidden config keys (finisher caps, engine portfolio,
pass_advice, layer_law_policy, and the LLM tool-call budget)
live in an Advanced collapsible, and max_tool_calls now rides
in the backend overrides so the dialog value governs backend
LLM runs (run_job.build_cfg already forwarded it). Existing
config.json files map losslessly (config keys and the strings
the pipeline consumes are unchanged). GUI smoke under xvfb on
the Nomad fixture asserts the recommended open state and the
stale-config notice path (21 checks, screenshots in
agent-runs/dialog-smoke/). Code only -- production backends
stay on 1.10.2, no redeploy.

### Off-plan -- SiliconBrane copyright headers (2026-11-25)

Template A of the SiliconBrane Copyright Header Standard
applied to every SiliconBrane-authored source file that lacked
one: the ai_router package, docker/server + run_job, the tests,
the bench/dataset scripts and the backend config page (HTML
comment form), each carrying its git creation year (2026 for
every file -- the repo history starts 2026-11-22). Pure comment
insertions (diff deletions: 0), no behaviour change, no version
bump; the shipped v1.12.0 PCM zip is unchanged -- the headers
ride the next release.

### Off-plan -- dialog display-fit fix, v1.12.1 (2026-11-25)

#169: the v1.12.0 dialog opened at a fixed 800x740 while its
content's natural size is ~950 px tall, so on 768-line displays
the bottom of the dialog (layers group tail, Advanced, status
lamp, Run/Cancel/Open buttons) was clipped with no way to reach
it. The settings stack now lives in a scrolled panel; the lamp
band, the action buttons and the log stay pinned outside the
scroll area; the opening size is the natural size capped at the
display's usable client area (95% x 93%, ui_model.capped_open_
size, unit-tested), and the dialog is explicitly resizable.
Layout/sizing only -- no control or behaviour changes. GUI
smoke at 1366x768 and 1024x768 under xvfb asserts the cap, the
pinned lamp/buttons and scroll reachability (screenshots in
agent-runs/dialog-smoke/). Code only -- production backends
stay on 1.10.2, no redeploy.

### Off-plan -- Phase 2 engine adoption + audit fix pass (branch `phase2-adoption-v1.12.2`, 2026-11-25/26)

#170/#171: the phase-2-end TraceMaker engine (598c4e5) is adopted
on this branch -- engine pin + provenance in the backend health,
engine_run contract plumbing, Reproducible run and Finish this
board dialog actions. Stage C self-test stopped the release:
Nomad finished 1 unconnected in both samples against the 0/0/14
baseline. The external audit of the branch was verified claim by
claim (agent-runs/audit-verify/REPORT-AUDIT-V1122-2026-11-26.md);
every proven claim is fixed on the branch and closed: #173
(pinned-build in-band upgrade path), #174 (route_open_only copper
protection), #175 (banned-layer delta key), #176 (deterministic
hygiene), #177 (portfolio route record), #178 (config page
controls + provenance), #179 (pour-split escalation), #180 (work
default recalibrated 20M -> 40M on the job-0d50e2a7 measurement).
Branch suites: pytest 87, standalone 40/40. NOT pushed and NOT
released. The owner's sequence then ran: Nomad through the
fixed pipeline on scratch :8734 met acceptance (0/0/14 at the
shipped 40M default; hbridge/mapone 0/0/0), and the rerun
engine A/B met the pre-declared decision rule on both clauses
(13/15 boards tie exactly, f91w improves 14-15 -> 9 open,
aggregate 17 vs ~22.5 open; full table on #170). The adoption
ruling is the owner's. #172 (route-batch) stays open with its
assessment.

**Ruled, merged and released (2026-11-26):** the owner adopted
the engine and ruled the merge of everything except the
engineered-nets line; the branch merged to main as 021a365 and
shipped in v1.12.2 (release entry below). The local branch is
deleted; #170/#171 are closed with the release evidence.

### Off-plan -- v1.12.2 audit fix pass, main-area fixes (2026-11-26)

The main-area proven claims of the adoption-branch audit
(agent-runs/audit-verify/REPORT-AUDIT-V1122-2026-11-26.md),
fixed and closed on main, no version bump (the #110-#113
residuals precedent): #181 (zone census skips rule areas --
the fixture measures 19 total / 13 rule areas / 6 pours on a
zone-by-zone enumeration; the audit report 11/8 arithmetic was
corrected on the issue), #182 (sidecar resolution single-
sourced in naming.sidecar_paths), #183 (dialog stale-settings
notice basis-consistent and refreshed on change). The audit
pytest exit-1 mechanism (an unguarded module-level pcbnew
import in tests/test_pcm_entrypoint.py) was DISPROVEN by AST
scan: the line-45 import is inside the harness string literal,
the loader half already guards, and no test file has an
unguarded module-level pcbnew import -- no code change. The
branch-area fixes (#173-#180) are recorded on
phase2-adoption-v1.12.2.

### Off-plan -- external audit round 6 fix pass (2026-11-26)

Eight claims from a sixth external audit (of v1.12.3, main
328e62f) were verified claim by claim; all eight proved REAL
(C5 and C8 per sub-part) and each is fixed on main in its own
commit chain with a fail-before/pass-after regression test, no
version bump: #191 (CRITICAL regression from #189: Pipeline
copies cfg, but run_auto switched Variant B by mutating the
caller's dict, so the B attempt ran Variant A's layer law and
escalation ran A twice -- proven on the shipped build from the
v1.12.3 Nomad acceptance job itself: its B and A final keys
are identical and its B ledger records no_tracks_on [In1.Cu]
only; run_auto now builds Variant B on its own Pipeline from
an explicit cfg copy, like Variant A already did), #192
(pinned engine bootstrap let the stored config URL beat
TRACEMAKER_URL when the pinned install was missing,
reinstalling the old engine every restart; env-first
selection only when the pin is missing, plus the tm_update
and tm_pinned_install_missing edges), #193 (failed engine
runs could become the delivered board: tool_route assigned
current/last_route before the engine_error check,
_route_variant consulted engine_error only when output was
missing, tool_reroute_window ignored rc and the route JSON;
failure is now checked before any state mutation on all three
paths), #194 (#185's llm+deterministic coercion now also
lives in Pipeline.__init__, so direct/local callers cannot
run --deterministic under LLM mode), #195 (fix_violations
could delete free stitching vias on a successful repair --
both rip loops now skip free vias per _via_is_free;
_zone_layers_by_net gained #181's rule-area skip; rollback
via keys come from the item add_via created, via _track_key),
#196 (#180's 40M work value never reached existing installs:
a persisted work of exactly 20000000 -- the pre-#180 default
-- is migrated to 40000000 on both the server and client load
paths, any other operator value untouched; run_job status
records banned_layer_tracks_delta and selftest_status gates
on it with a raw-count fallback), #197 (config page rendered
engine provenance into innerHTML unescaped; it now goes
through a prov() helper -- lines joined with ' | ', then the
page's esc() -- and the neighbouring version fields through
esc()), #198 (sidecar_paths never checked the board-stem
.kicad_dru when a different project stem won;
skeleton_intrusions counted vias layer-blind and treated
arcs as chords -- vias now intrude only on layers they span,
arcs are sampled start->mid->end under one item key).
Suites at the batch tip: pytest 127 passed, standalone 55/55
(baselines at 328e62f: 103, 46/46). Post-fix Nomad AUTO rerun
(local pipeline, phase-2-end binary, one run, not re-rolled):
Variant B's ledger records no_tracks_on [In1.Cu, In2.Cu], B
was kept with no escalation, final gate 0 unconnected / 0
split nets / 13 copper -- the v1.12.2 envelope restored; the
v1.12.3 acceptance's 3/1/13 is explained by #191 (its only
split was the 3V3 pour split Variant B exists to prevent),
not by AUTO wander. Incompleteness note: #189, #185, #181,
#180 and #173 were each incomplete in exactly the way this
round found -- the same pattern as round 5's corrections of
#176/#161. Whether this batch warrants a v1.12.4 patch
release is the owner's call; v1.12.3 as shipped contains the
#191 regression.

### Off-plan -- external audit round 5 fix pass (2026-11-26)

Six claims from a fifth external audit (of v1.12.2, main
fe310fe) were verified claim by claim and all six proved REAL;
each is fixed on main in its own commit chain with a
fail-before/pass-after regression test, no version bump:
#184 (deterministic tm_relax portfolio leg refused on 100% of
Reproducible runs -- --relax budgets by rounds, not --work;
route_flags now translates the budget into --round-work/
--rounds under deterministic; proven against the shipped
phase-2-end binary and in a full local pipeline run: leg route
JSON deterministic: true, 89/89, no refusal), #185 (LLM mode
could run with deterministic=True -- #176 disabled the dialog
checkbox without clearing it; the dialog now clears it,
build_cfg forces it off under llm, the config page guards it),
#186 (pour-skeleton cache validated on counts only -- a
count-preserving via move inside fix_violations served a stale
skeleton; the shape now carries zone-net via positions), #187
(fix_violations rollback lost via type/span/free and rounded
geometry to 1 um; keys are now exact-nm with full via
identity), #188 (_route_variant logged rc 3 as an error and
dropped the engine's refusal message; it now mirrors
tool_route), #189 (Pipeline.__init__ mutated the caller's cfg
dict; it copies). One semantics note: the #174 test's assert
on the caller's dict was updated to the #189 contract.

### P2.1b -- tool_fix_violations -- done, merged to main 2026-11-26

**Status (2026-11-26): MERGED to main** (merge 6ba630c) under
the owner's ruling, on top of the review-fix round (#158-#163,
closed). Merged-tree suites: pytest 95 passed, standalone
45/45 (the two new test files' module-level sys.exit was
guarded under __main__ at merge time so pytest collection
survives pcbnew being present). #155 is closed with the merge
evidence. What remains is measurement, not code: the
dataset-v3 bench rerun (step 0's improvement half) and a live
re-route-trade sample, both riding the Phase 2E harness (#62)
once it exists. Design tickets #164/#165/#166 stay open,
awaiting the owner's ruling; the merge shipped the branch's
current behaviour.


**Status (2026-11-25): implemented on branch
`p21b-fix-violations` (tip 49ccc5c), NOT merged.** Step 0 (#63)
is closed; the tool (#155) is implemented and left open for the
owner's review. An external review of the branch was verified
claim by claim the same day: H1/H2/H3, M5, M6a and a
test-collection guard were proven real and fixed on the branch
as #158-#163 (closed, fail-before/pass-after); M4/M6b/M6c are
ticketed as design decisions #164/#165/#166, awaiting the
owner's ruling. What remains is measurement, not code: the
dataset-v3 bench rerun (step 0's improvement half) and a live
re-route-trade sample, both on the Phase 2E harness (#62) once
it exists. The merge awaits the owner's review.

**Step 0 — #63, pour skeleton reservation pre-check.** Compute each pour's pad spanning tree (width =
zone min-thickness + slack + clearance deltas, confined to the pour
region) before routing/repair and reserve it: severing the skeleton is
a first-class cost, the reservation is inserted last and yields first
under congestion. On the dataset-v3 grid, 22 of 47 failures were
pour-split-only; the skeleton is prevention, and the tool below is the
cure for what still gets through. The same skeleton defines, for the
diff below, which pour faults count as router-added. Exit for step 0:
split-only failures drop measurably on the bench, no completion or
copper regression.

**Step 0 landed** (2026-11-25, branch `p21b-fix-violations`, commits
c627667..b9abb40 + this entry; NOT merged — owner reviews the lane's
landings first). Ruled shape (owner, 2026-11-25: "ok lets implement
63 then first"): grid-stamped reservation — each pour's pad spanning
tree (pads confined to the zone outline; inner layers take every pad
of the net as a via connection point; landed vias join as nodes;
width = zone min-thickness + 0.1 mm slack; corridor = width/2 +
clearance) is stamped last into the finisher grids as a hard
foreign-net keepout; engine passes stay unconstrained and the gate is
the catch: the summary carries an intrusion census (foreign copper
inside a reserved corridor) that `fault_count` counts as router-added
faults. The reservation yields first, per the ticket: a finisher
command that fails outright with it on re-runs once without it
(`skeleton_yield` recorded), and the accept/final keys price
intrusions after connectivity and real faults — the first cut shipped
without the yield and regressed esp32_S2 2 → 5 unconnected on
identical engine lineage (finish/heal `no_path`); with the yield the
board is at exact baseline parity. Local A/B exit measurement
(pristine 4cc04bb vs branch, identical runner/config, 3 self-tests +
3 pour-bearing train boards): no completion or copper regression on
any board — hbridge/mapone/imu identical, STM32-RF parity (+1.5%
wire), Nomad parity ({1, GND, 14}; +0.7% wire), esp32_S2 parity. The
exit's improvement half (split-only failures dropping on the
population) is NOT demonstrated locally — the local sample holds two
split-failure boards and both tie; it needs the dataset-v3 bench
rerun (backend time), which is the remaining step-0 measurement.
Config `pour_skeleton` (default on; off = pre-feature command lines).
Tests: tests/test_pour_skeleton.py (29 checks, fails on base);
branch suite 19/19 standalone + 40/40 pytest.

Repair copper faults on already-connected nets: diff the board's DRC
violations against the base board's; for each router-added fault, rip
only the offending net's copper within ±3 mm and re-close with the
exact-checked finisher under the faults-first accept key. Re-aimed by
the census: no bench upside (engine copper on connected bench boards
does not exist); the targets are re-route trades (bitaxe: +13 copper
bought −4 unconnected) and dense-board engine output. Also runs after
`reroute_window`, whose trades become worth taking if the added copper
can be cleaned locally. Exit: copper strictly down, unconnected
unchanged, on the sample. Kill: rip-and-reclose re-opens more than it
cleans.

**Tool stage landed** (2026-11-25, branch `p21b-fix-violations`,
commits 4475c73 + 806cb25 + this entry; #155 stays open for the
owner's review). Pipeline `tool_fix_violations` diffs item-level
DRC faults (JSON report) against the base board's — a fault is
router-added when no base fault of the same type sits within
0.5 mm — and works them in class order (shorts, crossings,
clearance, hole rules, then the rest; cap 32). The worker rips
only the offending net's copper within ±3 mm (plus vias the rip
strands) and re-closes with the exact-checked bridge planner;
per-fault rollback restores the ripped geometry when a re-close
cannot hold the net's component count. Gate-verified: the output
stands only if `fault_count` strictly drops, unconnected and
splits do not grow, and the faults-first accept key does not
regress — a fix that trades faults is reverted. Runs in AUTO
after `reroute_window`; config `fix_violations` (default on).
Local exit measurement (the step-0 A/B finals, tool driven on the
delivered boards against their own stripped bases): Nomad — the
one router-added fault (a dangling GND stub) fixed, copper
14 → 13, unconnected 1 → 1, splits unchanged; esp32_S2 —
`no_router_faults` (all 20 copper items pre-exist on its base;
board untouched). Kill criterion not triggered. The re-route-
trade sample (bitaxe-class) was not reproduced locally — no
local run produced an accepted trade to clean; the planted
fixtures cover the trade's mechanics (clearance graze and
same-layer crossing ripped and re-closed exactly, connectivity
preserved). Tests: tests/test_fix_violations.py (22 checks,
fails on base); branch suite green (see the report).

**Review-fix round** (2026-11-25, same branch; an external review
of this lane's landing was verified claim-by-claim against the
branch -- every proven defect fixed in its own chain, design-level
items ticketed for the owner's ruling; the verdict table is on
#155). Six fixes: #158 -- `fault_count` no longer counts
`skeleton_intrusions` (the step-0 text above describes the
original shape): the census is priced as its own term in the
accept/final keys and in the reroute connectivity key, which also
repairs the portfolio skip guard (it compared a winner's
intrusions against the stripped base's structural zero), the
tool's acceptance test (a fix removing a real fault while adding
an intrusion was rejected; the unconnected term is None-is-worst
now), and the reroute key (a real short could trade against
intrusions). #159 -- the tool never rips user-locked copper, and
rollback restores arcs as arcs (midpoint preserved) instead of
straight chords. #160 -- the base diff matches faults greedily
1-to-1 within 0.5 mm (the documented rule), replacing the grid
snap that misattributed in both directions. #161 -- the skeleton
cache validates on track/via counts and the board filename, so
via edits no longer serve stale skeletons. #162 -- each fault in
a `cmd_fix_violations` batch is judged against freshly refilled
zone fill. #163 -- the two P2.1b test files follow the #122
importorskip convention. Ticketed for ruling, not improvised:
#164 (isolated plane vias counted as intrusions, and plane
corridors stamping the global via block -- census semantics),
#165 (per-fault gating instead of one 32-fault batch gate), #166
(the yield fires only on total failure, so partial runs never
retry skeleton-blocked faults unreserved). The merge checklist
(conflicts in config/orchestrator/pipeline/worker against main
v1.11.6, plus the parity list) is recorded on #155; the branch is
still NOT merged.

### Off-plan -- v1.12.2 release: Phase 2 engine adopted + P2.1b merged (2026-11-26)

The owner ruled: merge everything to main except the
engineered-nets line (untouched; its merge gate after the final
exam stands). p21b-fix-violations merged as 6ba630c (CI
success), then phase2-adoption-v1.12.2 as 021a365 (CI
success). Merged-tree suites: pytest 95 passed, standalone
45/45. VERSION and BACKEND_VERSION to 1.12.2 (code only;
production backends stay on 1.10.2, no redeploy). pcm-repo
regenerated: ai-router-1.12.2.zip (119646 bytes, sha256
bf9f16fc46a4c09117c5d2628db77f080554b678e1ffcf12aeeeb9a49e565f80),
the 1.12.1 zip retired; the shipped zip registers exactly one
AIRouterPlugin under KiCad's own pcbnew.LoadPlugins. The
adopted engine is TraceMaker phase-2-end (598c4e5), pinned by
commit + provenance sha256 (the version string is still
0.12.1 -- TraceMaker #40). Adoption evidence: the pre-declared
A/B decision rule met on both clauses (13/15 boards tie
exactly, f91w improves 14-15 -> 9 open, aggregate 17 vs ~22.5
open; table on #170) and Nomad acceptance at 0/0/14 through
the fixed pipeline at the recalibrated 40M default. #155,
#170 and #171 are closed with this evidence; #172
(route-batch) stays open with its assessment. The merged
accept key is (fault_count, unconnected, splits,
starved_delta, intrusions, cost_tail), with fault_count =
FAULT_CLASSES + banned_delta (#175) and intrusions priced as
their own term (#158).

### Off-plan -- v1.12.3 release: external audit round 5 fixes (2026-11-26)

Patch release carrying only the external audit round 5 fix
pass (#184-#189, recorded above): #184 (deterministic
tm_relax portfolio leg refused on every Reproducible run --
route_flags now budgets --relax by rounds), #185 (LLM mode
could run with deterministic=True), #186 (pour-skeleton
cache served a stale skeleton on a count-preserving via
move), #187 (fix_violations rollback lost via type/span/
free and rounded geometry to 1 um), #188 (_route_variant
dropped the engine's error message -- the reporting gap
that hid #184), #189 (Pipeline.__init__ mutated the
caller's cfg dict). The shipped v1.12.2 contained all six
bugs; the fixes landed on main after that release and ship
here. VERSION and BACKEND_VERSION to 1.12.3 (code only;
production backends stay on 1.10.2, no redeploy). pcm-repo
regenerated: ai-router-1.12.3.zip (120749 bytes, sha256
46a473dc97326d9dd618f28ddb94f02374dad9af7a4d6cb3641089f71a4f66ff),
the 1.12.2 zip retired; the shipped zip registers exactly
one AIRouterPlugin under KiCad's own pcbnew.LoadPlugins.


### Off-plan -- v1.12.4 release: external audit round 6 fixes + Add server (2026-11-26)

Patch release carrying the external audit round 6 fix pass
(#191-#198, recorded above) plus Add server (#199, merged
from branch add-server-button in 6733516): #191 (CRITICAL
regression from #189 -- Variant B never ran in v1.12.3;
run_auto now builds Variant B on its own Pipeline from an
explicit cfg copy), #192 (pinned engine bootstrap let the
stored config URL beat TRACEMAKER_URL when the pinned
install was missing), #193 (failed engine runs could become
the delivered board), #194 (#185 llm+deterministic coercion
now also in Pipeline.__init__), #195 (fix_violations could
delete free stitching vias), #196 (#180 40M work value never
reached existing installs -- a persisted 20000000 is migrated
on both load paths), #197 (config page rendered engine
provenance unescaped), #198 (sidecar .kicad_dru stem;
skeleton intrusions were layer-blind), #199 (custom backend
servers in the Run on group: Add server modal, persisted
backend_servers list, Remove server with confirmation;
presets unchanged). Scope: the owner first ruled fixes only,
then extended the release to include #199 before the cut;
P2.7a (#190) stays out and rides the next release. The
shipped v1.12.3 contained all eight round-6 bugs, #191
included. VERSION and BACKEND_VERSION to 1.12.4 (code only;
production backends stay on 1.10.2, no redeploy). pcm-repo
regenerated: ai-router-1.12.4.zip (125068 bytes, sha256
9b4b7956ed6da8ea060f78651bc7af28bcb566997fb8caf380c9e6d8679b6c26),
the 1.12.3 zip retired; the shipped zip registers exactly
one AIRouterPlugin under KiCad pcbnew.LoadPlugins.


### Off-plan -- external audit round 7 fix pass (2026-11-26)

Five claims audited against v1.12.4 (d653e6e) and the held
P2.7a branch; all five verified real. Four fixed, one filed
for the owner's ruling:

- #209 (HIGH, code-verified; the wxMSW leg is unverified by
  us -- the bench is wxGTK): picking a custom server left
  its NAME in the Backend URL field on Windows -- the
  native combo overwrites the field with the selected label
  after the handler returns. The pick now defers its field
  writes (wx.CallAfter) and does not Skip for a custom
  entry; validate_new_server also rejects duplicate names.
- #211 (MEDIUM): switching servers leaked the custom token
  to presets (persisted as cfg['backend_token'], sent to
  the preset, 401) and dropped unsaved token edits
  (sync_server_token ran only in collect_cfg);
  _refresh_remove_btn lacked the _running guard. The dialog
  now tracks the represented entry (_sel_entry), folds an
  outgoing custom's token in at pick/add time, and stashes
  and restores the non-custom token (_preset_token), so a
  preset never inherits a custom server's token.
- #207 (HIGH; latent on main, live on combination): the
  P2.7a gate-verdict cache key omitted the .kicad_pro /
  .kicad_dru sidecars the DRC verdict depends on --
  reproduced behaviourally (a sidecar-only clearance edit,
  0.25 -> 3.0, was served the stale 138-violation verdict;
  a fresh DRC read 445). Not reachable in a main-line run
  as shipped -- nothing mutates the sidecar snapshot
  mid-run; it fires when the engineered-nets in-place
  .kicad_pro patch combines with the cache. Fixed on the
  branch before merge: the key now fingerprints the
  sidecars _sidecars() places beside the measured board.
- #208 (LOW): the cache keyed the base board as 'self' but
  byte-identical files under the reference tuple, so a
  finalize-pattern twin was re-measured. Byte-identical
  boards now share the base's entry (their deltas are the
  base's own -- 0 -- under either reference state).
- #212 (LOW, OPEN for the owner's ruling): run_auto orphans
  the caller-constructed Pipeline (workdir + strip + the
  1.1 s sleep) on every Variant B run -- the #191
  construction. The reuse fix is foreclosed by #191's own
  isolation test; the ticket carries a design sketch
  (accept the cost / caller-contract change / lazy
  Pipeline).

#190 (P2.7a) landed with this pass: the held local merge
was dropped, the cache corrected on the branch, and the
merge redone. No version bump; production backends stay
on 1.10.2.


### Off-plan -- external audit round 8 fix pass, main (2026-11-26)

One residual claim against the round 7 #211 fix, verified
real by code trace and a driven handler sequence:

- #213 (MEDIUM): editing the Backend URL after picking a
  custom server detached _sel_entry while the token field
  still held that server's token; the next custom pick's
  stash branch then recorded the custom token as
  _preset_token, and a later preset pick injected it (and
  collect_cfg persisted it). The dialog now tracks whether
  the token field's content is custom-derived
  (_tok_from_custom: set when a custom pick applies,
  cleared when a preset pick applies, on remove, and when
  the user types a token while no custom entry is
  represented) and stashes only genuinely non-custom
  content; the add-server stash carries the same guard.
  Regression tests drive the full pick -> edit -> pick ->
  preset sequence (fail-before / pass-after); the xvfb
  add-server smoke stays green.

The round also filed #214 (the engineered-nets LLM-mode
half-state, record-only -- the remedy is the #60+#141
ruling) and the branch-side fixes #215-#219 on the
engineered-nets-gui branch, and appended a second
discrepancy to #200 (record-only; still parked). No
version bump; production backends stay on 1.10.2.


### Off-plan -- v1.12.5 release: P2.7a gate-verdict cache + Add server picker fixes (2026-11-26)

Patch release carrying P2.7a (#190, landed on main in
352c125) and the external audit round 7 fixes to Add
server (#209, #211, recorded above): #190 (tool_gate
verdict cache keyed on the board bytes plus the config
fingerprint and reference states -- repeated gates on
unchanged boards are served from the cache and recorded
as such in the ledger; merged-tree mapone AUTO: 12 gate
calls, 2 DRC measurements, gate wall 14.8 s of a 98.0 s
run, final 0/0/0), #207 (the cache key now fingerprints
the beside-board .kicad_pro / .kicad_dru sidecars the
DRC verdict depends on), #208 (byte-identical boards
share the base's cache entry), #209 (server pick defers
its field writes via wx.CallAfter and does not Skip for
a custom entry -- on Windows the native combo overwrote
the URL with the server NAME; duplicate server names
also rejected), #211 (switching servers no longer leaks
a custom server's token to presets or drops unsaved
token edits). #212 (run_auto's orphaned caller Pipeline)
stays open for the owner's ruling. VERSION and
BACKEND_VERSION to 1.12.5 (code only; production
backends stay on 1.10.2, no redeploy). pcm-repo
regenerated: ai-router-1.12.5.zip (128005 bytes, sha256
5c638c4292edca14a0115587587923bd161c8f086ae80a6b92e46f2d58b4b759),
the 1.12.4 zip retired; the shipped zip registers
exactly one AIRouterPlugin under KiCad
pcbnew.LoadPlugins.

### Off-plan -- external audit round 10 fix pass, main (2026-11-26)
The auditor attested rounds 5-8 and the P2.7a cache clean
and found five defects in the just-landed #62 bench
harness and one #186 residual; all verified real against
bdfbfa1 and fixed in their own chains. #223 [HIGH]: the
nothing-worse gate passed crashed candidate boards --
run_board recorded status=done with no caused/gate when
the pipeline produced no final board, and nothing_worse
read a missing caused as {} and skipped None gate values;
a fully crashed candidate passed compare --gate (exit 0)
and ramp advanced past crashed tiers, while aggregates
summed only over gated records so crashes lowered the
totals. Now: no final board = error record; status !=
done, missing caused, or any None gate value is an
immediate regression on either side; aggregates count
missing/error records explicitly and the markdown shows
them (CLI proof: synthetic crashed candidate -> gate
FAIL, exit 3). #224: the resume guard matched prepared
input + cfg fingerprint only -- the fingerprint hashes
the tracemaker_path STRING, so an in-place engine rebuild
or a plugin update mixed stale records under a new
manifest identity; records now persist engine_sha256 +
git_sha and the guard checks both. #225 (bundle): the
README/test cfg key tm_work was not a real key ('work'
is) and silently changed only the fingerprint -- docs
and test fixed, effective_cfg warns loudly on unknown
override keys; effective_cfg takes machine tool paths
(tracemaker_path, kicad_cli) from config.load() instead
of the stale DEFAULTS path; kicad_drc uses the configured
kicad_cli; worker_op unlinks a stale .result.json before
invoking the worker (return code deliberately not gated:
the worker writes its result before exit and pcbnew can
segfault at exit after successful work). #226:
inventory._siblings delegated to naming.sidecar_paths
(#182/#198) -- renamed boards no longer lose their
project .kicad_pro/.kicad_dru in prep. #227: worker
_SKEL_CACHE via_sig now carries (TopLayer(), BottomLayer())
-- the skeleton consumes vias via IsOnLayer, so a
span-only via rework (through -> blind) changed the tree
while the #186 signature stood still; the #186 test
gains a span-only leg. The two branch-side round 10
items (#228, #229) are recorded on the engineered-nets-gui
branch's plan.md. Suites: pytest 158 + new bench tests,
standalone per the fix pass report. No version bump
(harness/tooling + one worker cache-key fix; rides the
next release).

### Off-plan -- backend web UI & accounts (branch `backend-ui`, 2026-11-29)

Owner-adopted plan executed in four phases on one branch; not
part of the numbered roadmap. The Docker backend's operator page
became a real web UI with user accounts, under a byte-compatible
API guarantee for the plugin (Phase 0 froze the HTTP contract as
tests; backend_client.py untouched). P0: contract freeze + six
server fixes S1-S6 (cancel-on-finished 409, log-tail seek, config
validation 400 {error, field}, bytes token compare, config mtime
cache, compose tag pin). P1: docker/auth.py -- scrypt users,
server-side sessions, CSRF, server-side role matrix
(admin/operator/viewer), login lockout, env-secret bootstrap,
token-gated first-run setup, recovery CLI, audit log; legacy
token sign-in defaults off once a user exists. P2: vendored
Bootstrap/Alpine/Chart.js UI at /, old page at /legacy, strict
CSP, the three config-page tests migrated to intent-level
assertions. P3: job detail + log streaming + SVG preview,
new-job, Security/Account/About views. P4: Playwright e2e
(tests/e2e/, 13/13 scenarios, docs/ui-screenshots/ in light +
dark), which caught two real bugs the API suites could not: the
standard Alpine.js build needs eval and was dead under the UI's
own CSP (switched to Alpine's CSP build + parser-safe
templates), and unread request bodies poisoned pooled keep-alive
connections (server now closes those connections;
tests/test_backend_keepalive.py). Optional Caddy HTTPS profile
(docker/docker-compose.https.yaml) verified live with Caddy's
internal CA. Suites: pytest 287 -> 367, standalone files 73 ->
82 (base 3b3823f). No version bump; PR opened for owner review,
not merged.

## In progress

- Phase 2E is under way. **#62 (bench harness) and #66
  (portfolio racing) have landed** on `main` (see the Phase 2E
  section); next in the block is item 3, the fair engine A/B
  (#45/#46/#52).
  v1.12.5 (P2.7a #190 + round 7 fixes #207-#211) is
  released and recorded in Done above; production
  backends stay on 1.10.2 until the owner calls a
  deploy. Open owner
  items: the #164/#165/#166 design rulings; #212
  (run_auto's orphaned Pipeline) with its design
  sketch; #172 (route-batch) stays open with its
  assessment.

## Remaining (in sequence)

### P2.7a — Performance quick wins (4–8 h)
**Landed on main (#190).** The
profile was worse than the estimate: a mapone AUTO run made 12 gate
calls for 2 distinct board states — 85.1 s of gate wall in a 174.6 s
run (base twice, portfolio winner 8x on identical bytes, final
twice). `tool_gate` now caches verdicts keyed on the board's exact
sha256 + a config fingerprint + the base-reference and lock-census
state a verdict depends on; identical bytes under identical state
are served (ledger records carry `cached: true`), any mutation
misses. Same mapone run after: 2 DRC measurements, gate wall
14.7 s, total 91.6 s (-47%), every verdict identical and the
delivered board byte-identical. Nomad (both escalation variants):
38 gate calls, 8 measurements, 30 served. Per-gate cost is ~90%
kicad-cli DRC against ~0.7 s of worker startup, so the
persistent-worker arm was measured and declined — the cache
removes the redundant measurements outright. Self-test boards
after: hbridge 0/0/0, mapone 0/0/0; Nomad 1/1/13 locally (older
pinned engine; the one miss is a 3V3 pour connection — the
fixture's documented AUTO wander class, cf. the v1.12.3
acceptance run's 3/1/13 on the phase-2-end backend). Suites:
pytest 107, standalone 47/47.

Landed via the round 7 pass (below): the cache was corrected
on the branch first (#207 sidecar fingerprint, #208
byte-identical keying), then merged. Merged tree: pytest
150, standalone 57/57. Merged-tree mapone AUTO profile:
12 gate calls, 2 DRC measurements, gate wall 14.8 s of a
98.0 s run, final envelope 0/0/0.

### Phase 2E — engine & measurement block
Six features adapted from the WeaveEngine review (2026-11-24; ideas
reimplemented, no code taken). The block sits here — after P2.7a,
before P2.7b — because its verdicts multiply: the harness and the
deterministic portfolio are preconditions for a fair engine A/B, and
that A/B's battery is where #64/#65 are judged. #63 is not here; it
rides as P2.1b's step 0 (above), because P2.1b's pour-side fault
definition comes from it.

1. **#62 — bench harness: prepared-input caching + nothing-worse
   gate.** Cache prepared inputs keyed by a hash of the
   source board files (re-prep on unchanged sources is byte-stable);
   score "worse" on routing-caused DRC — per board, per violation
   kind, DRC after routing minus DRC of the stripped input — never
   on raw counts. Committing the harness this way also discharges
   #54's remainder. First because every later verdict in this block,
   and the final exam, rides on it.
   **LANDED 2026-11-26** on `main` (merged from branch `phase2e-bench-harness`, merge 29ebf85):
   `bench_harness/` in the repo -- inventory with the
   train/held-out split and a hard exam guard (held-out boards
   refused outside `--exam`), prepared-input cache keyed by
   source-file hash with byte-stability verified on every hit
   (strip via the pipeline's own worker), single-stack runs
   recording the gate triple + wall + ledger + a manifest
   (git SHA, version, engine sha256, config fingerprint),
   KiCad-DRC caused deltas per board per kind, A/B compare
   tables, the nothing-worse gate, and a tiered ramp that
   stops at the first regressing tier. Proof (train + fixture
   boards only): selftest fixtures reproduced (hbridge 0/0/0,
   mapone 0/0/0, Nomad 0/0/13), three dataset-v3 train boards
   (one per stratum) ran end-to-end, a stack-vs-itself A/B
   returned identical triples with the gate passing, and a
   held-out selection was refused. This discharges #54's
   remainder (comment posted there; #54 itself stays open
   for the owner's closure call).
2. **#66 — portfolio racing, fixed-order selection.** Race
   whole engine passes at varied parameter sets, in heats; selection
   keeps the first COMPLETE variant in a fixed priority order, never
   the first to finish — the chosen result is independent of worker
   count and finish order, preserving the no-deadline determinism
   contract. Discharges #52's reproducibility defect in the portfolio
   stage. Before the A/B, so the A/B measures engines rather than a
   timing race.
   **LANDED 2026-11-27** on `main` (merged from branch
   `phase2e-portfolio-racing`, off bdfbfa1; merge cbfbe24):
   `Pipeline.tool_portfolio` now races the
   configured candidate list in heats of `portfolio_workers`
   (new config key, default 4). Selection is a pure function of
   the finished leg outcomes: the first COMPLETE candidate
   (gate unconnected 0 and fault count 0) in the configured
   order wins; if none completes, the pre-#66 best-`_accept_key`
   fallback decides, ties to the earlier candidate -- a
   deliberate semantics change per this item's text (previously
   the best key always won). Parallel legs run as child
   processes (`ai_router/race_leg.py`) on the shared stripped
   base, each in its own workdir; a decided heat
   group-terminates still-running legs (recorded `out-raced`),
   later heats never start (`not-run`); workers=1 runs the same
   scheduler in-process with early stop. No wall-clock input
   to selection -- the only timer is a per-leg watchdog
   backstop -- so deterministic mode stays deterministic. The
   ledger's portfolio record gains a per-leg `termination`
   (finished/failed/no_board/out-raced/not-run) and a `racing`
   block. Suites: pytest 170 (158 + 12 new), standalone 59/59.
   Proof on the #62 harness (train + fixtures; every per-board
   record verified status=done with a real gate triple -- the
   pre-#223 compare in this branch treated as advisory only):
   single-set baseline vs raced trio vs sequential trio. The
   stage winner key was never worse than the baseline's only
   leg on any board; STM32-RF's winner improved (tm_global
   (40,4) over tm_relax (42,6); delivered 0/0/37 vs 0/0/38, at
   the cost of +1 caused starved_thermal, identical in the
   sequential trio -- a property of the candidate set, not of
   racing); fixtures reproduced (hbridge/mapone/blind-vias
   0/0/0, juniper 1/0/33, Nomad 0/0/13 in two of three runs).
   Leg keys reproduced component-for-component across
   sequential and raced runs on STM32-RF and juniper, and
   Nomad's raced winner board was byte-identical (sha256) to
   the sequential run's; Nomad's legs and post-portfolio passes
   vary run-to-run in default mode (the #52 property -- one
   raced run delivered 1/0/13 from a byte-identical seed),
   which is item 3's A/B to measure, not racing's to fix.
   Delivered walls showed no racing win: the raced stack ran
   under load 10-25 from parallel work on the box while the
   baseline ran near-idle; the leg-second arithmetic (stage
   wall = slowest leg, not the sum of legs) is the mechanism
   evidence, and the fair wall verdict belongs to item 3.
   The default `engine_portfolio` is unchanged ('tm_relax');
   the owner ruled 2026-11-27 that it stays 'tm_relax' only
   (the trio remains opt-in via config).
3. **Fair engine A/B — #45, #46, #52. DONE (2026-11-27;
   #45/#46/#52 closed with evidence).** Landed: KRT
   `--keep-placement --board-rules` + banned-layer keepouts and
   a design-invariance gate on every portfolio candidate
   (footprints/pads/zones/outline; 1 um position tolerance for
   Specctra round-trip noise, zones exact); Freerouting `-mt 1`
   with banned layers exported as DSN power type and verified
   per leg; tm_relax bounded by rounds (50 x 20M floor, `--time`
   kept as backstop -- probes showed `--work` never bounded
   relax and a hidden ~120 s engine cap binds without `--time`),
   rounds/seconds/time_limited recorded per leg. Bench (harness
   runs ab4/ab5 + ab5-nomad-fr-ml350; tables in
   agent-runs/phase2e-ab/RESULTS-AB4.md): the trio's winner key
   was never worse than relax-only (juniper strictly better;
   Nomad's escape win did not survive the playbook -- every
   Nomad arm delivered (0,0,13)); racing changed no outcome on
   any board and bought ~0-9% wall only where no leg completes,
   losing where one completes fast, so the shipped default
   stays 'tm_relax' (the #66 owner ruling stands). KRT was
   rejected by the invariance gate on 5/5 boards (pours added
   or rewritten); Freerouting, fairly gated, completes small
   boards at 4-40x the TM legs' copper faults and was never
   selected. #52 repeats: candidate byte-identical 5/5 on one
   machine, deliveries (0,0,13) x3; cross-machine (ML350) the
   engine tournament picked a different winner
   (time_limited=False throughout) and Nomad delivered
   (2,1,13) -- the residual variance is engine scheduling
   sensitivity (TraceMaker #16/#17), not the plugin bound.
   Flagged for the owner on #52: deterministic mode's
   engine-internal ~120 s tournament cap on Nomad-class boards
   (changing it trades against #184).
4. **#64 — severance penalty in finisher candidate scoring**
   and **#65 — regret-order sequencing for multi-net repair.** Implemented against the finisher and judged
   on this block's A/B battery, per their acceptance criteria: keep
   each only if the A/B says it earns its cost.
   **DONE 2026-11-29 -- both KILL, unmerged.** The A/B ran
   on the #62 harness (ML350; 33 verdict runs across
   bitaxe, Nomad, SPIN and pocket-reform, plus 17
   controls; full record in
   agent-runs/phase2e-item4/RESULTS-AB6.md). #64
   severance: ilp 'failed' totals identical to control
   (9 = 9), repair activity not fewer (42 vs 41),
   delivered outcomes identical on all four boards at
   +6-28% wall -- the keep condition fails on its
   primary metric. #65 regret-order: no board improved
   completion, rounds-to-clean was already 1 in every
   run, ilp 'failed' totals moved the wrong way (11 vs
   9), and the both-mechanisms arm matched regret alone.
   Both issues CLOSED as KILL; branch `phase2e-item4`
   stays unmerged at ec8a75b as the record, the
   mechanisms behind their default-off flags.
   Takeaway: ilp_repair landed 0 routes across all 33
   runs -- any future revisit starts by diagnosing why
   ilp_repair itself doesn't land routes on these
   boards, not by adding scoring or ordering heuristics
   around it.
   **MERGED 2026-11-29** to main (merge 8bbc7a1);
   #262/#263 closed at merge: the diagnosis the
   takeaway above asked for. `cmd_ilp_repair` now
   records a per-attempt failure taxonomy in its diag
   record (generation / pricing / selection / leg
   outcome, per net per round), proven outcome-neutral
   by a control pair (identical results modulo the new
   `diag` key; geometrically identical delivered
   boards). Census (12 instrumented calls replaying
   ab6 gate states; fresh AUTO barely engages the
   stage): generation plans never fail (70/70); of 28
   executed legs, 3 routed, 12 failed and 13 died
   in-process -- leg execution is the biggest sink
   (46% inside the clearance-bump ladder), from the
   in-process LoadBoard+refill degradation that
   `finish_leg` already isolates into child processes;
   the cutset pricing leak is second (16 of 61
   net-instances: the cutset's only candidate dies
   when pricing re-plans hard against exactly its
   victim set); selection is exonerated (9/9
   not-selected were all-conflicted). #263: the
   `_plan_attempts` / `_plan_path` unpack-None crash
   on duplicate pad names is guard-fixed; the
   identity-keying root repair stays proposal P-E on
   #262, alongside P-C (self-verifying cutset) and
   P-D (leg hardening). Suites on the branch: pytest
   287 / standalone 73; re-verified on the merged
   main: pytest 287 / standalone 73.
5. **#61 — best-so-far output + shared time-limit semantics.** Atomic artifact writes; a checkpoint hook rewrites
   the output whenever a pass beats the best-so-far acceptance key;
   one wall-clock deadline shared by every worker in a backend run,
   after which the run finishes with the best so far. Results
   produced under a deadline are labelled non-deterministic.
   Independent of the A/B; placed last in the block, and
   pull-forwardable if a lost long run hurts first.
   **IMPLEMENTED 2026-11-27** on branch `phase2e-item5` (off
   main 7326fcc; NOT yet merged -- lane sequencing lands item
   4 first, and #61 closes at merge time): the checkpoint hook
   (tool_gate of the current board + portfolio adoption)
   prices candidates with the run key -- `_final_key` /
   `_unc_key` now defined in pipeline.py, imported by the
   orchestrator -- and rewrites the job's `result.kicad_pcb`
   on every strict improvement, atomically (write beside +
   rename; the result sidecars, the ledger copy and the
   pipeline's own ledger writes are atomic the same way). One
   absolute deadline: routing `time_limit_s` becomes
   `deadline_epoch` once at job start (`AIR_DEADLINE_EPOCH`
   for subprocess workers and race legs); tools refuse to
   START new work after it (portfolio legs resolve
   not-run/deadline, race heats stop starting), in-flight
   engine passes are capped through their own `--time`, and
   a result the deadline truncated is labelled
   (`deadline_hit` / `nondeterministic` in the job status +
   a ledger `deadline` record). Deadline-free runs are the
   old behaviour exactly. Proof: tests/test_best_so_far.py
   (10 tests, fail-before on 7326fcc); suites pytest 205 /
   standalone 63 (baselines 195 / 62); live fixture proofs --
   hbridge checkpoint run (artifact gate == delivered gate),
   mapone under a 20 s deadline (finished in 29.6 s,
   deadline_hit set, valid unc-5 artifact), a real run_job
   mapone job SIGTERMed at 74 s (the portfolio winner, unc 0,
   survived as result.kicad_pcb, byte-identical to its
   checkpoint sha; the stripped base measures 89
   unconnected), and a scratch-backend self-test cycle (both
   fixture jobs done at 0 unconnected, baselines recorded,
   verdicts PASS). Deadline semantics documented in the
   README's backend section. Production backends untouched
   (deployment is the owner's separate decision).
   **MERGED 2026-11-29** to main (merge 8a045b3); #61
   CLOSED at merge, with the acceptance evidence on the
   issue (the SIGTERM-surviving checkpoint artifact,
   sha256 5fbf862a71ee..., independent DRC 0 unconnected
   vs a stripped base of 89). The audit round 11
   follow-ups on the branch (#241 post-deadline Variant
   A escalation, #242 deadline reporting) were fixed
   and closed before the merge. Suites on the merged
   tree: pytest 212 / standalone 63.

**Diagnostic hardening (read-only; zero effect on routing
decisions — protects benchmark integrity on #62 / #45 / #46 /
#52):**

- **`.kicad_dru` preflight integrity check.** Before copying
  `.kicad_dru` into the workdir, scan for unbalanced
  S-expressions, stray top-level tokens, or `;` comments
  (KiCad's `.kicad_dru` parser only accepts `#` comments and
  silently drops rules on `;`), logging a warning and a
  ledger entry.
- **Pour-reachability / thermal-gap starvation
  diagnostics.** Extend #116 (`starved_thermal`) to verify
  every pad inside a zone outline connects to an island
  containing >= 2 pads of that net, reporting exact REF.PAD,
  effective `thermal_gap_mm` and `zone_clearance_mm` when a
  wide clearance (e.g. `AI-HV-*`) pinches off a pad.
- **Pin-named & copper-anchored split reports.** Resolve
  open ratsnest endpoints in `cmd_gate` (capped list) to
  `REF.PAD (PIN_NAME)` or "copper of REF.PAD at (x, y)",
  flagging same-XY cross-layer overlaps without a via;
  surface in LLM tool payloads and ReportDialog.

   **MERGED 2026-11-29** to main (merge 73df13e);
   #245/#246/#247 closed at merge: the `.kicad_dru`
   preflight scanner runs in
   `Pipeline.__init__` at the workdir copy (warn +
   ledger only; the copy always proceeds);
   `cmd_summary` gains the `_pour_stranded` census
   (gate record keys `pour_stranded` /
   `pour_stranded_total` -- #116's count extended with
   REF.PAD, `thermal_gap_mm` and `zone_clearance_mm`
   per stranded pad) and resolved split endpoints
   (`split_endpoints` / `split_overlaps` per split
   net; the gate record's `split_reports` rides the
   LLM gate payload verbatim and prints on the
   dialog's final-gate log -- the modeless ReportDialog
   does not exist on main; it is Section C work).
   Zero-effect proof: full AUTO runs of the hbridge and
   mapone fixtures (ML350, ai-router-backend:1.12.5
   image, plugin tree swapped via AIR_PLUGIN_PATH)
   delivered byte-identical boards and identical gate
   records vs main 35fb3a4, and gate output on a routed
   Nomad board is identical apart from the new keys.
   The optional full Nomad AUTO pair also finished:
   both trees delivered the identical gate record
   (0 unconnected, 60 violations, 13 copper, 169 vias,
   1627.9 mm wirelength); board bytes differ only in
   stitch-via placement/ordering (the known playbook
   byte variance, #52 residual (i)). Suites on the
   branch: pytest 249 / standalone 68; re-verified on
   the merged main: pytest 249 / standalone 68.

### P2.7b — C/C++ A* kernel (6–10 h)
A small ctypes 3D grid A* so the P2.2 / P2.3 searches are not
interpreter-capped (expected 50–100× on the inner loop). Identical
paths out for identical grids in, proven against the Python
implementation on the fixture battery before use.

**Status: MERGED 2026-11-29** to main (merge 0c3a982); #248
closed at merge. `native/astar_kernel.cpp` (one search routine,
C++17, built -ffp-contract=off / no fast-math so costs stay
bit-identical to CPython doubles) + ctypes binding
`ai_router/astar_kernel.py`; `Grid.astar` tries the kernel first
and falls back to the Python search unchanged on any problem
(kill switch `AIR_ASTAR_KERNEL=0`; `AIR_ASTAR_KERNEL_SO` pins a
specific .so). The backend image builds the .so into the package
(Dockerfile); the PCM zip ships only the pure-Python binding, so
plugin-side runs use the Python search until a native-distribution
decision is made. Identity proof: 89/89 harvested real finisher
grids (hbridge / mapone / Nomad heal attempts, incl. no-path and
max_pops cases) + the synthetic battery in
`tests/test_astar_kernel.py` — exact (path, cost) equality
everywhere; hbridge + mapone AUTO runs on the ML350 byte-identical
kernel-on vs kernel-off. Measured speedup (zorinbox, shared box):
20–31× on substantial real searches, ~22× aggregate — below the
50–100× estimate above; the residual kernel cost is per-call
full-grid state (dist/prev arrays), not the inner loop itself.
Scope note: `cutset_astar` (the Pareto-label MCR search) is NOT
kernelled here — it is the P2.2 substrate and a separate, larger
kernel job if P2.2 wants one.
Suites on the branch: pytest 251 / standalone 69;
re-verified on the merged main: pytest 251 /
standalone 69.

Follow-on (#259): generation-stamped kernel workspace +
goal layer mask -- **MERGED 2026-11-29** to main (merge
1b2dad2); #259 closed at merge. The per-call full-grid
state named above is gone: a thread_local grow-only
workspace with generation-stamped dist/prev
(block-granularity stamps -- the per-cell form measured
11-21% slower on real searches) and a uint64 goal layer
mask for single-XY goal sets (stamped-array fallback
otherwise); ABI, kill switch and the fail-soft contract
unchanged. Identity re-proven exact: 89/89 harvested
grids + 34/34 synthetic cases + hbridge/mapone AUTO
byte-identical. Measured honestly (zorinbox A/B, old vs
new kernel): full searches at parity (0.88-1.07x) -- the
80-150x expectation for this step did not materialise;
the win is in capped searches (max_pops=200: 0.21x,
about 4.7x faster; max_pops=2000: 0.69x), the via-hunt
shape that runs thousands of times per finish. Phase 2
of the same lane: Grid.build measured at 26.4% of
finish/heal wall, so the rasteriser was kernelled too
(`air_stamp_grid`, Grid.build only -- build_owners had
no calls in the measured workloads); 99/99 harvested
builds byte-identical, Nomad heal wall 124.2 s to
94.0 s (-24%). Suites on the branch: pytest 271 /
standalone 71; re-verified on the merged main:
pytest 279 / standalone 71.

### P2.2 — MCR victim selection, top-K (15–25 h)
`_plan_attempts` emits a single cut-set when singles are empty (attempt
selection engaged on only 2 of 10 battery nets in v1.7.0 for this
reason). Generate top-K (K=3..5) distinct cut-sets, price victims by
probed re-bridge cost, and add the free-space impossibility pre-check
so impossible attempts are rejected in seconds. Exit: re-bridge success
measurably above the v1.6.0 zero-closure baseline. Kill: probed costs
do not predict re-bridge success on the battery.

### P2.3 — Windowed PathFinder, half-halo edition (35–55 h)
Rip up all nets in a window, negotiated congestion with history,
exterior copper locked — with usage and history accumulated on the
Minkowski half-halo around each trace and via (two legal traces share
zero centreline cells while violating clearance; cell overlap is not
the conflict relation), bystander traces clipped at the window boundary
into fixed boundary pins, and iteration on the P2.7b kernel.
**Re-scope checkpoint before starting:** re-read this plan against
whatever the TraceMaker improvement programme has shipped by then.
Exit: closes ≥2 named residuals the current finisher cannot, at copper
≤ best-known, no regression on the 7-board set. Kill: two tuning
iterations with no closure the finisher + P2.2 cannot match → park it
with the measurements kept.

### P2.4 — 45° staircase collapse (4–8 h)
Collapse multi-step A* staircases into 2-segment 0°/45°/90° doglegs
under the P2.1 exact checker. Exit: equal closures, lower copper and
wirelength on the finish battery.

### P2.8 — Impedance-controlled nets (issue #67)
A feature axis, not finisher repair: user-marked nets get
stackup-computed widths, priority routing, EMC treatment, and
gate-verified arc smoothing. It sits here — after P2.4, whose
exact-check discipline its smoothing post-pass reuses, and after the
Phase 2E harness (#62) that its nothing-worse verification runs on.
It displaces nothing in the sequence above; it pulls forward only if
a funded work package takes it (the NLnet application names it),
decided at a re-scope checkpoint. Three steps, in the issue's own
staging:

**Paired with P2.9.** P2.8 and P2.9 are one framework — engineered
nets: shared marking, permanent first_nets, locking, and the per-net
verification report. P2.8 is the impedance sizing model; P2.9
(next) is the power sizing model. One framework decision precedes
both: where marks live (sidecar vs project file) — #68 names it an
open item, and it supersedes the "plugin config" wording in Step 1
below, which stands until the decision is taken.

- **Step 1 — marking, width, priority, report.** Marked nets and
  their target impedance live in the plugin config; an RF marking
  also carries the net's operating frequency. Marking a net RF
  switches transmission-line treatment always ON — there is no
  short-feed exemption (lambda/20 is 3.4 mm at 2.4 GHz; every real
  feed is electrically long). Frequency scales severity only:
  pitches, stub limits, the warning set. Width per layer
  from the board stackup via the IPC-2141 / Wadell closed forms (the
  equations KiCad's PCB Calculator uses), every assumption printed,
  placeholder stackups warned on, the computed width written into
  the net's class before routing. Marked nets route first — a
  permanent user-declared first_nets set — and are protected from
  later re-route windows. The run report states, per marked net:
  target vs calculated width, layer(s) used, via count,
  reference-plane check, and
  for RF nets the three scaling quantities: lambda_g at f,
  W/lambda_g, and estimated loss per unit length at f. The report
  states plainly that the tool verifies geometry and stackup math;
  it does not predict S11.
  Verification follows the annex's VER-1..5: the run generates fab
  notes (coupon request, Dk basis, finish/mask assumptions) with
  the coupon-is-not-the-feed disclaimer, and a pre-fab checklist
  gate mirroring vendor layout reviews; kicad-rfsim is a future EM
  bridge, explicitly not P2.8 scope. Exit: computed widths match KiCad PCB
  Calculator within rounding on a defined-stackup fixture; a marked
  net routes first at the computed width; unmarked nets do not
  regress on the standing A/B set.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented.** Markings live in a sidecar JSON beside the board
  (the Step 0 persistence ruling is still formally open; the store
  is isolated in ai_router/markings.py behind a narrow interface).
  ai_router/tlcalc.py ports KiCad 10's own calculator formulations
  (Hammerstad-Jensen/Kirschning-Jansen microstrip, KiCad stripline,
  Ghione-Naldi coplanar) plus Wadell embedded/coated, IPC-2141A/
  AN-905 differential microstrip and Cohn differential stripline --
  the sketch's "IPC-2141 closed forms" and the exit's "match KiCad"
  conflict (the IPC log form sits ~10% from KiCad's on a reference
  geometry), and KiCad's formulation won because the exit names it.
  Widths are computed per layer and reported per layer, but ONE
  width is applied per net: KiCad netclasses are per-net, so the
  primary layer's width is written (a per-layer width needs engine
  support -- open). The width lands as an AI-IMP-* netclass in the
  working copy's project file, replacing the net's pattern
  assignment (a second matching pattern makes KiCad build a
  composite class that kept the old width in testing), and is
  verified by readback before routing. Boards without a markings
  sidecar are untouched; a sidecar on a board with no stackup in
  the file still prioritises the nets but cannot size them.
- **Step 2 — EMC treatment + arc smoothing.** Keep marked nets on
  a layer with a solid reference; a gate check that the routed path
  crosses no split or gap in its reference pour — in the annex's
  form, reference-corridor severance within ±3h of the path is
  the strongest gate in the set (GATE-1..12); a GND return via
  beside every layer-change via on a marked net, within 2.54 mm,
  tightening to 1.5 mm in the 3–6 GHz band (all pitches in
  in-dielectric wavelength). Via fencing's job is GCPW ground
  tying only, at banded pitch (lambda_d/20 sub-GHz and 1–3 GHz,
  lambda_d/10 default at 3–6 GHz) — there
  is no measured evidence it improves an open microstrip feed's
  S11, and the tool does not claim it does; no guard traces are
  auto-inserted, and floating copper alongside marked RF nets is
  gated instead (a guard counts only if stitched at both ends). Vendor-derived feed-structure gates apply at all
  bands: vias in the feed gated where avoidable; branches and
  stubs gated at lambda_g/20; pi-match presence and the 50-ohm
  segment between the radio and antenna matches gated (GATE-7;
  displacement from the correct end is WARN-6) — superseding the
  refinements comment's presence-only wording; antenna keep-out
  intrusion checked;
  no thermal-relief spokes on RF-adjacent ground pads.
  Frequency-scaled warnings: feed loss computed and warned
  against budget (WARN-1..8: warn at 0.3 dB, GNSS/LNA at 0.2 dB,
  0.5 dB default budget; FR-4 ~0.1 dB/cm at 2.4 GHz rising to
  ~0.2 dB/cm at 5–6 GHz); ENIG on the RF path flagged above
  1 GHz, gate-visible at 3–6 GHz or on feeds over 20 mm (never
  a fail, never a precise number); copper roughness warn-only. Arc smoothing is a post-pass on marked
  nets only (fitted arcs, radius ≥ 3× trace width), accepted
  per net only if the exact gate proves zero clearance
  regression, rolled back otherwise — the engine stays
  straight-segment. Generation follows the annex's GEN-1..8
  (arcs R ≥ 3W or double-45, constant finished width, no feed vias
  by default, manufacturer land patterns treated as RF geometry).
  Bends are generation, not gate theatre: the gate checks only
  acute angles and width variation along the net (square corners
  are not a gate failure), and the tool never prints bend
  return-loss numbers (no
  calibrating measurement exists). Where a mitre is generated
  instead of an arc, it uses the Douville & James optimum,
  M = 52 + 65 · e^(−1.35 · W/h) percent. Explicitly NOT encoded
  (the research rules them out as over-treatment; annex
  NO-1..12): back-drilling
  at <= 6 GHz, bend return-loss quantification,
  roughness-corrected impedance (Huray needs fab foil parameters
  we will not have). Severity follows the comment's banded table
  (sub-GHz / 1–3 GHz / 3–6 GHz); at mmWave the tool refuses to
  present its checks as validation. Exit: each treatment gate-verified clean on the
  battery (zero added faults). Kill: a treatment that cannot place
  without gate regressions ships as a report-only warning instead —
  the gap-crossing check already is one.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented.** The checker is split in two: ai_router/rfcheck.py
  is a pure-Python rule module (path graph + GATE-1..12 / WARN-1..8
  evaluation over measured facts), and the worker's rfgeom command
  measures the facts with pcbnew (segments planarised at
  T-junctions; the GATE-1 corridor sampled at +/-3h against zone
  fills, pads and tracks of the reference net, the feed's own via
  antipads excluded by design). Treatments are worker commands
  sharing one legality core modelled on stitch (clearance to foreign
  copper, no-via rule areas, containment in the ground pour on every
  layer that carries one): rf_vias places a symmetric return pair
  per unserved feed via (single via as fallback, unplaceable vias
  reported), rf_fence does GCPW ground tying at the band pitch for
  coplanar nets that ask for it, and smooth replaces qualifying
  track-track joints with tangent arcs (R = min(3W, fit)). The
  pipeline admits each treatment as a unit through the acceptance
  gate (smoothing additionally requires the clearance class to
  hold), after the reroute window and before finalize; the report
  embeds the per-net checks, a VER-4 pre-fab checklist and the
  treatment record. Known draft limits: GATE-7 pi position is
  checked against the marking's declared ends (the pi blocks are
  user-declared footprints); GATE-9 pad-entry geometry and WARN-5
  width variation use endpoint/width facts only; the corridor
  oracle treats tracks of the reference net as coverage, which is
  generous where a wide pour exists. Verified on a synthetic
  4-layer fixture with planted defects (split reference, unserved
  vias, stub, thermal pad): checks report exactly the planted set,
  treatments repair the vias, and GATE-1 still fails afterwards --
  the plane gap is a layout defect, not hidden by the pass.
- **Step 3 — fast follow: differential pairs.** Width + gap for
  edge-coupled microstrip / stripline (e.g. 90 Ω USB). Length
  matching is explicitly out: a separate later item — length does
  not set impedance.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented.** A `differential` markings section (name, two nets,
  zdiff target, optional designer-pinned gap or width) is sized per
  layer by tlcalc.solve_diff_geometry (width at a declared gap, gap
  at a declared width, as-declared evaluation, and a default solve
  along gap == width — zdiff along that line is non-monotonic for
  stripline, so the default scans for its bracket). The primary
  layer's geometry lands as an AI-DIFF-* netclass (track width +
  diff-pair width/gap) on both legs, verified by effective-netclass
  readback; legs join first_nets. The report carries per-layer
  solutions, applied values, leg lengths and measured skew — skew
  as a fact only; length matching remains the separate item, and
  KiCad DRC's diff-pair checks remain the authority. Draft limits:
  solder mask is not modelled for pairs (flagged per layer), and
  pair generation is the engine's --diff-pairs mode — the plugin
  contributes marking, sizing, priority and verification, and does
  not itself couple the legs' geometry.

**Implementation sketch** (design discussion, 2026-11-24). Design
reference: issue #67 itself, its "Research refinements
(2026-11-24)" comment, and above all the ticket's design-rules
annex (two comments on #67, 2026-11-24) — the normative rule
set for this item, cited below by rule family: CALC-1..6,
GEN-1..8, GATE-1..12, WARN-1..8, NO-1..12, VER-1..5. Where the
annex differs in detail from the refinements comment, the annex
wins. Annex part 1 (CALC / GEN / GATE):
https://github.com/kaushikray2/kicad-ai-router/issues/67#issuecomment-7144947253
— part 2 (WARN / NO / VER, vendor quantified values, the banded
table, sources, open questions):
https://github.com/kaushikray2/kicad-ai-router/issues/67#issuecomment-7144971963
The plugin
encodes the math and the design rules as code; it never embeds the
standard's text.

- **Calculator module** (new, pure Python, unit-tested): the
  IPC-2141A closed-form family — surface and embedded microstrip,
  symmetric and asymmetric stripline, coplanar waveguide,
  edge-coupled differential — each giving Z0 from width, inverted
  by bisection on width. Every model carries its published validity
  range (e.g. microstrip ±5% only for 0.1 < W/H < 2.0, 1 < er < 15);
  outside range the tool reports it and falls back rather than
  extrapolating silently. Two corrections are modelled (the annex's CALC-1..6 also fix
  band evaluation — thresholds at band top, loss at band centre
  — and keep any roughness term out of the calculator): Dk at the
  operating frequency, using the fab's design Dk where published
  (the wrong Dk choice alone is a ~2.5% systematic Z0 error); and
  a solder-mask correction that switches on when dielectric height
  h <= ~0.25 mm (modelled 50 -> 48.7 ohm at h = 0.21 mm) and off at
  thick dielectrics. Fixtures: Saturn PCB Toolkit worked
  examples and KiCad PCB Calculator outputs (Step 1's exit).
- **Stackup reader:** BOARD_STACKUP via pcbnew (dielectric
  thickness and er per layer pair, copper thickness). Each copper
  layer is classified — surface microstrip, stripline between two
  planes, coplanar when a GND pour shares the layer — and the
  classification selects the formula. Placeholder stackups (default
  er everywhere, missing thicknesses) are flagged in the run report;
  the calculation is only as good as that data.
- **Run integration:** the computed width (and gap for pairs) is
  written into the working copy's netclass before routing; marked
  nets join the permanent first_nets advice set (the advice channel
  caps at 64 first nets, TraceMaker's limit); marked-net copper is
  locked against re-route windows via a net-scoped lock pass on the
  v1.10.1 lock machinery — today that machinery is corridor-scoped
  (it locks by geometry around a target net), so the net-scoped
  variant is an extension of the hook, not an existing switch.
- **Gate checks are the report:** post-route, per marked net —
  actual routed width measured, achieved Z0 recomputed from the
  actual width and stackup against target ± tolerance, the
  reference-pour gap-crossing check, via count. Return vias and via
  fencing are placed by the finisher through the existing stitch
  via-placement machinery; arc smoothing runs last, per net, under
  the exact checker.
- **Sources and licensing (hard rule):** implement the republished
  equations and cite IPC-2141A as the source — never lift IPC's
  verbatim text or tables into the repo. IPC-2141A is a paid
  standard (US$178, ANSI Webstore) and current IPC editions
  prohibit transferring their content into AI systems; the
  archive.org copies are unofficial uploads and are not a source.
  The equations are legitimately free: Saturn PCB Toolkit
  (cross-check reference), the open-source pcb-toolkit crate source
  on docs.rs (the 2141A closed forms and validity ranges),
  Wevolver's controlled-impedance guide, and National
  Semiconductor AN-905 (via TI) for the differential-microstrip
  forms. Designation correction: the RF/microwave guide is
  IPC-2252, not IPC-2251 (2251 is high-speed packaging).

### P2.9 — Power nets: worst-case current sizing (issue #68)
The second sizing model of the engineered-nets framework (paired
with P2.8, above): user-marked power nets sized by worst-case
circuit analysis instead of netclass defaults — per segment,
width = max(IPC-2152 thermal width, voltage-drop width) at stacked
corners. Sequenced after P2.8 because it builds on the shared
framework (marking, first_nets, locking, report); its sizing core
is independent of P2.8's impedance math. The ticket is the
reference document; this entry is its plan shape.

- **Step 0 — persistence decision (framework-level, before
  build).** Where marks, currents, mode tags, and corner settings
  live — sidecar vs project file — decides whether they travel
  when a project is shared. One answer for both P2.8 and P2.9.
- **Spike — schematic extraction (before Step 1).** Step 1's
  tree presupposes an input nothing in the stack has ever read:
  a schematic. This time-boxed probe proves or breaks that
  input on real schematics (the Nomad's, plus two or three from
  the open-schematics corpus) before the WCCA core is built —
  or estimated — on top of it. Three questions: (1) does
  kicad-cli's netlist export carry per-pin electrical types
  (they live in the symbol definitions), or must the .kicad_sch
  be parsed directly — either route is acceptable, the spike
  establishes which is real; (2) does the tree skeleton
  (sources / loads / conduits per power net, hierarchical
  sheets instance-counted) reconstruct correctly, hand-checked
  end to end on one real board; (3) what breaks — power
  symbols (a rail's root must resolve to the regulator or
  connector feeding it, or be recorded honestly as an external
  input), pins typed passive/unspecified in real libraries,
  multi-unit parts. Exit: extraction proven on the test set
  with one hand-verified tree, and Step 1 proceeds as written.
  Redirect: if pin types prove too sparse in practice, node
  types become user-declared in the marking step (the authority
  order already puts user values first) and Step 1 is
  re-scoped on that basis — the spike's output is the verdict,
  not code we keep.
  **Spike verdict (2026-11-24): extraction PROVEN** (full report:
  agent-runs/nets-spike/REPORT.md; also filed on #68). kicad-cli's
  netlist export carries per-pin electrical types and sheet paths
  in both formats -- no .kicad_sch parsing; hierarchical instance
  counting proven; the reference tree hand-verified end to end.
  The gap is sources, not loads: rails are commonly fed by
  passive-typed connectors and non-power_out pins, and power
  symbols are invisible in exports. Two model rules follow:
  (a) output-typed pins on power nets count as candidate sources;
  (b) a still-sourceless rail gets its root declared at marking
  time. The full user-declared fallback is NOT needed -- rail
  roots only.
- **Step 1 — power-tree WCCA core** (pure, unit-tested). The
  tree is built from the schematic's pin electrical types
  (power_out = source, power_in = load, the rest conduits),
  hierarchical sheets instance-counted — a new input surface:
  the pipeline today consumes boards only, so the schematic
  netlist (kicad-cli sch export) joins the run inputs. A segment's
  design current is the sum of its downstream load maxima
  (Extreme Value Analysis; RSS is explicitly wrong for
  simultaneous rail loads), with operating-mode/duty tags so
  mutually exclusive branches are not summed. Node types: loads
  (resistive / constant-current / constant-power; each carries a
  peak current for drop and a sustained current for thermal),
  conduits (rating CHECK only — a conduit's rating never sizes
  a trace; the downstream load sum does), protective devices
  (their rating is a FLOOR for the segments they guard, so the
  device stays the weakest link in a fault), regulators as
  transformer nodes (buck: input power = output power / eta_min,
  input current at minimum input voltage; LDO: Iin = Iout + Iq).
  Sizing: IPC-2152 thermal (Saturn PCB Toolkit as the fixture
  reference; the IPC-2221 closed form kept as a cross-check only)
  and drop V = I · rho(T) · L / (W · t) over the full current
  loop, rho at maximum operating temperature; corners are minimum
  manufactured cross-section, maximum ambient plus the user's
  delta-T budget, and the user's drop budget. Exit: sizing math
  matches Saturn outputs on the fixture set within rounding, and
  per-segment design currents match a hand-worked WCCA table
  exactly on the fixture schematic (one buck, one LDO, one
  FET-switched branch with mutually exclusive loads, one fused
  input, one hierarchical repeated load).
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented.** Sizing-math annex filed on #68 first (sources:
  Saturn Toolkit Help v8.45; Brooks & Adam 2015, the published
  fits to the IPC-2152 charts). Thermal sizing implements those
  fits (external + internal rows) at minimum manufactured
  geometry, with the IPC-2221 closed form as cross-check only.
  Via capacity uses the barrel-area model at the IPC-2221
  external constant: it lands 3-16% below the ticket's indicative
  Saturn points (conservative), and exact Saturn parity is NOT
  claimed -- Saturn publishes no via equations and its model is
  height-dependent; the gap is recorded on the ticket. The tree
  builder (ai_router/powertree.py) works on the kicadsexpr
  netlist export with the spike's rules, closes the rail set over
  declared edge components (a fused input stub has no typed
  pins), and computes EVA design currents per operating mode;
  the hand-worked fixture table (fused input, buck, LDO,
  FET-switched exclusive branch, 4x hierarchical load, CP and
  resistive corners) matches exactly in tests. Markings carry
  the power schema (voltage corners, per-ref loads/regulators/
  conduits/protective, root-level power_corners).
- **Step 2 — run integration + verification.** Per-segment
  widths applied to the routed board; via arrays placed by the
  finisher (barrel cross-section matching, IPC-2152; via
  violations reported per segment). One friction to design
  around: the pipeline sets width per net through the netclass,
  while the tree sizes per segment — where a tree segment is
  its own net they coincide; the rest needs a widen-only post-pass
  on finished copper under the exact checker. Drop is computed on
  the full loop (a return trace's or fragmented pour's resistance
  included; a solid-plane return is stated as an assumption);
  pour-carried segments are reported as such (interplay with the
  #63 skeleton). Post-route, every segment is recomputed with
  actual lengths and widths; the report states design currents
  with each load's contribution and its source, the corner set,
  thermal and drop results per segment, via counts and
  violations, and every assumption. The report also carries a
  decoupling checklist per load — cap present on the rail local
  to the load, pin-to-cap distance against the stated budget,
  via-path sharing note — a geometric checklist, not a PDN
  simulation (rider comment on #68, 2026-11-24). A segment that cannot meet
  its budget in the available space is reported failed with its
  shortfall — never silently widened into clearance
  violations. Fallback: with no currents available, a
  resistances-only report (loop resistance per rail pair, no
  sizing claim) — the tool never invents a current. Exit: the
  ticket's acceptance on the fixture board; unmarked nets do not
  regress on the standing A/B set.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented.** ai_router/powerplan.py attributes cornered
  currents to routed segments per operating mode over the copper
  graph (worker powergeom facts), sizes them, plans via arrays
  by barrel capacity, computes full-loop drop at planned widths
  (solid-plane return is a stated assumption when the return net
  has a filled zone), detects pour-carried segments, and emits
  the decoupling checklist per load.  Widths are applied
  widen-only by track uuid and via arrays placed by the finisher
  machinery, both admitted through the exact checker; failed
  segments report their shortfall.  Incomplete rails get the
  resistances-only report.
- **Step 3 — KB estimation layer (separate service, ships
  last, blocks nothing).** Authority order: user-entered values,
  then KB values the user has confirmed, then nothing —
  unconfirmed estimates are never applied to sizing. The KB is a
  separate service behind a small versioned interface (the
  kb-mcp shape: query by MPN + condition → structured values
  with citation and confirmed flag; write-back for
  confirmations). Extraction returns value + type (peak/
  sustained) + conditions + citation (datasheet document and
  revision, table, page); the user confirms once per part in a
  review queue; confirmed values cache under MPN + datasheet
  revision (MPN alone is an incorrect key). Deployment modes:
  hosted central corpus / optional bundled compose profile /
  bring-your-own endpoint. Setup lives on the autorouter
  webpage (endpoint status, datasheet upload, confirmation
  queue, corpus view — not LibreChat); hosted deployments pin
  the endpoint — custom endpoints are self-hosted-only (SSRF).
  This narrows, and does not revive, the ditched KB-to-router
  idea: the KB supplies structured electrical values to a
  deterministic calculator, never layout prose or routing
  advice. Exit: every estimated current in a report traces to a
  citation the user confirmed or a value the user typed.
  Deferral: this step can slip without blocking Steps 1–2 —
  user-entered currents are the authority and need no KB.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented (plugin side).** ai_router/kbclient.py: versioned
  interface (v1), confirmation cache keyed MPN + datasheet
  revision, HTTP/Dict transports with confirm write-back, and
  resolve_loads enforcing user > KB-confirmed > nothing.  The
  confirmation-queue UI lives on the autorouter webpage
  (deployment piece, not this repo).- **Stated limitations** (from the ticket): thermal coupling
  between adjacent power conductors is not modelled; drop
  verification is DC only (no pulsed-load droop, no decoupling
  dynamics).

### P2.10 — Length-matched groups (issue #69)
The third sizing model of the engineered-nets block: delay.
Sequenced after P2.8 — it reuses that item's per-layer delay
math (effective permittivity from the stackup) and its
post-pass pattern. The user declares a match group (member nets
or one differential pair), a target (longest member / absolute
length / absolute delay) and a tolerance in mm or ps. Generation
is a post-pass on finished nets: meander / trombone length added
in available space, per member, accepted only if the exact
checker proves zero clearance regression and connectivity is
unchanged, rolled back otherwise; marked and locked copper is
respected. The report states per member: routed length, computed
delay, delta to target, in/out of tolerance. Exit: on a fixture
pair with a known delta, skew lands within tolerance at zero
added gate faults and unmarked nets do not regress; reported
lengths/delays match hand measurement within rounding; a member
that cannot fit reports its shortfall — never silently
accepted. Stated limitation: no field solver, no meander
self-coupling model; the report says so.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented.** markings length_groups schema (nets or a diff
  pair by name; longest / absolute length / absolute delay
  targets; mm and/or ps tolerances); ai_router/lengthmatch.py
  evaluates per-member length + delay from routed geometry
  (powergeom facts incl. arc lengths); the worker meander
  command adds accordion length on the member's longest segment
  and tool_length_match admits it only through the exact
  checker, re-evaluates, and reports shortfalls as failures.

### P2.11 — High-voltage domains (issue #70)
The safety axis of the engineered-nets block. The user assigns
nets to voltage domains (working voltage plus the assumptions
the tables need: pollution degree, material group / CTI, coating
or altitude where applicable — all printed in the report).
Required creepage and clearance are computed from the published
standard tables (IPC-2221B / IEC 62368-1 family) as code, under
#67's licensing discipline. Gate checks on the routed board:
clearance in air between domains, and creepage as a surface
path — measured around slots, grooves and board edges, not as
a straight-line distance; under-component paths only where
footprint body data exists, otherwise reported as unmodelled.
Pre-route option: materialise domain clearances as keepouts the
engines respect (interplay with #42). The tool reports
violations with the limiting geometry located; it does not move
copper to fix them. Exit: table outputs match published worked
examples within rounding; on a fixture with a slot and known
spacings, measured creepage/clearance match hand computation
and a planted violation is caught and located. Stated
limitation: a design aid, not a certification.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented.** IPC-2221B Table 6-1 as code (research annex on
  #70; IEC 62368-1 creepage tables recorded as a gap, not
  reconstructed); hvgeom facts; per-pair clearance (exact
  geometry) + surface creepage (grid path around slots/cutouts)
  vs the table value with violations located; opt-in pad
  keepout materialisation via the #42 zone layer.

### P2.12 — Quiet nets (issue #71)
The GATE-family extension of the engineered-nets block — no new
math engine, so it is the cheapest item here and may pull
forward ahead of P2.10/P2.11 without disturbing them. The user
marks nets (or a component's pins, e.g. a crystal's) as quiet,
with an isolation distance; a small profile set (crystal,
analog, reference) supplies stated, overridable defaults.
Post-route gates: no foreign tracks or vias inside the quiet
corridor except the net's own connections; no aggressor
crossings over/under on adjacent layers within the corridor;
crystal land-pattern keepout respected; load-cap ground-return
continuity; guard continuity under #67's termination rule.
Optional pre-route keepout materialisation (interplay with
#42). The report lists intrusions with locations, per quiet
net. Exit: a planted intrusion on the fixture is caught and
located; a clean fixture passes; with materialisation on, the
engines produce no copper inside the generated keepout and
unmarked nets do not regress. Stated limitation: geometric
isolation only — no coupling simulation, no dB claims.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented.** markings quiet schema (net or component ref;
  crystal/analog/reference profiles with stated tool-default
  isolations, user-overridable); ai_router/quietnets.py gates
  on hvgeom facts (corridor + adjacent-layer intrusions,
  land-pattern keepout, load-cap ground return, guard ties at
  component level); opt-in keepout materialisation.  This
  completes the engineered-nets block (#67-#71 + #42) as first
  drafts; the branch merges only after the final exam.

#### Pre-merge closure before the Final Exam (#131)

Owner's closure list for the engineered-nets block, recorded
2026-11-27. These items land on the branch before the merge
gate above is evaluated; the exam rules themselves are
unchanged.

- **P2.8 (#67) — `tol_pct` wiring + pour-gate fixture.**
  Validate `0 < tol_pct <= 50` in
  `markings._check_impedance_entry` (default 10% per
  IPC-2141A / IPC-6012E) and surface it under ImpedanceForm
  Advanced. GATE-10 stays the geometric neck-down/step
  check; add per-layer stackup Z0(w_routed, layer) grading
  against `z0_ohm * (1 ± tol_pct/100)`. Live-exercise the
  pour-dependent rfcheck gates — GATE-1 (corridor
  severance), GATE-8 (thermal-relief RF ground pads),
  GATE-12 (power-vs-GND reference pour) — on a 4-layer
  GND-pour acceptance fixture.
- **P2.9 (#68) — UNKNOWN loads, `root.pin`, rail naming +
  chained-chain fixture.** Saveable UNKNOWN loads
  (`"unknown": true` in `loads.<ref>`, mutually exclusive
  with `peak_a`/`kb`) route into powertree's existing
  `unknown_loads` → `complete=False` resistances-only path.
  Enforce `root.pin` in `powerplan._plan_rail` (emit
  `declared_root_pin_not_on_net` when unmatched). Include
  `'marked_nets'` in `tool_power()`'s early returns
  (`netlist_unavailable`, `tree_failed`, `needs_stackup`) so
  recorded-only rows name their rails instead of
  "Power — rail". Live-exercise a chained buck regulator +
  conduit (`r_mohm`/`rating_a`) + protective fuse floor
  (#136) on a 3-rail board.
- **P2.10 (#69) — meander upgrade + live fixture.** Upgrade
  `worker.cmd_meander` before live acceptance: edge-to-edge
  leg spacing `S >= max(3W, 3H_diel, 2*clr + 0.2)` against
  ladder self-coupling speedup; lobe height cap <= 3.0 mm;
  45° chamfers replacing 90° corners with closed-form
  `(2 - sqrt(2))c` length compensation; probe unlocked
  straight segments in descending length order on both sides
  (+1/-1) against same-layer obstacles and Edge.Cuts. Then a
  live meander acceptance fixture proving skew tunes into
  tolerance at 0 added DRC faults, reporting PASS with the
  post-meander delta (the #217 reporting fix is already
  shipped; the fixture is the remaining work).
- **P2.11 (#70) — #200 unparked + IEC creepage follow-up.**
  #200 is unparked by the owner's 2026-11-27 ruling: fix it
  with one shared `_hv_worst_pair_req_mm(...,
  terminations=True)` helper across `_eng_patch_pro_hv` and
  `_domain_setup`, including the implicit 0 V rest-of-board
  domain (uncoated, max_alt) and symmetric
  `max(req(d), req(other))`. Follow-up (pre-exam or right
  after merge): IEC 62368-1 / IEC 60664-1 creepage — Tier 1:
  optional `rms_v`, `insulation`
  (functional|basic|supplementary|reinforced),
  `material_group` (I|II|IIIa|IIIb), and explicit
  `min_clearance_mm` / `min_creepage_mm` overrides feeding
  `hvdomains.creepage_path` + netclasses; Tier 2: a built-in
  estimator cross-verified from >= 3 independent published
  vendor engineering references (TI, ADI, Würth) with linear
  interpolation and 2x reinforced scaling, plus a warning
  when an HV footprint's own pin pitch < required_mm.
  Kill/pivot: stay at Tier 1 if any PD/CTI cell is ambiguous
  across sources.
- **Block-wide (#60 + #141 / #214) — Option (b) adopted.**
  By the owner's 2026-11-27 ruling, markings in LLM mode
  take Option (b): expose `pipe._eng_first_nets` in
  `tool_board_summary()` / Pass 1 `tool_route`, and run the
  exact deterministic `run_auto` epilogue
  (`tool_fix_violations` → `_run_engineered_stages` →
  `finalize` → `tool_gate` → `engineered_report` +
  `placement_audit`) after the LLM tool loop exits. Option
  (c) (TraceMaker session interface) stays deferred to
  Phase 3.
- **Already closed on the branch (recorded, not open
  work):** `_pan_board_to` restricted to vias / segments
  <= 4 mm (#220, fa4e2f6); `_list_sel` preserved across
  `MarkingsEditorDialog.refresh_list()` (#221, 4628966),
  including the net-view source-net follow-up (#228,
  f0f0eb1).

### P2.5 — Push-and-shove spike (15–20 h, hard stop, gated behind P2.3)
Runs only if P2.3 leaves a shove-shaped residual class behind. Default
verdict NO unless it produces a closure nothing else has.

### Parallel / Pre-Exam Polish

Non-blocking items that may land alongside the sequence
above (before the final exam unless noted); none of them
changes an exam rule or an exit/kill gate.

- **Two-tier target-keyed LLM RepeatGuard**
  (`orchestrator.py` `run_llm`). Clean-room guard refusing
  identical failing/no-progress calls after
  `REPEAT_LIMIT = 2` AND consecutive failures on the same
  target entity (`net`/`nets`/`ref`/`refs`, ignoring
  parameter dithering) after `STREAK_LIMIT = 4`, returning an
  explicit strategy-switch hint and resetting on progress.
  Exit: unit tests verify stuck loops terminate in <= 6
  calls.
- **Deterministic Suggest-candidates detector**
  (`markings_model.py` / `markings_dialog.py`). Read-only,
  confidence-scored modal checklist (never auto-writes
  sidecars, never invents currents/HV voltages) detecting
  `_P`/`_N` diff pairs with >= 2 shared endpoints, powertree
  rails + `"unknown": true` loads, crystal + pF load caps,
  RF antenna-to-radio 2-hop chains + candidate pi refs,
  indexed bus length groups (>= 3 bits), and conservative
  HV name/isolation candidates (blank `peak_v`). Exit:
  >= 90% precision on 5 real boards.
- **Status (2026-11-27, branch preexam-polish):** both items
  above LANDED on this branch. RepeatGuard: `orchestrator.RepeatGuard`
  wired into `run_llm` (repeat tier REPEAT_LIMIT = 2, streak tier
  STREAK_LIMIT = 4, strategy-switch hint, progress resets both
  tiers); exit met -- unit tests show an identical stuck loop
  stops executing after 2 calls and a parameter-dithered
  same-target loop after 4 (inside the <= 6 bound). Suggest
  detector: landed as `ai_router/suggest.py` (pure detectors +
  pcbnew loader, shipped in the PCM zip); the modal-checklist
  wiring into `markings_dialog.py` follows the engineered-nets
  merge, since those files live on that line. Exit met -- 9
  candidates over 5 real boards (hbridge, mapone, Nomad fixture,
  STM32-RF, juniper twig; fixtures/train only), 9 true positives,
  100% precision, after two measurement-driven fixes (crystal
  GND-pad pollution; RF feed-choke / radio-on-the-antenna-net).
  The differential-pair, bus-group and HV detectors produced no
  candidates on those boards -- unit-tested only, no precision
  evidence yet. Full record: zorinbox
  agent-runs/preexam-polish/measure/RESULTS-SUGGEST.md.
- **Status (2026-11-29):** both items above MERGED to
  main (merge 2408bb6), after the audit round 11
  follow-ups on the branch (#239 RepeatGuard
  failure-detection, per-tool target keys and per-call
  progress reset; #240 detector coverage gaps) and the
  #243 0V ground-alias guard. Suites on the merged
  tree: pytest 236 / standalone 65. The Suggest
  detector's dialog wiring still follows the
  engineered-nets merge, as recorded above.
- **Two-phase silkscreen- & inner-pour-safe GND stitching**
  (`worker.cmd_stitch`; optional pre-exam or Phase 3).
  Exclude foreign inner-layer pours and `F.SilkS`/`B.SilkS`
  text/outlines on grid stitching passes, followed by
  targeted island-saving vias (0.1 mm pour ring). Note:
  affects AUTO deliverables — only land ahead of #131 if
  validated on dev boards first; otherwise defer to Phase 3.
- **GUI & lifecycle polish.** Modeless ReportDialog on
  Windows for live canvas panning (consider); resolve #212
  (`run_auto` orphaned caller `Pipeline`).

### Final exam
The 49 held-out dataset-v3 boards have never been run. At the end of
Phase 2: run once, Phase 2 stack vs v1.9.6 stack, both numbers reported
whatever they say. Do not tune against them. The exam runs on the
Phase 2E harness (#62): cached prepared inputs, scored by the
routing-caused-DRC nothing-worse gate alongside CP_delta.

## Queued outside Phase 2

- **Fair engine A/B** (issues #45, #46, #52): moved into Phase 2E
  (above).
- **Issue #54 remainder:** commit the PCBWorld-Bench harness —
  discharged by Phase 2E item #62 (above).
- **Placement audit preprocess** (issue #42): moved into the
  engineered-nets branch lane (see Parallel lane, above).
- **Engine adoption:** the plugin runs the pinned TraceMaker release.
  Trying newer engine builds is parked until the TraceMaker programme's
  own Phase 2 finishes.

## After Phase 2 — Phase 3 gets planned from the results

There is deliberately no Phase 3 plan yet. Phase 2 was scoped to end in
measurements, and Phase 3 will be written from them. Planning it
earlier would mean sizing workstreams against numbers nobody has.

### The evidence Phase 3 will be planned from

- **The final exam.** The 49 held-out boards, Phase 2 stack vs v1.9.6
  stack: clean pass / CP_delta, unconnected, copper, wall time. This is
  the generalization number — it says whether Phase 2's wins hold on
  boards nothing was tuned against, and where the remaining losses
  live.
- **Per-item verdicts.** Each workstream's A/B outcome, including the
  kills. If P2.3 parks, its measurements bound what negotiation can buy
  here; if P2.2's probed costs predict re-bridge success, victim pricing
  becomes a platform later items can build on — and if they do not,
  that line closes.
- **The re-scope checkpoint record.** What the TraceMaker programme
  shipped during Phase 2 (its later stages: a determinism mode, a
  finish mode, bystander-safe re-route) and what the engine-adoption
  measurement then showed. Engine capability decides how much router
  the plugin still needs to be.
- **The fair engine A/B.** Whether KRT and Freerouting, run fairly,
  earn permanent portfolio seats changes the portfolio's shape — and
  what a per-instance chooser would have to choose between.
- **The residual census.** A P2.0-style decomposition run on the final
  stack: whatever fault classes and unconnected residuals remain after
  Phase 2 are Phase 3's problem statement, in the same base / routed /
  final terms.

### Candidate directions (uncommitted)

- **KiCad IPC migration.** KiCad 11 removes the SWIG bindings the
  worker is built on; moving board access to the IPC API is the one
  candidate with an external clock. Its size depends on how much of
  the worker's pcbnew surface Phase 2 leaves standing.
- **Engine integration, second round.** If the engine's finish mode
  and deterministic mode land and measure well, finisher stages retire
  or re-shape around them, and self-test tolerances can shrink toward
  exact gates.
- **Per-instance algorithm selection.** The portfolio already logs
  per-board features and per-engine outcomes; at this data scale the
  research conclusion was a SATzilla-style chooser over learned
  policies. Phase 2's batteries roughly double the labelled runs
  available to build one from.
- **Placement audit preprocess (issue #42).** Materialise library
  rules on the working copy and report placement-shaped faults before
  routing — the census showed placement geometry is the dominant fault
  source, and no router release fixes it.
  **Status (engineered-nets branch, 2026-11-24): first draft
  implemented ahead of Phase 3** (owner lane direction pulled it
  into this branch): library_rules + placement_audit modules,
  auditgeom/audit_zones worker commands, pipeline preprocess with
  ledger provenance, RF-class first_nets advice.  The same
  materialisation layer serves #70/#71.

- **Automated component placement** (`autoplacement_plan.md`,
  Stages 0–4 / Phases A0–A5). Share a
  KiCad-version-independent JSON geometry IR (`place_ir.py`)
  with the KiCad 11 IPC migration above, so board extraction
  is written once for both routing and placement. Core
  architecture: 3-layer collision model (`F.CrtYd`,
  `B.CrtYd`, `through_board` PTH/NPTH drills + heights),
  `PCB_GROUP` rigid macros, KiCad 9/10 native placement rule
  areas (sheet/class/group), `held_by_locked_copper`
  auto-anchoring, 10 nF–1 µF decoupling & structural
  switcher hot-loop rules (`SW`/`BST`/`FB`,
  smallest-cap-first, outward `away` inductor orientation,
  4 mm `FB` keep-away), net-selective IC escape moats +
  1.2 mm fine-pitch pad exit corridors, weighted
  schematic-graph passive clustering (`isHelper` guard),
  Python reference SA → C++17 `libair_place` (with optional
  >= 400-part electrostatic seed), and Stage 4 closed-loop
  TraceMaker routing-probe selection. Benchmarked on a
  leak-free 3-arm re-placement protocol (Human vs.
  Unclustered HPWL vs. Full Auto-Placer).
- **Optional multimodal `look` tool** for vision-capable LLM
  endpoints. Read-only cropped SVG/PNG region view paired
  strictly with exact numeric open-connection/DRC lists
  (<= 4 images/run; the LLM never emits geometry). Kill
  criterion: skip unless benchmarks show measurable triage
  reduction over pin-named text reports.

### How it gets written

Same discipline as Phase 2: drafted from the evidence above, reviewed
against the code before adoption, sequenced measurement-first, and
every workstream carries an exit and a kill criterion. Until then,
this section is the whole of the Phase 3 plan.
