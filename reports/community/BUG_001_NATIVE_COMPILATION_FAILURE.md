# BUG-001 — Native C++ compilation failure

## Confirmed cause

GitHub Issue #1 and the two detailed shard logs identify the same incompatibility. The portable compiler was Clang 19.1.7. Visual Studio Build Tools 18 selected MSVC 14.52.37025 through its default toolset. Its STL rejected Clang 19 in \`yvals_core.h:923\` with \`STL1000: Unexpected compiler version, expected Clang 22 or newer.\`

The failure JSON records 146 failed lifted shards with STL1000 and zero OOM indications. Seven module table units passed. The failing lifted units include \`nxrecomp/cxx.h\`, which brings in the C++ STL. The reported host has a Core i7-13700K, 32 GB RAM and an RTX 4070 Ti. The GPU's SUPER designation is unverified.

[GitHub Issue #1](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/1)

## Candidate correction

- Launcher discovery enumerates Visual Studio installations and accepts complete MSVC 14.44 toolsets even when a newer default toolset is selected. It reuses compatible installed components or cached official components. Existing incompatible descriptors are rejected. On user consent, the normal provisioner acquires four SHA-256-pinned Microsoft VSIX components locally, including the CRT import libraries in the Store package.
- The exact production Clang settings compile an original C++20 lifted-style unit through the real nxrecomp, STL, CRT, SDK and LLVM header chain. The selected x64 lld-link then produces a PE linked against the selected libraries. The probe checks host x86-64-v3 features, records actual commands and does not run its output.
- The build isolates default compiler and linker flags, uses descriptor-selected INCLUDE, LIB and LIBPATH, fixes the CMake compiler, linker, archiver and SDK tools, and refreshes an incompatible CMake cache. The existing per-object fingerprints bind the compiler and relevant headers. Native stage fingerprints also bind the selected link tools, SDK and CRT files.
- The installer retains verified game preparation data and retries by source identity. The object builder stops scheduling new shards after three equal compiler errors while letting active jobs finish. Copy Diagnostics shares structured, sanitized compiler details.

The candidate retains LLVM 19.1.7. Microsoft's headers and STL compatibility guard were left intact. The shader pipeline remains at the published implementation.

## Evidence and acceptance

The primary compatible environment is MSVC 14.44.35207 with Windows SDK 10.0.26100 and the actual portable Clang 19.1.7/lld-link. See the regression report for tested negative cases. The external user's existing Visual Studio installation and the original issue remain in place. Full external acceptance depends on the affected user retrying with their existing prepared data.

[Regression report](INSTALLATION_COMPATIBILITY_REGRESSION.md)
