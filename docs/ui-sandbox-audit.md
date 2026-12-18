---
type: reference
description: "Audit of vic3_tools and vic3-sandbox for the end-to-end UI design loop (asset generation -> DDS -> GUI -> v3 bench matrix) and long VM runs (TOOLS-2)"
project: vic3
tags: [v3, gui, gfx, sandbox]
---
# Audit of `vic3_tools` and `vic3-sandbox` (UI Design Loop & Long Runs)

Audit date: 2026-12-18 (game 1.15.3, Python 3.14.6, Pillow + NumPy + ONNX Runtime installed on host; no external BC7/DXT5 CLI encoders).

Goal: verify what already works in `vic3_tools`, `bridge/vm`, `bridge/game`, `comfy/`, and the fork's `tools/vic3_hooks.ps1` / `vic3_ui_points.ps1`, pinpoint concrete bugs and gaps, and define a prioritized P0/P1/P2 plan for the end-to-end UI design loop (`generation -> .dds -> .gui -> static v3 gui -> v3 bench across languages, themes, and scales -> visual/log audit`) and reliable long VM runs.

---

## 1. What Already Exists and Works

| Area | Component | Status & Capabilities |
| --- | --- | --- |
| **Asset pipeline** | `vic3tools/gfx/cards.py`, `cli_gfx.py` | Card-based workflow (`<mod>/gfx_src/<kind>/<name>.toml`): 11 vanilla kinds (`goods`, `invention`, `event_icon`, `building`, `law`, `production_method`, `timed_modifier`, `logo`, `event`, `illustration`, `layer`); `v3 gfx new/gen/pick/build/check/dds`. |
| **Asset pipeline** | `vic3tools/gfx/dds.py` | Pure-Python writer for uncompressed 32-bit `BGRA8` DDS with full premultiplied-alpha mipmap chain (`mip_chain()` + `write()`), matching the vast majority of vanilla `gfx/interface` textures. Header inspector `info()`. |
| **Asset pipeline** | `vic3tools/gfx/workflows.py`, `comfy/v3_nodes/` | 10 ComfyUI workflows (`ld_00`..`ld_50`) across 4 models (`qwen21`, `zimage`, `klein4b`, `krea2`), Qwen 2.1 RGBA background removal (`cutout()`), contact sheet (`variants_sheet()`), 12 custom `V3*` nodes, and `comfy/bk2frames.py` for `.bk2` event stills. |
| **Bench & VM bridge** | `vic3tools/bench.py`, `cli_bench.py`, `bridge/vm/Invoke-SandboxRun.ps1` | Hyper-V VM runner with incremental zip mod sync, `v3 bench start/do/shot/diff/profile/stop`, `--scale`, `--language`, `--theme`, `--crop`, side-by-side pixel `diff`, OCR-driven `v3 bench profile`, auto-recovery from disconnected guest desktop sessions. |
| **Static GUI** | `vic3tools/cli_gui.py`, `gui/resolve.py`, `render.py`, `fit.py` | Full Jomini GUI resolver (`resolve`, `types`, `templates`, `textures`, `names`, `style`, `set`), offline renderer (`v3 gui render` with `--compare`), multi-language × scale contact sheet (`v3 gui grid`), 11-language text-width checker (`v3 gui fit`), and `v3 lint` rules (`gui-type-ignored`, `text-fit`, `braces`, `bom`). |
| **Long VM runs** | `bridge/game/run_vic3_sandbox.ps1`, `vic3_ui_lib.ps1`, `vic3_hooks.ps1` | Headless-safe Hyper-V runs at 2560×1440, autosave counting by write timestamp, rotating `debug.*.log` / `error.*.log` capture (`Save-DebugParts`), user-activity yield (`Wait-User` / `Reset-UI`), `-Observe` mode, project hook interface (`Hook-AfterLoad`, `Hook-FindHeir`, `Hook-ShotSteps`). |

---

## 2. Concrete Gaps, Bugs, and Bottlenecks

### Direction 1 — Asset Pipeline (Generation → `.dds` → Game)

