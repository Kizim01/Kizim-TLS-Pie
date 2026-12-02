# TLS-Pie / Kizim Robotics — project context

> **This is the short handbook: how things stand now.** Streamlined 2026-09-23 from a
> 917 KB, 12,300-line pass-by-pass diary. The diary is preserved verbatim at
> [`docs/PROJECT_HISTORY.md`](docs/PROJECT_HISTORY.md). Code comments that cite
> "PROJECT_CONTEXT, Nth pass" point there — search it for `Nth pass`.
>
> **Keep this file short.** Update the sections in place; do not append a diary. A pass
> that needs a long write-up goes at the end of `docs/PROJECT_HISTORY.md`, with one line
> here under "Recent changes".

---

## ▶ Restart here (2026-12-02)

- **2026-12-02:** this handbook replaced the 917 KB diary (`4558c36`). The **E57 export was built, tested and then PARKED** by the operator: it lives on branch `park/e57-export` (`0c9a107`, pushed; reversion-audited, five breaks each caught by name), is **not on main and not in the exes**, and `pye57` is installed in the dev `.venv` only. See [Open items](#open-items) for the plan agreed from the operator's two briefs.
- **Exes** are unchanged since 2026-09-23.
- **Commits before that** (all on `origin/main`, github.com/Kizim01/Kizim-TLS-Pie; exes rebuilt and verified after each):
  - `39d5c2f` makes the export cut walk 12× faster, and `.laz` files are compressed again.
  - `b5327a4` runs the merge on 4 threads and adds **Export for SketchUp**.
  - `e6baddd` makes Export for SketchUp follow the clip box.
  - `b5e062a` adds the restart note and `windows-converter/tools/`.
- **Suite:** 2260 passed, 0 failed. Run it as `PYTHONUTF8=1 .venv\Scripts\python.exe test_tlsconvert.py` from `windows-converter\`. Without UTF-8 mode, a node harness's output fails to decode and the run crashes.
- **Open, in the operator's order:** see [Open items](#open-items).

---

## What the project is

- A terrestrial lidar scanner: a **Velodyne VLP-16** puck mounted on its side on a stepper pan head.
- A **Raspberry Pi 4B** runs the motor and the capture, and nothing else. It is headless and driven from a phone web panel.
- Captures (`.pcap` + `.json` sidecar + optional `.jpg` 360 photo) go to a **Windows workstation**. There the Python/numpy converter and **TLS-Pie Studio** decode, colour, align, clean and export them to LAS/LAZ/PLY/DXF for SketchUp (Trimble Scan Essentials) and 3ds Max.
- The wider company concept is an autonomous lidar-mapping swarm; see `FUNDING_CONCEPT_NOTE.md` and `PITCH_DECK_OUTLINE.md`.
- `AI_HANDOFF_CHANGELOG.md`, `START_HERE.md`, `SETUP_PACKAGE_18.07.26`, `MicroView_Setup_Package` and the Rev 1.0 schematic describe the **old MicroView architecture**. They are stale.

---

## The rig (hardware)

### Architecture
- The Pi 4B runs the motor and the capture in one process: `tls_scan.py`, plus `tls_stepper.py` (pigpio DMA `wave_chain`).
- The MicroView, level shifter U2, handshake lines and buttons SW1–5 are **gone**. The MicroView pin table in the history is reference only.
- The web panel is `http://<pi>:8080/`, served by `tls_web.py`: stdlib only, a daemon thread in `tls_scan.py`, one shared abort path. Status is also written to `/tmp/tlspie/VLPrecord.status`.
- The scanner refuses to start if port 8080 can't bind. `--no-web` without `--scan` is refused.
- The local screen is a 5.5" Waveshare HDMI AMOLED (1080×1920 portrait). `tls-kiosk.service` runs `cage` + chromium on `localhost:8080`, the same app the phone gets.
- Boot runs black → intro video (mpv `--hwdec=no`) → panel, in about 6.4 s. Trace it with `TLSPIE_KIOSK_TRACE=1`.

### Pins (BCM, env-overridable)
- STEP is GPIO19 (hdr 35), DIR is GPIO26 (37) and ENABLE is GPIO13 (33), each through a 1 kΩ series resistor.
- A 10 kΩ ENABLE pull-up goes to the driver's VCC, on the driver side of the 1 kΩ.
- DS3231 RTC on I²C GPIO2/3:
  - Vin goes to **3V3** (pin 1). Address `0x68`, driver `rtc-ds1307`.
  - `fake-hwclock` is removed and `i2c-dev` is in `/etc/modules`.
- Free: GPIO5, 6, 12, 17, 22, 27, and SPI0 (GPIO7–11).

### Drivetrain and scan
- Motor: NEMA 17, 1.8°, 2 A. Gearing is 50:1 with 1/16 microstepping on a Big Easy Driver (A4983).
- **`STEPS_PER_REV = 160000`**, measured in both directions. The 320k and 640k figures in old notes are wrong.
- `CUR ADJ PWR` was turned 1/8 turn **down**, and every speed is now silent. Don't touch it. If it gets disturbed, turn it down until the head falls short of 360°, then back off.
- Profiles:

  | Profile | Sweep | Speed | Time | Where it ends |
  |---|---|---|---|---|
  | `slow` | 378° | 1°/s | 6.3 min | where it finishes |
  | `fast` "Quick" | 378° | 2°/s | ~3¼ min | where it finishes |
  | `rapid` "180° Rapid" | 190.8° | 2°/s | ~1¾ min | walks back its 10.8° overlap (4,800 steps) and ends at 180 |

  `park_deg(profile) = sweep_deg − return_deg`. A 180° pan is still a complete dome, because the sideways fan is a full vertical circle.
- There is no return leg. The panel's **Restart** walks the head back; `TLSPIE_RETURN_DEG_PER_S` governs only that.
- Head position persists in `~/TLS-Pie/head_position.json` (`{steps, known, provenance}`), with atomic writes.
- STOP during a sweep:
  - deletes only this scan's capture and sidecar, then returns the head to where the scan started;
  - a second STOP halts the return and reports how many degrees short it stopped;
  - `request_stop` answers 409 when idle.
- Watchdog: a move taking longer than `expected × 1.25 + 3 s` raises `MoveOverran`. It runs on the monotonic clock. The pan track stays on the wall clock because tcpdump stamps with it, and a clock step is recorded in `sweep.clock_step_s`.
- `tls_pitchcheck.collect()` refuses a sweep under 270°.

### Mount geometry
- `MOUNT_ROLL_DEG = +90`. `MOUNT_PITCH_DEG = 8.4` (±0.2°) is the fan's zero; re-measure it if the puck is ever unbolted (`tls_pitchcheck.py SCAN.pcap 0 4 8.4 12`).
- The corrected decode (see [Decode](#decode)) adds +0.27, for an effective pitch of **8.67**.
- The rig is **height-agnostic**: there is no instrument-height input. `LEVER_Z_M` is the offset from the pan axis.
- The camera sits about 0.10 m above the lidar centre.

### Power
- The pack is **4S3P** (12 cells, ~9 Ah / 130 Wh, ~5 h runtime at ~26 W), on a Cricklewood `BMS4S` (common port, no `C-` pad). The star point is `BMS P−`, and exactly one wire touches `B−`.
- The motor is fed from the switched pack directly. **U6 is deleted**; don't re-add it.
- The VLP-16 takes raw pack voltage (≤16.8 V, in spec). It needs up to 3 A at spin-up. F1 is 6 A.
- `S1` is the main switch and the e-stop, a closed decision. `S1` and `S2` are in parallel off the fused node, so "all off" means both.
- Charge chain: USB-C PD trigger at **20 V** (DIP labelled) → `BCD5A` buck at 16.8 V / 1.5 A → `S3` charge isolate.
  - Charge with S1 and S2 open, from a floating supply.
  - **Open S3 when the charge ends**, until D1 is fitted.
  - 16.68 V after charging is normal relaxation; don't trim it up.

### Network and storage
- `eth0` → puck: Pi `192.168.1.100`, puck `192.168.1.201`. Data arrives on `:2368` (753 pkt/s), position on `:8308`. Product `0x22`, **Strongest** return mode `0x37`.
- `wlan0` joins the phone hotspot (`10.153.229.0/24`). Set it up with `setup_wifi.sh <SSID>`, which prompts for the password and refuses a 192.168.1.x clash.
- mDNS (`tlspie.local`) has worked on recent networks but not reliably on the hotspot; fall back to the IP.
- Scans go to USB `/media/tlsusb` if it's usable, otherwise to SD. The target is chosen once at PREFLIGHT and needs ≥1 GB free.
  - There's no automount: the panel has "Check for USB" and "Eject USB".
  - `.pcap`, `.cloud` and `.json` travel together.
  - Don't pull the stick mid-scan.
- tcpdump runs with `-Z root` unconditionally, because vfat and exFAT can't chown.

### Panel
- Scan buttons come from the served profile set.
- Stop, Restart head, Full screen, Add to Home screen.
- Shut down / Reboot: two taps with a 5 s arm; refused during a scan; USB is unmounted first.
- Scans card with a WebGL viewer and X/Y/Z/twist nudge, saved to the sidecar.
- The Pi builds only a ~150k-point preview `.cloud` (still block-azimuth decode). Full resolution is done on the workstation.

### Working with the Pi
- `ssh tlspie` (key `~/.ssh/tlspie_ed25519`). User `lipi`, project `~/TLS-Pie`. The service `tls-scan` runs as root.
- **The OS must be Bookworm**. Trixie has no `pigpiod`. In Imager it's under "Raspberry Pi OS (other)".
- Deploy with `python scratchpad\mos\deploy53.py <host>` (in the session scratchpad). It:
  - backs up to `~/TLS-Pie/.deploy-backup/<ts>` and copies only the files that differ;
  - verifies checksums and runs the 12 Pi suites (578 passed at the 2026-09-13 deploy);
  - restarts `tls-scan` only if everything is green and the scanner is idle.

  Manual fallback: `scp "Raspberry Pie4/TLS-Pie/"*.py tlspie:~/TLS-Pie/`, then `systemctl restart tls-scan`. Never `git pull` on the Pi.
- Bench order: `gpio_selftest.py`, then `tls_stepper.py --plan`, then `tls_scan.py --check`, then `--scan … --no-record`. For a demo without hardware: `systemd-run --unit=tls-demo … tls_scan.py --no-record`.
- Never scan from a foreground SSH session; use the unit. Stop `tls-scan` before `burst_probe.py`.

---

## The workstation (`windows-converter/`)

### Build, test, verify
- **Three exes**, always rebuilt together, because they share library code:
  - `TLS-Pie-Studio.exe`
  - `TLS-Pie-Converter.exe` (GUI)
  - `tlsconvert.exe` (console)
- Build with `.venv\Scripts\python.exe build_exe.py`. Edit `build_exe.py`, never the `.spec` files, which are output.
- **Build only with Studio closed** (0 processes, check `tasklist`) and no `.part` export growing. Otherwise you get `[WinError 5]`, and the old exe still passes selftest.
- A build packs the working tree, so build from a clean tree.
- After a build, verify:
  - `TLS-Pie-Studio.exe --selftest` returns 0 and reports edgechromium and the RTX 3050 Ti. This is the gate.
  - `tlsconvert.exe --gpu` returns 0. `tlsconvert.exe` has no `--selftest`, so rc=2 there is expected.
  - `check_build_carries.py` finds the new symbols. It reads the PyInstaller archive; a plain grep of the exe finds nothing because modules are compressed.
- The GPU engine is optional. `build_cuda_engine.py` builds a `cuda-engine\` folder (~180 MB) that sits beside the exes. CuPy is never in the exe. Install it for dev with `pip install "cupy-cuda13x[ctk]"`.
- Bundled: onnxruntime and `tlsconvert/models/xfeat_2048_512x1024.onnx`. The DISK/LightGlue model (58 MB) is gitignored and exported with fabio-sim/LightGlue-ONNX.
- Tests: `test_tlsconvert.py` (main suite) and `test_drawing.py` (DXF). The Pi suites are in `Raspberry Pie4/TLS-Pie/test_*.py`.
- Diagnostics are in `windows-converter/tools/` (see its README):
  - `su.py`, the SketchUp MCP client;
  - `prof.py`, the per-capture profiler;
  - `parity.py`, the old/new mask check;
  - `mbench.py`, the merge benchmark;
  - `grids.py`, the grid-size counter;
  - `bench.py`, the LAS/LAZ writer benchmark.
- Logs: `%LOCALAPPDATA%\TLS-Pie\studio.log`. Its `renderer:` line proves which GPU drew; SwiftShader means it fell back to software.
- **Machine:** Ryzen 7 6800HS (8 cores / 16 threads), 31 GB RAM, RTX 3050 Ti Laptop 4 GB. It is memory-bandwidth bound. `msedgewebview2.exe` is set to High performance; `desktop.prefer_fast_gpu()` rewrites that preference at every start.
- The Studio sets `OPENBLAS_NUM_THREADS=1` before numpy loads. OpenBLAS workers on short-lived HTTP threads crashed with 0xC0000005.

### Pipeline
- **Decode** (`decode.py`, `rig.py`): see [Decode](#decode). It takes an `xp` backend (NumPy or CuPy, float64, bit-identical).
- **Colour** (`colour.py`): the 360 photo `<stem>.jpg` sits beside `<stem>.pcap`.
  - The pose is yaw, pitch, roll, `camera_z` and the seat `camera_x/y` (±15 cm).
  - Colour is sampled after the lean and before the placement.
  - Solving order:
    1. the feature matcher (`match.py`: XFeat/DISK, RANSAC, `MATCH_MIN=30`, `MATCH_MARGIN=2.0`);
    2. the ladder climb (`climb_pose`: seed heights, rungs, then a `deep_refine` polish);
    3. **Deep align**, which searches all 360°.
  - Grades are `matched`, `confirmed`, `sure` and `given`. `given` means the operator typed the heading, and auto tools skip those poses.
  - A pose that can't be repainted is kept as `unrestored_pose` and never dropped.
- **Registration** (`registration.py`):
  - `solve_gicp` gives 6-DOF and is split into `Setup` (turn + shift) and `Lean` (tip + bank, `Lean.MAX_DEG` 45).
  - `solve_ladder` runs a seed fan, then 10→5→2→1 cm, plus a floor-plan FFT seeder.
  - Refine limits: 1.0 m / 20°, tilt 8°.
  - `solve_multi` fits a scan to up to 4 neighbours within 8 m.
  - `close_loop` is a pose-graph least squares with a Geman-McClure robust kernel.
- **Level:**
  - A room-wide `Level` holds the tilt, north and origin, and never folds into a Setup.
  - It can come from the floor (`level_from_floor`) or from the walls ("Straighten from the walls", `up_from_wall_normals`).
- **Clean** (`clean.py`): hides points, never deletes them.
  - Weak-return filter plus a stray test (defaults: 10 cm cell, 3 neighbours; never set the cell below 8 cm).
  - **Keep within N m**: 1–30 m, default 4.
  - **Smooth surfaces**: off by default, 3–15 cm cell, moves points at most 3 cm along the normal.
- **Cuts** (`pipeline.Edit`): a cut is an *operation* replayed for both preview and export, never removed data.
  - It stores per-cloud `frames`, so it follows its points.
  - Ops carry `order`: drops and bring-backs apply in order, and keeps come first.
  - `_reaches`: a cut touches only the clouds it has a frame for, so a cloud imported later is untouched.
  - A lasso carries a clip-box stamp, and clip-hidden points are spared.
  - `_Cells` rules out whole 0.5 m blocks per outline.
- **Merge and export** (`pipeline.merge`, `export.py`):
  - The merge runs on 4 threads (`merge_workers` = min(4, captures, cores/2)), and is **written in capture order**. `OnePerCell` keeps the first point per cell, so order changes the file.
  - `LasWriter` passes `do_compress` explicitly, using LazrsParallel.
  - Output is LAS 1.4, point format 2, 1 mm scale, zero offsets.
  - Writers write to `.part` and `os.replace` only on success. If the destination is locked, the result is saved as `name (new).laz`.
  - Hidden clouds are not exported.
  - Beside every `.las/.laz/.ply` goes a **camera manifest**: `.camera_manifest.json`, `.camera_positions.csv`, `.export_report.md` and `.camera_preview.png` (schema in `CAMERA_MANIFEST.md`).
- **DXF** (`drawing.py`): R12 POLYLINE only.
  - Layers: `TLS-WALLS`, `TLS-LVL-###`, `TLS-OUTLINE`, `TLS-STRUCT`, `TLS-NOTES`, and others.
  - Walls come from a cell complex. Levels are found with a top-face ratio test. No faces are written (`face=False`).
  - 3ds Max can't read point clouds except `.rcp/.rcs` (ReCap only), which is why DXF exists.
- **Projects**: `.tlspie` pointer files with relative-then-absolute paths. A merged `.laz` is one cloud and cannot be split back into scans.
- **Shoot sorting** (`shoot.py`, "Sort, open and solve a shoot…"):
  - pairs photos to captures by clock, with a picture check;
  - moves files rather than copying them;
  - deletes aborted sweeps only below 0.90 of the complete-capture size.

### Decode
- The corrected decode is the default:
  - `rig.DEFAULT_PER_LASER_AZIMUTH = True`
  - `FAN_ANGLE_CORRECTION_DEG = (-0.46, 0.09)`
  - `PER_LASER_AZIMUTH_PITCH_DELTA = 0.27` (effective pitch 8.67)
  - `ELEVATION_OFFSET_DEG = -0.06`
  - `VERTICAL_OFFSET_MM_BY_LASER` (manual Table 9-1)
- `--block-azimuth` reproduces the old decode.
- Solves are stamped with `rig.decode_stamp`. On open, placements made on the `block`/unstamped decode are **carried across** (`decode_shift`, Kabsch). Placements from any other decode are flagged `stale_decode`.
- Noise: single-return shot noise is 5.1 mm, and a raw wall is 8–12 mm thick. The datasheet's ±3 cm is accuracy, not scatter.

### Studio (what the operator sees)
- A workflow bar opens trays, which can be folded, closed or reordered (kept in `localStorage`).
- **Picking:** double-click a cloud or press K. Picking aims the move controls only, never the cut scope; the Delete tray has its own scope dropdown.
- **Placement:**
  - Gizmo (move arms, turn and tilt rings), Reset buttons, pair picks `P`, Level `G`, Check `T`.
  - Auto-align, Fit to neighbours, **Close the loop** (once per survey, at the end), Straighten from the walls.
- **Photo:**
  - Match the picture, Pin the picture (3 pins ≈ 0.25°), Deep align, Deep align them all.
  - Nudges, camera height, heading box.
- **Cuts:**
  - lasso, rectangle, circle `E`, polygon `N`;
  - Enter deletes, Shift-Enter keeps only, Alt-Enter brings back;
  - right-click closes a polygon, Esc discards;
  - clip box with grips;
  - Put every point back / Put this cloud back.
- **Clean:** Remove strays (everywhere), Keep within, Smooth surfaces.
- **Export tray:** Export (Save as…), Export clip only, **Export for SketchUp**, Outline from clip box (DXF).
- **Rendering:**
  - a point budget of up to 60M, shared among the shown clouds;
  - a "rush twin" (decimated copy) while sliders or drags are held, then refinement at 500k points per frame;
  - the move replay runs for one cloud in a Web Worker.
- Undo is one stack, cuts included. It is cleared on project open or scan removal.

### SketchUp
- The operator uses **Trimble Scan Essentials**, so `.laz` is the format. This is settled.
- **Export for SketchUp:** writes `<name> sketchup.laz` beside the chosen file at a **1 cm grid**, whatever the slider says. If the clip box is on, the export is exactly what the box shows.
- Point counts on the restaurant job (20 captures, 441M returns):

  | Grid | Points | Approx. `.laz` size |
  |---|---|---|
  | 5 mm | 91.6M | |
  | 1 cm | 33.6M | ~150 MB |
  | 2 cm | 11.6M | |
  | 5 cm | 2.9M | |

  A comfortable load on this laptop is 30–50M points; the limit is Scan Essentials' `.rwp` import. Files of 4–8 GB crash it.
- **Freezing:** Scan Essentials `Global_Settings` `"density":100` makes orbiting freeze. Use 0–20. A cloud can also be hidden there (`"clouds":{…:false}`).
- **MCP:** SketchUp 2026 with the `sketchup-mcp2` 0.3.1 extension listens on `127.0.0.1:9877`.
  - Framing is a 4-byte big-endian length plus JSON-RPC 2.0: send `hello` first, then `tools/call`. The client is `tools/su.py`.
  - `eval_ruby` is **read-only unless the operator asks**. Don't use view presets, which move the operator's camera; use `view.write_image` instead.

### Live jobs (operator's data)
- `C:\Users\sunun\Desktop\RESTAURANT SCAN` is the main job. The operator opens `scan project (grades repaired).tlspie`.
- `C:\Users\sunun\Desktop\ministry of sound`.
- The T7 drive (`D:`) is not always mounted.
- **Don't press "Level to a surface" on the restaurant**: its floor slopes 0.24° while the walls are plumb, and the raised areas (+0.18 m) are real.

---

## Standing rules

**Operator and data**
- **Never write the operator's files.** Deliver changes as sibling copies.
- Never delete a `.part` from a refused move; it may be the only copy.
- Commit and push only when asked. `git add` named paths only.
- `windows-converter/cutjs_tmp.js` is an untracked leftover. Leave it alone unless asked.
- Operator preferences:
  - cuts stay out of Deep align;
  - a newly imported cloud is untouched by earlier cuts;
  - the head doesn't drive home after a scan;
  - drag-to-move shows the full scan.
- A code name isn't the operator's name: the "quick 180" is the 180 Rapid.
- Check `git log` before trusting a "current" claim; parallel sessions land commits.

**Design**
- **The file must get what the screen shows.** Preview and export share one path for every rule (`planFor` ↔ `_scope`, `maskOf` ↔ `Edit.mask`).
- An empty scope means *no cloud*, never every cloud.
- No UI control the exporter can't honour: store the value first, then build the widget.
- New server fields must be copied in the page's `loadScan`. A placement has two doors, `_placement` and `_take_placement`.
- Key by identity (path or id), never by list position.
- A function that reports state must not choose it.
- Refuse, don't clamp, a fit past its limits. Every refusal or spare is reported with counts; a silent guard under a visible button reads as a broken button.
- A missing value is null, never 0 (`or 0.0` merges "absent" with "zero").
- Robust reweighting beats hard thresholds. Put thresholds where the data has a gap. Don't tune margins on 7–9 samples.
- Bring-backs don't commute with drops: never regroup ops without keeping `order`.
- Don't ship room-shaped calibration fits; test on held-out captures from other rooms.

**Testing and verification**
- **Reversion-audit every fix:**
  1. break the code on purpose;
  2. confirm that exactly the named checks fail, rather than crash;
  3. restore it byte-for-byte (md5), then re-run green.

  Run at most 4 audits at a time. **Never restore with `git checkout --`**: it has discarded uncommitted work, and `.gitattributes` eol=lf fights CRLF `align.py`.
- Checks must fail by name, not crash the suite. Use `.get`, `find` and NaN, not `index`, `.group` on None or `np.allclose` on mismatched shapes.
- Prefer node or Python harnesses that **run the shipped code** (`_js_func`; prefix `"async "` because it strips it) over matching the source.
- Probes must use the button's code path. Fixtures stand away from the origin, include furniture, and lean.
- Measure before optimising, with wall clock on the real project. cProfile distorts. A deadline is not a cost.
- Verify against the frozen exe, not the dev environment.
- Look at the screen (grim/screenshots) rather than trusting a component's report of itself.

**Environment traps**
- Bash here carries `__COMPAT_LAYER=DetectorsAppHealth`, which stops Edge and WebView2 from rendering. Strip it, or launch from PowerShell.
- Write scratch scripts with Write/Edit, not heredocs: heredocs mangle `\n` and backslashes.
- Subprocess output under cp1252 breaks on ⛔/⭐; use `PYTHONUTF8=1`.
- The Edit tool can leave LF lines inside CRLF files.
- `ping 192.168.1.201` proves nothing, because the hotspot NAT answers. Check `/sys/class/net/eth0/carrier` and `ip neigh`.
- Restarting journald isn't enough; you also need `journalctl --flush`.
- Windows caches icons.

**Hardware**
- Never wire a button to GPIO27; it has been output-only since the 12 V incident.
- I²C module Vin must be 3V3, never 5 V.
- MPU6050 clashes with the RTC at `0x68`; prefer SPI parts.
- Don't drive the driver's VCC pin; it's an output. Never unplug the motor while the driver is powered.
- Don't fit the 3S `NLY-3C-V3.0` board.
- The multimeter's 10 A jack is unfused; never put it across the pack.
- Keep `disable_fw_kms_setup=1`, or the display goes dark. Every Waveshare `hdmi_*` guide is wrong for KMS Bookworm.
- Kiosk: no `PAMName`/`TTYPath`, `--force-device-scale-factor`, `--app` with `--kiosk`, or `backdrop-filter`. mpv must map after chromium.
- An unmeasured offset is unknown, not zero: `MOUNT_PITCH_DEG = 0` once cost a 28 cm wedge.

---

## Open items

**The plan agreed on 2026-12-02** (from the operator's `lidar-rig-project-brief.md` and `lidar-rig-improvement-brief.md` in their Downloads, and the review of them):
- **Operator, on site, first:**
  - the **Disto test**: ten clear openings, 1 to 6 m, in five or six rooms; tabulate scan against Disto, then plot error against distance (a constant is a range offset, a slope is a scale factor);
  - the **repeatability test**: eight scans of one scene without moving anything.

  These come before any calibration work. The benchmark to beat is Bula et al. 2020 (a VLP-16 rig like this one): 1.23 cm average against tape. Joinery wants about ±3 mm on openings.
- **Code, next:** **α1 as a reporting check only.** α1 is Bula's test: the 16 lasers each rebuild the room, so their disagreement measures calibration error without targets.
  - Log the number per scan, with the warm-up time and session date, and change nothing.
  - What it shows across sessions decides the calibration design:
    - stable → freeze the intrinsics;
    - moves with warm-up → a warm-up protocol;
    - moves between sessions with no pattern → only then a small per-session fit.
  - Any fit must report each parameter's uncertainty and drop what the room can't observe, and be judged on held-out captures. The 52-parameter self-calibration failed exactly here.
- **Encoder question:** settle it empirically.
  - Compare a clockwise sweep against an anticlockwise one; this needs a reverse profile.
  - Measure the angular closure of the 378° self-overlap, on six to eight repeat scans.
  - Set the bar at two to three times the spread of those repeats, not at a guessed figure.
- **Look-alike rooms:** TEASER++ was dropped, because it can't break the ambiguity of rooms that look alike. Better levers:
  - whole-panorama photo descriptors to choose which station pairs are candidates;
  - a station-order hint recorded on site.
- **Dual return:** a one-station trial for the window halo. The decoder already reads the return mode.
- **E57:** parked on `park/e57-export`, ready to merge if scans need handing to other software. A natural extension is embedding each station's 360 photo with its pose.

**Operator-facing (newest first)**
1. **The operator's original ask:** compare the SketchUp model's wall dimensions against the cloud, to check how the points are read.
   - SketchUp is reachable (`tools/su.py`).
   - The model's walls must come from **tape or plans**, not be traced from this cloud, or the comparison proves nothing.
2. **The far-field halo:** the SketchUp export spans 231 × 88 m, while 99% of points are within 40 m. Offer a "keep within" on export.
3. The operator's Scan Essentials density is still 100; they were told 0–20.
4. Export for SketchUp: not yet confirmed pressed in the exe on the real job and opened in SketchUp.
5. Watch on the rig: the first real STOP, the first 180 Rapid, and a scan started soon after boot.
6. Is the intensity colour ramp right? Ask the operator.

**Code**
- The block rule-out in the page's JS `maskOf`, to match `Edit.mask`.
- Not measured:
  - merge with more than 4 threads;
  - parallel export processes;
  - a vertex bbox prefilter in `_inside_polygon`.
- Geometry offered, not started:
  - per-laser fan offsets plus a twice-per-turn term;
  - per-session range offsets;
  - a 45-minute warm-up and a double scan.
- DXF is parked:
  - no mesh (OBJ/FBX);
  - no sections or elevations;
  - not reachable from the CLI (`-f`) or the Converter GUI;
  - seating area reads low (6.1 m²).
- The selftest doesn't check the ONNX models or `match.available()`.
- `take_edit` KeyError when a box has no `hi`: the cut list is silently ignored.
- `level_from_floor` judges odd captures against an average that includes themselves.
- "Make this the reference" is not built. Blind align is right about 5 times in 9; the hinted fit is the recommended workflow.
- The sorter doesn't read name clocks first, has no operator anchor, and has a stale docstring.

**Hardware (not fitted or not bought)**
- D1 Schottky (1N5822).
- INA226 (never connected).
- Bulk 100 µF capacitor on VMOT.
- Status LEDs.
- Inclinometer (SCL3300 preferred) with a bubble UI.
- Integrated camera (HQ IMX477 fisheye).
- Verify PM1's shunt leg.
- Measure the VLP-16 barrel-jack size.
- The Pi showed `throttled 0x50000` (under-voltage).
- `TLSPIE_WEB_TOKEN` is unset.

---

## Recent changes

One line each, newest first. Full write-ups are in `docs/PROJECT_HISTORY.md`, under the matching "LIVE STATE (2026-09-13, fifty-sixth pass)" PART.

- 2026-12-02 (`e5a94b5` + `0c9a107`, branch `park/e57-export`, PARKED): E57 export, one scan per station, each in its own frame with its pose. Suite 2275/0 on that branch; reversion audit 5 of 5 caught by name. A real capture agrees with LAZ to the millimetre on every point. E57 is about 19 B/pt against LAZ's 3.5.
- 2026-12-02 (`4558c36`): context file streamlined into this handbook; the diary moved to `docs/PROJECT_HISTORY.md`.
- 2026-09-23 (`e6baddd`): Export for SketchUp follows the clip box.
- 2026-09-23 (`b5327a4`): merge on 4 threads, 335 → 177 s for 6 captures, byte-identical; Export for SketchUp at a 1 cm grid.
- 2026-09-23 (`39d5c2f`): the cut walk tests only what each cut could change, 353 → 30 s per capture with identical output. `.laz` is compressed again: the 08-28 to 09-23 ".laz" files were plain LAS at 26 B/pt.
- Earlier in the 56th pass: the bring-back lasso; a cut reaches only the clouds that existed when it was drawn; moved-cloud replay runs in a Worker; Deep align ignores cuts; Deep align settles heading at the rig stack first; placements carried across decodes on open.
- 2026-09-13 (56th pass): wall noise measured; Smooth surfaces and Keep within shipped; corrected decode made the default; Pi deployed (578 green).
