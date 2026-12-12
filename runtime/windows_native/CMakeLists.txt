cmake_minimum_required(VERSION 3.25)
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded")
project(xc3_windows_native LANGUAGES CXX RC)

if(NOT MSVC OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
  message(FATAL_ERROR "Use clang-cl for AMD64 Windows")
endif()

get_filename_component(workspace "${CMAKE_CURRENT_SOURCE_DIR}/../.." ABSOLUTE)
set(OUROBOROS_ARTIFACT_ROOT "${workspace}" CACHE PATH "Read-only root for verified inherited artifacts")
set(snapshot "${OUROBOROS_ARTIFACT_ROOT}/backups/ouroboros-c49e59a/builds")
option(OUROBOROS_RUNTIME_V036 "Link XC2 v0.3.6 nxrt/nxrt_gfx runtime (PR #192/#194, FFmpeg HW decode, Vorbis, Play UI)" OFF)
option(OUROBOROS_PLAY_UI "Enable in-game F1 Settings Menu and F10 Performance HUD via nxrt::play" OFF)
option(OUROBOROS_R7_UI_CATALOG "Enable the R7 in-game UI catalog" OFF)
option(OUROBOROS_R6_PROMPTS "Enable local Switch 2 controller prompt overlays" OFF)
set(OUROBOROS_NXRT_V036_DIR "${workspace}/builds/windows-performance-r1/nxrt-v036" CACHE PATH "Build directory of nxrt v0.3.6")
if(OUROBOROS_RUNTIME_V036)
  set(xc2 "${OUROBOROS_ARTIFACT_ROOT}/local/xc2-v0.3.6-study")
else()
  set(xc2 "${OUROBOROS_ARTIFACT_ROOT}/references/xc2-ns2-recomp")
endif()
set(OUROBOROS_XC2_SOURCE_DIR "${xc2}" CACHE PATH "Explicit verified XC2 source checkout")
set(xc2 "${OUROBOROS_XC2_SOURCE_DIR}")
set(OUROBOROS_MEDIA_DIR "${OUROBOROS_ARTIFACT_ROOT}/dependencies/media-r1" CACHE PATH "FFmpeg and codec import libraries")
set(OUROBOROS_SPIRV_VALIDATOR "${OUROBOROS_ARTIFACT_ROOT}/dependencies/spirv-tools/ucrt64/bin/spirv-val.exe" CACHE FILEPATH "SPIR-V validator")
set(OUROBOROS_SDK_EXTRA_LIFTER "${OUROBOROS_ARTIFACT_ROOT}/references/xc3-linux-port/recomp" CACHE PATH "SDK recompiler package parent")
set(vendor "${xc2}/third_party/fefw-recomp")
set(dependencies "${OUROBOROS_GFX_DEPS}")
set(OUROBOROS_LIFTED_DIR "${snapshot}/m4-first-boot/CMakeFiles/xc3_lift.dir" CACHE PATH "Directory containing the 153 lifted .cpp.obj files")
file(GLOB_RECURSE lifted "${OUROBOROS_LIFTED_DIR}/*.cpp.obj")
list(LENGTH lifted object_count)
if(NOT object_count EQUAL 153)
  message(FATAL_ERROR "Expected 153 verified Microsoft x64 objects in ${OUROBOROS_LIFTED_DIR}, found ${object_count}")
endif()
set_source_files_properties(${lifted} PROPERTIES EXTERNAL_OBJECT TRUE)

set(OUROBOROS_MODULE_TABLE "${snapshot}/m6-vulkan/module_table.inc" CACHE FILEPATH
  "Module table generated from the verified ExeFS")
configure_file("${OUROBOROS_MODULE_TABLE}" module_table.inc COPYONLY)
file(READ "${xc2}/xc2/src/x2_opus301.cpp" opus)
set(output_copy "    std::memcpy(reinterpret_cast<void*>(static_cast<uintptr_t>(out)), r->data, r->n);")
string(FIND "${opus}" "${output_copy}" matched)
if(matched LESS 0)
  message(FATAL_ERROR "The pinned Opus PCM path changed")
endif()
string(REPLACE "${output_copy}" "${output_copy}
    static std::atomic<unsigned> measured{};
    if (r->n && measured.fetch_add(1, std::memory_order_relaxed) < 12) {
        size_t nonzero = 0;
        for (size_t pos = 0; pos < r->n; ++pos) nonzero += (r->data[pos] != 0);
        NXLOG_I(kTag, \"XC3 PCM from SDK: samples=%d bytes=%zu nonzero_bytes=%zu\", r->samples, r->n, nonzero);
    }" opus "${opus}")
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/xc3_opus.cpp" CONTENT "${opus}" @ONLY)

set(OUROBOROS_WIN_RC "")
if(WIN32 AND EXISTS "${workspace}/resources/windows/xc3.rc" AND EXISTS "${workspace}/assets/branding/ouroboros.ico")
  set(OUROBOROS_WIN_RC "${workspace}/resources/windows/xc3.rc")
endif()
add_executable(xc3 ../first_boot/boot.cpp ../first_boot/vulkan_boot.cpp
               "${CMAKE_CURRENT_BINARY_DIR}/xc3_opus.cpp" "${xc2}/xc2/src/x2_audio301.cpp" ${lifted} ${OUROBOROS_WIN_RC})
target_compile_features(xc3 PRIVATE cxx_std_20)
target_compile_definitions(xc3 PRIVATE OUROBOROS_VULKAN=1 OUROBOROS_OPUS_BRIDGE=1
                           VK_NO_PROTOTYPES VK_USE_PLATFORM_WIN32_KHR NOMINMAX WIN32_LEAN_AND_MEAN)
target_include_directories(xc3 PRIVATE "${CMAKE_CURRENT_BINARY_DIR}"
  "${vendor}/runtime/include" "${vendor}/runtime/src/services" "${vendor}/recomp/include"
  "${dependencies}/vulkan_headers/include" "${dependencies}/volk" "${dependencies}/vma/include")
set(libs "${snapshot}/m6-vulkan/nxrt")
if(OUROBOROS_RUNTIME_V036)
  set(v036 "${OUROBOROS_NXRT_V036_DIR}")
  set(media_r1 "${OUROBOROS_MEDIA_DIR}")
  # XC3 Switch 2 SDK 21.4 compatibility overrides (same 2 clean patches from M4 first_boot, keeping v0.3.6 source untouched):
  # 1. IHidServer cmd 3150 SetMouseLibraryVersion
  set(v036_hid "${vendor}/runtime/src/services/hid.cpp")
  file(READ "${v036_hid}" v036_hid_text)
  set(v036_hid_anchor "    // ---- resource and the device activations")
  string(FIND "${v036_hid_text}" "${v036_hid_anchor}" v036_hid_pos)
  if(v036_hid_pos LESS 0)
    message(FATAL_ERROR "v0.3.6 hid.cpp anchor changed")
  endif()
  file(READ "${CMAKE_CURRENT_SOURCE_DIR}/../first_boot/hid_mouse_version.inc" v036_mouse_handler)
  string(REPLACE "${v036_hid_anchor}" "${v036_mouse_handler}\n${v036_hid_anchor}" v036_hid_text "${v036_hid_text}")
  file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/hid_v036_xc3.cpp" CONTENT "${v036_hid_text}" @ONLY)
  # 2. AOC discovery against title.program_id (0x010074f013262000) instead of Program 1 process_program_id
  set(v036_misc "${vendor}/runtime/src/services/misc.cpp")
  file(READ "${v036_misc}" v036_misc_text)
  set(v036_aoc_anchor "static std::string aoc_romfs_dir()")
  set(v036_aoc_end "// ---- caps:u (caps:su is in album.cpp)")
  string(FIND "${v036_misc_text}" "${v036_aoc_anchor}" v036_aoc_start)
  string(FIND "${v036_misc_text}" "${v036_aoc_end}" v036_aoc_stop)
  if(v036_aoc_start LESS 0 OR v036_aoc_stop LESS v036_aoc_start)
    message(FATAL_ERROR "v0.3.6 misc.cpp AOC anchor changed")
  endif()
  math(EXPR v036_aoc_len "${v036_aoc_stop} - ${v036_aoc_start}")
  string(SUBSTRING "${v036_misc_text}" 0 ${v036_aoc_start} v036_misc_pre)
  string(SUBSTRING "${v036_misc_text}" ${v036_aoc_start} ${v036_aoc_len} v036_aoc_body)
  string(SUBSTRING "${v036_misc_text}" ${v036_aoc_stop} -1 v036_misc_suf)
  string(REPLACE "profile().program_id" "aoc_application_id()" v036_aoc_body "${v036_aoc_body}")
  set(v036_aoc_app "static uint64_t aoc_application_id() { return static_cast<uint64_t>(config_get_int(\"title\", \"program_id\", static_cast<int64_t>(profile().program_id))); }")
  file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/misc_v036_xc3.cpp" CONTENT "${v036_misc_pre}${v036_aoc_app}\n${v036_aoc_body}${v036_misc_suf}" @ONLY)
  target_sources(xc3 PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/hid_v036_xc3.cpp" "${CMAKE_CURRENT_BINARY_DIR}/misc_v036_xc3.cpp")
  # 3. XC3 switches between multiple TexturePools per frame; keep an 8-slot per-pool TpoolSnap/SpoolSnap cache
  #    instead of discarding and full-copying thousands of entries on every pool switch (saves ~21% of nvn-render CPU).
  option(OUROBOROS_TPOOL_MULTISNAP "Multi-pool TpoolSnap/SpoolSnap cache in nvn_replay for XC3" ON)
  if(OUROBOROS_TPOOL_MULTISNAP)
    file(READ "${vendor}/runtime/src/gfx/nvn/nvn_replay.cpp" v036_replay)
    string(REPLACE "\r\n" "\n" v036_replay "${v036_replay}")
    set(tpool_anchor_1 "TpoolSnap g_tpool_snap;\nSpoolSnap g_spool_snap;")
    set(tpool_anchor_2 "        g_tpool_snap.sync(S.tpool.get());\n        g_spool_snap.sync(S.spool.get());")
    set(tpool_anchor_3 "        if (g_tpool_snap.pool.get() != S.tpool.get()) g_tpool_snap.sync(S.tpool.get());\n        if (tid < g_tpool_snap.entries.size()) {\n            const TpoolSnap::Entry& e = g_tpool_snap.entries[tid];")
    set(tpool_anchor_4 "        if (g_spool_snap.pool.get() != S.spool.get()) g_spool_snap.sync(S.spool.get());\n        if (sid < g_spool_snap.entries.size() && g_spool_snap.entries[sid].used) {\n            r.smp_ptr = &g_spool_snap.entries[sid].smp;\n            r.vk_sampler = g_spool_snap.get_vk(sid);")
    set(tpool_anchor_5 "    g_tpool_snap.clear();\n    g_spool_snap.clear();")
    foreach(ta tpool_anchor_1 tpool_anchor_2 tpool_anchor_3 tpool_anchor_4 tpool_anchor_5)
      string(FIND "${v036_replay}" "${${ta}}" tpos)
      if(tpos LESS 0)
        message(FATAL_ERROR "v0.3.6 nvn_replay.cpp multi-pool anchor ${ta} changed")
      endif()
    endforeach()
    string(REPLACE "${tpool_anchor_1}" [=[
template<typename SnapT, typename PoolT>
struct MultiPoolSnap {
    static constexpr size_t kSlots = 8;
    SnapT slots[kSlots];
    uint64_t stamp[kSlots]{};
    uint64_t tick = 0;
    uint64_t hits_active = 0;
    uint64_t hits_slot = 0;
    uint64_t misses_free = 0;
    uint64_t evictions = 0;
    SnapT* active = &slots[0];
    SnapT* sync(PoolT* p) {
        if (!p) return active;
        if (active->pool.get() == p) {
            ++hits_active;
            active->sync(p);
            return active;
        }
        size_t lru = 0;
        bool has_free = false;
        for (size_t i = 0; i < kSlots; ++i) {
            if (slots[i].pool.get() == p) {
                ++hits_slot;
                active = &slots[i];
                stamp[i] = ++tick;
                active->sync(p);
                return active;
            }
            if (!slots[i].pool && !has_free) { lru = i; has_free = true; }
            if (!has_free && stamp[i] < stamp[lru]) lru = i;
        }
        if (has_free) ++misses_free;
        else ++evictions;
        active = &slots[lru];
        stamp[lru] = ++tick;
        active->sync(p);
        return active;
    }
    void maybe_log(const char* kind) {
        static thread_local uint32_t log_gate = 0;
        if ((++log_gate & 0xFFFu) != 0) return;
        static auto last_tpool = std::chrono::steady_clock::now();
        static auto last_spool = std::chrono::steady_clock::now();
        auto& last = (kind && kind[0] == 't') ? last_tpool : last_spool;
        const auto now = std::chrono::steady_clock::now();
        if (now - last < std::chrono::seconds(20)) return;
        last = now;
        size_t live = 0;
        for (size_t i = 0; i < kSlots; ++i) if (slots[i].pool) ++live;
        NXLOG_I("nvn.multipool", "%s: active_hits=%llu slot_hits=%llu cold_fills=%llu evictions=%llu live_pools=%zu/%zu",
                kind, static_cast<unsigned long long>(hits_active), static_cast<unsigned long long>(hits_slot),
                static_cast<unsigned long long>(misses_free), static_cast<unsigned long long>(evictions), live, kSlots);
    }
    void clear() {
        for (size_t i = 0; i < kSlots; ++i) { slots[i].clear(); stamp[i] = 0; }
        active = &slots[0];
        tick = 0;
    }
};
MultiPoolSnap<TpoolSnap, TexturePool> g_tpool_multi;
MultiPoolSnap<SpoolSnap, SamplerPool> g_spool_multi;
]=] v036_replay "${v036_replay}")
    string(REPLACE "${tpool_anchor_2}" "        g_tpool_multi.sync(S.tpool.get());\n        g_spool_multi.sync(S.spool.get());\n        g_tpool_multi.maybe_log(\"tpool\");\n        g_spool_multi.maybe_log(\"spool\");" v036_replay "${v036_replay}")
    string(REPLACE "${tpool_anchor_3}" "        TpoolSnap* ts = g_tpool_multi.sync(S.tpool.get());\n        if (tid < ts->entries.size()) {\n            const TpoolSnap::Entry& e = ts->entries[tid];" v036_replay "${v036_replay}")
    string(REPLACE "${tpool_anchor_4}" "        SpoolSnap* ss = g_spool_multi.sync(S.spool.get());\n        if (sid < ss->entries.size() && ss->entries[sid].used) {\n            r.smp_ptr = &ss->entries[sid].smp;\n            r.vk_sampler = ss->get_vk(sid);" v036_replay "${v036_replay}")
    string(REPLACE "${tpool_anchor_5}" "    g_tpool_multi.clear();\n    g_spool_multi.clear();" v036_replay "${v036_replay}")
    file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/nvn_replay_multipool.cpp" CONTENT "${v036_replay}" @ONLY)
    option(OUROBOROS_R3_GFX_RECOVERY "Enable R3 enemy rendering & texture recovery patches (api_program + nvn_replay)" OFF)
    if(OUROBOROS_R3_GFX_RECOVERY)
      find_package(Python3 REQUIRED COMPONENTS Interpreter)
      set(r3_gfx_patch "${workspace}/tools/patch_r3_graphics_recovery.py")
      set(r3_api_prog "${CMAKE_CURRENT_BINARY_DIR}/r3_gfx/api_program_r3.cpp")
      set(r3_replay "${CMAKE_CURRENT_BINARY_DIR}/r3_gfx/nvn_replay_r3.cpp")
      option(OUROBOROS_R4_PROGRAM_BINDING "Gate draws on the outcome of selected shader-stage binds" ON)
      set(r4_binding_arg)
      if(OUROBOROS_R4_PROGRAM_BINDING)
        set(r4_binding_arg --r4-program-binding)
        configure_file("${CMAKE_CURRENT_SOURCE_DIR}/program_bind_state.h"
                       "${CMAKE_CURRENT_BINARY_DIR}/r3_gfx/program_bind_state.h" COPYONLY)
      endif()
      execute_process(
        COMMAND "${Python3_EXECUTABLE}" -B "${r3_gfx_patch}"
                --api-program-in "${vendor}/runtime/src/gfx/nvn/api_program.cpp"
                --api-program-out "${r3_api_prog}"
                --nvn-replay-in "${CMAKE_CURRENT_BINARY_DIR}/nvn_replay_multipool.cpp"
                --nvn-replay-out "${r3_replay}" ${r4_binding_arg}
        RESULT_VARIABLE r3_gfx_rc
      )
      if(NOT r3_gfx_rc EQUAL 0)
        message(FATAL_ERROR "patch_r3_graphics_recovery.py failed with rc=${r3_gfx_rc}")
      endif()
      set(xc3_replay_tu "${r3_replay}")
      target_sources(xc3 PRIVATE "${r3_api_prog}")
      target_compile_definitions(xc3 PRIVATE OUROBOROS_R3_GFX_RECOVERY=1)
    else()
      set(xc3_replay_tu "${CMAKE_CURRENT_BINARY_DIR}/nvn_replay_multipool.cpp")
    endif()
    target_include_directories(xc3 PRIVATE "${vendor}/runtime/src/gfx" "${vendor}/runtime/src/gfx/nvn"
      "${vendor}/runtime/src/gfx/nvn/third_party" "${dependencies}/zstd/lib" "${dependencies}/imgui" "${dependencies}/sdl3/include")
    target_compile_definitions(xc3 PRIVATE VMA_STATIC_VULKAN_FUNCTIONS=0 VMA_DYNAMIC_VULKAN_FUNCTIONS=1 OUROBOROS_TPOOL_MULTISNAP=1)
  endif()
  target_compile_definitions(xc3 PRIVATE OUROBOROS_RUNTIME_V036=1 OUROBOROS_MEDIA=1
                             OUROBOROS_SPIRV_XFB_FIX=1 OUROBOROS_VCODEC_FLUSH_FIX=1)
  target_link_libraries(xc3 PRIVATE
    "${v036}/nxrt.lib" "${v036}/nxrt_gfx.lib" "${v036}/nxrt.lib" "${v036}/nxrt_gfx.lib"
    "${v036}/nxrt_imgui.lib" "${v036}/nxrt_volk.lib" "${v036}/nxrt_tiling.lib"
    "${v036}/nxrt_astc2bc7.lib" "${v036}/nxrt_zstd.lib"
    "${v036}/third_party/dav1d/nxrt_dav1d.lib"
    "${v036}/_deps/sdl3-build/SDL3-static.lib"
    "${media_r1}/lib/avcodec.lib" "${media_r1}/lib/avutil.lib"
    "${media_r1}/lib/vpx.lib" "${media_r1}/lib/vorbis.lib" "${media_r1}/lib/ogg.lib"
    bcrypt psapi kernel32 user32 gdi32 winmm imm32 ole32 oleaut32 version uuid advapi32
    setupapi shell32 dinput8)
  # The R6 launcher resolves the pinned R5 media binaries through PATH.
  if(NOT OUROBOROS_R6_PROMPTS)
    add_custom_command(TARGET xc3 POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_if_different
      "${media_r1}/bin/avcodec-63.dll" "${media_r1}/bin/avutil-61.dll" "${media_r1}/bin/swresample-7.dll"
      "${media_r1}/bin/libvpx-1.dll" "${media_r1}/bin/libvorbis-0.dll" "${media_r1}/bin/libogg-0.dll"
      "${media_r1}/bin/libwinpthread-1.dll"
      "$<TARGET_FILE_DIR:xc3>")
  endif()
  option(OUROBOROS_R3_TEMPORAL "Enable R3 production temporal adapter (anti-ghosting TAAU + DLSS/FSR depth fix)" OFF)
  if(OUROBOROS_R3_TEMPORAL)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(r3_temporal_source "${vendor}/runtime/src/gfx/nvn/api_dlss_replay.cpp")
    set(r3_temporal_patch "${workspace}/tools/patch_r3_temporal.py")
    set(r3_temporal_cpp "${CMAKE_CURRENT_BINARY_DIR}/nvn_temporal_r3.cpp")
    set(r3_taau_cpp "${CMAKE_CURRENT_BINARY_DIR}/extras/taau.cpp")
    find_program(OUROBOROS_GLSLANG glslangValidator REQUIRED)
    set(spirv_validator "${OUROBOROS_SPIRV_VALIDATOR}")
    add_custom_command(OUTPUT "${r3_temporal_cpp}" "${r3_taau_cpp}"
      BYPRODUCTS "${CMAKE_CURRENT_BINARY_DIR}/extras/taau.h" "${CMAKE_CURRENT_BINARY_DIR}/extras/taau_shaders.inc"
      COMMAND "${Python3_EXECUTABLE}" -B "${r3_temporal_patch}" "${r3_temporal_source}" "${r3_temporal_cpp}"
              --runtime "${vendor}/runtime" --glslang "${OUROBOROS_GLSLANG}" --spirv-val "${spirv_validator}"
      DEPENDS "${r3_temporal_source}" "${r3_temporal_patch}" VERBATIM)
    target_sources(xc3 PRIVATE "${r3_temporal_cpp}" "${r3_taau_cpp}")
    target_include_directories(xc3 PRIVATE "${vendor}/runtime/src/gfx" "${vendor}/runtime/src/gfx/nvn"
      "${dependencies}/imgui" "${dependencies}/sdl3/include")
    target_compile_definitions(xc3 PRIVATE OUROBOROS_R3_TEMPORAL=1)
  endif()
  option(OUROBOROS_SCENE_RESOLUTION "Enable XC3 scene-resolution policy and telemetry" ${OUROBOROS_R3_TEMPORAL})
  if(OUROBOROS_SCENE_RESOLUTION)
    if(NOT OUROBOROS_R3_TEMPORAL)
      message(FATAL_ERROR "The XC3 scene-resolution adapter requires OUROBOROS_R3_TEMPORAL")
    endif()
    set(scene_patch "${workspace}/tools/patch_xc3_scene_resolution.py")
    set(scene_overlay "${CMAKE_CURRENT_BINARY_DIR}/overlay_scene.cpp")
    set(scene_texture "${CMAKE_CURRENT_BINARY_DIR}/nvn_gpu_texture_scene.cpp")
    add_custom_command(OUTPUT "${scene_overlay}" "${scene_texture}"
      COMMAND "${Python3_EXECUTABLE}" -B "${scene_patch}" "${vendor}/runtime" "${scene_overlay}" "${scene_texture}"
      DEPENDS "${scene_patch}" "${r3_temporal_patch}" "${vendor}/runtime/src/gfx/overlay.cpp"
              "${vendor}/runtime/src/gfx/nvn/nvn_gpu_texture.cpp" VERBATIM)
    target_sources(xc3 PRIVATE "${scene_overlay}" "${scene_texture}" ../first_boot/xc3_scene_resolution.cpp)
    set_property(SOURCE "${r3_temporal_cpp}" ../first_boot/boot.cpp ../first_boot/xc3_play_ui.cpp
      APPEND PROPERTY COMPILE_DEFINITIONS OUROBOROS_SCENE_RESOLUTION=1)
    set_property(SOURCE "${r3_temporal_cpp}" "${scene_overlay}" "${scene_texture}" APPEND PROPERTY
      INCLUDE_DIRECTORIES "${CMAKE_CURRENT_SOURCE_DIR}/../first_boot")
    set_property(SOURCE "${scene_overlay}" APPEND PROPERTY
      INCLUDE_DIRECTORIES "${dependencies}/imgui/backends")
    set_property(SOURCE "${scene_texture}" APPEND PROPERTY
      INCLUDE_DIRECTORIES "${vendor}/tools/tiling/include" "${vendor}/tools/textures/include")
  endif()
  option(OUROBOROS_TEMPORAL_PROBE "Compile safe opt-in temporal stage readbacks" OFF)
  if(OUROBOROS_TEMPORAL_PROBE)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(temporal_source "${vendor}/runtime/src/gfx/nvn/api_dlss_replay.cpp")
    set(temporal_patch "${workspace}/tools/patch_temporal_probe.py")
    set(temporal_probe "${CMAKE_CURRENT_BINARY_DIR}/nvn_temporal_probe.cpp")
    set(sdk_prep "${CMAKE_CURRENT_BINARY_DIR}/extras/taau.cpp")
    find_program(OUROBOROS_GLSLANG glslangValidator REQUIRED)
    set(spirv_validator "${OUROBOROS_SPIRV_VALIDATOR}")
    add_custom_command(OUTPUT "${temporal_probe}" "${sdk_prep}"
      BYPRODUCTS "${CMAKE_CURRENT_BINARY_DIR}/extras/taau.h" "${CMAKE_CURRENT_BINARY_DIR}/extras/taau_shaders.inc"
      COMMAND "${Python3_EXECUTABLE}" -B "${temporal_patch}" "${temporal_source}" "${temporal_probe}"
              --runtime "${vendor}/runtime" --glslang "${OUROBOROS_GLSLANG}" --spirv-val "${spirv_validator}"
      DEPENDS "${temporal_source}" "${temporal_patch}" VERBATIM)
    target_sources(xc3 PRIVATE "${temporal_probe}" "${sdk_prep}")
    target_include_directories(xc3 PRIVATE "${vendor}/runtime/src/gfx" "${vendor}/runtime/src/gfx/nvn"
      "${dependencies}/imgui" "${dependencies}/sdl3/include")
  endif()
  option(OUROBOROS_SDL_VIRTUAL_TEST "Build the SDL3 virtual controller regression" OFF)
  if(OUROBOROS_SDL_VIRTUAL_TEST)
    add_executable(r2_virtual_gamepad "${workspace}/tests/r2_virtual_gamepad.cpp")
    target_compile_features(r2_virtual_gamepad PRIVATE cxx_std_20)
    target_include_directories(r2_virtual_gamepad PRIVATE "../first_boot" "${vendor}/runtime/include" "${dependencies}/sdl3/include")
    target_link_libraries(r2_virtual_gamepad PRIVATE "${v036}/_deps/sdl3-build/SDL3-static.lib"
      kernel32 user32 gdi32 winmm imm32 ole32 oleaut32 version uuid advapi32 setupapi shell32 dinput8)
  endif()
  if(OUROBOROS_PLAY_UI)
    target_sources(xc3 PRIVATE ../first_boot/xc3_play_ui.cpp)
    target_compile_definitions(xc3 PRIVATE OUROBOROS_PLAY_UI=1)
    target_include_directories(xc3 PRIVATE
      "${vendor}/runtime/src/gfx" "${vendor}/runtime/src/gfx/play" "${vendor}/runtime/src/gfx/nvn"
      "${dependencies}/imgui" "${dependencies}/sdl3/include")
  endif()
  option(OUROBOROS_R3_DISPATCH "Enable R3 direct GuestFn tail-call cache in host_import" OFF)
  if(OUROBOROS_R3_DISPATCH)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(r3_dispatch_patch "${workspace}/tools/patch_r3_dispatch.py")
    set(r3_nxmodule "${CMAKE_CURRENT_BINARY_DIR}/r3_dispatch/nxmodule_r3.cpp")
    set(r3_abi_glue "${CMAKE_CURRENT_BINARY_DIR}/r3_dispatch/abi_glue_r3.cpp")
    execute_process(
      COMMAND "${Python3_EXECUTABLE}" -B "${r3_dispatch_patch}"
              --runtime "${vendor}/runtime" --out-dir "${CMAKE_CURRENT_BINARY_DIR}/r3_dispatch"
      RESULT_VARIABLE r3_disp_rc
    )
    if(NOT r3_disp_rc EQUAL 0)
      message(FATAL_ERROR "patch_r3_dispatch.py failed with rc=${r3_disp_rc}")
    endif()
    target_sources(xc3 PRIVATE "${r3_nxmodule}" "${r3_abi_glue}")
    target_compile_definitions(xc3 PRIVATE OUROBOROS_R3_DISPATCH=1)
  endif()
  option(OUROBOROS_R3_SDK_HLE "Enable R3 verified native CAS fast-paths for hot XC3 3.0.0 SDK mutex routines" OFF)
  if(OUROBOROS_R3_SDK_HLE)
    target_sources(xc3 PRIVATE ../first_boot/xc3_fast_hle.cpp)
    target_compile_definitions(xc3 PRIVATE OUROBOROS_R3_SDK_HLE=1)
  endif()
  option(OUROBOROS_R3_NVN "Enable R3 coalesced write-watch polling and lock-free clean-bit skip" OFF)
  if(OUROBOROS_R3_NVN)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(r3_nvn_patch "${workspace}/tools/patch_r3_nvn.py")
    set(r3_ww_cpp "${CMAKE_CURRENT_BINARY_DIR}/r3_nvn/write_watch_r3.cpp")
    execute_process(
      COMMAND "${Python3_EXECUTABLE}" -B "${r3_nvn_patch}"
              --runtime "${vendor}/runtime" --out-dir "${CMAKE_CURRENT_BINARY_DIR}/r3_nvn"
      RESULT_VARIABLE r3_nvn_rc
    )
    if(NOT r3_nvn_rc EQUAL 0)
      message(FATAL_ERROR "patch_r3_nvn.py failed with rc=${r3_nvn_rc}")
    endif()
    set(xc3_ww_tu "${r3_ww_cpp}")
    target_compile_definitions(xc3 PRIVATE OUROBOROS_R3_NVN=1)
  else()
    set(xc3_ww_tu "${vendor}/runtime/src/mem/write_watch.cpp")
  endif()
  option(OUROBOROS_R5_STABILITY "Enable R5 lazy VAMM commit (R5-LAZY-VAMM) and R_AARCH64_TLSDESC reloc 1031 fix (R5-RELOC-1031)" OFF)
  if(OUROBOROS_R5_STABILITY)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(r5_patch "${workspace}/tools/patch_r5_stability.py")
    set(r5_out "${CMAKE_CURRENT_BINARY_DIR}/r5_stability")
    execute_process(
      COMMAND "${Python3_EXECUTABLE}" -B "${r5_patch}"
              --runtime "${vendor}/runtime" --out-dir "${r5_out}"
      RESULT_VARIABLE r5_rc
    )
    if(NOT r5_rc EQUAL 0)
      message(FATAL_ERROR "patch_r5_stability.py failed with rc=${r5_rc}")
    endif()
    set(xc3_pool_tu "${r5_out}/nvn_gpu_pool_r5.cpp")
    target_sources(xc3 PRIVATE
      "${r5_out}/svc_memory_r5.cpp"
      "${r5_out}/memory_r5.cpp"
      "${r5_out}/module_r5.cpp"
      "${r5_out}/fs_r5.cpp"
    )
    target_include_directories(xc3 PRIVATE
      "${CMAKE_CURRENT_SOURCE_DIR}"
      "${vendor}/runtime/src/loader"
      "${vendor}/runtime/src/kernel"
      "${vendor}/runtime/src/mem"
      "${vendor}/runtime/src/services"
      "${vendor}/runtime/src/fs"
    )
    target_compile_definitions(xc3 PRIVATE OUROBOROS_R5_STABILITY=1)
  else()
    set(xc3_pool_tu "${vendor}/runtime/src/gfx/nvn/nvn_gpu_pool.cpp")
  endif()
  option(OUROBOROS_P1_PERFORMANCE "Enable P1 performance optimizations and host x86-64-v3 codegen" ON)
  if(OUROBOROS_P1_PERFORMANCE)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(p1_patch "${workspace}/tools/patch_p1_performance.py")
    set(p1_out "${CMAKE_CURRENT_BINARY_DIR}/p1_perf")
    set(p1_replay_tu "${p1_out}/nvn_replay_p1.cpp")
    set(p1_pool_tu "${p1_out}/nvn_gpu_pool_p1.cpp")
    set(p1_ww_tu "${p1_out}/write_watch_p1.cpp")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${p1_patch}")
    execute_process(
      COMMAND "${Python3_EXECUTABLE}" -B "${p1_patch}"
              --replay-in "${xc3_replay_tu}" --replay-out "${p1_replay_tu}"
              --pool-in "${xc3_pool_tu}" --pool-out "${p1_pool_tu}"
              --ww-in "${xc3_ww_tu}" --ww-out "${p1_ww_tu}"
      RESULT_VARIABLE p1_rc
    )
    if(NOT p1_rc EQUAL 0)
      message(FATAL_ERROR "patch_p1_performance.py failed with rc=${p1_rc}")
    endif()
    set(xc3_replay_tu "${p1_replay_tu}")
    set(xc3_pool_tu "${p1_pool_tu}")
    set(xc3_ww_tu "${p1_ww_tu}")
    option(OUROBOROS_P3_PERFORMANCE "Enable P3 large-bind VRAM mirroring and NVN command recording optimizations" ON)
    if(OUROBOROS_P3_PERFORMANCE)
      set(p3_patch "${workspace}/tools/patch_p3_performance.py")
      set(p3_out "${CMAKE_CURRENT_BINARY_DIR}/p3_perf")
      set(p3_pool_tu "${p3_out}/nvn_gpu_pool_p3.cpp")
      set(p3_cmdbuf_tu "${p3_out}/api_cmdbuf_p3.cpp")
      set(p3_cmdstate_tu "${p3_out}/api_cmd_state_p3.cpp")
      set(p3_handles_tu "${p3_out}/nvn_cmd_handles_p3.cpp")
      set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${p3_patch}")
      execute_process(
        COMMAND "${Python3_EXECUTABLE}" -B "${p3_patch}"
                --pool-in "${xc3_pool_tu}" --pool-out "${p3_pool_tu}"
                --cmdbuf-in "${vendor}/runtime/src/gfx/nvn/api_cmdbuf.cpp" --cmdbuf-out "${p3_cmdbuf_tu}"
                --cmdstate-in "${vendor}/runtime/src/gfx/nvn/api_cmd_state.cpp" --cmdstate-out "${p3_cmdstate_tu}"
                --handles-in "${vendor}/runtime/src/gfx/nvn/nvn_cmd_handles.cpp" --handles-out "${p3_handles_tu}"
        RESULT_VARIABLE p3_rc
      )
      if(NOT p3_rc EQUAL 0)
        message(FATAL_ERROR "patch_p3_performance.py failed with rc=${p3_rc}")
      endif()
      set(xc3_pool_tu "${p3_pool_tu}")
      target_sources(xc3 PRIVATE
        "${p3_cmdstate_tu}"
        "${p3_cmdbuf_tu}"
        "${p3_handles_tu}"
        "${vendor}/runtime/src/gfx/nvn/api_cmd_work.cpp"
        "${vendor}/runtime/src/gfx/nvn/nvn_objects.cpp"
      )
      target_compile_definitions(xc3 PRIVATE OUROBOROS_P3_PERFORMANCE=1)
    else()
      target_sources(xc3 PRIVATE
        "${vendor}/runtime/src/gfx/nvn/api_cmd_state.cpp"
        "${vendor}/runtime/src/gfx/nvn/api_cmdbuf.cpp"
        "${vendor}/runtime/src/gfx/nvn/nvn_objects.cpp"
      )
    endif()
    set(OUROBOROS_HOST_MARCH "x86-64-v3" CACHE STRING "Host CPU ISA target for P1/P3 C++ compilation (x86-64-v3 or x86-64)")
    if(MSVC AND CMAKE_CXX_COMPILER_ID MATCHES "Clang" AND OUROBOROS_HOST_MARCH)
      target_compile_options(xc3 PRIVATE $<$<COMPILE_LANGUAGE:CXX>:/clang:-march=${OUROBOROS_HOST_MARCH}>)
    endif()
    target_compile_definitions(xc3 PRIVATE OUROBOROS_P1_PERFORMANCE=1)
  endif()
  target_sources(xc3 PRIVATE "${xc3_replay_tu}" "${xc3_ww_tu}" "${xc3_pool_tu}")
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  set(vk_loss_patch "${workspace}/tools/patch_vulkan_device_loss.py")
  set(vk_gfx "${vendor}/runtime/src/gfx")
  set(vk_loss_out "${CMAKE_CURRENT_BINARY_DIR}/device_loss")
  set(vk_loss_sources "${vk_loss_out}/vk_device.cpp" "${vk_loss_out}/vk_renderer.cpp" "${vk_loss_out}/nvn_gpu.cpp")
  add_custom_command(OUTPUT ${vk_loss_sources}
    COMMAND "${Python3_EXECUTABLE}" -B "${vk_loss_patch}" --gfx "${vk_gfx}" --out "${vk_loss_out}"
    DEPENDS "${vk_loss_patch}" "${vk_gfx}/vk_device.cpp" "${vk_gfx}/vk_renderer.cpp"
            "${vk_gfx}/nvn/nvn_gpu.cpp" VERBATIM)
  target_sources(xc3 PRIVATE ${vk_loss_sources})
  target_include_directories(xc3 PRIVATE "${vk_gfx}" "${vk_gfx}/nvn" "${dependencies}/sdl3/include")
  # Keep the existing pipeline cache identity and its on-disk format.
  if(OUROBOROS_P1_PERFORMANCE)
    set(p2_pipeline_patch "${workspace}/tools/patch_p2_pipeline.py")
    set(p2_pipeline_src "${vendor}/runtime/src/gfx/nvn/nvn_pipeline.cpp")
    set(p2_pipeline_tu "${CMAKE_CURRENT_BINARY_DIR}/nvn_pipeline_p2.cpp")
    add_custom_command(OUTPUT "${p2_pipeline_tu}"
      COMMAND "${Python3_EXECUTABLE}" -B "${p2_pipeline_patch}" "${p2_pipeline_src}" "${p2_pipeline_tu}"
      DEPENDS "${p2_pipeline_patch}" "${p2_pipeline_src}" "${p1_patch}" VERBATIM)
    target_sources(xc3 PRIVATE "${p2_pipeline_tu}")
  endif()

  if(OUROBOROS_R6_PROMPTS)
    if(NOT OUROBOROS_R5_STABILITY OR NOT OUROBOROS_PLAY_UI)
      message(FATAL_ERROR "R6 prompts require the R5 stability and play UI targets")
    endif()
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(r6_patch "${workspace}/tools/patch_r6_romfs.py")
    set(r6_romfs "${vendor}/runtime/src/services/fs_romfs.cpp")
    set(r6_generated "${CMAKE_CURRENT_BINARY_DIR}/fs_romfs_r6.cpp")
    add_custom_command(OUTPUT "${r6_generated}"
      COMMAND "${Python3_EXECUTABLE}" -B "${r6_patch}" "${r6_romfs}" "${r6_generated}"
      DEPENDS "${r6_patch}" "${r6_romfs}" VERBATIM)
    set(mod_shaders_patch "${workspace}/tools/patch_nvn_shaders.py")
    set(mod_shaders_src "${vendor}/runtime/src/gfx/nvn/nvn_shaders.cpp")
    set(mod_shaders_gen "${CMAKE_CURRENT_BINARY_DIR}/nvn_shaders_mod.cpp")
    add_custom_command(OUTPUT "${mod_shaders_gen}"
      COMMAND "${Python3_EXECUTABLE}" -B "${mod_shaders_patch}" "${mod_shaders_src}" "${mod_shaders_gen}"
      DEPENDS "${mod_shaders_patch}" "${mod_shaders_src}" VERBATIM)
    target_sources(xc3 PRIVATE "${r6_generated}" "${mod_shaders_gen}" ../first_boot/controller_prompts.cpp)
    target_include_directories(xc3 PRIVATE "../first_boot")
    target_compile_definitions(xc3 PRIVATE OUROBOROS_R6_PROMPTS=1)
    target_link_libraries(xc3 PRIVATE bcrypt)
  endif()
  if(OUROBOROS_R7_UI_CATALOG)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    file(GLOB r7_catalogs CONFIGURE_DEPENDS "${workspace}/localization/*.json")
    set(r7_catalog "${CMAKE_CURRENT_BINARY_DIR}/ouroboros_ui_catalog.h")
    add_custom_command(OUTPUT "${r7_catalog}"
      COMMAND "${Python3_EXECUTABLE}" -B "${workspace}/tools/make_ui_catalog.py" "${workspace}/localization" "${r7_catalog}"
      DEPENDS "${workspace}/tools/make_ui_catalog.py" ${r7_catalogs} VERBATIM)
    target_sources(xc3 PRIVATE "${r7_catalog}")
    target_compile_definitions(xc3 PRIVATE OUROBOROS_R7_UI_CATALOG=1)
  endif()
  option(OUROBOROS_R3_PGO_GEN "Link LLVM profile runtime for instrumentation PGO training" OFF)
  if(OUROBOROS_R3_PGO_GEN)
    find_library(LLVM_PROFILE_RT NAMES clang_rt.profile-x86_64
      HINTS "C:/Program Files (x86)/Microsoft Visual Studio/2022/BuildTools/VC/Tools/Llvm/x64/lib/clang/19/lib/windows")
    if(NOT LLVM_PROFILE_RT)
      message(FATAL_ERROR "clang_rt.profile-x86_64.lib not found for OUROBOROS_R3_PGO_GEN")
    endif()
    target_link_libraries(xc3 PRIVATE "${LLVM_PROFILE_RT}")
    target_compile_definitions(xc3 PRIVATE OUROBOROS_R3_PGO_GEN=1)
  endif()
else()
  target_link_libraries(xc3 PRIVATE
    "${libs}/nxrt.lib" "${libs}/nxrt_gfx.lib" "${libs}/nxrt.lib" "${libs}/nxrt_gfx.lib"
    "${libs}/nxrt_imgui.lib" "${libs}/nxrt_volk.lib" "${libs}/nxrt_tiling.lib"
    "${libs}/nxrt_astc2bc7.lib" "${libs}/nxrt_zstd.lib"
    "${snapshot}/m6-vulkan/_deps/sdl3-build/SDL3-static.lib"
    bcrypt psapi kernel32 user32 gdi32 winmm imm32 ole32 oleaut32 version uuid advapi32
    setupapi shell32 dinput8)
endif()
target_link_options(xc3 PRIVATE /MAP /STACK:67108864 /HIGHENTROPYVA:NO /INCREMENTAL:NO)

option(OUROBOROS_TRACE_COMPUTE "Build the tracked compute pipeline translation unit" OFF)
if(OUROBOROS_TRACE_COMPUTE)
  file(READ "${vendor}/runtime/src/gfx/nvn/nvn_pipeline.cpp" pipeline)
  set(compute_start "        const VkResult cr = create_compute_pipeline_tracked(vkdev(), g_cache, &ci, &pipe);")
  string(FIND "${pipeline}" "${compute_start}" matched)
  if(matched LESS 0)
    message(FATAL_ERROR "The pinned compute path changed")
  endif()
  string(REPLACE "${compute_start}" [=[
        const bool disable_opt = config_get_bool("ouroboros", "compute_no_opt", false);
        if (disable_opt) ci.flags |= VK_PIPELINE_CREATE_DISABLE_OPTIMIZATION_BIT;
        NXLOG_I(kTag, "XC3 compute compile begin %s flags=0x%x", cs->hash.c_str(), ci.flags);
        const VkResult cr = create_compute_pipeline_tracked(vkdev(), g_cache, &ci, &pipe);
        NXLOG_I(kTag, "XC3 compute compile end %s result=%d", cs->hash.c_str(), static_cast<int>(cr));
]=] pipeline "${pipeline}")
  file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/nvn_pipeline_traced.cpp" CONTENT "${pipeline}" @ONLY)
  target_sources(xc3 PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/nvn_pipeline_traced.cpp")
  target_include_directories(xc3 PRIVATE "${vendor}/runtime/src/gfx" "${vendor}/runtime/src/gfx/nvn"
    "${vendor}/runtime/src/gfx/nvn/third_party" "${dependencies}/zstd/lib")
  target_compile_definitions(xc3 PRIVATE VMA_STATIC_VULKAN_FUNCTIONS=0 VMA_DYNAMIC_VULKAN_FUNCTIONS=1)
endif()

option(OUROBOROS_SPIRV_XFB_FIX "Patch spirv_add_xfb type ordering for XC3 4eaa899e10febda7" OFF)
if(OUROBOROS_SPIRV_XFB_FIX)
  file(READ "${vendor}/runtime/src/gfx/nvn/nvn_spirv_patch.cpp" spv_patch)
  set(xfb_anchor_1 "    std::map<uint32_t, bool> whole;                                   // variable used as a whole (store, load, copy)\n    for (const Inst& n : insts) {\n        const uint32_t* w = &in[n.at];\n        if (!first_type && is_type_or_constant(n.op)) first_type = n.at;\n        if (n.op == OpCapability) first_cap_end = n.at + n.len;\n        if (n.op == OpEntryPoint && !entry_id) entry_id = w[2];\n        if (n.op == OpEntryPoint || n.op == OpExecutionMode) after_entry = n.at + n.len;\n        if (n.op == OpTypeFloat && n.len >= 3 && w[2] == 32) f32 = w[1];\n        else if (n.op == OpTypeVector && n.len == 4) vecs[{w[2], w[3]}] = w[1];\n        else if (n.op == OpTypePointer && n.len == 4) ptrs[{w[2], w[3]}] = w[1];")
  set(xfb_anchor_2 "    std::vector<uint32_t> decos, decls;\n    std::map<uint32_t, uint32_t> new_ptr;       // variable id -> replacement pointer type")
  set(xfb_anchor_3 "            if (vit != vecs.end()) {\n                vid = vit->second;\n            } else {")
  set(xfb_anchor_4 "            if (pit != ptrs.end()) {\n                pid = pit->second;\n            } else {")
  set(xfb_anchor_5 "        decos.insert(decos.end(), {(4u << 16) | OpDecorate, d.first, DecOffset, d.second});\n    }\n    std::vector<uint32_t> res;")
  set(xfb_anchor_6 "            decls_done = true;\n        }\n        std::vector<uint32_t> copy(in.begin() + static_cast<std::ptrdiff_t>(n.at), in.begin() + static_cast<std::ptrdiff_t>(n.at + n.len));")
  string(REPLACE "\r\n" "\n" spv_patch "${spv_patch}")
  foreach(anchor_var xfb_anchor_1 xfb_anchor_2 xfb_anchor_3 xfb_anchor_4 xfb_anchor_5 xfb_anchor_6)
    string(FIND "${spv_patch}" "${${anchor_var}}" pos)
    if(pos LESS 0)
      message(FATAL_ERROR "The pinned nvn_spirv_patch.cpp XFB anchor ${anchor_var} changed")
    endif()
  endforeach()
  string(REPLACE "${xfb_anchor_1}" "    std::map<uint32_t, bool> whole;                                   // variable used as a whole (store, load, copy)\n    std::map<uint32_t, size_t> type_at;                               // existing vector / pointer type id -> its instruction\n    for (const Inst& n : insts) {\n        const uint32_t* w = &in[n.at];\n        if (!first_type && is_type_or_constant(n.op)) first_type = n.at;\n        if (n.op == OpCapability) first_cap_end = n.at + n.len;\n        if (n.op == OpEntryPoint && !entry_id) entry_id = w[2];\n        if (n.op == OpEntryPoint || n.op == OpExecutionMode) after_entry = n.at + n.len;\n        if (n.op == OpTypeFloat && n.len >= 3 && w[2] == 32) f32 = w[1];\n        else if (n.op == OpTypeVector && n.len == 4) vecs[{w[2], w[3]}] = w[1], type_at[w[1]] = n.at;\n        else if (n.op == OpTypePointer && n.len == 4) ptrs[{w[2], w[3]}] = w[1], type_at[w[1]] = n.at;" spv_patch "${spv_patch}")
  string(REPLACE "${xfb_anchor_2}" "    std::vector<uint32_t> decos, decls;\n    std::map<uint32_t, uint32_t> new_ptr;       // variable id -> replacement pointer type\n    std::vector<uint32_t> reused;               // existing vector / pointer types the narrowed variables use" spv_patch "${spv_patch}")
  string(REPLACE "${xfb_anchor_3}" "            if (vit != vecs.end()) {\n                vid = vit->second;\n                reused.push_back(vid);\n            } else {" spv_patch "${spv_patch}")
  string(REPLACE "${xfb_anchor_4}" "            if (pit != ptrs.end()) {\n                pid = pit->second;\n                reused.push_back(pid);\n            } else {" spv_patch "${spv_patch}")
  string(REPLACE "${xfb_anchor_5}" "        decos.insert(decos.end(), {(4u << 16) | OpDecorate, d.first, DecOffset, d.second});\n    }\n    // Move reused vector/pointer types declared after the first narrowed output variable up ahead of it (XC3 4eaa899e10febda7).\n    size_t insert_at = 0;\n    for (const Inst& n : insts)\n        if ((n.op == OpVariable && n.len >= 4 && in[n.at + 3] == StorageOutput && new_ptr.count(in[n.at + 2])) || n.op == OpFunction) {\n            insert_at = n.at;\n            break;\n        }\n    std::set<size_t> moved;\n    {\n        std::vector<uint32_t> front;\n        std::vector<size_t> order;\n        for (uint32_t id : reused) {\n            auto t = type_at.find(id);\n            if (t != type_at.end() && t->second > insert_at && !moved.count(t->second)) moved.insert(t->second), order.push_back(t->second);\n        }\n        std::sort(order.begin(), order.end());\n        for (size_t at : order) front.insert(front.end(), in.begin() + static_cast<std::ptrdiff_t>(at), in.begin() + static_cast<std::ptrdiff_t>(at + (in[at] >> 16)));\n        decls.insert(decls.begin(), front.begin(), front.end());\n    }\n    std::vector<uint32_t> res;" spv_patch "${spv_patch}")
  string(REPLACE "${xfb_anchor_6}" "            decls_done = true;\n        }\n        if (moved.count(n.at)) continue;\n        std::vector<uint32_t> copy(in.begin() + static_cast<std::ptrdiff_t>(n.at), in.begin() + static_cast<std::ptrdiff_t>(n.at + n.len));" spv_patch "${spv_patch}")
  file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/nvn_spirv_patch_fixed.cpp" CONTENT "${spv_patch}" @ONLY)
  target_sources(xc3 PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/nvn_spirv_patch_fixed.cpp")
  target_include_directories(xc3 PRIVATE "${vendor}/runtime/src/gfx" "${vendor}/runtime/src/gfx/nvn")
  target_compile_definitions(xc3 PRIVATE OUROBOROS_SPIRV_XFB_FIX=1)
endif()

option(OUROBOROS_MEDIA "Build the pinned host WebM decoder with Windows codec libraries" OFF)
option(OUROBOROS_VCODEC_FLUSH_FIX "Patch video_codec.cpp flush/start decoder reuse state for back-to-back XC3 movies" OFF)
if(OUROBOROS_MEDIA)
  set(codecs "${workspace}/dependencies/media-codecs/ucrt64")
  if(OUROBOROS_VCODEC_FLUSH_FIX)
    file(READ "${vendor}/runtime/src/media/video_codec.cpp" vcodec_src)
    string(REPLACE "\r\n" "\n" vcodec_src "${vcodec_src}")
    set(vcodec_start_anchor "        {\n            std::lock_guard<std::mutex> lk(d->mu);\n            d->started = true;\n            d->want_submit_signal = true;\n        }")
    set(vcodec_flush_anchor "    {\n        std::lock_guard<std::mutex> lk(d->mu);\n        // Flush: decoded pictures are dropped; every registered buffer goes back to waiting for a picture (the release path\n        // bumps the generation, so an old fence handle does not read a stale image).\n        for (uint32_t i = 0; i < d->slot.size(); ++i) {\n            Decoder::Slot& s = d->slot[i];\n            if (!s.reg) continue;\n            s.filled = false;\n            s.gen++;\n            s.w = s.h = 0;\n            s.ts = 0;\n            s.eos = false;\n            if (d->pend.size() < 32) d->pend.push_back(i);\n            if (d->fifo.size() < 8) d->fifo.push_back(i);\n        }\n        d->ready.clear();\n        vpx_close(*d);\n#if NXRT_HAVE_DAV1D\n        av1_close(*d);   // the next packet after a flush starts at a key frame and carries the sequence header again\n#endif\n        d->want_submit_signal = true;\n    }")
    string(FIND "${vcodec_src}" "${vcodec_start_anchor}" pos_start)
    string(FIND "${vcodec_src}" "${vcodec_flush_anchor}" pos_flush)
    if(pos_start LESS 0 OR pos_flush LESS 0)
      message(FATAL_ERROR "The pinned video_codec.cpp flush/start anchors changed")
    endif()
    string(REPLACE "${vcodec_start_anchor}" "        {\n            std::lock_guard<std::mutex> lk(d->mu);\n            d->started = true;\n            d->want_submit_signal = true;\n            if (d->film_end_signaled || d->eos_queued) {\n                d->eos_pending = false;\n                d->eos_queued = false;\n                d->film_end_signaled = false;\n            }\n        }" vcodec_src "${vcodec_src}")
    string(REPLACE "${vcodec_flush_anchor}" "    {\n        std::lock_guard<std::mutex> dlk(d->dec_mu);\n        std::lock_guard<std::mutex> lk(d->mu);\n        // Flush: drop stale queues and EOS latches so a reused decoder starts a fresh movie cleanly.\n        d->pend.clear();\n        d->fifo.clear();\n        d->pending.clear();\n        d->ready.clear();\n        d->eos_pending = false;\n        d->eos_queued = false;\n        d->film_end_signaled = false;\n        for (uint32_t i = 0; i < d->slot.size(); ++i) {\n            Decoder::Slot& s = d->slot[i];\n            if (!s.reg) continue;\n            s.filled = false;\n            s.gen++;\n            s.w = s.h = 0;\n            s.ts = 0;\n            s.eos = false;\n            if (d->pend.size() < 32) d->pend.push_back(i);\n            if (d->fifo.size() < 8) d->fifo.push_back(i);\n        }\n        vpx_close(*d);\n#if NXRT_HAVE_DAV1D\n        av1_close(*d);   // the next packet after a flush starts at a key frame and carries the sequence header again\n#endif\n        d->want_submit_signal = true;\n    }" vcodec_src "${vcodec_src}")
    file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/video_codec_fixed.cpp" CONTENT "${vcodec_src}" @ONLY)
    target_sources(xc3 PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/video_codec_fixed.cpp"
                               "${vendor}/runtime/src/media/movie_vdec.cpp")
    target_include_directories(xc3 PRIVATE "${vendor}/runtime/src/media")
    target_compile_definitions(xc3 PRIVATE OUROBOROS_VCODEC_FLUSH_FIX=1)
  else()
    target_sources(xc3 PRIVATE "${vendor}/runtime/src/media/video_codec.cpp"
                               "${vendor}/runtime/src/media/movie_vdec.cpp")
  endif()
  target_include_directories(xc3 PRIVATE "${codecs}/include")
  target_compile_definitions(xc3 PRIVATE OUROBOROS_MEDIA=1 NXRT_HAVE_LIBVPX=1 NXRT_HAVE_DAV1D=1 NXRT_HAVE_VORBIS=0
                             NXRT_HAVE_FFMPEG=0)
  target_link_libraries(xc3 PRIVATE "${codecs}/lib/libvpx.dll.a" "${codecs}/lib/libdav1d.dll.a")
  add_custom_command(TARGET xc3 POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_if_different
    "${codecs}/bin/libvpx-1.dll" "${codecs}/bin/libdav1d-7.dll" "${codecs}/bin/libwinpthread-1.dll"
    "$<TARGET_FILE_DIR:xc3>")
endif()

option(OUROBOROS_SDK_EXTRA_ENTRIES "Lift and register the 16 missing sdk libjpeg-turbo NEON entries (0x5bf50..0x5ea88)" OFF)
set(OUROBOROS_SDK_NSO "" CACHE FILEPATH "Path to read-only XC3 NS2 sdk NSO for lifting extra entries")
if(OUROBOROS_SDK_EXTRA_ENTRIES)
  if(NOT EXISTS "${OUROBOROS_SDK_NSO}")
    message(FATAL_ERROR "OUROBOROS_SDK_EXTRA_ENTRIES requires a valid read-only OUROBOROS_SDK_NSO path")
  endif()
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  set(sdk_extra_cpp "${CMAKE_CURRENT_BINARY_DIR}/sdk_jpeg_extra_entries.cpp")
  set(sdk_extra_script "${workspace}/tools/lift_sdk_extra_entries.py")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${sdk_extra_script}" "${OUROBOROS_SDK_NSO}")
  execute_process(
    COMMAND "${Python3_EXECUTABLE}" -B "${sdk_extra_script}"
            --sdk "${OUROBOROS_SDK_NSO}"
            --recomp-dir "${OUROBOROS_SDK_EXTRA_LIFTER}"
            --out "${sdk_extra_cpp}"
    RESULT_VARIABLE sdk_lift_rc
  )
  if(NOT sdk_lift_rc EQUAL 0)
    message(FATAL_ERROR "lift_sdk_extra_entries.py failed with rc=${sdk_lift_rc}")
  endif()
  target_sources(xc3 PRIVATE "${sdk_extra_cpp}")
  target_compile_definitions(xc3 PRIVATE OUROBOROS_SDK_EXTRA_ENTRIES=1)
endif()
