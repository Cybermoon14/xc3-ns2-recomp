// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <array>
#include <cstdint>
#include <string_view>

#include <nxrt/input.h>
#include <nxrt/input_source.h>

namespace ouroboros {

enum class FaceLayout { Automatic, PC, Nintendo };

constexpr FaceLayout face_layout(std::string_view value) {
    if (value == "pc") return FaceLayout::PC;
    if (value == "nintendo") return FaceLayout::Nintendo;
    return FaceLayout::Automatic;
}

constexpr uint64_t map_face_buttons(uint32_t buttons, const uint8_t (&labels)[4],
                                    nxrt::input::PadKind kind, FaceLayout layout, bool printed_labels) {
    using namespace nxrt::hid;
    constexpr std::array pc{kBtnA, kBtnB, kBtnX, kBtnY};
    constexpr std::array nintendo{kBtnB, kBtnA, kBtnY, kBtnX};
    const auto& positions = layout == FaceLayout::Nintendo
        || (layout == FaceLayout::Automatic && kind == nxrt::input::PadKind::Switch) ? nintendo : pc;
    uint64_t guest = 0;
    for (unsigned index = 0; index < positions.size(); ++index) {
        if ((buttons & (1u << index)) == 0) continue;
        guest |= btn(printed_labels && labels[index] < pc.size() ? pc[labels[index]] : positions[index]);
    }
    return guest;
}

constexpr const char* controller_family(nxrt::input::PadKind kind) {
    using nxrt::input::PadKind;
    switch (kind) {
        case PadKind::Xbox: return "Xbox";
        case PadKind::PlayStation: return "PlayStation";
        case PadKind::Switch: return "Nintendo";
        default: return "SDL gamepad";
    }
}

uint32_t active_gamepad();

} // namespace ouroboros