1. **No BC7 / DXT5 encoder on the host (informational + gap for large textures):**
   - Checked system PATH and standard install roots: `texconv`, `nvcompress`, `nvtt_export`, `magick`, `ffmpeg`, `compressonatorcli`, `cuttlefish` are **not installed**.
   - Python environment (`C:\Python314\python.exe`): `PIL` (Pillow), `numpy`, and `onnxruntime` are installed; `wand`, `rembg`, `cv2`, `imagecodecs`, `quicktex` are missing.
   - For small/medium UI icons (`104×104`..`256×256`), pure-Python `BGRA8` + mips in `vic3tools/gfx/dds.py:62-81` matches vanilla (`dds.py:3-5`). However, for large opaque assets (`event` `1536×1024` ≈ 8.4 MB uncompressed, loading screens, backgrounds), there is no optional `texconv` / BC7 / DXT5 backend.
2. **Bug — `v3 gfx check` contradicts `KINDS["timed_modifier"]` (`cli_gfx.py:182-183` vs `cards.py:36`):**
   - `cards.py:36` sets `mips=False` for `timed_modifier`. `v3 gfx build` writes `mips=1`, and then `v3 gfx check` unconditionally fails it via `dds.py:28` (`vanilla_like` requires `mips > 1`).
3. **Bug — `v3 gfx dds --size` misclassifies opaque RGBA PNGs (`cli_gfx.py:199-201`):**
   - `cmd_dds` passes `opaque=img.mode != "RGBA"` to `fit()`. An opaque illustration saved as RGBA (alpha = 255 everywhere) is treated as a transparent icon and gets 4% transparent padding instead of cover-cropping. Compare with `cards.py:209`, which properly checks `img.getextrema()[3][0] == 255`.
4. **Bug — `v3 gfx new --kind event` fails to auto-populate samples (`cli_gfx.py:85-88` vs `cards.py:42`):**
   - `KINDS["event"]["folder"]` is a human note string (`"(vanilla_events/ in ComfyUI's input: stills of gfx/event_pictures/*.bk2)"`), not a real path, so `folder.is_dir()` is always `False` and `samples` stays empty.
5. **No offline/standalone cutout:**
   - `v3 gfx pick` (`cli_gfx.py:133-134`) requires a running ComfyUI server with Qwen 2.1 (`workflows.py:883-893`, 25 steps on GPU) for background removal. There is no standalone `v3 gfx cutout` command and no fast local fallback (e.g. ONNX/rembg or flat-background chroma/flood cutout) when working with externally generated or edited PNGs.
6. **FORK-9 open items (`workflows.py:321, 785-795`):**
   - `v3 gfx workflows save --model` assigns one model to all `ld_01..ld_50` instead of per-kind defaults (ADR-0295). FLUX.3 klein is not yet added (blocked on `HF_TOKEN`).
7. **No static `.gui` → `.dds` texture audit:**
   - Neither `v3 gfx check` nor `v3 lint` verifies that every `texture = "..."` in a mod's `.gui` files resolves to an existing `.dds`/`.png` in the mod/vanilla set, or checks alpha presence on icon kinds (`goods`, `law`, `event_icon`, etc.).

### Direction 2 — Visual Acceptance Matrix (`v3 bench` & `bridge/game`)

1. **P0 Bug — `v3 bench do` / `shot` resets guest `pdx_settings.json` to `scale = 1` (`Invoke-SandboxRun.ps1:201-213`):**
   - When `v3 bench start --scale 1.3 --language english --theme ip4` launches the game, it writes `scale = "1.3"` into guest `pdx_settings.json`.
   - Every subsequent `v3 bench do` / `v3 bench shot` calls `Invoke-SandboxRun.ps1 -WithGame -Script vic3_ui.ps1` **without** `-GuiScale`, `-Language`, or `-Theme`.
   - Line 207 executes: `if (-not $GuiScale -and ($Script -eq "vic3_ui.ps1" ...)) { $GuiScale = "1" }`, and lines 212–213 **overwrite** guest `pdx_settings.json` with `scale = "1"`.
   - When `vic3_ui.ps1` dot-sources `vic3_ui_lib.ps1:214-218`, it reads `$script:UiScale = 1.0` from the overwritten file even though the running game is at `1.3`! All anchored clicks (`Scale-Px`), `Date-Crop`, and `Is-Screen` break on any `scale != 1` bench session.
   - Fix: when `-WithGame` is set, skip writing `pdx_settings.json` (and `user_bindings`).
