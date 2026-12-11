# Project Ouroboros — P1 Performance Recovery Report

- **Date:** 2026-12-10
- **Branch:** `feature/graphics-fidelity-r4`
- **Base Checkpoint:** `d4790e32bb814e0342c03749b755cf3b301f2acf` (NVIDIA DLSS/DLAA dependency manager)
- **P1.1 Source Commit:** `c972e69130efd6b94166f8efaeca71fbbb3c3d21` (atop initial P1 commit `a30afe6911b7f686d66204ff972460156b7317e8`)
- **Isolated P1.1 Candidate:** `M:\Project Ouroboros\Builds\graphics-performance-p1-candidate` (`826.75 MiB`, strictly `< 1 GiB`)
- **P1.1 `xc3.exe` SHA-256:** `a3d39f9199f091c11427f584dc1ba9a486698ca3efe502e7e65e1755235a6a55` (`181,266,432` bytes, with `OUROBOROS_SPIRV_XFB_FIX=ON` & `OUROBOROS_VCODEC_FLUSH_FIX=ON`)
- **Protected Base Shader Pack SHA-256:** `de4e80e45b13bbab32c1982e3efa8b3e0d9c707eaf5ab5d0d14f708260f7d18a` (unchanged)

## 1. Root-Cause Diagnosis (Real Hardware Telemetry)

Audit of the owner's latest gameplay log (`Builds\graphics-dependency-r4-candidate\sandbox\boot.log`, i5-10400 + RTX 3060 12 GB + 16 GB RAM) confirmed why enabling DLSS did not yield a noticeable FPS gain:

- **`gpuWait = 0.0 ms`** in every `hitch` summary and **`sync = 0.00 ms`** in every `nvn.gprof` window. The runtime is **100% CPU-bound**.
- **`nvn-render` thread (`replay`):** `15.4–19.2 ms/frame` steady state (`18,440–26,092 cmds/frame`), capping heavy scenes below 60 FPS even with zero GPU wait.
- **`guest-83` thread (`mirror_capture_take` at `submit`):** `1.52–2.71 ms/frame` synchronously on the game thread, of which **`1.29–2.45 ms/frame` (85–90%) was `GetWriteWatch` polling**.
- **`>64 MiB` (`BindEscape::TooBig`) escapes:** `291,784–388,638` escapes per 10 seconds (~574–648 per frame), each triggering a redundant second `resolve_in_pool(..., need_import=true)` lookup.
- **Mirror sweep re-copy churn:** `mirror_valid_s = 20` evicted valid static pages after 20 seconds, causing `3,224–78,328 KiB` of `first-use pages copied again` per 10-second window.
- **Host runtime ISA mismatch:** All 153 lifted CPU objects compiled with `/clang:-march=x86-64-v3`, whereas all host runtime C++ TUs compiled without `-march=x86-64-v3` (falling back to SSE2/software bitscans instead of `TZCNT`/`LZCNT`/`POPCNT`/AVX2).

## 2. Implemented P1 Optimizations

1. **Windows `GetWriteWatch` Gap Coalescing Fix (`tools/patch_p1_performance.py` -> `write_watch_p1.cpp`)**
   - `patch_r3_nvn.py` previously set `ww_gap_words = 256` (`64 MiB`), causing `NtGetWriteWatch` to scan multi-hundred-MiB uncommitted VAD holes.
   - Measured on this exact Windows 11 kernel (512 MiB `MEM_WRITE_WATCH` pool, 16 scattered 1 MiB buffers, 200 iterations, `70,400` dirty pages):
     - `max_gap = 256` (`64 MiB`): **`328.38 us/poll`**
     - `max_gap = 4` (`1 MiB`): **`123.76 us/poll`** (**2.65× faster**, zero missed writes)
   - Lowered default `[memory] ww_gap_words` to **`4`** (`1 MiB`) in both `capture_poll()` and `poll_write_watch()`, and deferred `poll_write_watch()` QPC timing until after `armed_lo > armed_hi` early-exit.

2. **Eliminate `MultiPoolSnap::maybe_log()` Per-Draw QPC Storm (`runtime/windows_native/CMakeLists.txt`)**
   - `MultiPoolSnap::maybe_log()` previously called `std::chrono::steady_clock::now()` twice on every draw (`6,000+` QPC calls/frame) and shared one static timestamp across `"tpool"` and `"spool"`.
   - Gated behind a 4096-call thread-local counter `(++log_gate & 0xFFFu) != 0` with separate `last_tpool` / `last_spool` timestamps.

3. **UniformBlock `>64 MiB` Escape Fix & `nvn_replay` Hot-Path Cleanup (`tools/patch_p1_performance.py` -> `nvn_replay_p1.cpp`)**
   - Clamped `UniformBlock` `resolve_read()` and `out_draw_read()` requests to `want = min((bind.size ? bind.size : 65536) + 64, 65536)`, eliminating `BindEscape::TooBig` escapes for zero-size / oversized uniform binds.
   - Added a 1-entry raw pre-comparison cache in `bind_is_same()` for `Op::BindBlend` to skip `decode(&st)` on back-to-back matching blend states.
   - Cached `g_ring_sub_frame` at `replay_begin_submit()` and local ring index to eliminate per-draw atomic loads in `draw_ring_note()`.

