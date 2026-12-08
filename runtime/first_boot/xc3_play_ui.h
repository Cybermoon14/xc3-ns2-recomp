// SPDX-License-Identifier: GPL-3.0-or-later
// Project Ouroboros — XC3 NS2 Windows Native Edition (Performance R3)
// In-game F1 Settings Menu & F10 Performance HUD integration for nxrt::play.
#pragma once

#include <cstdint>
#include <string>

namespace nxrt::play {
struct GameDefaults;
struct GamePlay;
struct Settings;
}

namespace ouroboros {

const nxrt::play::GameDefaults* xc3_game_defaults();
const nxrt::play::GamePlay* xc3_game_play();

void xc3_set_runtime_meta(const char* build_tag, uint32_t shader_count);
void xc3_note_present_frame();
void xc3_note_audio_sample();

// Writes a safe local diagnostic report (zero dumps, zero keys, zero saves).
bool xc3_write_diagnostic_report(const std::string& path, std::string* err = nullptr);

// Selects and applies one of the 5 XC3 Performance Presets (0..4).
// 0: Original / Safe
// 1: RTX 3060 — Quality (Native 1080p)
// 2: RTX 3060 — Balanced 60 (Recommended)
// 3: RTX 3060 — Performance 60
// 4: Experimental / Benchmark
void xc3_apply_preset(nxrt::play::Settings& s, int preset_index, bool write_nxrt_ini);

// Request switching to a specific tab (0..6) programmatically (for automated screenshot verification).
void xc3_request_ui_tab(int tab_index);

}  // namespace ouroboros