2. **P0 Bug — `v3 bench stop` log collection window is broken (`vic3_ui.ps1:34-35`, `bench.py:141-142`):**
   - Each `v3 bench` step creates a fresh output folder (`bMMDD_HHMMSS_stop`), so `t0.txt` written by `start` is never in `stop`'s `$OutDir`.
   - `vic3_ui.ps1:35` falls back to `(Get-Date).AddHours(-3)`, which can mix logs from earlier bench runs or miss startup `gui.log` / `error.log` if the bench stayed open >3 hours.
   - `v3 bench stop` also does not summarize `gui.log` or `error.log` automatically.
3. **No matrix command or bench contact sheet (`bench.py`, `cli_bench.py`):**
   - `v3 bench` only provides single-step `start`, `do`, `shot`, `diff`, `stop`.
   - There is **no `v3 bench matrix`** to iterate over `--langs russian,english --themes base,ip4,ep2 --scales 1.0,1.3`, run a shared step/crop spec, assemble a labeled contact sheet (`sheet.jpg` / `sheet.png`), and output a combined `gui.log` + `error.log` report.
   - `bench.py` has no contact-sheet generator (only 2-image side-by-side `diff` at `bench.py:198-208`).
4. **Fragile `Wait-Screen "game"` under non-base themes (`vic3_ui_lib.ps1:349-350`):**
   - `$Screens.game` matches hardcoded RGB averages `(76, 68, 68)` ±25 on the left sidebar and `(82, 73, 70)` ±20 on the top-right date bar. DLC themes (`votp`, `ip4`, `ep2`, etc.) shift sidebar/header hues; if outside tolerance, `Wait-Screen "game"` stalls for the full `LoadWaitSec` (400 s) on every themed start.
5. **Silent no-op in `pdx_settings.json` regex patching (`Invoke-SandboxRun.ps1:208-210`):**
   - `-replace` silently does nothing if `"selected_ui_skin_theme"` or `"scale"` is absent from the host's `pdx_settings.json` (should parse/mutate JSON or warn when regex does not match).
6. **Unnecessary unpause/advance on `v3 bench start` (`run_vic3_sandbox.ps1:226-233`, `bench.py:104`):**
   - `bench.start()` passes `RunMinutes = 0`, yet `run_vic3_sandbox.ps1:228-233` still sends speed `5`, unpauses, waits up to 24–48 s for `Is-Advancing`, and then pauses again — advancing in-game days and adding 15–30 s overhead per matrix cell.

### Direction 3 — Click Stability & Static `v3 gui`

1. **Scale-blind helpers in `vic3_ui_lib.ps1` and `vic3_ui.ps1`:**
   - Only `Click-Window` (`vic3_ui_lib.ps1:230-231`) and `Is-Screen` (`372-374`) support `$anchor` + `Scale-Px`.
   - `Hover-Window` (`476`), `Scroll-Window` (`511`), `Drag-Window` (`604`), `Ctrl-Click-Window` (`244`), `Shot-Region` (`652`), `Find-Link` (`460`), `Find-Collapsed` (`523`), `Find-Thumb` (`586`), `Region-Sig` (`570`), and `Row-Profile` (`621`) ignore `$script:UiScale` completely.
   - `vic3_ui.ps1` steps `prof` (`108, 110`), `browse` (`136-167`), `market` (`182-184`), and `census` (`197-211`) use hardcoded `scale = 1` pixel boxes and fractions (e.g. scrollbar at `x = 608` / `0.2375`, panel crop `0 0 640 1440`).
