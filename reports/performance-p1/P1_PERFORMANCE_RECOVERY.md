# Project Ouroboros — P1 Performance Recovery Report

- **Date:** 2026-12-10
- **Branch:** `feature/graphics-fidelity-r4`
- **Base Checkpoint:** `d4790e32bb814e0342c03749b755cf3b301f2acf` (NVIDIA DLSS/DLAA dependency manager)
- **Isolated P1 Candidate:** `M:\Project Ouroboros\Builds\graphics-performance-p1-candidate` (`826.75 MiB`, strictly `< 1 GiB`)
- **P1 `xc3.exe` SHA-256:** `c3a8ae292886bb05918b6d88cb668f4d5202d33733b8dcce695a6e90aa3e6a22` (`181,266,432` bytes, with `OUROBOROS_SPIRV_XFB_FIX=ON` & `OUROBOROS_VCODEC_FLUSH_FIX=ON`)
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

## 4. Owner A/B Gameplay Validation Instructions

Compare the two isolated candidates in the same open-field / combat area:
- **Baseline (R4 + DLSS Manager):** `M:\Project Ouroboros\Builds\graphics-dependency-r4-candidate\launcher\xc3-launcher.exe`
- **P1 Performance Candidate:** `M:\Project Ouroboros\Builds\graphics-performance-p1-candidate\launcher\xc3-launcher.exe`

After ~2 minutes of identical gameplay in each candidate, compare `sandbox\boot.log` lines for:
- `nvn.pool: mirror_capture time` (`poll` ms/capture at submit)
- `nvn.pool: mirror_capture, last 10 s` (`>64 MiB` escapes and `first-use pages copied again`)
- `hitch: per frame` (`replay` ms, mean FPS, 1% low FPS)
