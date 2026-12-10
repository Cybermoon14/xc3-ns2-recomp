// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <array>
#include <cstdint>

namespace nxrt { class Module; }

namespace ouroboros::scene_resolution {

struct Extent {
    unsigned width = 0;
    unsigned height = 0;
    constexpr explicit operator bool() const { return width && height; }
    constexpr bool operator==(const Extent&) const = default;
};

inline constexpr Extent presentation_1080p{1920, 1080};
// XC3 3.0.0's two table-backed branches of the docked NVN2 scene controller.
inline constexpr std::array<uint32_t, 12> original_dynamic_scales{
    0x3faaaaab, 0x3fa22222, 0x3f955555, 0x3f888889, 0x3f800000, 0x3f800000,
    0x3f2aaaab, 0x3f222222, 0x3f155555, 0x3f088889, 0x3f000000, 0x3f000000,
};

constexpr auto fixed_dynamic_scales() {
    auto scales = original_dynamic_scales;
    for (std::size_t i = 0; i < scales.size(); ++i)
        scales[i] = original_dynamic_scales[i < 6 ? 0 : 6];
    return scales;
}

struct Sample {
    Extent scene;
    Extent reconstruction_output;
    const char* reconstruction = nullptr;
};

bool fixed_requested();
bool fixed_applied();
void apply_guest_policy(const nxrt::Module& main);
void record(Extent guest_scene, Extent guest_output, Extent input, Extent output, const char* mode);
Sample current();

}  // namespace ouroboros::scene_resolution