2. **Stale & unanchored coordinates in `Economic-and-Financial-Ledgerdemain-Mod/tools/vic3_ui_points.ps1`:**
   - Measured on **1.13.11 + scale 1.0 + Russian UI + 2560×1440** (`vic3_ui_points.ps1:2-3`).
   - Zero anchors (`tl`, `tr`, etc.) are used anywhere in `vic3_ui_points.ps1` (all 95 lines: `$Neutral`, `Pages`, `CardShots`, `BudgetTipShots`, `PopShots`, `infl`, `budget`, `currency`).
   - Hardcoded coordinates break both at `scale != 1` (e.g. `1.3`) and under 1.15.3 / R10 layout changes (sidebar icon offsets, budget tab X coordinates `0.0496 / 0.1035 / 0.156 / 0.21`, close button `0.2265 0.095`, top-bar currency hover `0.0975 0.0916`).
3. **No OCR-based click/hover step in `vic3_ui.ps1` / `v3 bench`:**
   - `bench.py:121-138` (`profile`) already uses Windows OCR (`vic3tools/ocr.py`) to locate `"root"` and `"edge"` buttons at any scale/theme. Exposing `click-text` / `hover-text` (or resolving coordinates via OCR on the host in `v3 bench`) would decouple UI tests from brittle pixel coordinates during R10 redesigns.
4. **Static `v3 gui` gaps before launching the VM:**
   - `v3 gui render` and `v3 gui grid` (`cli_gui.py:45-78`, `gui/render.py`) have **no `--theme` option** (cannot preview DLC skin texture overrides from `dlc/<dlc>/gfx/skins/<skin>/`).
   - `gui/render.py:22-23` does not composite `modify_texture` layers (important for headers/themes) and stretches `Corneredtiled` instead of tiling.
   - No batch `v3 gui` check for all windows/types in a mod (missing textures, broken `using =` templates, multi-line overflow across all 11 languages).

### Direction 4 — Long VM Run Reliability

1. **P0 Bug — `Sit-Heir` leaves the game in observer mode (`run_vic3_sandbox.ps1:137-160`):**
   - Line 140 clicks «Продолжить в режиме наблюдателя» (`0.13 0.981 "bl"`), entering observer mode.
   - Line 151 runs `Console-Cmd (Get-Game) "tag $heir"` **without** first toggling `observe` off!
   - As documented in `vic3_ui_lib.ps1:263-265` and `vic3-sandbox/SKILL.md:82`, `tag` while observing **does not exit observer mode**. Consequently, after `Sit-Heir` triggers, the game stays in observer mode for the rest of the run and E&F's GUI money bridge outputs `0` on every subsequent tick.
   - Additionally, `Sit-Heir` does not re-issue `enable_ai $AiTag` if `$AiTag` was specific to the old tag.
2. **P0 Bug — `Hook-FindHeir` fails under `-NoModLogs`, buffered logs, or resumed saves (`vic3_hooks.ps1:24-34`, `ld_subject_metal.txt:16,30`):**
   - `ld_subject_metal.txt:16,30` gates `EFH|...|gone|tag ...` and `EFH|...|heir|tag ...` behind `if = { limit = { zz_ef_logs_on = yes } ... }`. With `-NoModLogs`, `EFH|` is never written and `Sit-Heir` always times out after 3 min.
   - Even with logs on, `debug.log` is 512 KB-buffered; in observer mode a single weekly tick may not flush within 3 minutes.
   - `vic3_hooks.ps1:25-26` scans `dbgparts/*.log` + `debug*.log` **unsorted** and without filtering by `$t0`, so `Select-Object -Last 1` can match a stale `EFH|` line from an earlier run or wrong rotated part.
   - On `-StartSave` runs where `-Tag` is not explicitly passed, `$Tag` defaults to `"BUG"` (`run_vic3_sandbox.ps1:81`), so `Hook-FindHeir "BUG"` never matches a gone `SWI`.
