# KiCad 11 readiness: where `pcbnew` is used, and what replaces it

Phase 7 of the [programme plan](programme-plan.md), step "inventory first".
Written 2026-12-29 against v1.13.0 (`69d3c4e`). `tests/test_kicad11_inventory.py`
fails when a module starts or stops using `pcbnew`, or a worker command is
missing here, so this page stays true.

## What changes

| Fact | Source |
|---|---|
| The `pcbnew` Python module is gone in KiCad 11. It is deprecated since 9.0. | [KiCad developer docs](https://dev-docs.kicad.org/en/apis-and-binding/pcbnew/index.html), [kicad-python](https://pypi.org/project/kicad-python/) |
| Its successor, the IPC API, talks to a KiCad that is running. KiCad 9 and 10 need the window open; KiCad 11 also has `kicad-cli api-server [--socket PATH] FILE`, which needs none. | [Add-on developer docs](https://dev-docs.kicad.org/en/apis-and-binding/ipc-api/for-addon-developers/index.html), [CLI docs (10.99)](https://docs.kicad.org/master/en/cli/cli.html) |
| KiCad plans no library that reads boards without a running KiCad. | Add-on developer docs |
| kicad-python 0.9.3 (1 Dec 2026) lists reading and changing tracks, vias, pads, zones and shapes, zone refill, save, pad outlines, connected items, design rules, collision checks (11 only) and "focus on items". It lists no DRC, no ratsnest and no Specctra session import. | [Board reference](https://docs.kicad.org/kicad-python-main/board.html) |
| 11.0.0-rc1 is out (official image `kicad/kicad:11.0.0-rc1`, 19 Dec 2026); 11.0 is expected between late January and February 2027. | [Docker Hub](https://hub.docker.com/r/kicad/kicad/tags); the date is from user reports, [discussion 682](https://github.com/mixelpixx/KiCAD-MCP-Server/discussions/682) |

## Seen on KiCad 11.0.0-rc1

Run 2026-12-29 in that image (`sha256:3e26f467...`, 22 development boards,
compared with KiCad 10.0.9):

- **No `pcbnew` module**, and no kicad-python, numpy or wxPython either.
- **Unconnected items are the same on all 22 boards**, and so is every
  violation on 14. The other eight differ mostly in silkscreen, text and line
  width checks; e3w2q has 20 solder mask bridges fewer.
- **Zone fills** agree to 0.01 mm² on 19 boards. harmalkar differs by
  1.6 mm², and one zone each on sfast (119 mm²) and zl2brg (61 mm²) is filled
  differently.
- **The file format changed** (version 20261031). A footprint has no `(at x y
  angle)` any more but `(transform (translate x y) (rotate angle) (scale 1 1))`.
  `kicad_text.py` reads both and refuses a form it does not know. **The pinned
  TraceMaker does not read it, says nothing, and routes with the parts in the
  wrong places** (tried on ondras). Nothing we ship today can hand it such a
  file, because KiCad 10 does not open one.
- **`kicad-cli pcb downgrade --target 10.0` gives KiCad 10 its board back.** On
  all 22 boards every part and pad is unchanged, KiCad 10's DRC finds exactly
  the same (each kind of violation, unconnected items), the net classes are the
  same, and on ondras TraceMaker's search was the same to the last step.
- `kicad-cli pcb export specctra` exists; importing a session does not. Its
  files differ from KiCad 10's and have not been given to Freerouting yet.
- Not tried: `api-server`, which needs kicad-python; boards that use features
  new in KiCad 11, which `downgrade` drops only with `--force`.

## Where we use it

| Module | Use | Plan |
|---|---|---|
| `worker.py` | everything the finishers, repairs and measurements do (47 names of the module, 126 kinds of call on its objects) | see the next table |
| `ai_router_plugin.py` | the toolbar button (`ActionPlugin`) and the open board's path | **port**: an IPC plugin (`plugin.json`) starts the same window as its own program |
| `markings_dialog.py` | moves the editor's view to a finding | **port**: `focus_on_items` |
| `bench.py`, `dataset-v3/filter_and_baseline.py` | measurement scripts, not shipped | port with the worker |
| `board_facts.py`, `board_index.py`, `suggest.py` | reading nets, parts, layers and zones for the windows | **done**: `kicad_text.py` reads the file |

`dialog.py` and the wizards use wx only. `pipeline.py` never imports it; it
starts `worker.py` as a child with KiCad's Python (`kicad_tools.python_exe`).

## The worker's commands

*Fill* = needs zones filled; *joined* = asks KiCad what is connected.

| Command | Needs | Class | Replacement |
|---|---|---|---|
| `stackup`, `size_census`, `scorecard`, `design_fingerprint`, `auditgeom` | reading | port | board file |
| `strip`, `lock_all`, `lock_window`, `restore_locks`, `audit_zones` | reading, writing | port | edits to the board file, like `kicad_writer.py` |
| `hvgeom`, `rfgeom`, `powergeom` | fill | port | fill, then board file |
| `summary`, `skeleton` | fill, joined | port | fill, then board file and our own connectivity |
| `power_widen`, `power_vias`, `smooth`, `meander`, `rf_vias`, `rf_fence` | fill, writing | port | as above, plus edits |
| `finish_leg`, `finish_probe`, `finish_attempt`, `finish_attempt_once`, `long_leg`, `long_attempt`, `heal`, `heal_attempt`, `stitch`, `fix_violations`, `prune` | fill and joined, over and over in one run | port, or **engine** where Phase 4's comparison prefers it | as above; the fill must be quick |
| `refill` | fill | **kicad-cli** | `pcb drc --refill-zones --save-board` |
| `freeroute` | Specctra export and import | **kicad-cli** (export), own reader (import) | `pcb export specctra`; KiCad 11 has no import |
| `krt_route` | copies nets and layer bans into zones, fill | port | edits to the board file |
| `ilp_repair` | fill, joined | **retire** | already out of AUTO (Phase 1 step 5); owner decides on removal |

`worker.py` loads a board in 42 places, saves in 23, refills zones in 46 and
rebuilds the connectivity in 29.

## Measured: zone fill without `pcbnew`

22 development boards, KiCad 10.0.8, Windows: `kicad-cli pcb drc
--refill-zones --save-board` gives **the same filled polygons, point for
point, as the worker's own refill in every zone of every board** (81 zones on
17 boards; five boards have none).

It is slower, because each call starts KiCad and runs the whole DRC. Linux,
KiCad 10.0.9, four spare threads:

| Board | in-process: load + fill | `kicad-cli` |
|---|---|---|
| SK21 | 0.3 s | 1.3 s |
| zl2brg | 0.7 s | 2.0 s |
| e3w2q | 2.5 s | 20 s |

On Windows, four at a time, a call took 18 to 77 s. So it can take over the
single refills, not the ones inside repair loops: those need KiCad 11's
api-server, which keeps the board open. Its speed is not known yet.

## Recommended route

**First, the bridge.** Only what runs in the user's KiCad has to work without
`pcbnew` on the day KiCad 11 comes out. The backend can stay on KiCad 10:

1. **The window as an IPC plugin.** KiCad 9 and 10 can run those too, so one
   package can serve both.
2. On KiCad 11 it makes a KiCad 10 copy with `kicad-cli pcb downgrade` and
   sends that to the backend, whose worker, KiCad and TraceMaker are unchanged.
   KiCad 11 opens the result as it opens any older board. A board that cannot
   be converted without loss is refused, with KiCad's own list of what is in
   the way.
3. Routing on the user's own computer with only KiCad 11 there is not possible
   yet, and the window says so.

**Then, the port,** without the date pressing:

4. **TraceMaker reads and writes the new file format**, and refuses one newer
   than it knows.
5. **One board module of our own** that reads and writes the file and offers
   the calls the worker uses, proven on KiCad 10: same board, same command,
   same answer from both. The three small readers were moved this way.
6. **Connectivity of our own** on that module, checked against KiCad's
   unconnected items.
7. **One place that fills zones:** `pcbnew` on KiCad 10, api-server on
   KiCad 11, `kicad-cli` when neither is there.

The alternative, kicad-python everywhere in the worker, needs a KiCad process
for every parallel repair.

## Not known yet

- Refill speed and stability of the api-server, several side by side.
- Which Python an IPC plugin runs with on each system, and how it gets
  wxPython.
- What changes between rc1 and 11.0.
