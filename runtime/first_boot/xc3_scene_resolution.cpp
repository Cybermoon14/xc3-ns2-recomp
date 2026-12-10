// SPDX-License-Identifier: GPL-3.0-or-later
#include "xc3_scene_resolution.h"

#include <chrono>
#include <cstring>
#include <windows.h>
#include <mutex>

#include "nxrt/config.h"
#include "nxrt/log.h"
#include "nxrt/module.h"

namespace ouroboros::scene_resolution {
namespace {
using Clock = std::chrono::steady_clock;
std::mutex sample_mutex;
Sample sample;
bool fixed_active = false;
Clock::time_point sampled_at;
}

bool fixed_requested() {
    static const bool fixed = nxrt::config_get_str("upscale", "internal_resolution", "dynamic") == "fixed_1080p";
    return fixed;
}

bool fixed_applied() { return fixed_active; }

void apply_guest_policy(const nxrt::Module& main) {
    if (!fixed_requested()) return;
    if (nxrt::config_get_str("upscale", "render_quality", "native") != "native" ||
        nxrt::config_get_str("am", "resolution", "") != "1920x1080") {
        NXLOG_W("xc3.scene", "fixed 1080p requires the native attachment profile and 1920x1080 game output");
        return;
    }

    // boot.cpp verifies the main NSO digest before mapping it. Check the two
    // contiguous DRS tables again. The lifted functions load these as guest data.
    constexpr uintptr_t table_offset = 0x14ed08c;
    auto* const table = reinterpret_cast<void*>(main.base() + table_offset);
    // The DRS update at main+0xfccaa0 also switches to an emergency mode
    // at the lowest level. Its private load threshold guards that transition.
    constexpr uintptr_t threshold_offset = 0x1b03380;
    constexpr float original_threshold = 94.0f;
    constexpr float fixed_threshold = 1000000.0f;
    auto* const threshold = reinterpret_cast<float*>(main.base() + threshold_offset);
    constexpr auto fixed = fixed_dynamic_scales();
    constexpr auto bytes = sizeof(fixed);
    if (std::memcmp(table, original_dynamic_scales.data(), bytes) != 0 || *threshold != original_threshold) {
        NXLOG_W("xc3.scene", "guest DRS data signature mismatch; dynamic resolution active");
        return;
    }

    DWORD original_protection;
    if (!VirtualProtect(table, bytes, PAGE_READWRITE, &original_protection)) {
        NXLOG_W("xc3.scene", "guest DRS table protection change failed (%lu); dynamic resolution active", GetLastError());
        return;
    }
    std::memcpy(table, fixed.data(), bytes);
    DWORD unused;
    if (!VirtualProtect(table, bytes, original_protection, &unused)) {
        std::memcpy(table, original_dynamic_scales.data(), bytes);
        const DWORD error = GetLastError();
        VirtualProtect(table, bytes, original_protection, &unused);
        NXLOG_W("xc3.scene", "guest DRS table protection restore failed (%lu); restored original values", error);
        return;
    }
    *threshold = fixed_threshold;
    fixed_active = true;
    NXLOG_I("xc3.scene", "fixed 1080p selected: pinned both guest 3D DRS scale tables and raised the guest DRS-only load threshold");
}

void record(Extent guest_scene, Extent guest_output, Extent input, Extent output, const char* mode) {
    if (!input || !output) return;
    const auto now = Clock::now();
    const std::lock_guard lock(sample_mutex);
    const bool changed = sample.scene != input || sample.reconstruction_output != output || sample.reconstruction != mode;
    sample = {input, output, mode};
    sampled_at = now;
    if (changed) {
        const char* state = !fixed_applied() ? "dynamic" : input == presentation_1080p ? "fixed-match" : "fixed-mismatch";
        NXLOG_I("xc3.scene", "%s | guest input %ux%u -> guest output %ux%u | scene input %ux%u -> reconstruction output %ux%u | %s",
                state, guest_scene.width, guest_scene.height, guest_output.width, guest_output.height,
                input.width, input.height, output.width, output.height, mode);
    }
}

Sample current() {
    const std::lock_guard lock(sample_mutex);
    if (Clock::now() - sampled_at > std::chrono::seconds(1)) return {};
    return sample;
}

}  // namespace ouroboros::scene_resolution
