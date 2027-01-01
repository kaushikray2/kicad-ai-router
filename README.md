# KiCad AI Router

Developed by [SiliconBrane Inc](https://www.siliconbrane.com)

![version](https://img.shields.io/badge/version-v1.13.0-blue)
![license](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)

KiCad AI Router is a routing and routing-repair system for KiCad 10.

The project started from a simple observation after a lot of experiments: large language models are terrible at geometry, but surprisingly useful for deciding what to try next.

Instead of letting an AI draw copper directly, KiCad AI Router uses deterministic routing tools that generate all board geometry. The AI, when enabled, only chooses strategies and tool ordering. Every change is verified before it is accepted.

If a routing step introduces new violations, it gets reverted.

The goal is not to replace PCB designers or compete with professional routing workflows. The goal is to automate as much of the repetitive routing work as possible while producing results that survive real KiCad verification.

---

## How it works

The system is built around a simple rule:

> The router decides. The gate judges.

Routing tools generate candidate changes. Those changes are then checked using:

- `kicad-cli` DRC
- Exact clearance validation
- Per-layer track accounting
- Connectivity checks
- Split-net analysis

A change is considered successful only if the gate accepts it.

Not because an LLM says it looks good.
Not because connectivity improved.
Not because a heuristic thinks it is better.

Only the gate's result matters.

---

## What it can do

### Design intent wizard

**Design intent…** in the plugin window asks, in six steps, for what a board has to respect:

1. **Fab:** JLCPCB, PCBWay, OSH Park or generic IPC class 2/3 limits.
2. **Stackup:** the board's own or a fab preset, with the track widths it gives.
3. **Net roles:** proposed from net and part names, the engine's part rules and, only if you ask, your AI model. The model sees net and part names, can only name roles, and nothing counts until you confirm it.
4. **Limits:** impedance, pairs, lengths, power, high voltage, quiet nets, clock spacing, nets through series parts, Kelvin sense, switching loops, thermal pads, test points and placement, in one table.
5. **Checks** before routing: fab limits, stackup, courtyards, custom rules, ERC when there is a schematic, and the engine's own checks when it is on this computer.
6. **Write:** saves `<board>.ai-router-intent.json` and writes a copy of the board, project and rules in `<board>-constrained/`, where KiCad's own DRC checks the limits. Your own board is not changed. If you changed the copy since, the wizard asks before writing again and puts your files in a folder beside it.

The limits add to the ones your project has: an error KiCad gives for your board stays an error in the copy. The one exception is a differential pair you ask an impedance for: between its two halves KiCad uses the gap worked out for it, even if your netclass asks for more. Two things to know: clock spacing is checked between tracks only, not to vias or pads, and KiCad rules do not tell apart net names that differ only in upper and lower case (the wizard's result points these out).

Old `.ai-router-markings.json` files are still read. AUTO matches marked length groups while it routes, but a connection comes first: on a very full board some lengths may stay unmatched, and the run can take longer, in our tests up to half an hour for each layer variant. Every length that is off is reported. Switching loops, thermal pads and test points are checked and reported; the router does not yet build them.

### Automatic placement (experimental)

**This feature is experimental and turned off until you turn it on**: the plugin asks the first time you click **Place parts (experimental)…**. Routing never places parts by itself. In our final measurement (2026-12-29, 22 development boards, KiCad 10.0.9, TraceMaker placer `ea7ee0a`, plugin `1e21ab8`), 12 boards were fully connected after automatic placement and routing, against 16 with the original hand placement; our target was 15. Without the four boards where placement itself failed, or where parts of unknown size had to stay out, it was 11 against 13 on 18 boards. With full routing of up to four layouts within two hours (see step 3 below), on 20 boards never used before (2026-12-30, placer `0f35efb`, plugin `cd1976a`), it was 15 against 18 by hand, where 17 were needed: the target was missed again. The final version (plugin `94c860f`), on 20 further new boards the same day, completed 13, as many as by hand. It had no more placement faults than the hand layout on 19 of the 20, but on one very full board it had 63 courtyard overlaps against 43 by hand, so by our rule it missed. Boards it did not complete were often left with more open connections than by hand. Look at every result closely before you use it.

The button places the parts of a board and lets you review the result before anything is saved:

1. **Check the parts.** Before anything is placed, every part that is not locked has to pass: it has a courtyard, its size is known, its pads are drawn properly and do not touch each other, no other part has its name, and it fits on the board. With the schematic beside the board, KiCad also compares the two: a pad for every pin, the same nets, a symbol for every part. A part that fails is not placed. A missing or broken courtyard can be repaired: it is drawn on the new board round the part's body and pads with 0.25 mm to spare. Where the footprint does not show how big the body is (many switches, plugs and modules), the window asks you for its width and height from the datasheet, once for each footprint, and draws what you enter over the pads. The rest has to be corrected in KiCad, and the window says what to do, with the part's datasheet: the link or the part number in its footprint or symbol (a double click opens the link). Nothing is looked up online. Chips, connectors and switches with neither are listed, because nobody can check their footprint. If you keep a library of datasheet land patterns (setting `footprint_refs`), the pads are compared with it too, and a part that differs is not placed. After that you can stop there, or place the others and leave these parts where they are. Your own board and your libraries are not changed, so correct the footprint in your library as well.
2. **Place.** The parts that belong together are found from the netlist: a capacitor at its supply pin, a crystal at its oscillator pins, the loop of a switching regulator, protection parts at their connector. The placement limits of your design intent come first. Fields in your footprints count too: `AIRuleDecapMm`, `AIRuleEdgeClearanceMm` and keepout areas. TraceMaker's placer then makes ten tries, or as many as you set: the first its usual one, each further one round another arrangement of the big chips. It keeps the space straight in front of chips' signal pins clear, so that their tracks get out.
3. **Judge.** Each try is checked by KiCad's DRC, checked against the limits above, and test-routed: with more than four tries, all of them for 45 seconds and the best four for 5 minutes. The test route keeps tracks off the layers that automatic routing keeps free first (your ground and power planes), and it keeps your design intent. Ten tries took between 11 minutes and just over an hour on 21 of our 22 test boards, half of them under 40 minutes (8 processor threads per board); a board with many parts that cannot be placed took longer, close to two hours. The try with the fewest placement faults wins (where every try has some, up to a quarter more of them does not count against a try that connects more), then the one that breaks the fewest rules (a pin that the parts round it shut in counts as one), then the one the test route leaves the fewest connections open on, then the one that keeps more of the suggestions unless it needs over a tenth more wire.
   Set **Full routing, minutes** (off by default) to have the best tries routed by the whole automatic run when their test routes leave connections open, up to four of them, until one is complete or the time is over. A test route leaves out the finishing steps, so it cannot tell which of two nearly complete layouts will complete. Open connections after the test route alone do not mean the board cannot be routed: of 16 four-layer boards it left unfinished, the whole automatic run completed 9 (2026-12-31, KiCad 10.0.9, plugin `ccf201c`). If none is complete and the best has only a few open connections left, small parts beside them are moved by up to 2 mm or turned, and the move is kept only when it connects more without a new fault or a broken rule; this takes up to 40 minutes more. The new board then has its tracks. They keep the rules of your design intent, and the new board's project file and rules have the net classes and limits that go with it. Of several fully routed tries the same order counts, and the window tells how many copper faults the routing added, by KiCad's check; faults inside a footprint, which were there before, are not in that number.
4. **Review.** The window lists what is wrong or could be better and shows where it is, with a map of where tracks will be crowded. Click the parts you like to keep them where they are, then place the rest again. The next round starts from this placement without its tracks. **Stop** ends the running program at once.
5. **Save as a new board.** Your own board is never changed. The new board has the new positions and no tracks, except locked ones and unless you asked for full routing. Without tracks its zones are not filled either: the old fill went round the old places of the pads. Routing fills them, or press **B** in KiCad.

Put connectors, mounting holes, the keys of a keyboard and anything else that has a fixed place there first, and lock them: locked parts do not move. The window asks for the size of a locked part too when its footprint does not show it, so that nothing is placed under it. Parts stay on the side of the board they are on, unless you tick **Use both sides**: then small parts may move to the other side, while connectors, switches and lights stay. That is for boards that are too full; assembly on two sides costs more. Copper zones and drawings stay where they are, so check pours drawn round a part. Some parts are never moved, and the window lists them: a part with a keepout area of its own (many radio modules, some USB and card sockets), one with a piece of the board outline in it, test points and others with a single pad, mounting holes, and connectors within 2 mm of the board edge. Put these in place yourself first; one that still lies beside the board does not pass the parts check. Two parts with the same reference have to get names of their own before they can be placed. KiCad's settings of your project count: a placement fault that you set to "ignore" or "warning" there, for example overlapping courtyards, is not counted as one.

Placing runs on your backend or on this computer. Both need the program `tracemaker-place` beside TraceMaker, in a version that takes `--constraints`. A backend whose TraceMaker has none says so. A backend knows the rules in your footprints' fields on the board, but not those that are only in a footprint library of your project.

### Multi-engine portfolio and full-board passes

Full-board routing runs in `AUTO` mode (the default, measured path):

- **Engine portfolio (`engine_portfolio`):** Before standard passes, candidate routes from stripped base can run across TraceMaker variants (`tm_relax` enabled by default; `tm_global`, `tm_escape` opt-in) as well as bundled **Freerouting 2.5** and **KiCadRoutingTools (KRT)** in the Docker backend. Candidates are judged faults-first by the gate so high-violation routes never win on connectivity alone.
- **Layer law and graded layer pricing (`no_tracks_on`, `layer_cost`, `layer_law_policy`):** Inner reference/power planes can be hard-banned (`no_tracks_on`), automatically escalated from plane-protected to open when signal nets stay split (`layer_law_policy=auto`), or priced per cell (`layer_cost`, e.g. `In1.Cu=10,In2.Cu=10`) so inner layers are used only when outer detours are worse.
- **Iterative triage passes:** Up to `max_passes` TraceMaker passes promote failing signal nets (or priority pairs/corridors) and retain the best pass on connectivity, split count, DRC faults, and cost-weighted wirelength.

### Post-pass routing repair

When full-board passes leave split nets or isolated pour islands, deterministic repair stages run in sequence:

- **Engine repair windows (`engine_repair`):** The engine lifts the copper around each connection that is still open and routes it again, all or nothing. Runs first; skipped when the board's existing copper is kept.
- **Closing the last gaps (`close_gaps`):** The engine searches each remaining connection on a very fine lattice and may move other tracks aside by up to 0.1 mm. Needs an engine with the `close` command, which the pinned release does not have yet; skipped otherwise.
- **Local and board-scale finishing (`finish_leg`, `long_finish`):** 3D grid A* finishing (respecting configured bans and layer costs), single- and cut-set victim displacement with re-bridging, and large-window hard-A* paths for distant fragments. (`ilp_repair` no longer runs in `AUTO` mode: re-measured on 61 net instances, it closed none that the other finishers had not. It remains available to `LLM` mode.)
- **Focused finishing (`engine_finish`):** Last of all, the engine spends its whole budget on what is still open, with several variants for each connection. It closes connections the other steps miss and the other way round.
- **Pour stitching and plane healing (`stitch`, `heal`, `prune`):** Via stitching and short track bridges for floating pour pads, additive bridges (with island via-hunting) for split power/ground planes, dead-copper pruning, and a post-prune pour pass.
- **Windowed engine re-route (`reroute_window`, opt-in):** Locks copper outside a stuck connection's corridor (preserving user-locked tracks by UUID), lets TraceMaker `--reroute` rip and re-route the window, and accepts the trade under a configurable key (`connectivity` or `faults`).

Finisher and heal additions are checked before commit against exact clearance, keepout, drill (`hole_clearance` / `hole_to_hole`), and `Edge.Cuts` geometry. Stitch vias are checked against pads, vias, tracks and no-via areas only; hole spacing and the board edge are left to the gate. Every pipeline step is gated by `kicad-cli` DRC plus the banned-layer track census (reverting steps that degrade the stage's acceptance key).

### AUTO mode vs. LLM mode

- **AUTO mode (default):** Deterministic strategy and repair sequence, no LLM required. All published benchmarks and backend self-tests run in `AUTO` mode.
- **LLM mode (experimental):** Any OpenAI-compatible endpoint drives the `v1.8` tool loop (`route`, `gate`, `finish_leg`, `long_finish`, `ilp_repair`, `stitch_gnd`, `heal`, `prune`) without emitting geometry. Newer `v1.9+` stages (`portfolio`, `reroute_window`, `layer_law_policy`) run in `AUTO` mode only; on endpoint error, `LLM` mode falls back to `AUTO`.

### Automated tests and self-tests

- Unit and pcbnew fixture tests in `tests/`, run in GitHub Actions CI inside the KiCad 10 backend image on every push (skipping `pcbnew`-dependent fixtures cleanly outside KiCad).
- Built-in end-to-end backend self-tests (`docker/selftest/`, triggered via the web UI or `POST /api/selftest/run`).

---

## Results

All measurements below were run in `AUTO` mode (`strip_existing=true`, no LLM) and verified with `kicad-cli` DRC plus the pipeline's connectivity and banned-layer census. They were not run with the *Reproducible run* option: the default `tm_relax` engine pass was limited by wall-clock time until #52 was fixed (after `v1.12.5`), so results from before that could vary with machine speed.

### Held-out exam (2026-11-30)

The most important result: 49 boards that were never used for tuning, routed once each by two versions. Errors count as failures.

| | Newer: `v1.12.5` line, engine phase-2-end | Older: `v1.9.6`, engine 0.12.1 |
|---|---|---|
| Finished without an error | 43 of 49 | 49 of 49 |
| Fully connected boards | 28 | 28 |
| Clean boards | 5 | 11 |
| Connections completed, all 49 boards | 84.44% | 95.67% |
| Connections completed, the 43 boards both finished | 96.99% | 96.23% |
| Copper violations on those 43 boards | 2,388 | 1,389 |

**The newer version did not win.** Six boards were lost to one crash (fixed since, #301). On the boards both finished, completion was about equal and the older version's copper was markedly cleaner. The newer version may also have used 2 to 4 times the compute. Full record: `docs/programme-plan.md`, Phase 1 item 1. The exam boards are spent and have not been re-run, so there is no held-out result for the current code.

### Early PCBench sample (`v1.6`–`v1.7`, pre-portfolio baseline)

- 24-board development sample drawn from the 59-board PCBench corpus (`AUTO` mode, default `In1.Cu` ban): **23 of 24** boards routed to 0 unconnected items, with 1 router-added copper-clearance violation across the 23 completed boards.

### `dataset-v3` corpus (`v1.8`, layer-law ablation)

- **139** public KiCad boards (`dataset-v3/`, manifests and submission drivers in-repo). The **432** backend runs cover the 90 training boards only; 49 were held out.
- Boards that reached 0 unconnected: 22 of 36 two-layer boards, and 21 (Variant A) and 22 (Variant B) of 54 multilayer boards.
- On those boards, median wirelength against the original human routing was **0.91×** (two-layer) and **0.83×** (multilayer); median via count was **0.78×** and **0.74×–0.81×**. These describe the boards that finished, which tend to be the easier ones. (Recomputed from `dataset-v3/dataset.json` on 2026-12-26; this page used to quote 0.83× for all boards and 1.0×–1.1× for vias.)
- Layer law, on the 54 multilayer boards: always using Variant A left 334 unconnected, always B 340, and the better of the two per board 290. The shipped rule (`layer_law_policy=auto`: B first, then A if signal nets stay split) comes to **309**, which closes 25 of the 44-connection gap. That figure is **simulated** from the A and B runs; the rule itself never fired on a backend job in this dataset (#8).
- Net ordering was **not measured**. The ordering setting did not reach the backend, so those arms were repeat runs of one configuration (#8, `CHANGELOG.md` v1.8.1).

### Tiered benchmark & `P2.0` fault census (`v1.9.5`–`v1.9.6`)

- Decomposing **60** production run ledgers at three gates (`base` → `routed` → `final`) showed **0 net router-added copper DRC violations** on completed bench boards — the raw copper violations (416 across 43 boards, led by `solder_mask_bridge` and `copper_edge_clearance`) were already present in the unrouted input placements.
- Scored against each board's own stripped input (`CP_delta`: 0 unconnected, 0 splits, and no increase in DRC faults over base), completion stands at **1.00 (easy)**, **1.00 (medium)**, and **0.90 (hard)**. *(The standalone tier-sweep harness with hash-cached prepared inputs is tracked for commit under `#62`.)*

### Known limitation

Congestion remains the hardest problem.

Several approaches were tested, including:

- ILP candidate selection
- Improved victim re-bridging
- Attempt ranking
- PathFinder-style negotiation routing

None showed measurable improvement on the remaining congestion-bound failures.

The project is a strong routing finisher and routing-repair system.

It is not a magic autorouter.

---

## Requirements

### Required

- KiCad 10
- Python 3
- `kicad-cli`

### For full-board routing

- TraceMaker 0.12.1

Place the binary in:

```
tracemaker/0.12.1/
```

inside the backend data directory.

The backend fetches TraceMaker from the configured URL (`TRACEMAKER_URL` or the `tracemaker.url` config) -- on first startup and via its update endpoint -- and installs it only after a sha256 check against the recorded hash for that version (first use of a new version is trust-on-first-use). A local file path or `file://` URL can be configured instead of a download.

For the best results, use the forked TraceMaker from https://github.com/kaushikray2/TraceMaker -- that fork is the engine this plugin is developed and tested against.

#### Upgrading the engine

Each backend release pins one TraceMaker build by archive sha256. The engine's version string does **not** change between builds -- two different builds both report `0.12.1` -- so the pin, not the version, is what identifies the build a release runs.

When you upgrade the backend, the download URL has to move with the pin: set `TRACEMAKER_URL` to the new release's archive. The build pinned by the current source is `https://github.com/kaushikray2/TraceMaker/releases/download/phase-4-end/tracemaker-0.12.1-linux-x86_64.tar.gz`. If the URL still points at the previous release's archive, the old engine is re-installed on every restart and the pinned build is never installed. The startup log prints `TraceMaker bootstrap: installed 0.12.1` either way, because that line names the version, not the build.

To confirm an upgrade worked, check `/health`: `tracemaker_provenance` shows the installed build's tag and commit, and `engine_pin_missing` is `false`. If the pinned build is not installed, the backend logs a `TraceMaker WARNING: the pinned engine build is NOT installed` line at startup, `/health` reports `engine_pin_missing: true`, and both web UIs show a warning banner. The backend keeps running with the installed engine in that state -- the warning exists so a missed upgrade does not look like a success.

### For AI mode

Any OpenAI-compatible API endpoint.

AUTO mode does not require an LLM.

On a shared backend, LLM jobs use the endpoint and key saved in the
backend's settings, so they are off by default: an admin turns them
on with "Allow LLM jobs" in the web UI's Settings
(`routing.allow_llm_jobs`). Until then a job that asks for LLM mode
is refused with a 403. A backend whose saved default mode was
already LLM keeps it on after the upgrade.

### Backend

Either:

- Docker (recommended)
- A Linux host with KiCad 10 and Python 3 running `docker/server.py` directly (cancelling a job uses POSIX process groups, so Windows is not supported as a backend host; use Docker there)

---

## Installation

### Installing the KiCad plugin

Add the repository to KiCad's Plugin and Content Manager
(Preferences -> Plugin and Content Manager -> Manage Repositories)
by URL:

```
https://raw.githubusercontent.com/kaushikray2/kicad-ai-router/main/pcm-repo/repository.json
```

or download the package zip from this repository and install it
from the Plugin and Content Manager via "Install from File...":

```
pcm-repo/ai-router-1.13.0.zip
```

Configure the backend connection in:

```
~/.config/ai_router/config.json
```

#### Platform support

| | Backend runs | Local runs ("This computer") |
|---|---|---|
| Linux | Yes | Yes |
| Windows, macOS | Yes | Only with a TraceMaker program you built yourself: its releases are Linux builds |

Local runs use the Python and `kicad-cli` of the KiCad that opened
the plugin. Set the TraceMaker path in the dialog; there is no
default. macOS is untested.

#### Windows notes

- The PCM installs the package under your **Documents** folder:
  `Documents\KiCad\10.0\3rdparty\plugins\ca_siliconbrane_ai-router\`
  (the package folder is the package identifier with dots replaced
  by underscores).
- After installing or updating, **fully restart KiCad** -- the
  toolbar button and the Tools -> External Plugins entry appear
  only once the PCB Editor has restarted and re-scanned its
  plugins.
- Button still missing? Open the Python Console
  (Tools -> Scripting Console) in the PCB Editor and run
  `import ai_router`. If registration failed, the console shows
  `ai_router: plugin not registered (...)` -- the text in
  brackets names the module that failed to load.
- The configuration file on Windows is
  `%USERPROFILE%\.config\ai_router\config.json`.
- **v1.11.5 and earlier:** the PCM package was built without the
  entry point KiCad's plugin loader looks for, so a PCM install
  was never discovered (fixed in v1.11.6 -- update if you can).
  If you are stuck on 1.11.5, copy the `ai_router` folder from
  the installed package (path above) into
  `Documents\KiCad\10.0\scripting\plugins\ai_router\` and
  restart KiCad; remove that copy once you update past 1.11.5.

---

### Starting the backend

```bash
cd docker
docker build -f Dockerfile -t ai-router-backend ..
docker run -d -p 127.0.0.1:8731:8731 -v $PWD/data:/data ai-router-backend
```

#### The KiCad base image

The backend image does not install KiCad itself. It builds
`FROM` a base image we publish -- Ubuntu 24.04 plus the pinned
KiCad packages and the backend apt/Python dependencies
(`docker/Dockerfile.kicad-base`) -- referenced in
`docker/Dockerfile` by tag and digest:

```
ghcr.io/kaushikray2/ai-router-kicad-base:<kicad-version>-<n>@sha256:<digest>
```

Builds therefore never touch the KiCad PPA. That matters
because the PPA keeps only the newest patch release: when
10.0.9 superseded 10.0.8, the exact pin in the old build
stopped installing and every CI image build failed (#356).
A floating pin is not the answer either -- `kicad-cli` DRC is
the gate, so the judge must never move silently. Every job
run record (`status.json`) names the base it ran under as
`kicad_base_image`, next to `kicad_cli`.

The base image redistributes KiCad binaries (KiCad is
GPL-3.0-or-later). The corresponding source is the KiCad
source repository (https://gitlab.com/kicad/code/kicad) and
the source packages of the KiCad 10.0 PPA the image
installs from (`ppa:kicad/kicad-10.0-releases`,
https://launchpad.net/~kicad/+archive/ubuntu/kicad-10.0-releases).
The same note ships in the image at
`/usr/share/doc/ai-router-kicad-base/KICAD-SOURCE.txt` and
in the `ca.siliconbrane.kicad.source` image label.

The base is published manually, never automatically: the
"KiCad base image" workflow (`workflow_dispatch`) builds
`docker/Dockerfile.kicad-base` and pushes the tag. Until the
first publish lands (or for an offline build), build the base
locally and substitute it -- CI does exactly this as a
bootstrap:

```bash
docker build -f docker/Dockerfile.kicad-base -t ghcr.io/kaushikray2/ai-router-kicad-base:10.0.9-1 .
docker build -f docker/Dockerfile --build-arg KICAD_BASE_IMAGE=ghcr.io/kaushikray2/ai-router-kicad-base:10.0.9-1 -t ai-router-backend .
```

**A deliberate KiCad bump** is its own PR, in this order:

1. Update the KiCad pins in `docker/Dockerfile.kicad-base`
   and the `<n>` in its tag (and in the default tag of the
   publish workflow).
2. Dispatch the "KiCad base image" workflow to publish the
   new base; note the digest it reports.
3. Move the digest pin in `docker/Dockerfile` to the
   published digest.
4. Repeat the #356 gate check under the new KiCad: the four
   delivered boards (mapone, hbridge, co2mon, vumeter)
   re-gated, plus one mapone AUTO run end to end. The gate
   records must match the old KiCad exactly; if any count
   moves, stop -- do not merge.

On first startup the backend creates:

- Configuration files
- Authentication token
- Runtime directories

#### Data directory ownership

The server runs as a fixed user, `airuser`, uid **1001** --
never as root. `/data` is a host directory bind-mounted into
the container, and on a fresh deployment it is typically owned
by root or by your host user, which the server could not
write. The image's entrypoint handles this: the container
starts as root, the entrypoint chowns `/data` and the subtrees
the server itself uses (`config`, `runs`, `logs`, `tracemaker`,
`selftest`) that are not already owned by uid 1001 -- anything
else mounted there is logged and left untouched -- then drops
to uid 1001
and starts the server. A fresh data directory therefore works
on first start with no manual step. (If you run the image
with your own `--user`, the entrypoint cannot chown; run
`sudo chown -R 1001:1001 <data dir>` on the host once instead.)

The backend also includes built-in self-tests using public sample boards.

Tests can be run through:

- The status page
- `POST /api/selftest/run`

#### Time limits and best-so-far results

Backend routing runs are not all-or-nothing. While a job runs,
the result artifact (`result.kicad_pcb` in the job's run
directory, served at `GET /api/runs/<id>/result`) is rewritten
whenever a finished pass or portfolio variant beats the best
gate key seen so far, and every write is atomic (written beside
the target, then renamed over it), so the file is always a
complete, gate-checkable board. Killing a job, cancelling it,
or losing the runner at any point leaves the best routing found
so far as the artifact instead of nothing.

A run can also be time-boxed with the routing setting
`time_limit_s` (seconds, `0` = no limit -- the default; settable
in the backend's `config.json` routing section, via
`POST /api/config`, or as a per-job override). At job start the
limit is converted once into a single absolute deadline -- one
point in time, shared by every worker in the run (the pipeline,
its worker subprocesses and the portfolio race legs all compare
against the same instant). When the deadline passes, no new
work starts: the run finishes with the best board so far. A
result the deadline actually truncated is labelled in the job
status (`deadline_hit` / `nondeterministic`) -- how much routing
got done by then depends on machine speed. A deadline that
never binds changes nothing and labels nothing, and
deadline-free runs keep the usual determinism contract.

#### Engine memory

The routing engine can remember connections that failed in earlier
runs and route them first next time. It is **off by default**, so a
board does not come out differently because of what was routed before
it. Turn it on with *Engine memory* in the plugin or on the backend's
settings page (`engine_memory`, also a per-job override); it is never
used in a Reproducible run. The job's `status.json` says what
happened in `engine_memory`: `off`, `used`, `not_confirmed` (on, but
the engine left no trace of using it) or `null` (no engine run).

#### Memory limit

The compose service carries a container memory limit,
`mem_limit: ${AIR_MEM_LIMIT:-24g}` -- override it in the
environment (`AIR_MEM_LIMIT=32g docker compose up -d`). The
limit covers the whole container: the HTTP server plus every
job worker it spawns. It exists so a memory runaway kills a
job, not the host; a job that hits it is marked `error` and
the server keeps serving.

Size the limit from the per-job peak, times the concurrency
you configure. Measured on the largest board ever submitted
to the production backend (10,113,374 bytes,
`e3w2q_Kasumigasane-keypad__0.kicad_pcb`), a full AUTO job at
`max_concurrent_jobs` 1 peaked at 22,030,303,232 bytes
(~20.5 GiB, the container cgroup's `memory.peak` on a scratch
backend; the idle server is ~80 MB). The 24g default covers
that board class at concurrency 1 with about 3.5 GiB of
headroom. Ordinary boards are smaller (the largest engine
peak observed on the dev set is ~5.1 GiB), but size from
the largest board you actually route -- and multiply the
per-job figure by
`max_concurrent_jobs` (config `max_concurrent_jobs`, clamped
to a ceiling of 64): the worst case is one peak per concurrent
job.

One stage deserves its own warning: AUTO *can* reach the
finisher's ladder. After the route passes, `run_auto` calls
`tool_finish_leg` for every still-split signal net (up to
`finish_signal_cap`, default 8), and `cmd_finish_leg` runs the
`finish_attempt` ladder -- so a job's peak is not bounded by
the routing passes alone. That ladder has peaked at 14.3 GB
on a single gate board in engine testing -- one reason the
per-job figure to size from is the measured whole-job peak,
not a routing-pass number.

---

## Backend web UI & accounts

The backend serves its operator UI at `/` (the pre-accounts
single-page UI remains available at `/legacy` for this release).
The UI is served entirely by the backend itself -- vendored
Bootstrap / Alpine.js / Chart.js, no CDN, no external requests --
and the backend stays Python-standard-library only.

**Accounts and roles.** Sign-in is by username + password
(scrypt password hashes, server-side sessions, login throttling
with lockout after repeated failures, an audit log at
`<data>/logs/audit.jsonl`). Roles:

| Role | Can |
|---|---|
| viewer | read everything: jobs, gate results, logs, downloads |
| operator | viewer + submit/cancel jobs, run the self-test, edit routing and LLM settings |
| admin | operator + TraceMaker select/update, record baselines, users, sessions, API-token rotation, allowed hosts, security settings, allowing LLM jobs |

A job may override only these settings: `mode`, `max_passes`,
`no_tracks_on`, `layer_cost`, `strip_existing`, `max_tool_calls`,
`deterministic`, `route_open_only`,
`pair_negotiate`, `engine_memory`, `engineered_nets` and `time_limit_s`. `POST /api/runs` refuses any
other key with a 400 that names it; everything else comes from the
backend's own settings. A placement job (`POST /api/place`) takes only
`keep` (parts that stay), `scratch`, `both_sides`, `tries` (1 to 24, default 10), `full_min` (minutes
for routing the best tries fully, 0 to 1440, default 0: off), `seed` (the
number of the first try; another number, another placement), `fix_parts` (draw
missing courtyards on the new board), `leave_out` (parts not to place) and `sizes`
(the body of parts whose footprint does not show it, in mm:
`{"SW1": [15.6, 15.6]}`, or with its middle seen from the footprint's origin,
`[width, height, x, y]`); its report is
at `GET /api/runs/<id>/place`, and the placement without its tracks at
`GET /api/runs/<id>/unrouted`. A job whose parts do not pass the parts check
ends with an error that names them. The backend has no schematic, so it does
not compare the symbols; the plugin window does that before it sends the job.

The plugin is unaffected on the routes it uses -- but the
token is no longer an admin credential (#310).
`Authorization: Bearer <auth_token>` is scoped to the plugin's
own surface -- `/health`, `/api/runs*` and `/api/place` --
and is refused (403) on everything else: users, sessions,
API-token rotation, the audit log, the config and TraceMaker
administration all require signing in as a user with the role
the route needs (admin for those). Scripts or tools that used
the shared token for admin actions must switch to an admin
sign-in; that break is deliberate -- the token ships in every
plugin install, so it must not be able to administer the
server.

**First admin -- pick one:**

- *Docker secret (recommended for compose):* set `AIR_ADMIN_USER`
  and `AIR_ADMIN_PASSWORD_FILE` (a file containing the password,
  e.g. a Docker secret mounted into the container). On a backend
  with no users yet, that admin is created at startup.
- *First-run setup page:* with no users configured, the UI shows
  a setup screen that asks for the backend `auth_token` (from
  `<data>/config/config.json`) as proof of host access, then
  creates the first administrator.
- *Recovery CLI* (works any time, from the host):
  `docker exec -u airuser ai-router-backend python3 /opt/ai-router/server.py user add|passwd|list|disable <name>`
  -- the password is read from the terminal, never from argv. The CLI also drops to uid 1001 itself when started as root, so users.json always stays readable by the server.

Admins manage users, sessions and the API token from the
**Security** page; an admin-created or admin-reset account must
change its password at first sign-in.

**Legacy token sign-in.** The old shared-token sign-in
(`POST /login`, the `air_token` cookie) works only while no
user accounts exist -- it is how the first admin is created
(that, or `/auth/setup` with the token). Once any account
exists the legacy sign-in is retired: `/login` refuses, the
`air_token` cookie no longer authenticates, and an explicit
`auth.legacy_token_login: true` is ignored; the Security
settings show the toggle as unavailable, with the reason.
Before accounts exist, `auth.legacy_token_login` still
controls it (default on). Retiring it does not affect the
plugin's Bearer token.

**HTTPS (optional).** `docker/docker-compose.https.yaml` adds a
Caddy 2 container (Apache-2.0, a separate program) that
terminates TLS in front of the backend:

```bash
cd docker
AIR_TLS_SITE=router.lan docker compose -f docker-compose.yaml -f docker-compose.https.yaml up -d
```

Caddy issues an internal-CA certificate for `AIR_TLS_SITE`
(default `localhost`); clients must trust Caddy's root CA from
the `caddy_data` volume (`caddy/pki/authorities/local/root.crt`).
For a public DNS name, remove `tls internal` from
`docker/Caddyfile` and Caddy will fetch a public ACME
certificate instead. Behind the proxy, set
`auth.trust_proxy: true` and `auth.cookie_secure: true` in the
backend config (Security page or `config.json`) so the backend
honours `X-Forwarded-Proto`, uses `X-Forwarded-For` for login
throttling and audit, and marks session cookies `Secure`.
Also add the site name itself (`router.lan` in this example) to
**Allowed hosts** on the Security page: Caddy forwards the
original `Host` header, and the backend rejects any host that is
neither one of its own addresses nor an allowed host (403).
The backend's own port stays published on loopback only
(127.0.0.1:8731), so a plugin on the host can keep using it
directly. A plugin going through Caddy uses the site's address as its
Backend URL (`https://router.lan`). Up to v1.12.5 the plugin refuses a
URL without a port, so write `https://router.lan:443` there.

**End-to-end UI tests** (development only, Playwright; not part
of the shipped image): `python3 tests/e2e/run_e2e.py` -- see
`tests/e2e/README.md`. Screenshots of every view in light and
dark mode live in `docs/ui-screenshots/`.

## Repository layout

```text
ai_router/                the KiCad plugin and the routing pipeline
├── ai_router_plugin.py   KiCad entry point
├── dialog.py, ui_model.py
├── intent.py, intent_model.py, intent_dialog.py   design intent and its wizard
├── kicad_writer.py       writes the intent into KiCad's own rules
├── rolecheck.py          checks what KiCad cannot
├── backend_client.py     talks to a remote backend
├── orchestrator.py       AUTO and LLM strategy
├── pipeline.py           routing stages and the gate
├── engine_run.py         TraceMaker command lines and results
├── worker.py             geometry tools (run under pcbnew)
├── astar_kernel.py       loads the native A* kernel
└── config.py             settings and defaults

native/                   C++ source of the A* kernel
docker/                   backend: server.py, run_job.py, auth.py,
                          job_policy.py, web/ (UI), selftest/,
                          Dockerfile, compose files
bench_harness/            A/B measurement harness
tests/                    test suite; tests/e2e/ is the browser suite
dataset-v1/ -v2/ -v3/     benchmark manifests and results
docs/                     programme plan and records
pcm-repo/                 published plugin package and its index
build_package.py          builds the package and the index
CHANGELOG.md
```

### Important files

**worker.py**

Contains the geometry tools that execute under KiCad's Python environment.

**pipeline.py**

Wraps routing and repair tools with gate validation.

**orchestrator.py**

Implements AUTO mode and LLM-assisted strategy selection.

**dataset-v1 / v2 / v3**

Benchmark datasets, runners and result archives used during development.

**CHANGELOG.md**

The full engineering history of the project, including failed experiments, discarded ideas and the data that led to design decisions.

---

## Philosophy

Most AI routing projects start by asking:

> Can an LLM route a PCB?

This project asks a different question:

> Can a deterministic router become better if an LLM only decides what to try next?

Everything in this repository follows that idea.

The AI is optional.

The geometry is deterministic.

Verification is mandatory.

---

## Appendix: design notes from the development record

*(Moved verbatim from CHANGELOG.md on 2026-11-25, #149 D10 -- the changelog keeps versions and dated records only.)*


Routes a board from inside KiCad using the measured hybrid procedure:
an LLM (any OpenAI-compatible endpoint) makes **strategy** decisions only,
while deterministic tools do all geometry — TraceMaker for full-board
passes, a scripted grid-A* finisher for stuck legs, a connectivity-probe
stitcher for GND pour islands, and `kicad-cli` DRC as the only gate.

This is the pipeline validated by hand on the in-house board (Rev K → K2 → K3
→ in-place finish: 0 unconnected), packaged as a plugin. The LLM never
emits coordinates or traces; every effective experiment showed that path
is a dead end, and every fix moved the design back toward this split.

## Install

Copy the `ai_router/` folder into KiCad's scripting plugins directory:

    ~/.local/share/kicad/10.0/scripting/plugins/ai_router/

Restart KiCad (or refresh external plugins). The plugin appears as
**AI Router (LLM orchestrator)** with a toolbar button.

## Use

1. Open the board in Pcbnew, save it, launch the plugin.
2. Configure: endpoint, model, API key (if the endpoint needs one),
   TraceMaker binary path, mode, max passes, banned layers.
   Defaults point at the home large backend host llama.cpp server
   (`http://backend host:8080/v1`, `qwen3-coder-30b`).
3. Run. The plugin works on **copies** in an `ai-route-<timestamp>/`
   folder next to your board — your open board is never modified.
   A `ledger.json` in that folder records every step.
4. When it finishes, "Open result board" loads `final.kicad_pcb`.

## Modes

- **llm** — the model drives the tool loop under a written playbook
  (orient → route with protected first-nets → gate → promote casualties →
  finish stuck legs in place → stitch pour islands → done). If the
  endpoint errors, the run falls back to AUTO for the remainder.
- **auto** — the same playbook as deterministic rules, no model needed.

Endpoints without native tool calling are handled by a JSON-action
fallback parser (the model answers with `{"tool": ..., "args": ...}`).

## Tools the orchestrator can call

| tool | what it does |
|---|---|
| `board_summary` | nets, pad counts, split nets via KiCad connectivity |
| `scorecard` | worst decoupling caps by distance to nearest same-net pad |
| `route` | one TraceMaker pass (layer law enforced by `--no-tracks-on`) |
| `gate` | `kicad-cli pcb drc --refill-zones`; unconnected decomposed into pour vs signal |
| `finish_leg` | grid-A* finisher for one net; single-net displacement + re-bridge when blocked; planner clearance = board rule + margin |
| `stitch_gnd` | probes every GND pad's connectivity cluster; one stitch via per floating island, verified by re-probe |
| `done` | end the run |

## Rules baked in (measured, not guessed)

- **Refill before every save.** Zone fills are stored polygons; any layout
  change leaves them stale and the GUI shows pours flowing over new
  traces. Strip, every route pass, and finalize all refill first.
- **Layer law by construction:** In1.Cu (GND plane) is never routed;
  In2.Cu (power plane) banned by default (configurable).
- **First-net protection does not bind between first nets** — a protected
  net can still be ripped by another protected net; that is what
  `finish_leg` exists for.
- **Pour items ≠ signal failures.** Judge a pass by split signal nets;
  pour fragmentation is closed at the end by stitching.
- The gate (KiCad DRC after refill) is the only verdict — never the
  router's own counts.

## Honest limits

- TraceMaker is a heuristic search: identical inputs vary run to run
  (measured 5–9 unconnected across equivalent passes). The triage loop +
  finisher absorb that variance; a single pass guarantees nothing.
- A 30B local model's judgment is the weak link. The deterministic tools
  carry correctness; AUTO mode is the safety net and the baseline.
- `finish_leg` handles one missing leg of one net per call and displaces
  at most one net. Boards needing multi-net surgery still need a human.


## License

GPL-3.0-or-later.

Copyright (c) 2026 SiliconBrane Inc.

The sample boards included in `docker/selftest/` are public open-hardware designs and remain covered by their respective licenses.