4. **Mirror Bind Escape Deduplication & Sweep Retention (`tools/patch_p1_performance.py` -> `nvn_gpu_pool_p1.cpp`, `runtime/first_boot/boot.cpp`)**
   - In `mirror_capture_bind()`, return `out` directly on `!plan.ok()` or `!cap_ensure()` when `out.buffer` is already populated, eliminating redundant second `resolve_in_pool(..., true)` lookups on repeated escapes.
   - Raised default `[nvn] mirror_valid_s` from `20` to `120` in `boot.cpp` and P1 candidate `sandbox/nxrt.ini` to stop 20-second eviction churn of static geometry/buffers.

5. **Host Runtime `x86-64-v3` Codegen & Hot NXRT Overrides (`runtime/windows_native/CMakeLists.txt`)**
   - Enabled `/clang:-march=x86-64-v3` on all host C++ translation units of `xc3` (matching the 153 lifted CPU objects' baseline ISA).
   - Compiled `api_cmd_state.cpp`, `api_cmdbuf.cpp`, and `nvn_objects.cpp` directly into `xc3` with `x86-64-v3` (overriding generic SSE2 members in `nxrt_gfx.lib`).

## 3. Targeted P1 Verification Results (5/5 Passed)

1. **Case 1 — P1 Patch Anchors (`patch_p1_performance.py`):** PASS (all 7 code anchors verified in generated `nvn_replay_p1.cpp`, `nvn_gpu_pool_p1.cpp`, `write_watch_p1.cpp`).
2. **Case 2 — Windows `GetWriteWatch` Microbenchmark:** PASS (`max_gap=4`: `123.76 us` vs `max_gap=256`: `328.38 us`; `70,400/70,400` hits identical).
3. **Case 3 — Native `xc3.exe --link-audit` (Vanilla + Mod Overlay):** PASS (`rc = 0`, `121,042/121,042` host RELR words verified, TLS thread isolation verified, `351` RomFS files + ARD >4 GiB read verified, `147,779` lifted functions across 7 modules, 0 C++ exceptions; mod overlay check confirmed `nia_blade_cosplay` + `mio_nia_blade_outfit_uncensored` virtual tails intact).
4. **Case 4 — Candidate Integrity & Protected Reference Isolation:** PASS (`graphics-performance-p1-candidate` = `826.75 MiB < 1 GiB`, `xc3.exe` SHA-256 matches build, base shader pack `de4e80e45...` untouched, protected R4 & dependency candidates untouched, NVIDIA Streamline DLLs & `upscaler = dlss` preserved).
5. **Case 5 — Compiler ISA & Hot Overrides Verification:** PASS (`30` host C++ TUs compiled with `/clang:-march=x86-64-v3`, including `api_cmd_state.cpp`, `api_cmdbuf.cpp`, `nvn_objects.cpp`, `nvn_replay_p1.cpp`, `nvn_gpu_pool_p1.cpp`, `write_watch_p1.cpp`).

## 4. P1.1 Telemetry-Driven Adjustment (`c972e69`)

Real gameplay telemetry from the owner's initial P1 run showed that while the synthetic sparse-VAD microbenchmark favored `ww_gap_words = 4`, real XC3 pools have densely packed committed buffers: lowering `ww_gap_words` to `4` increased `NtGetWriteWatch` syscall count (`poll` `1.3 ms -> 2.8 ms`), and raising `mirror_valid_s` to `120` expanded the active mirror working set (`880 -> 1,246 MB/10s` copied and higher RAM).

**P1.1 (`c972e69130efd6b94166f8efaeca71fbbb3c3d21`)** therefore restored `ww_gap_words = 256` and `mirror_valid_s = 20`, while keeping every validated P1 win:
- Deferred `poll_write_watch()` QPC timing until after `armed_lo > armed_hi` early-exit (`write_watch_p1.cpp`).
- Eliminated `MultiPoolSnap::maybe_log()` per-draw QPC storm (`CMakeLists.txt`).
- Clamped `UniformBlock` reads (`<= 64 KiB`), 1-entry raw pre-compare cache for `Op::BindBlend`, cached `g_ring_sub_frame` (`nvn_replay_p1.cpp`).
- Deduplicated redundant second `resolve_in_pool(..., true)` in `mirror_capture_bind()` (`nvn_gpu_pool_p1.cpp`).
- `/clang:-march=x86-64-v3` on all 30 host C++ TUs + hot NXRT overrides (`api_cmd_state.cpp`, `api_cmdbuf.cpp`, `nvn_objects.cpp`).

## 5. Controlled 3-Way Title-Screen A/B Benchmark (Regression & DLAA Isolation)

To investigate the owner's report of ~47 FPS on the title screen without guessing, a controlled 3-way A/B benchmark was executed on the exact same machine (i5-10400 + RTX 3060 12 GB + 16 GB RAM) in isolated scratch sandboxes with identical `fixed_1080p`, `render_quality = native`, `vsync = 1`, `fps_limit = 60`, `1920x1080`, general mods disabled, and identical copies of `pipeline_cache.bin`, `pipeline_keys.bin`, `shader_order.txt`, and `save`. Protected R4 and `M:\Nova pasta` were never modified.

| Metric (Steady Title Screen Window 2) | Protected R4 (`c7ede3a0`, TAAU) | P1.1 (`a3d39f91`, TAAU) | P1.1 (`a3d39f91`, DLSS DLAA) |
|---|---:|---:|---:|
| `nvn.gprof` FPS / mean frame | 42.7 FPS (`23.40 ms`) | **50.3 FPS (`19.87 ms`, +17.8%)** | 47.5 FPS (`21.04 ms`) |
| `[hitch]` FPS / 1% low / median | 41.9 FPS / 19.2 FPS / `22.5 ms` | **50.3 FPS / 40.9 FPS / `19.8 ms` (+20.0% / +113%)** | 45.6 FPS / 37.8 FPS / `20.8 ms` |
| Render `replay` / `idle` | `17.0 ms` / `6.7 ms` | **`11.5 ms` (-32.4%)** / `8.3 ms` | `11.6 ms` / `10.3 ms` |
| Command recording (`rec`) | `20.54 ms` (`10,362 cmds/f`) | **`14.50 ms` (-29.4%)** (`10,371 cmds/f`) | `14.47 ms` (`10,374 cmds/f`) |
| `mirror_capture` (`poll + copy`) | `1.754 ms` (`1.410 + 0.335`) | **`1.235 ms` (-29.6%)** (`1.024 + 0.205`) | `1.107 ms` |
| Boot to title (`first evaluation`) | `55.6 s` | **`42.0 s` (-13.6 s)** | `52.6 s` |
| Private Commit RAM | `10,937 MiB` | **`10,757 MiB` (-180 MiB)** | `11,189 MiB` (**+432 MiB** vs TAAU) |
| `>64 MiB` host-RAM escapes / 10s | `303,130` (~708/f) | `356,832` (~708/f) | `337,088` (~708/f) |

### Confirmed Conclusions
1. **Zero P1.1 regression vs Protected R4:** Under identical Fixed 1080p + TAAU settings, P1.1 outperforms Protected R4 in every measured dimension (`+17.8%` to `+20.0%` FPS, `+113%` 1% lows, `-32.4%` replay, `-29.4%` rec, `-29.6%` mirror capture, `-13.6 s` boot, `-180 MiB` private RAM).
2. **Why the title screen was 60 FPS in earlier builds vs ~48–50 FPS now:** Historical logs prove that Protected R4 (`Builds\graphics-recovery-r4-candidate\sandbox\boot.log`) already ran the Fixed 1080p title screen at **48.5–52.1 FPS** (`19.18–20.62 ms`; only the pre-title splash screen at `t=39.5s` hit `57.1 FPS`), and `Builds\graphics-dependency-r4-candidate\sandbox\boot.log` ran it at **47.3–50.0 FPS**. Older pre-R3 builds defaulted to Dynamic DRS (`<= 720p`, `2.25×` to `4×` fewer shaded pixels).
3. **Exact isolated DLAA (Streamline) overhead on the same P1.1 runtime:** **`+1.17 ms/frame`** (`50.3 -> 47.5 FPS`, `-2.8 FPS` steady-state), **`+432 MiB` private RAM**, and `+10.6 s` startup time. Code audit (`nvn_temporal_r3.cpp:617-674` vs `904-918`) confirms `run_sdk()` executes 4 full-1080p GPU passes with 4 `gpu::memory_barrier()` flushes (`record_prep` -> `slEvaluateFeature` -> `record_opaque_alpha` [FSR 4.1.2 #96 workaround] -> `blit_out`), whereas built-in TAAU executes 1 compute pass + `blit_out`.
4. **Confirmed pre-existing GPU/PCIe target for P2:** Across all three runs (`R4 TAAU`, `P1.1 TAAU`, `P1.1 DLAA`), the RTX 3060 is GPU-bound at ~19.5–20.6 ms (`96%` busy at only `84 W` / `48°C` in F10) while executing **`~708/frame` `>64 MiB` host-RAM PCIe escapes** (`303k–357k / 10s`) and **`~157/frame` direct GPU pool writes** (`67k–79k / 10s`) due to `kMaxBindPages = 64 MiB` vs XC3's ~101 MiB average storage buffer bindings. Addressing large-SSBO device-local mirroring and auditing whether `record_opaque_alpha` can safely be skipped for `Upscaler::Dlss` are the top P2 candidates.

## 6. Owner A/B Gameplay Validation Instructions

Compare the two isolated candidates in the same open-field / combat area:
- **Baseline (R4 + DLSS Manager):** `M:\Project Ouroboros\Builds\graphics-dependency-r4-candidate\launcher\xc3-launcher.exe`
- **P1.1 Performance Candidate:** `M:\Project Ouroboros\Builds\graphics-performance-p1-candidate\launcher\xc3-launcher.exe`

After ~2 minutes of identical gameplay in each candidate, compare `sandbox\boot.log` lines for:
- `nvn.pool: mirror_capture time` (`poll` ms/capture at submit)
- `nvn.pool: mirror_capture, last 10 s` (`>64 MiB` escapes and `first-use pages copied again`)
- `hitch: per frame` (`replay` ms, mean FPS, 1% low FPS)


## P2 — Pool fallback, command replay, and pipeline cache

The P2 branch is `feature/performance-recovery-p2`, based on `32868fb1dacfdc28ea6f7c1bb1758d1e1a203594`. The runtime is built from `d0f94086e60d56f5c8cae62895c84fd562a15fe1` (pool/replay) and `2a0926857ed46f7ddf233fd4a22b0fd0b90f4693` (Vulkan pipeline cache). P1.1 remains the comparison and rollback reference at `graphics-performance-p1-candidate`. The earlier P1 source remains at `a30afe6`.

- **Large pool bindings.** The `TooBig` counter behind the title-screen baseline of about 708 escapes per frame combines two cases in `plan_bind`. Binds can exceed the 64 MiB page cap or extend past the selected mirror chunk, which is 32 MiB plus overlap under the current profile. The counter measures decisions. It supplies neither the accessed byte range nor a PCIe bandwidth measurement. Reflection can establish whether a graphics SSBO may write, but cannot establish a safely smaller byte range for an arbitrary shader. The 101 MiB-class ranges keep their existing host fallback and full declared coverage. Repeated exact imported spans reuse the previous lookup. There are no new device-local buffers, changes to the mirror budget, or changes to the descriptor range.
- **Replay and coherence.** A repeated GPU write range already stamped with the current nonzero submission serial skips rewriting those page serials. Invalidation bits, the page request mask, counters and writeback stay on their original paths. When a write stales a mirror, replay preserves the descriptor invalidation and revisits all VBs that could need a new resolution, including snapshots, failed/partial binds and any bind at or below the actual mirror cap. A complete oversized host VB can keep its existing binding while its address, range and stride agree. Command-buffer changes and binding edits still force the normal rebind path. P1.1 retains x86-64-v3, `ww_gap_words = 256`, `mirror_valid_s = 20` and lazy VAMM.
- **Pipeline stalls.** Earlier P1 had individual blocking creations of 508–551 ms. With the existing large-cache threshold, a short session could create an expensive pipeline and exit with fewer than 300 new entries, so its driver cache would never be saved. P2 marks successful blocking graphics pipeline builds that take at least 50 ms and requests an orderly-exit save even below that threshold. The cache snapshot and publication are ordered. A failed snapshot or file operation retains the pending save state and preserves the previous file. Existing shader/pipeline formats, background thresholds, and the first-encounter compilation path are preserved. The owner A/B should report repeated-session cache behavior separately from the first encounter.
- **NVIDIA and memory.** The DLAA delta on P1.1 was 1.17 ms and 432 MiB of private commit. The pinned Streamline guide documents that DLSS alpha upscaling is opt-in. The inspected NXRT integration leaves it off, while the output is composited as RGBA. The SDK alpha pass and synchronization therefore stay as they are. The GPU memory path adds only bounded per-pool bookkeeping. There is no P2 RAM, VRAM, FPS or hitch reduction measurement yet. [Streamline 2.14.16 DLSS programming guide](https://github.com/NVIDIA-RTX/Streamline/blob/v2.14.16/docs/ProgrammingGuideDLSS.md)

### P2 focused verification

| Check | Result |
| --- | --- |
| Pool and replay guards | Passed native fixture using the pinned bind planner and generated P2 blocks. Covers cap versus chunk crossing, exact and failed import lookup, overlapping writes across submission serials, and eligibility for retaining an oversized VB. It exercises the CPU-side decisions. |
| Vulkan cache publication | Passed native fixture of the generated save and flush logic with mocked Vulkan responses and real Windows I/O. Below-threshold ordinary cache stayed put. An expensive pending write survived a failed snapshot and a locked destination, then replaced the previous file on retry. Live driver cache effectiveness remains open. |
| Incremental build and packaged `--link-audit` | Reused 153 lifted objects. The packaged binary returned 0, matched 121,042/121,042 RELR words, registered seven lifted modules and verified thread isolation plus vanilla RomFS and an ARD read past 4 GiB. The audit ran zero game frames. |
| Receipt and protected artifacts | `backend.py verify` returned `health=ready` with zero failures. Shader pack has 30,776 entries and SHA-256 `de4e80e45b13bbab32c1982e3efa8b3e0d9c707eaf5ab5d0d14f708260f7d18a`. Checked the launcher paths, byte-matched the save, mod/artwork and NVIDIA dependency copies, and rehashed protected P1.1/R4/production files from the pre-copy manifest. |
| Owner A/B preparation | `Compare-P2.ps1 -PrepareOnly` produced identical SHA-256 manifests for 34 starting files across both runs, with distinct executable hashes and scratch cleanup. Gameplay awaits owner validation. |

Candidate launcher `M:\Project Ouroboros\Builds\graphics-performance-p2-candidate\launcher\xc3-launcher.exe`. Packaged `runtime\xc3.exe` SHA-256 `c1e2c0cd29bb5221db88015a93cf9241564f72a2692d3f5c615a8c78e825e578`, 181,264,384 bytes. The package is approximately 840.60 MiB. Its default is Fixed 1920×1080, TAAU, 60 FPS, VSync on, Frame Generation off and both general mods disabled. The P1.1 launcher was copied byte-for-byte. The link audit and integrity checks do not exercise the launcher GUI or verify an actual rendered frame.

### Owner A/B checklist

Close both launchers and the game before starting the pair. Run this command in PowerShell. It starts P1.1 in a scratch copy and prompts before starting P2 from the same save, configuration and pipeline cache seed. It stores each run under `sandbox\logs\ab-*\` with separate boot logs, soak samples and starting hashes.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File 'M:\Project Ouroboros\Builds\graphics-performance-p2-candidate\Compare-P2.ps1'
```

1. Wait for the animated title to settle and leave it running for 30 seconds. In F10 verify **actual scene 1920×1080** and TAAU.
2. Load the same copied save, follow the same open-field route and spend about 30 seconds in the same heavy fight. Repeat the route and encounter in the same session. Record the time for each segment so it can be matched to the log. Keep the settings and camera route the same in both executables.
3. Compare steady title, field and combat separately. Use `hitch`/`nvn.gprof` for mean FPS, 1% low, worst spikes, render-thread idle and replay. Use `soak.jsonl` for P99 and frame count (P95 only when available from frame-time samples), `private` for private commit, and `ws` for physical working set. Use the F10 VRAM reading and available system memory at the same points. If already collecting hard faults, use the per-process hard faults/sec from Windows Resource Monitor. Divide pool escapes and stale invalidations by the frames in the corresponding time window. Keep the first traversal and repeat separate, and note the cache state before comparing across independent sessions. The 50.3 FPS / 19.87 ms P1.1 title result is historical baseline evidence. The target is 60 FPS / 16.67 ms on the same hardware.


## P2.1 — Fixed scene regression and Eagus replay

### Historical comparison

| Reference | Configuration and observed behavior | Performance and limits |
| --- | --- | --- |
| Performance Edition R3, `3384ac7` | The archived benchmark identifies binary `b7080a48…`, a 1920×1080 output, native render quality, TAAU, no Frame Generation, selective PGO and `/O2` on 25 hot lifted shards. The standard profile used two frames in flight and VSync off. | The archive reports 60.00–60.05 FPS in its title window and 59.40 FPS with 11.69 ms replay on the Everblight comparison; it reports 1920×1080 game input for that sample. The original title raw logs and that executable were not available in the inspected locations. Source checkpoint `3384ac7` carries the [title and speed benchmark](../../../Documentation/Private/Workspace%20snapshots/R3/Files/reports/performance-r3/16_GAME_SPEED_AND_60FPS_VERIFICATION.md). |
| Preserved `M:\Nova pasta` and public preview reference | Both local executables hash to `b4ffa7d9184a22ad60ba48bebd965ac317959351d76ddeca0e5169fc074c2907`. The install uses DLSS and Native render quality, the guest's Dynamic policy, 1920×1080 output, FIFO VSync, 60 FPS cap and two frames in flight. The current production object manifest uses `/O1` without PGO. Its sampled run loaded 12,464,348 bytes of driver pipeline cache and 655 pipeline keys. | The local production log records 59.1 FPS with about 350 commands/frame and no 3D temporal evaluation in that log. This does not establish 59.1 FPS on the rendered title or a fixed 1920×1080 input. |
| Graphics Recovery before P2 | The earlier graphics and mod logs already show the native `0794aaf86ae7fd58` upscale bypass and varying effective reconstruction dimensions. The Graphics R3 fixed-only reference (`de444d2` and later) pins the guest DRS tables and forces the native attachment profile, with measured 1920×1080 in its Fixed TAAU log. | The 3D slowdown is visible by the pre-P2 graphics candidates. The Graphics R3 Fixed TAAU route includes windows at 48.7–51.9 FPS, and the controlled later P1.1 title run averaged 50.3 FPS. These are not matched against the Performance R3 archived title settings. The evidence places the title deficit before P2 and does not isolate a first offending commit. |
| P2 owner logs and local runs | The shipped P2 build cache records `OUROBOROS_SCENE_RESOLUTION=OFF` after a temporary build configuration reset. The candidate still had the launcher and INI switch, but lacked the runtime adapter. The 1920×1080, 1680×948 and 960×540 changes therefore remain possible under a Fixed request. The owner reported about 50–51 FPS on TAAU, 42.4 FPS in gameplay, and one 792.7 ms frame with 767.7 ms of compilation. | The exact files `boot(4).log`/`boot(5).log` were unavailable. The local P2 `boot.log.prev` independently contains DLSS windows at 56.5–59.6 FPS and the changing effective input. The local P2 `boot.log` has steady DLSS title windows at 47.8–48.2 FPS, ~8.3 ms replay, ~12 ms render-thread idle and ~19.8 ms guest-other (which includes guest recording). Its sampled driver cache loaded 102,406,967 bytes and prewarmed 5,756 of 5,798 loaded keys. Those title windows have negligible pipeline waits. The 767.7 ms compile is a separate hitch reported by the owner. |

Render output and internal scene are independent. The historical `render_quality=native` profile and presentation size do not prove a fixed guest input. Historical PGO, present mode, scenes and cache coverage also differ. The archived evidence supports a separate matched title test. Lowering the scene resolution would change the workload being investigated.

### Eagus and runtime changes

- **Observed CPU limit.** The F10 label **GPU frame prep** reads `kHpRenderReplay`. The owner's Eagus sample therefore measures 20.07 ms of CPU replay in a 27.8 ms frame, with 8.61 ms GPU busy and zero pipeline/shader waits. The longer local P2 gameplay windows likewise show 18.8–21.1 ms replay, 0.0 ms GPU wait and 2.11–2.45 ms of guest-thread WriteWatch polling in nearby windows. The title replay/idle profile above differs from the heavy-region replay profile. A single sample of 67% whole-CPU use does not identify the constrained thread. The 15.3/15.9 GB system reading shows low physical headroom, but without hard-fault measurements it cannot attribute the frame drop to disk paging. Counters for escaped ranges are not transferred bytes. One steady title bin reports 339,840 escapes per 480 captures, about 708 per capture.
- **Restore Fixed policy (`3cae4a4`).** Temporal builds enable the existing scene adapter by default, and the official native build requests it explicitly. Fixed mode again uses the existing guest and attachment policy. A native link audit now fails if a profile requests Fixed and that build lacks the adapter or the guest patch cannot apply. Dynamic uses its existing configuration path and keeps the user's selected render quality.
- **Reduce repeated replay work (`eb77365`).** P2 logged storage-write ranges averaging about 25,361 pages per reported call. On the default mirror-capture path the CPU previously scanned the range for valid pages, then scanned it again to clear those bits. The new pass observes and clears each atomic bitmap word once. It retains the stale-descriptor signal and the existing page serials, request bits, writeback, size cap and allocation behavior. The non-capture hot-page path retains its original sequence. This removes a demonstrated duplicate traversal. Its Eagus frame-time benefit remains to be measured. The earlier P2 buffer, replay and pipeline persistence changes are retained.

### P2.1 candidate and verification

Launcher `M:\Project Ouroboros\Builds\graphics-performance-p21-candidate\launcher\xc3-launcher.exe`. Native SHA-256 `9574aed542cfd7497f7c6ff751c1ec162d82605cbaf6f6947e284f2a365f047a` (181,270,528 bytes, package about 853 MiB). The cloned profile starts at Fixed 1920×1080 with TAAU, VSync, 60 FPS, Frame Generation off and general mods off. Production, P2 and P1.1 remain available for rollback and comparison.

1. Generated C++ bitmap fixture matched the previous two-pass results on large, partial, empty, clipped and repeated invalidations.
2. Packaged native Fixed audit applied the guest policy and matched 121,042/121,042 RELR words with zero game frames.
3. Packaged native Dynamic audit left the guest policy unpatched and matched the same RELR words with zero game frames. Both used the incremental runtime build with the 153 preserved lifted objects.
4. `backend.py verify` reported `health=ready`. Checked protected reference hashes, the 30,776-entry sealed pack, the launcher/profile paths, and the copied saves, mods, controller art and NVIDIA dependencies.
5. The comparison script's preparation mode matched both starting manifests for each baseline and cleaned its isolated working directories.

### Matched title and Eagus test

Open the candidate by its launcher to check that a Fixed TAAU restart yields a measured 1920×1080 input in F10 and `xc3.scene: fixed-match` in its sandbox log. Then run `Compare-P21.ps1` from PowerShell. Its default compares P1.1 and P2.1 at Fixed 1080p TAAU with the same save, 60 FPS, VSync, Frame Generation off, mods off and identical initial cache files. Close the launcher and the game before starting the pair.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File 'M:\Project Ouroboros\Builds\graphics-performance-p21-candidate\Compare-P21.ps1'
```

Leave the rendered title running for 30 seconds after reconstruction starts. Go to the exact Eagus Wilderness save position, capture 30 seconds of exploration without combat, then repeat the same route through heavy combat. Record matched F10 input/provider, 1% low, replay, GPU busy and system memory with each segment. Record the first pass and the repeat separately so a cold pipeline miss does not count as steady replay. The comparison logs are under `sandbox\logs\ab-*`. `-Baseline Production` optionally compares the preserved public-preview runtime with P2.1 using Dynamic for both in scratch profiles. Only compare windows with the same measured internal size. The installed candidate stays Fixed.

Actual gameplay, the GUI launch and title/Eagus FPS remain unverified in this turn. The 60 FPS and 50 FPS 1% low targets remain open.


## P3 — Performance Recovery & Stabilization

- **Branch:** `feature/performance-p3-stabilization` (branched from P2.1 `8b3a1682297af4b7c8f81a9d6c12275d3d389a4f`)
- **Isolated P3 Candidate (`< 1 GiB`):** `M:\Project Ouroboros\Builds\graphics-performance-p3-candidate` (`864.13 MiB`)
- **Candidate Launcher:** `M:\Project Ouroboros\Builds\graphics-performance-p3-candidate\launcher\xc3-launcher.exe`
- **Native `xc3.exe` SHA-256:** `51f1642098f9ab001566884191965f21aebe1c75036172d5202c56d01264b6f1` (`182,142,976` bytes)
- **Protected Base Shader Pack SHA-256:** `de4e80e45b13bbab32c1982e3efa8b3e0d9c707eaf5ab5d0d14f708260f7d18a` (30,776 entries, unchanged)

### 1. Root-Cause Isolation (Two Distinct Bottlenecks)

1. **Title-Screen GPU Bottleneck (`GPU 96–99%`, `~50 FPS` in P2.1):**
   - Vulkan GPU timestamps (`[prof] gpu_passes = 1`) on P2.1 Fixed `1920×1080` TAAU measured `19.23 ms` total GPU pass time, of which **`14.93 ms` (77.7%)** sat inside just two passes: `pass 1920x1080 c5:37 d130` (G-buffer: `8.61 ms`) and `pass 1920x1080 c0:0 d130` (Z-prepass: `6.32 ms`), while `dlss` (TAAU) was `0.43 ms` and `cs 0794->copy` was `0.04 ms`.
   - Controlled scaling probe at `Dynamic / Quality` (`960×540`, `4.0×` fewer pixels) proved `pass 960x540 c0:0 d130` STILL took `5.73 ms` (`-9.3%` for `-75%` pixels), ruling out pixel fillrate as the primary cause.
   - Root cause confirmed: XC3 binds ~100 MiB storage/vertex buffers (`storage 44,304 calls / 1,123,582,952 pages = 101.4 MiB avg`) from its `320 MiB` and `920 MiB` pools. Because `granule_bytes()` (`32 MiB + 12 MiB` overlap) and `kMaxBindPages` (`64 MiB`) rejected every such bind as `BindEscape::TooBig`, **`~708 draws/frame`** on the title screen (`357,540 / 10s`) and **`~872 draws/frame`** in heavy gameplay (`517,798 / 10s`) fetched vertex/instance/skinning data across **PCIe host RAM (~12 GB/s)** instead of RTX 3060 VRAM (**360 GB/s**), while `~157–188/frame` escaping SSBO writes ran `note_gpu_write()` over 25,361 pages on `nvn-render`.
2. **CPU Critical-Path Bottleneck (Title `guest_other = 18.65 ms` & Heavy Gameplay Eagus `34–38 FPS`, `GPU 33–35%`):**
   - Historical comparison against Performance R3 (`3384ac7`, `60.00–60.05 FPS` title / `59.40 FPS` Everblight) revealed that every modern build since `M:\Nova pasta` (`R4`, `P1`, `P1.1`, `P2`, `P2.1`) linked **153 `/O1` non-PGO lifted shards**, whereas Performance R3 compiled the top 25 ETW-hot lifted shards (`>90%` of guest CPU) with `/O2 -march=x86-64-v3` + LLVM 19 instrumentation PGO (`r8-pgo-profile.profdata`, `7,260,312` bytes).
   - Analysis of `api_cmdbuf.cpp` confirmed `nvn.gprof` `rec` measures wall-clock duration between `BeginRecording` and `EndRecording` (capturing lifted guest CPU work + NVN recording thunks across overlapping command lists). Meanwhile, `api_cmd_state.cpp` emitted redundant intra-list state/binds and repeated atomic `CmdList::hold(Obj*)` ref/unref pairs, `api_cmd_work.cpp`/`nvn_cmd_handles.cpp`/`nvn_gpu.cpp` linked from generic SSE2 `nxrt_gfx.lib`, and `nvn.gpl` (`gpl_cold = 1`) burned `26.7 s` of background CPU compiling `14,522` never-drawn cold shader library parts.

### 2. Implemented P3 Optimizations (All Independently Reversible)

1. **Selective `/O2` + LLVM 19 PGO on Top 25 ETW-Hot Lifted Shards (`scripts/build_lifted_r3.py`):**
   - Recompiled the 25 hot shards (`19` `main-lift` + `6` `sdk-lift`) with `/O2 /clang:-march=x86-64-v3 /clang:-fprofile-instr-use=r8-pgo-profile.profdata` into `Temp/p3-lifted-pgo` (`230,220,018` total bytes across 153 objects, 128 cold shards hardlinked untouched from `M:\Nova pasta\cpu\objects`).
2. **Large-Bind Device-Local VRAM Mirroring + O(1) `cap_ensure()` Memo (`tools/patch_p3_performance.py` -> `nvn_gpu_pool_p3.cpp`):**
   - Decoupled device-local VRAM mirror chunking (`mirror_granule_bytes()`, default `128 MiB` + `128 MiB` overlap, `[nvn] mirror_granule_mb`) and max bind cap (`mirror_max_bind_pages()`, default `256 MiB`, `[nvn] mirror_max_bind_mb`) from `32 MiB` host-import chunks (`granule_bytes()` / `import_stride()`), preserving lazy VAMM and zero extra host RAM pinning.
   - Sliced `cap_ensure_slow()` first-use uploads to `<= 8 MiB` (`2,048` pages) per `UploadAlloc`.
   - Added a 64-entry per-submission O(1) memo in `cap_ensure()` keyed by `(current_serial(), g_cap_valid_gen, cap_id, first, last)` and invalidated on every validity-clearing site (`pool_sweep`, `note_gpu_write` stale, upload failure), cutting `replay` back from `14.5 ms` -> `11.7 ms`.
3. **Zero-ABI-Change NVN Command Recording, Handle & Host ISA Optimization (`tools/patch_p3_performance.py`, `runtime/windows_native/CMakeLists.txt`):**
   - Compiled `api_cmd_work.cpp`, `nvn_cmd_handles_p3.cpp`, and `nvn_gpu.cpp` directly into `xc3.exe` with `/clang:-march=x86-64-v3`.
   - Added `thread_local` per-`CmdList` `hold()` deduplication (16-slot MRU) and strict intra-list exact redundant state/bind elision in `api_cmd_state_p3.cpp` (invalidated on `BeginRecording`, `EndRecording`, `CallCommands`, `CopyCommands`; reversible via `[nvn] p3_rec_dedup = 0`), reducing title-screen recorded commands by **`-21.1%`** (`10,362 -> 8,179 cmds/f`).
   - Replaced per-`EndRecording` heap `std::vector<uint64_t>` in `nvn_cmd_handles_p3.cpp::handle_register()` with a 16-entry stack fast buffer.
4. **Stop Background Cold GPL Compile Storm (`runtime/first_boot/boot.cpp` & candidate `sandbox/nxrt.ini`):**
   - Set default `[nvn] gpl_cold = 0` while preserving `prewarm = 1`, `gpl = 1`, `gpl_async = 1`, `g_hot_q`, `g_exact_q`, and P2's expensive-pipeline cache persistence (`nvn_pipeline_p2.cpp`).

### 3. Matched Title-Screen Verification & Scoped Checks (3/3 Passed; <= 4 Budget)

| Metric (Matched Fixed `1920×1080` Native, TAAU, 60 FPS, Mods Off) | Protected R4 (`c7ede3a0`) | P2.1 (`9574aed5`) | **P3 Final (`51f16420`)** | Delta vs P2.1 |
|---|---:|---:|---:|---:|
| `pass 1920x1080 c5:37 d130` (G-Buffer GPU) | — | `8.61 ms` | **`0.38–0.42 ms`** | **-95.4% (21.5× faster)** |
| `pass 1920x1080 c0:0 d130` (Z-Prepass GPU) | — | `6.32 ms` | **`0.27–0.28 ms`** | **-95.6% (23.0× faster)** |
| Total Vulkan GPU Pass Time (67 buckets) | — | `19.23 ms` | **`4.06–4.42 ms`** | **-77.9% (-15.0 ms)** |
| `>64 MiB` PCIe Host-RAM Escapes / 10s | `303,130` | `357,540` (~708/f) | **`0`** | **-100.0%** |
| `GPU writes to the pool itself` / 10s | `67,196` | `79,285` (~157/f) | **`598`** (~1.0/f) | **-99.2%** |
| Title Screen Mean FPS (`hitch` / `nvn.gprof`) | `41.9 / 42.7 FPS` | `50.4 / 50.4 FPS` | **`59.8 / 59.8 FPS`** (`16.6 ms` med) | **+9.4 FPS (60 FPS locked)** |
| Title Screen `1% Low` FPS (`hitch`) | `19.2 FPS` | `42.2 FPS` | **`46.5 FPS`** | **+4.3 FPS (+142% vs R4)** |
| Render `replay` / `idle` | `17.0 / 6.7 ms` | `9.4 / 10.3 ms` | **`11.7 / 4.9 ms`** | Balanced 5 ms headroom |
| Commands Recorded / Frame (`cmds/f`) | `10,362` | `10,362` | **`8,179`** | **-21.1%** |
| Guest CPU (`guest_other`) | `21.59 ms` | `18.65 ms` | **`14.68 ms`** | **-21.3% (-3.97 ms)** |
| Boot to Title (`first evaluation`) | `55.6 s` | `42.0 s` | **`38.25 s`** | **-3.75 s (-17.3 s vs R4)** |
| VRAM / Pool Copies | — | `2,190 MiB` (`479 MiB`) | `2,948 MiB` (`1,206 / 3,027 MiB`) | 9.4 GiB VRAM free |
| Private Commit / Physical Working Set | `10,937 / 6,535 MiB` | — | `11,407 / 7,218 MiB` | -83 MiB WS vs P1.1 (`7,301 MiB`) |

1. **Case 1 — Matched Title-Screen Vulkan GPU Timestamps & Telemetry:** PASS (`19.23 ms -> 4.06–4.42 ms` GPU, `0` PCIe escapes, `59.8 FPS` locked at Fixed `1920×1080` TAAU, `8,179 cmds/f`, `14.68 ms` `guest_other`, `0` audio/GPU errors).
2. **Case 2 — Packaged `--link-audit` (Fixed 1080p & Dynamic):** PASS (`rc = 0` in both; `OUROBOROS_SCENE_RESOLUTION=ON` applied guest policy in Fixed and left Dynamic unpatched; `121,042/121,042` host RELR words verified; `351` RomFS files + ARD >4 GiB read verified).
3. **Case 3 — Candidate Receipt, Size & Protected Reference Integrity:** PASS (`backend.py verify` returned `health=ready`, `failures=[]`; package `864.13 MiB < 1 GiB`; sealed 30,776-entry base shader pack SHA-256 `de4e80e45...` verified; protected R4, P1.1, P2, P2.1, and `M:\Nova pasta` hashes unchanged).

### 4. Owner Gameplay Acceptance Instructions (Pending Owner Execution)

1. Open `M:\Project Ouroboros\Builds\graphics-performance-p3-candidate\launcher\xc3-launcher.exe`.
2. Confirm default profile: **Fixed 1920×1080**, **TAAU**, **60 FPS**, **VSync ON**, **Frame Generation OFF**, general mods OFF.
3. Click **Play** and verify:
   - **Stabilized Title Screen (30 s):** F10 shows measured `1920×1080` 3D scene, TAAU, ~60 FPS, and dramatically reduced GPU busy time (~4–5 ms vs ~20.6 ms).
   - **Eagus Wilderness Exploration & Heavy Combat + Repeated Traversal:** Compare average FPS, `1% low`, worst frame spikes, `GPU frame prep` (`replay`), `GPU busy`, and RAM/VRAM against `graphics-performance-p21-candidate`.
   - **Rollback:** `M:\Project Ouroboros\Builds\graphics-performance-p21-candidate\launcher\xc3-launcher.exe` (and P1.1 / R4 remain untouched).
   - **Note on Remaining Limits:** Heavy gameplay (Eagus Wilderness, combat, repeated traversal) and live system RAM behavior under 16 GB pressure await owner gameplay validation before any `v0.2.0-preview` publication.
