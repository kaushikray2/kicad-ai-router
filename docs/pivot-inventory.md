# Pivot inventory — feature preservation (Phase 0.5)

Compiled 2026-11-29 for the pivot freeze. Every implemented feature is
mapped to the phase of `docs/programme-plan.md` where it lands, with the
module paths and the test files that prove the feature exists at the
archived tip. Module and test lists were taken from `git ls-tree` /
`git grep` at the exact tips below — not from memory.

| Line | Tip | Preserved by |
|---|---|---|
| main | `29ae8db` | tag `pivot-2026-11-29`, release tags v1.7.0–v1.12.5 |
| backend-ui (PR #271) | `48f3cdf` | tag `archive/backend-ui`, live branch kept |
| engineered-nets-gui | `51b8ef6` | tag `archive/engineered-nets-gui`, live branch kept |
| engineered-nets | `57848bc` | tag `archive/engineered-nets` (contained in -gui) |
| phase2e-item4 (#64/#65 KILL) | `ec8a75b` | tag `archive/phase2e-item4` |

## main @ 29ae8db — kept as-is (base of every phase)

| Feature | Modules | Proving tests |
|---|---|---|
| Portfolio racing | `ai_router/orchestrator.py`, `ai_router/race_leg.py`, `ai_router/pipeline.py` | `tests/test_portfolio_racing.py`, `tests/test_portfolio_route_record.py`, `tests/test_selection_cost_ledger.py` |
| Gate + gate-verdict cache | `ai_router/pipeline.py` (`tool_gate`, `_gate_cache_key`) | `tests/test_gate_verdict_cache.py`, `tests/test_gate_summary_once.py` |
| Best-so-far / shared deadline | `ai_router/pipeline.py` | `tests/test_best_so_far.py`, `tests/test_work_default.py`, `tests/test_work_migration.py` |
| Bench harness + held-out guard (exit 4) | `bench_harness/` (`inventory.py`, `prep.py`, `runner.py`, `compare.py`, `drc.py`) | `tests/test_bench_harness.py` |
| A* kernel + air_stamp_grid | `ai_router/astar_kernel.py`, `native/astar_kernel.cpp`, `ai_router/worker.py` (Grid) | `tests/test_astar_kernel.py`, `tests/test_stamp_grid.py` |
| Section B diagnostics (dru preflight #245, pour reachability #246, pin-named split reports #247) | `ai_router/worker.py` (`cmd_summary`, `_pour_stranded`, `split_reports`) | `tests/test_dru_preflight.py`, `tests/test_pour_reachability.py`, `tests/test_split_reports.py`, `tests/test_summary_components.py` |
| RepeatGuard | `ai_router/orchestrator.py` | `tests/test_repeat_guard.py` |
| Suggest detector | `ai_router/suggest.py` | `tests/test_suggest_candidates.py` |
| ilp taxonomy (#262) | `ai_router/worker.py` (`_ilp_candidates` diag) | `tests/test_ilp_repair_taxonomy.py`, `tests/test_plan_dup_pad_names.py`, `tests/test_pad_clusters_identity.py` |
| Layer cost | `ai_router/worker.py`, `ai_router/config.py` | `tests/test_layer_cost.py`, `tests/test_layer_cost_fractional.py`, `tests/test_extra_layer_pricing.py`, `tests/test_stitch_layer_cost.py`, `tests/test_worker_layer_cost_guard.py`, `tests/test_portfolio_layer_cost.py` |
| Layer law (banned layers, DSN law) | `ai_router/dsn_law.py`, `ai_router/worker.py`, `ai_router/pipeline.py`, `ai_router/orchestrator.py` (escalation) | `tests/test_dsn_law.py`, `tests/test_banned_layer_delta.py`, `tests/test_resolve_ban_names.py`, `tests/test_empty_ban_set.py` |
| Pour toolkit (stitch / heal / fix_violations / skeleton) | `ai_router/worker.py` (`cmd_stitch`, `cmd_heal`, `cmd_fix_violations`, `cmd_skeleton`, `pour_skeletons`) | `tests/test_fix_violations.py`, `tests/test_fix_violations_free_vias.py`, `tests/test_pour_skeleton.py`, `tests/test_escalation_pour_splits.py`, `tests/test_skeleton_intrusion_layers.py` |
| Add server (custom backend servers) | `ai_router/ui_model.py`, `ai_router/dialog.py`, `ai_router/config.py` | `tests/test_backend_servers.py`, `tests/test_dialog_model.py` |
| PCM packaging | `build_package.py`, `pcm-repo/` | `tests/test_pcm_entrypoint.py`, `tests/test_release_hygiene.py`, `tests/test_repository_json.py` |
| Via-on-pad census (#72 metric) | `ai_router/worker.py` | `tests/test_via_on_pad_census.py` |

## backend-ui @ 48f3cdf — Phase 1 (merge, PR #271)

| Feature | Modules | Proving tests |
|---|---|---|
| Web UI shell (Bootstrap 5.3.8 / Alpine CSP build / Chart.js, vendored, no CDN) | `docker/web/index.html`, `docker/web/app.js`, `docker/web/app.css`, `docker/web/vendor/`, `docker/web/THIRD_PARTY_NOTICES.md` | `tests/test_backend_ui_phase3.py`, `tests/test_backend_ui_round16.py`, `tests/e2e/run_e2e.py`, `docs/ui-screenshots/` (25 screenshots) |
| Accounts, roles, CSRF, sessions, audit, lockout | `docker/auth.py`, `docker/server.py` | `tests/test_backend_auth.py`, `tests/test_backend_auth_api.py`, `tests/test_backend_round16.py` |
| Job detail, chunked log streaming, SVG board preview, browser job submit | `docker/server.py`, `docker/web/app.js` | `tests/test_backend_job_endpoints.py`, `tests/test_backend_ui_phase3.py` |
| Security / Account / About pages, masked token + rotate | `docker/web/app.js`, `docker/server.py` | `tests/test_backend_ui_phase3.py`, `tests/test_backend_round16.py` |
| Contract freeze + real-client compatibility | `docker/server.py`, `ai_router/backend_client.py` (unmodified) | `tests/test_backend_api_contract.py`, `tests/test_backend_client_compat.py`, `tests/test_backend_server_fixes.py`, `tests/test_backend_keepalive.py` |
| Legacy config page at /legacy | `docker/config_page.html` | `tests/test_config_page_controls.py`, `tests/test_config_page_layer_cost.py`, `tests/test_config_page_provenance_esc.py` |
| Caddy HTTPS profile | `docker/Caddyfile`, `docker/docker-compose.https.yaml` | live-smoked in P4 (record: PR #271) |
| e2e workflow (owner-pushed, token lacks workflow scope) | commit `678d88f` — local-only in the backend-ui clone, pinned there as local branch `e2e-workflow-local`; file copy at `agent-runs/backend-ui/round16/e2e.yml.saved` (sha256 4e0d9799…) | `tests/e2e/run_e2e.py` (13/13 at 48f3cdf) |

## engineered-nets-gui @ 51b8ef6 — Phase 2 (wizard), Phase 3 (placement checker)

| Feature | Modules | Proving tests | Lands in |
|---|---|---|---|
| Markings sidecar store + editor GUI (6 sections), verdict bar + Report dialog, Locate | `ai_router/markings.py`, `ai_router/markings_model.py`, `ai_router/markings_dialog.py` | `tests/test_markings.py`, `tests/test_markings_gui_model.py`, `tests/test_markings_sidecar.py`, `tests/test_markings_stem_resolution.py`, `tests/eng_gui_fixture/` | Phase 2 → Design Intent wizard |
| tlcalc — Z0 / Zdiff solver (multi-ply, mask, Cohn validity) | `ai_router/tlcalc.py` | `tests/test_tlcalc.py` | Phase 2 (calculator of record) |
| rfcheck / rfgeom treatments — RF GATE/WARN checks, return vias, fencing, arc smoothing | `ai_router/rfcheck.py`; geometry in `ai_router/worker.py` (`cmd_smooth`) | `tests/test_rfcheck.py`, `tests/test_rf_b20.py`, `tests/test_rfgeom_fixes.py`, `tests/test_smooth_arc_geometry.py`, `tests/test_rfcheck_pour_fixture.py`, `tests/test_treatment_dominance.py` | Phase 2 (checks) / Phase 5 (fence generation) |
| Power tree, WCCA, per-segment sizing, KB estimation | `ai_router/powertree.py`, `ai_router/powerplan.py`, `ai_router/wcca.py`, `ai_router/kbclient.py`; `ai_router/worker.py` (`cmd_power_widen`, `cmd_power_vias`) | `tests/test_powertree.py`, `tests/test_powertree_b11.py`, `tests/test_powertree_regulator_edges.py`, `tests/test_powerplan.py`, `tests/test_wcca.py`, `tests/test_kbclient.py`, `tests/test_kbclient_b12.py`, `tests/test_power_chain_fixture.py`, `tests/test_engineered_power.py` | Phase 2 (intent) / Phase 5 (widening) / Phase 6 (IR-drop report) |
| Length/delay groups + chamfered meanders | `ai_router/lengthmatch.py`; `ai_router/worker.py` (`cmd_meander`) | `tests/test_lengthmatch.py`, `tests/test_lengthmatch_modes.py`, `tests/test_length_match_need.py`, `tests/test_meander_acceptance.py`, `tests/test_meander_locked.py`, `tests/test_meander_outline.py`, `tests/test_meander_si.py`, `tests/test_engineered_length.py` | Phase 2 (groups) / Phase 4 (tuning) |
| HV domains — IPC-2221B + IEC Tier 1 creepage/clearance, AI-HV netclasses, domain keepouts | `ai_router/hvdomains.py` | `tests/test_hvdomains.py`, `tests/test_hvdomains_b21.py`, `tests/test_hvdomains_readings.py`, `tests/test_hvdomains_signed.py`, `tests/test_hvdomains_terminations.py`, `tests/test_hv_netclasses.py`, `tests/test_hv_worst_pair.py`, `tests/test_engineered_hv.py` | Phase 2 |
| Quiet nets — quiet profiles, isolation keepouts | `ai_router/quietnets.py` | `tests/test_quietnets.py`, `tests/test_quietnets_ground.py`, `tests/test_engineered_quiet.py` | Phase 2 |
| Placement audit + library rules + board index (#42, parked) | `ai_router/placement_audit.py`, `ai_router/library_rules.py`, `ai_router/board_index.py` | `tests/test_placement_audit.py`, `tests/test_placement_audit_switch.py`, `tests/test_board_index.py` | Phase 3 (unparked as the placement checker) |
| Backend parity — sidecar + netlist upload, server/run_job placement | `ai_router/backend_client.py`, `ai_router/pipeline.py`, `docker/server.py` (branch) | `tests/test_engineered_pipeline.py`, `tests/test_llm_engineered_epilogue.py`, `tests/test_dialog_eng_smoke.py`, `tests/test_engineered_audit.py`, `tests/test_engineered_step2.py`, `tests/test_engineered_step3.py`, `tests/test_engineered_switch.py` | Phase 2 |

## phase2e-item4 @ ec8a75b — archive only, do not port

| Feature | Modules | Proving tests |
|---|---|---|
| #64 severance (barrier-closure) penalty + #65 regret-order sequencing — both measured KILL (record: zorinbox `agent-runs/phase2e-item4/RESULTS-AB6.md`, 42 ML350 run records) | `ai_router/worker.py`, `ai_router/orchestrator.py` (branch-only commits b63d442, bc92994, 0b58070, ec8a75b) | `tests/test_item4_flags.py`, `tests/test_regret_order.py`, `tests/test_severance_scoring.py` |

## Local docs

| Doc | State at pivot |
|---|---|
| `autoplacement_plan.md` | Not in the repo at `29ae8db` and not found in the zorinbox workspace clones at the pivot. Owner holds it and will attach it for Phase 3 (Stage 1 + §5 kept; solver stages behind the adapter). |