3. **Why long Switzerland runs stall or abort (`run_vic3_sandbox.ps1:245-283`):**
   - **False-positive stall & Space-bar tug-of-war:** In late game (1880s+) or during half-yearly autosaves, a single day tick can exceed 16 s. `Is-Advancing $p 16` (`270, 275`) misreads a slow tick as paused and presses `Space` — actually **pausing** the game — then toggles `Space` again (`280`) and loops without advancing `$ranSec`.
   - **Unrecoverable modal / undetected `gameover`:** `Is-Screen "gameover"` (`vic3_ui_lib.ps1:365-366`) checks narrow RGB tolerance (`tol = 8, flat = 6`) calibrated on 1.13.11 base skin. If a theme, scale, or event popup obscures it, `Sit-Heir` never runs; the loop spins for 60 extra minutes (`$wallEnd = RunMinutes + 60`) taking `stall_*.png` every ~2 min until timeout.
   - **Log loss during stall checks:** `Is-Advancing $p 16` is called up to 3 times per iteration (up to 48 s) without calling `Save-DebugParts`, while E&F debug logs rotate a 512 KB part every 2–4 s (`run_vic3_sandbox.ps1:246-248`).
   - **Missing `continue_game.json` guard (`run_vic3_sandbox.ps1:116-117`):** `-StartSave` crashes on a clean guest if `continue_game.json` does not yet exist.
