# BUG-001 installation compatibility regression

The v0.1.1-preview candidate keeps Clang 19.1.7 and targets a locally validated MSVC 14.44 toolset. Testing uses synthetic C++ and does not require game code, archives, save files, or shader inputs.

| Check | Validation |
| --- | --- |
| Installed MSVC 14.44.35207 and SDK 10.0.26100 | Actual portable Clang compiled the lifted-style C++20 fixture with the production flags. The pinned lld-link produced a Windows x64 PE. |
| Official no-host MSVC path | Downloaded and hashed all four Microsoft VSIX files. Exercised the production extraction path with a deliberate interruption, then used the official contents to compile and link. The completed toolset was reused without downloading again. |
| CMake and Ninja | Built an independent C++20 target with the provisioned CRT, descriptor-selected compiler, archiver, linker, SDK resource compiler and manifest tool. Verified configuration in a path containing spaces and checked CMake cache refresh conditions. |
| Newer MSVC alongside supported MSVC | Fixture has MSVC 14.52.37025 in one VS installation and two 14.44 versions in a second. Only the supported series is returned and the newest patch in that series takes precedence. |
| Contaminated Visual Studio environment | Conflicting INCLUDE, LIB, LIBPATH, CL, LINK, SDK and CMake settings were injected. The isolated production environment compiled and linked in a path containing spaces and Japanese characters. |
| Negative toolchain cases | The reported 14.52 descriptor was rejected. An isolated synthetic STL1000 header, a bad SDK header, missing nxrecomp includes, and missing SDK libraries were surfaced using the actual portable compiler and linker. A synthetic unsupported CPU result failed before compilation. |
| Repeated fatal diagnostic | Injected the same compiler error on every shard. With serial scheduling, three failed and 150 were left unscheduled. A simultaneous low-memory indication did not override the explicit compiler error. |
| Interrupted retry | A failed preflight left the original preparation and source receipts untouched. A compatible retry handed the same verified preparation directory to the existing resume path. |
| Diagnostic export | A synthetic compiler failure yielded the fatal message and redacted command while excluding private paths, credentials, and raw source snippets. |

The extracted Microsoft libraries stayed in private temporary storage and are outside the release archive. The local package is for external acceptance. The affected user has yet to validate the revised installer in the reported VS Build Tools 18 environment. Issue #1 remains open.

Shader preparation eventually completed for the second reporter. BUG-002 was dismissed and is outside the candidate.

[BUG-001 root cause](BUG_001_NATIVE_COMPILATION_FAILURE.md)
