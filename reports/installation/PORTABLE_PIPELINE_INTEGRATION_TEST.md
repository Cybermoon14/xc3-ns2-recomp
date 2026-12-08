# Project Ouroboros — Portable Pipeline Synthetic Integration Test Report

## 1. Packaged Artifact Under Test

- **Package Archive:** `xc3-ns2-recomp-v0.1.0-preview-windows-x64.zip`
- **Archive Size:** `318,927,178` bytes
- **Archive SHA-256:** `6c38f860a0ab8137185c28725ac462f7e9de4db1df8d094a1f5e7e3b0eed72f1`
- **Packaged Source Commit (`BUILD_INFO.json`):** `fef8b80d998879ab1a132efbd7f572122e660e74`
- **Extracted Package Verification Location:** `M:\Ouroboros-Public-Preview-Test-v2`
- **Extracted Integrity Check:** `6,929` files verified against `SHA256SUMS.txt` with `0` mismatches (`6,930` entries including `SHA256SUMS.txt` inside archive).

---

## 2. Isolated Synthetic End-to-End Pipeline Execution (`PortablePipelineSyntheticIntegrationTest`)

Executed with `OUROBOROS_TEST_PACKAGE=M:\Ouroboros-Public-Preview-Test-v2` and all host developer tool directories stripped from `PATH` (retaining only the unpacked `toolchain\` directories, WinSDK bin dir, and `Windows\System32`).

| Pipeline Step | Actual Tool Executed | Result |
| --- | --- | --- |
| 1. Packaged Python isolation | `M:\Ouroboros-Public-Preview-Test-v2\toolchain\python\python.exe -I -B -X utf8` | PASS |
| 2. `nxrecomp` bootstrap preflight | `M:\Ouroboros-Public-Preview-Test-v2\tools\nxrecomp_bootstrap.py` (`capstone`, `lz4.block`, `zstandard`, `PIL.Image`, `nxrecomp.*`, 6 workers) | PASS |
| 3. Generic synthetic ARM64 NSO0 lifting | `nxrecomp_bootstrap.py ... lift synth_nso` (`mov w0, #42; ret` NSO0 + `MOD0` + `.eh_frame_hdr`) | PASS |
| 4–5. Parallel C++ shard compilation | `toolchain\llvm\bin\clang-cl.exe` (`ThreadPoolExecutor(max_workers=2)`, `/O1 -std:c++20 -MT`) | PASS |
| 6. x86-64 COFF validation | `scripts/build_lifted_r3.py::validate_coff_x64` on every compiled `.cpp.obj` | PASS |
| 7–8. Resource compile + native linking & run | SDK `rc.exe` on `.rc` with `ouroboros.ico` + `toolchain\llvm\bin\lld-link.exe` -> `synth_test.exe` (`OUROBOROS_SYNTH_OK`) | PASS |
| 9. Generic runtime dependency probe | `toolchain\cmake\bin\cmake.exe` + `ninja.exe` + `clang-cl.exe` (`CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded"`, `nxrt/log.h` + `avutil-61.dll` load) | PASS |
| 10. Shader compilation & SPIR-V validation | `glslangValidator.exe -V --target-env vulkan1.3`, `spirv-val.exe --target-env vulkan1.3`, and `spirv_harness.exe --help` | PASS |

- **Packaged E2E Result:** `Ran 1 test in 14.759s — OK`
- **Full Repository Suite (`python -m unittest discover -s tests -v`):** `Ran 63 tests in 56.684s — OK (skipped=1)` (`test_real_archive_inventory` skipped due to private mod archives).