4. **`-Observe` vs fork GUI-bridge mode:**
   - Pure vanilla / non-GUI-bridge soak runs should use `-Observe` (immune to country annexation / game-over). Fork runs require a played country (because E&F's GUI bridge does not run in observer mode), so they need a rock-solid `Sit-Heir` + optional guard/warning when `-Observe` is combined with hooks that declare a GUI bridge.

---

## 3. Prioritized Engineering Plan (P0 / P1 / P2)

### P0 — Fix Breaking Bugs Blocking UI Matrix & Long Runs

1. **Preserve guest `pdx_settings.json` on `-WithGame` + fix `v3 bench start` / `stop` lifecycle:**
   - `bridge/vm/Invoke-SandboxRun.ps1`: skip overwriting `pdx_settings.json` (and `user_bindings`) when `-WithGame` is set; parse/mutate JSON properly instead of silent `-replace` when setting `scale`, `language`, `selected_ui_skin_theme`.
   - `bridge/game/run_vic3_sandbox.ps1`: when `RunMinutes -eq 0` and `-KeepOpen`, skip the speed-5 unpause/re-pause block (`226-233`) so `v3 bench start` stays paused on the exact start date and saves 15–30 s per cell.
   - `vic3tools/bench.py` + `vic3_ui.ps1`: persist session `t0` in `bench_dir()/session.json` (or guest `C:\vic3tools\bench_t0.txt`) so `v3 bench stop` collects exact logs for the current bench session and prints a `gui.log` + `error.log` summary.
2. **Fix `Sit-Heir` & long-run stall resilience:**
   - `bridge/game/run_vic3_sandbox.ps1`: in `Sit-Heir`, send `observe` to exit observer mode **before** `tag $heir` (and re-apply `enable_ai` if needed); add a `Save-DebugParts` call inside `Is-Advancing` / `Is-AdvancingPassive` polling loops; increase stall threshold or check process CPU/date-crop over a configurable window (`-StallSec`, default 30 s) and close stray `escmenu`/dialogs on stall; guard `continue_game.json` creation on `-StartSave`.
   - `Economic-and-Financial-Ledgerdemain-Mod/common/scripted_effects/ld_subject_metal.txt` & `tools/vic3_hooks.ps1`: always log `EFH|...|gone` / `heir` (even when `zz_ef_logs_on = no` — negligible volume, only fires when a country dies); sort `dbgparts` + `debug*.log` chronologically and filter by `$t0` in `Hook-FindHeir`; fallback to reading the played country tag if `-Tag` was omitted.
3. **Add `v3 bench matrix` (one-command visual acceptance grid + log audit):**
   - New command `v3 bench matrix` in `vic3tools/cli_bench.py` & `vic3tools/bench.py`:
     - Inputs: `--langs russian,english`, `--themes base,ip4,ep2`, `--scales 1.0,1.3`, `--save <name>` (or `--tag SWI`), `--steps "<vic3_ui steps>"` (or `--spec <toml>` with named views & crops).
     - Runs each `(lang, theme, scale)` cell in the VM, crops each named view, stitches a labeled contact sheet (`sheet.jpg` / `sheet.png`, rows = views, cols = `lang × theme × scale`), and aggregates `gui.log` + `error.log` errors into `report.md` / JSON.
   - Also relax/adapt `$Screens.game` (`vic3_ui_lib.ps1:349-350`) so `Wait-Screen "game"` recognizes non-base DLC themes without waiting 400 s.

### P1 — Close Click Fragility, Static GUI Checks & Asset Pipeline Gaps

4. **Scale-aware `vic3_ui_lib.ps1` + OCR targeting (`click-text` / `hover-text`):**
   - Add optional `[anchor]` (`tl`, `tr`, `bl`, `br`, `bc`) scaling to `Hover-Window`, `Scroll-Window`, `Drag-Window`, `Shot-Region`, and `vic3_ui.ps1` (`hover`, `scroll`, `crop`, `browse`).
   - Add `v3 bench click-text "<label>"` / `hover-text "<label>"` (reusing `vic3tools/ocr.py` already proven in `v3 bench profile`) so R10 UI tests can open tabs/buttons by visible text regardless of scale, language, or 1.15.3 layout shifts.
   - Re-calibrate `Economic-and-Financial-Ledgerdemain-Mod/tools/vic3_ui_points.ps1` for 1.15.3 with explicit anchors (or replace fragile macros with OCR/hotkey-driven steps).
5. **Asset pipeline polish & static `.gui` → `.dds` checks (`v3 gfx` + `v3 lint`):**
   - Fix `cli_gfx.py:182-183` (`v3 gfx check` respects `timed_modifier` `mips=False`), `cli_gfx.py:201` (`cmd_dds` checks `img.getextrema()[3][0] == 255` instead of `img.mode != "RGBA"`), and `cards.py:42` (`event` sample folder resolution).
   - Add `v3 gfx cutout <in.png> <out.png>` with local fallback (flat-background alpha cutout or optional `rembg` using the already-installed `onnxruntime`) alongside ComfyUI Qwen 2.1.
   - Add optional `texconv` / BC7 / DXT5 support in `v3 gfx dds --format bgra8|bc7|dxt5` (auto-detecting `texconv.exe` in `%LOCALAPPDATA%\vic3tools\bin\`, like `vic3-tiger.exe`, and checking it in `v3 doctor`).
   - Add a `v3 lint` / `v3 gfx` rule checking that all `texture = "..."` paths in mod `.gui` files exist in the active mod set and that icon DDS files have non-trivial alpha.
6. **Theme support in static `v3 gui render` / `v3 gui grid`:**
   - Add `--theme <skin>` to `v3 gui render` and `v3 gui grid`, resolving textures from `dlc/<dlc>/gfx/skins/<skin>/...` before `gfx/interface/...`, so theme contrast and layout can be previewed offline before booting the VM.

### P2 — Nice-to-Have & Quality of Life

7. **Complete FORK-9 per-kind workflow defaults:**
   - Update `v3 gfx workflows save` (`workflows.py:785-795`) to apply per-kind model defaults per ADR-0295 (`qwen21` for illustrations/events, `klein4b` for building icons), and add FLUX.3 klein once `HF_TOKEN` is provided.
8. **Offline `render.py` fidelity & batch mod scan:**
   - Support `Corneredtiled` tiling and basic `modify_texture` (`overlay` / `alphamultiply`) in `vic3tools/gui/render.py`, plus `v3 gui fit --mod <dir>` for multi-line / dynamic-width audit across all 11 languages.
9. **Explicit `-Observe` guard for GUI-bridge mods:**
   - Allow `vic3_hooks.ps1` to set `$script:NeedsPlayerCountry = $true` so `run_vic3_sandbox.ps1 -Observe` prints a clear warning (or requires `-ForceObserve`) when run against E&F.
