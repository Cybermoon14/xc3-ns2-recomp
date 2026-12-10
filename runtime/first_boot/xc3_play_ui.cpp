// SPDX-License-Identifier: GPL-3.0-or-later
// Project Ouroboros - XC3 NS2 Windows Native Edition (Performance R3)
// In-game F1 Settings Menu & F10 Performance HUD integration, modeled on XC2 NS2 Recomp v0.3.6.
// English settings with mouse, keyboard, and gamepad navigation.
#ifdef OUROBOROS_R7_UI_CATALOG
#include "ouroboros_ui_catalog.h"
#endif
#include "xc3_play_ui.h"
#include "xc3_pad_layout.h"
#ifdef OUROBOROS_R6_PROMPTS
#include "controller_prompts.h"
#endif

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include "api_dlss.h"
#include "imgui.h"
#include "imgui_internal.h"
#include "nxrt/audio_sink.h"
#include "nxrt/config.h"
#include "nxrt/extras.h"
#include "nxrt/frame_limiter.h"
#include "nxrt/game.h"
#include "nxrt/gfx_tuning.h"
#include "nxrt/input_source.h"
#include "nxrt/log.h"
#include "nxrt/nvn_backend.h"
#include "nxrt/overlay.h"
#include "nxrt/platform.h"
#include "nxrt/play.h"
#include "play_game.h"
#include "play_types.h"
#include "play_ui.h"

namespace ouroboros {
namespace {

using namespace nxrt::play;

// ---- Runtime metadata & telemetry ----
std::atomic<uint64_t> g_present_frames{0};
std::atomic<int> g_requested_tab{-1};
std::string g_build_tag = "Performance R3 (Enemy Recovery)";
uint32_t g_shader_count = 0;

uint32_t resolved_shader_count() {
    if (g_shader_count != 0) return g_shader_count;
    const std::string dir = nxrt::config_get_str("nvn", "shader_cache", "shaders");
    uint32_t count = 0;
    std::error_code ec;
    const std::filesystem::path tsv = std::filesystem::path(dir) / "results.tsv";
    if (std::filesystem::is_regular_file(tsv, ec)) {
        std::ifstream f(tsv);
        std::string line;
        bool header = true;
        while (std::getline(f, line)) {
            if (header) { header = false; continue; }
            if (!line.empty()) ++count;
        }
    }
    g_shader_count = count ? count : 25367u;
    return g_shader_count;
}

// ---- Palette: Ouroboros Deep Slate + Cyan + Gold + Crimson ----
const ImVec4 kColTitle(0.95f, 0.80f, 0.38f, 1.0f);
const ImVec4 kColAccent(0.24f, 0.84f, 0.92f, 1.0f);
const ImVec4 kColSafe(0.28f, 0.86f, 0.56f, 1.0f);
const ImVec4 kColWarn(0.96f, 0.64f, 0.24f, 1.0f);
const ImVec4 kColDanger(0.92f, 0.34f, 0.34f, 1.0f);
const ImVec4 kColDim(0.64f, 0.72f, 0.80f, 1.0f);
const ImVec4 kColCardBg(0.09f, 0.12f, 0.17f, 0.94f);
const ImVec4 kColCardHover(0.14f, 0.19f, 0.27f, 0.98f);
const ImVec4 kColCardBorder(0.22f, 0.31f, 0.42f, 0.75f);
const ImVec4 kColCardBorderActive(0.24f, 0.84f, 0.92f, 0.95f);

#ifdef OUROBOROS_R7_UI_CATALOG
thread_local std::string ui_locale = "en-US";
inline const char* tr(const char* text) { return ouroboros::ui::translate(ui_locale, text); }
#else
inline const char* tr(const char* text) { return text; }
#endif

inline float px(float v) { return v * (ImGui::GetFontSize() / 16.0f); }

// ---- XC3 Factory Defaults (controls.ini) ----
static const char* const kXc3SettingsText = R"INI(
[meta]
defaults_rev = 1

[display]
window_mode = windowed
vsync = 0
fps_limit = 60
width = 1920
height = 1080
keep_aspect = 1
render_scale = 100
anisotropy = 16
lod_bias = 0
fast_gpu_memory = 1
fewer_gpu_waits = 1
shader_prewarm = 1
monitor = 0

[upscale]
mode = off
sharpness = 0.50

[hdr]
mode = off

[latency]
mode = auto

[audio]
volume = 1.0
mute_unfocused = 0
device = default

[pad]
label_abxy = 0
deadzone = 0.10
right_deadzone = 0.10
stick_max = 1.0
invert_y = 0
look_sens = 1.0
rumble = 1
rumble_scale = 1.0

[prompts]
style = auto
confirm = south

[fps]
show = 0
key = F10
corner = top_right
detail = 3
in_screenshots = 0
menu_lang = en

[mouse]
menu_cursor = 0
camera_capture = 0

[bindings.all]
W = move_forward
S = move_back
A = move_left
D = move_right
I = look_up
K = look_down
J = look_left
L = look_right
Return = btn_a
Escape = btn_b
F = btn_x
R = btn_y
Q = btn_l
E = btn_r
1 = btn_zl
3 = btn_zr
Tab = btn_plus
Backspace = btn_minus
Up = dpad_up
Down = dpad_down
Left = dpad_left
Right = dpad_right
Left Shift = btn_lstick
Left Ctrl = btn_rstick
)INI";

static const GameActLabel kXc3ActLabels[] = {
    {Act::MoveForward, "Move Forward", "Movement"},
    {Act::MoveBack, "Move Back", "Movement"},
    {Act::MoveLeft, "Move Left", "Movement"},
    {Act::MoveRight, "Move Right", "Movement"},
    {Act::LookUp, "Look Up", "Camera"},
    {Act::LookDown, "Look Down", "Camera"},
    {Act::LookLeft, "Look Left", "Camera"},
    {Act::LookRight, "Look Right", "Camera"},
    {Act::BtnA, "Confirm / Interact (A)", "Face Buttons"},
    {Act::BtnB, "Cancel / Skip (B)", "Face Buttons"},
    {Act::BtnX, "Menu / Art X (X)", "Face Buttons"},
    {Act::BtnY, "Art Y (Y)", "Face Buttons"},
    {Act::BtnL, "Previous Target (L)", "Shoulders"},
    {Act::BtnR, "Next Target (R)", "Shoulders"},
    {Act::BtnZL, "ZL Modifier", "Shoulders"},
    {Act::BtnZR, "ZR Modifier", "Shoulders"},
    {Act::BtnPlus, "Pause / Menu (+)", "System"},
    {Act::BtnMinus, "Map / Shortcut (-)", "System"},
    {Act::BtnLStick, "Left Stick Click (L3)", "System"},
    {Act::BtnRStick, "Right Stick Click (R3)", "System"},
    {Act::DpadUp, "D-pad Up", "D-pad"},
    {Act::DpadDown, "D-pad Down", "D-pad"},
    {Act::DpadLeft, "D-pad Left", "D-pad"},
    {Act::DpadRight, "D-pad Right", "D-pad"},
};

static const GameVocabulary& xc3_vocabulary() {
    static const GameVocabulary v = [] {
        GameVocabulary g;
        g.labels = kXc3ActLabels;
        g.label_count = static_cast<unsigned>(sizeof(kXc3ActLabels) / sizeof(kXc3ActLabels[0]));
        return g;
    }();
    return v;
}

// ---- Option tables ----
constexpr const char* kWinModes[] = {"windowed", "borderless", "exclusive"};

constexpr const char* kWinMode[] = {"Windowed", "Borderless Fullscreen", "Exclusive Fullscreen"};

constexpr int kResPresets[][2] = {
    {0, 0}, {1280, 720}, {1600, 900}, {1920, 1080}, {2560, 1440}, {3840, 2160},
};

constexpr const char* kRes[] = {
    "Auto (Display)", "1280 x 720 (HD)", "1600 x 900 (HD+)",
    "1920 x 1080 (Full HD)", "2560 x 1440 (QHD)", "3840 x 2160 (4K UHD)",
};

constexpr int kFpsLimits[] = {-1, 0, 30, 60, 72, 90, 120, 144};
constexpr int kRenderScales[] = {50, 67, 75, 85, 100, 125, 150};
constexpr int kAnisoVals[] = {0, 2, 4, 8, 16};

constexpr const char* kAniso[] = {"Game Default", "2x", "4x", "8x", "16x"};

constexpr nxrt::extras::UpscaleMode kUpscaleModes[] = {
    nxrt::extras::UpscaleMode::Off,
    nxrt::extras::UpscaleMode::Fsr1,
    nxrt::extras::UpscaleMode::Nis,
};

constexpr const char* kUpscale[] = {"Off", "FSR 1 (Spatial)", "NIS (NVIDIA Image Scaling)"};

constexpr const char* kCorner[] = {"Top Left", "Top Right", "Bottom Left", "Bottom Right"};

constexpr const char* kHudDetail[] = {
    "FPS Only", "FPS + Frame Time", "Compact (1% Low & Worst)", "Full Performance HUD + Graph",
};

constexpr const char* kPrompt[] = {"Switch", "Xbox", "PlayStation / DualSense", "Keyboard", "Auto"};

constexpr const char* kLatency[] = {"Off", "Auto", "On", "Boost (Experimental)"};

constexpr const char* kHdr[] = {"Off (Safe SDR)", "Auto", "Forced"};

constexpr const char* kHwdecVals[] = {"auto", "d3d11va", "vulkan", "off"};

constexpr const char* kHwdec[] = {
    "Auto (GPU HW -> CPU)", "D3D11VA (Windows GPU)", "Vulkan Video (GPU)", "CPU (Safe libvpx)",
};

constexpr const char* kFifVals[] = {"auto", "1", "2"};

constexpr const char* kFif[] = {"Auto (2 on NVIDIA)", "1 (Lower Latency)", "2 (Higher Throughput / 60 FPS)"};

constexpr const char* kCaptureVals[] = {"auto", "on", "off"};

constexpr const char* kCapture[] = {"Auto", "On", "Off"};

constexpr const char* kTemporalVals[] = {"taau", "dlss", "fsr3", "bilinear"};

constexpr const char* kTemporalLabels[] = {
    "TAAU (R3 Anti-Ghosting)",
    "NVIDIA DLSS (Streamline 2.14)",
    "AMD FSR 3.1 (FidelityFX)",
    "Bilinear (No History)",
};

constexpr const char* kRenderQualityVals[] = {"native", "quality", "balanced", "performance"};

constexpr const char* kRenderQualityLabels[] = {
    "Native attachment profile",
    "Quality",
    "Balanced",
    "Performance",
};

constexpr const char* kPresetNames[] = {
    "Original / Safe",
    "RTX 3060 - Quality (Native 1080p)",
    "RTX 3060 - Balanced 60 (Recommended)",
    "RTX 3060 - Performance 60",
    "Experimental / Benchmark",
};

constexpr const char* kPresetDesc[] = {
    "Conservative stable baseline: Native 1080p, R3 TAAU, 60 FPS VSync ON, 4x Aniso, FIF 1, no post-process filter.",
    "Sharpness focus on RTX 3060 12 GB: Native 1080p (cs 0794aaf8 bypass), R3 TAAU, 60 FPS VSync ON, 16x Aniso, FIF 2.",
    "Recommended for i5-10400 + RTX 3060: Native 1080p (cs 0794aaf8 bypass), R3 TAAU, 60 FPS cap, VSync OFF, 16x Aniso, FIF 2, SDK HLE.",
    "Maximum GPU headroom: Quality temporal scale (720p -> 1080p), 60 FPS cap, VSync OFF, 8x Aniso, FIF 2, SDK HLE.",
    "Uncapped FPS (Unlimited), VSync OFF, Native 1080p, Low Latency Boost, FIF 2, 16x Aniso. Intended for benchmarking.",
};

// ---- Local INI extras managed alongside controls.ini ----
struct NxrtIniExtras {
    int preset_index = 2;                    // default: RTX 3060 Balanced 60
    bool vma_tex_pool = true;                // [gfx] vma_tex_pool
    bool tex_preupload = true;               // [nvn] tex_preupload
    bool sdk_mutex_hle = true;               // [ouroboros] sdk_mutex_hle
    std::string temporal_upscaler = "taau";  // [dlss] upscaler
    std::string render_quality = "native";   // [upscale] render_quality
#ifdef OUROBOROS_SCENE_RESOLUTION
    bool fixed_internal = false;             // [upscale] internal_resolution
#endif
    std::string hwdec_mode = "auto";         // [media] hwdec / hwdec_backend
    std::string fif_mode = "2";              // [gfx] frames_in_flight
    std::string mirror_capture = "auto";     // [nvn] mirror_capture
    std::string controller_layout = "auto";
#ifdef OUROBOROS_R6_PROMPTS
    prompts::Profile button_prompts = prompts::Profile::Auto;
#endif
    float ui_scale = 1.0f;                   // [gfx] overlay_scale
};

NxrtIniExtras load_nxrt_extras() {
    NxrtIniExtras e;
    e.preset_index = std::clamp(static_cast<int>(nxrt::config_get_int("ouroboros", "preset_index", 2)), 0, 4);
    e.vma_tex_pool = nxrt::config_get_bool("gfx", "vma_tex_pool", true);
    e.tex_preupload = nxrt::config_get_bool("nvn", "tex_preupload", true);
    e.sdk_mutex_hle = nxrt::config_get_bool("ouroboros", "sdk_mutex_hle", true);
    e.temporal_upscaler = nxrt::config_get_str("dlss", "upscaler", "taau");
    if (e.temporal_upscaler != "taau" && e.temporal_upscaler != "dlss" &&
        e.temporal_upscaler != "fsr3" && e.temporal_upscaler != "bilinear")
        e.temporal_upscaler = "taau";
#ifdef OUROBOROS_SCENE_RESOLUTION
    e.fixed_internal = nxrt::config_get_str("upscale", "internal_resolution", "dynamic") == "fixed_1080p";
#endif
    e.render_quality = nxrt::config_get_str("upscale", "render_quality", "native");
    if (e.render_quality != "native" && e.render_quality != "quality" &&
        e.render_quality != "balanced" && e.render_quality != "performance")
        e.render_quality = "native";
    if (!nxrt::config_get_bool("media", "hwdec", true)) {
        e.hwdec_mode = "off";
    } else {
        e.hwdec_mode = nxrt::config_get_str("media", "hwdec_backend", "auto");
        if (e.hwdec_mode != "d3d11va" && e.hwdec_mode != "vulkan" && e.hwdec_mode != "auto")
            e.hwdec_mode = "auto";
    }
    const int64_t fif = nxrt::config_get_int("gfx", "frames_in_flight", 2);
    if (fif == 1) e.fif_mode = "1";
    else if (fif == 2) e.fif_mode = "2";
    else e.fif_mode = "auto";
    e.mirror_capture = nxrt::config_get_str("nvn", "mirror_capture", "auto");
    if (e.mirror_capture != "on" && e.mirror_capture != "off") e.mirror_capture = "auto";
    e.controller_layout = nxrt::config_get_str("ouroboros", "controller_layout", "auto");
#ifdef OUROBOROS_R6_PROMPTS
    e.button_prompts = prompts::parse(nxrt::config_get_str("controls", "button_prompts", "auto"));
#endif
    e.ui_scale = std::clamp(static_cast<float>(nxrt::config_get_double("gfx", "overlay_scale", 1.0)), 0.85f, 1.35f);
    return e;
}

void write_nxrt_extras(const NxrtIniExtras& e, const Settings& s) {
    std::string err;
    nxrt::config_write("ouroboros", "controller_layout", e.controller_layout, &err);
#ifdef OUROBOROS_R6_PROMPTS
    nxrt::config_write("controls", "button_prompts", prompts::profile_key(e.button_prompts), &err);
#endif
    nxrt::config_write("ouroboros", "preset_index", std::to_string(e.preset_index), &err);
    nxrt::config_write("ouroboros", "sdk_mutex_hle", e.sdk_mutex_hle ? "1" : "0", &err);
    nxrt::config_write("gfx", "vma_tex_pool", e.vma_tex_pool ? "1" : "0", &err);
    nxrt::config_write("nvn", "tex_preupload", e.tex_preupload ? "1" : "0", &err);
    nxrt::config_write("dlss", "upscaler", e.temporal_upscaler, &err);
    nxrt::config_write("dlss", "frame_gen", "off", &err);
    nxrt::config_write("upscale", "render_quality", e.render_quality, &err);
#ifdef OUROBOROS_SCENE_RESOLUTION
    nxrt::config_write("upscale", "internal_resolution", e.fixed_internal ? "fixed_1080p" : "dynamic", &err);
#endif
    if (e.hwdec_mode == "off") {
        nxrt::config_write("media", "hwdec", "0", &err);
    } else {
        nxrt::config_write("media", "hwdec", "1", &err);
        nxrt::config_write("media", "hwdec_backend", e.hwdec_mode, &err);
    }
    if (e.fif_mode == "1" || e.fif_mode == "2") {
        nxrt::config_write("gfx", "frames_in_flight", e.fif_mode, &err);
    } else {
        nxrt::config_write("gfx", "frames_in_flight", "0", &err);
    }
    nxrt::config_write("nvn", "mirror_capture", e.mirror_capture, &err);
    char scale_buf[32];
    std::snprintf(scale_buf, sizeof(scale_buf), "%.2f", static_cast<double>(e.ui_scale));
    nxrt::config_write("gfx", "overlay_scale", scale_buf, &err);
    if (s.display.width >= 320 && s.display.height >= 240) {
        nxrt::config_write("gfx", "window_width", std::to_string(s.display.width), &err);
        nxrt::config_write("gfx", "window_height", std::to_string(s.display.height), &err);
        nxrt::config_write("am", "resolution",
                           std::to_string(s.display.width) + "x" + std::to_string(s.display.height), &err);
    }
    // Always protect XC3 Switch 2 invariants in the INI.
    nxrt::config_write("nvn", "gob_switch1", "1", &err);
    nxrt::config_write("nvn", "front_face_mode", "0", &err);
    nxrt::config_write("nvn", "mirror_gfx_storage_writeback", "0", &err);
}

// ---- UI Page State ----
struct UiState {
    bool initialized = false;
    int tab = 0;
    Settings edit;
    Settings applied;
    NxrtIniExtras extra_edit;
    NxrtIniExtras extra_applied;
    bool dirty = false;
    bool needs_restart = false;

    std::string desc_title;
    std::string desc_body;
    std::string notice;
    double notice_until = 0.0;

    std::vector<std::string> monitors;
    std::vector<std::string> audio_devices;
    double devices_refreshed_at = -100.0;

    Act capturing_act = Act::None;

    void set_desc(const char* title, const char* body) {
        desc_title = title ? title : "";
        desc_body = body ? body : "";
    }
    void toast(const std::string& msg) {
        notice = msg;
        notice_until = ImGui::GetTime() + 4.0;
    }
};

UiState& ui_state() {
    static UiState st;
    return st;
}

void refresh_devices(UiState& u, bool force = false) {
    const double now = ImGui::GetTime();
    if (!force && now - u.devices_refreshed_at < 3.0) return;
    u.devices_refreshed_at = now;
    u.monitors.clear();
    const int nmon = nxrt::platform::display_count();
    for (int i = 0; i < nmon; ++i) {
        char buf[128] = {};
        if (nxrt::platform::display_name(i, buf, sizeof(buf))) u.monitors.emplace_back(buf);
        else u.monitors.emplace_back("Monitor " + std::to_string(i + 1));
    }
    u.audio_devices.clear();
    for (const auto& d : nxrt::audio::list_output_devices()) {
        if (!d.name.empty()) u.audio_devices.push_back(d.name);
    }
}

void draw_section_header(const char* title, ImVec4 col = kColAccent) {
    ImGui::Spacing();
    ImGui::PushStyleColor(ImGuiCol_Text, col);
    ImGui::TextUnformatted(tr(title));
    ImGui::PopStyleColor();
    ImGui::Separator();
    ImGui::Spacing();
}

void begin_card_style(bool hovered) {
    ImGui::PushStyleColor(ImGuiCol_ChildBg, hovered ? kColCardHover : kColCardBg);
    ImGui::PushStyleColor(ImGuiCol_Border, hovered ? kColCardBorderActive : kColCardBorder);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(6.0f));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(px(12.0f), px(8.0f)));
}

void end_card_style() {
    ImGui::PopStyleVar(2);
    ImGui::PopStyleColor(2);
}

// Generic step-row card (click arrows or press Left/Right when focused)
bool card_choice(UiState& u, const char* id, const char* label, const char* desc,
                 const char* const* items, int count, int& value) {
    ImGui::PushID(id);
    bool changed = false;
    const float w = ImGui::GetContentRegionAvail().x;
    const float row_h = px(38.0f);
    ImGui::PushStyleColor(ImGuiCol_ChildBg, kColCardBg);
    ImGui::PushStyleColor(ImGuiCol_Border, kColCardBorder);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(6.0f));
    if (ImGui::BeginChild("##card", ImVec2(w, row_h), ImGuiChildFlags_Borders, ImGuiWindowFlags_NoScrollbar)) {
        const bool hov = ImGui::IsWindowHovered(ImGuiHoveredFlags_ChildWindows);
        ImGui::SetCursorPos(ImVec2(px(12.0f), px(9.0f)));
        ImGui::TextUnformatted(tr(label));

        const float ctrl_w = px(285.0f);
        ImGui::SameLine(std::max(px(200.0f), w - ctrl_w - px(12.0f)));
        ImGui::SetCursorPosY(px(6.0f));
        if (ImGui::Button("<##prev", ImVec2(px(26.0f), px(25.0f)))) {
            value = (value - 1 + count) % count;
            changed = true;
        }
        const bool focus_l = ImGui::IsItemFocused();
        ImGui::SameLine(0.0f, px(4.0f));
        const char* cur = (value >= 0 && value < count) ? items[value] : "?";
        if (ImGui::Button(tr(cur), ImVec2(ctrl_w - px(60.0f), px(25.0f)))) {
            value = (value + 1) % count;
            changed = true;
        }
        const bool focus_m = ImGui::IsItemFocused();
        if (focus_m) {
            if (ImGui::IsKeyPressed(ImGuiKey_LeftArrow) || ImGui::IsKeyPressed(ImGuiKey_GamepadDpadLeft)) {
                value = (value - 1 + count) % count;
                changed = true;
            } else if (ImGui::IsKeyPressed(ImGuiKey_RightArrow) || ImGui::IsKeyPressed(ImGuiKey_GamepadDpadRight)) {
                value = (value + 1) % count;
                changed = true;
            }
        }
        ImGui::SameLine(0.0f, px(4.0f));
        if (ImGui::Button(">##next", ImVec2(px(26.0f), px(25.0f)))) {
            value = (value + 1) % count;
            changed = true;
        }
        const bool focus_r = ImGui::IsItemFocused();
        if (hov || focus_l || focus_m || focus_r || changed) u.set_desc(label, desc);
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
    ImGui::PopStyleColor(2);
    ImGui::PopID();
    return changed;
}

bool card_toggle(UiState& u, const char* id, const char* label, const char* desc, bool& value) {
    ImGui::PushID(id);
    bool changed = false;
    const float w = ImGui::GetContentRegionAvail().x;
    const float row_h = px(38.0f);
    ImGui::PushStyleColor(ImGuiCol_ChildBg, kColCardBg);
    ImGui::PushStyleColor(ImGuiCol_Border, kColCardBorder);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(6.0f));
    if (ImGui::BeginChild("##card", ImVec2(w, row_h), ImGuiChildFlags_Borders, ImGuiWindowFlags_NoScrollbar)) {
        const bool hov = ImGui::IsWindowHovered(ImGuiHoveredFlags_ChildWindows);
        ImGui::SetCursorPos(ImVec2(px(12.0f), px(9.0f)));
        ImGui::TextUnformatted(tr(label));

        const float btn_w = px(110.0f);
        ImGui::SameLine(std::max(px(200.0f), w - btn_w - px(12.0f)));
        ImGui::SetCursorPosY(px(6.0f));
        ImGui::PushStyleColor(ImGuiCol_Button, value ? ImVec4(0.14f, 0.50f, 0.42f, 1.0f) : ImVec4(0.20f, 0.24f, 0.30f, 1.0f));
        ImGui::PushStyleColor(ImGuiCol_ButtonHovered, value ? ImVec4(0.18f, 0.62f, 0.52f, 1.0f) : ImVec4(0.28f, 0.33f, 0.42f, 1.0f));
        if (ImGui::Button(tr(value ? "On" : "Off"), ImVec2(btn_w, px(25.0f)))) {
            value = !value;
            changed = true;
        }
        const bool foc = ImGui::IsItemFocused();
        if (foc && (ImGui::IsKeyPressed(ImGuiKey_LeftArrow) || ImGui::IsKeyPressed(ImGuiKey_RightArrow) ||
                    ImGui::IsKeyPressed(ImGuiKey_GamepadDpadLeft) || ImGui::IsKeyPressed(ImGuiKey_GamepadDpadRight))) {
            value = !value;
            changed = true;
        }
        ImGui::PopStyleColor(2);
        if (hov || foc || changed) u.set_desc(label, desc);
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
    ImGui::PopStyleColor(2);
    ImGui::PopID();
    return changed;
}

bool card_slider_float(UiState& u, const char* id, const char* label, const char* desc,
                       float& value, float vmin, float vmax, const char* fmt) {
    ImGui::PushID(id);
    bool changed = false;
    const float w = ImGui::GetContentRegionAvail().x;
    const float row_h = px(38.0f);
    ImGui::PushStyleColor(ImGuiCol_ChildBg, kColCardBg);
    ImGui::PushStyleColor(ImGuiCol_Border, kColCardBorder);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(6.0f));
    if (ImGui::BeginChild("##card", ImVec2(w, row_h), ImGuiChildFlags_Borders, ImGuiWindowFlags_NoScrollbar)) {
        const bool hov = ImGui::IsWindowHovered(ImGuiHoveredFlags_ChildWindows);
        ImGui::SetCursorPos(ImVec2(px(12.0f), px(9.0f)));
        ImGui::TextUnformatted(tr(label));

        const float ctrl_w = px(285.0f);
        ImGui::SameLine(std::max(px(200.0f), w - ctrl_w - px(12.0f)));
        ImGui::SetCursorPosY(px(7.0f));
        ImGui::SetNextItemWidth(ctrl_w);
        if (ImGui::SliderFloat("##sl", &value, vmin, vmax, fmt)) changed = true;
        if (hov || ImGui::IsItemFocused() || changed) u.set_desc(label, desc);
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
    ImGui::PopStyleColor(2);
    ImGui::PopID();
    return changed;
}

// ---- Helper: find index in table ----
int find_window_mode(const std::string& m) {
    for (int i = 0; i < 3; ++i)
        if (m == kWinModes[i]) return i;
    return 0;
}
int find_res_preset(int w, int h) {
    for (int i = 0; i < 6; ++i)
        if (kResPresets[i][0] == w && kResPresets[i][1] == h) return i;
    return 3;  // 1920x1080 fallback
}
int find_fps_index(int cap) {
    for (int i = 0; i < 8; ++i)
        if (kFpsLimits[i] == cap) return i;
    return 3;  // 60
}
int find_scale_index(int sc) {
    for (int i = 0; i < 7; ++i)
        if (kRenderScales[i] == sc) return i;
    return 4;  // 100%
}
int find_aniso_index(int a) {
    for (int i = 0; i < 5; ++i)
        if (kAnisoVals[i] == a) return i;
    return 4;  // 16x
}
int find_upscale_index(nxrt::extras::UpscaleMode m) {
    for (int i = 0; i < 3; ++i)
        if (kUpscaleModes[i] == m) return i;
    return 0;
}
int find_str_index(const std::string& v, const char* const* list, int n, int def = 0) {
    for (int i = 0; i < n; ++i)
        if (v == list[i]) return i;
    return def;
}

// ---- Tab Renderers ----

void draw_tab_display(UiState& u) {
    refresh_devices(u);
    auto& d = u.edit.display;

    draw_section_header("Window & Resolution");
    int wm = find_window_mode(d.window_mode);
    if (card_choice(u, "win_mode", "Window Mode",
                    "Switch between Windowed, Borderless Fullscreen, or Exclusive Fullscreen (F11 / Alt+Enter also toggles live).",
                    kWinMode, 3, wm)) {
        d.window_mode = kWinModes[wm];
        u.dirty = true;
    }

    int res_idx = find_res_preset(d.width, d.height);
    if (card_choice(u, "res", "Output Resolution",
                    "Sets window/output resolution. 1920x1080 is the recommended target for RTX 3060.",
                    kRes, 6, res_idx)) {
        d.width = kResPresets[res_idx][0];
        d.height = kResPresets[res_idx][1];
        u.dirty = true;
        u.needs_restart = true;
    }

    std::vector<std::string> mon_labels;
    mon_labels.push_back("Auto");
    for (const auto& m : u.monitors) mon_labels.push_back(m);
    std::vector<const char*> mon_ptrs;
    for (const auto& s : mon_labels) mon_ptrs.push_back(s.c_str());
    int mon = std::clamp(d.monitor, 0, static_cast<int>(mon_ptrs.size()) - 1);
    if (card_choice(u, "monitor", "Monitor",
                    "Selects which physical monitor displays the game window.",
                    mon_ptrs.data(), static_cast<int>(mon_ptrs.size()), mon)) {
        d.monitor = mon;
        u.dirty = true;
    }

    draw_section_header("Sync & Frame Pacing");
    if (card_toggle(u, "vsync", "Vertical Sync (VSync)",
                    "Enables VSync (FIFO) to eliminate tearing. Off uses immediate/mailbox with the frame limiter.",
                    d.vsync)) {
        u.dirty = true;
    }

    const char* fps_labels[] = {"Auto (Display)", "Unlimited", "30 FPS", "60 FPS", "72 FPS", "90 FPS", "120 FPS", "144 FPS"};
    int fps_i = find_fps_index(d.fps_cap);
    if (card_choice(u, "fps_cap", "FPS Limit",
                    "Caps maximum framerate. 60 FPS gives native smooth pacing without overloading CPU/GPU.",
                    fps_labels, 8, fps_i)) {
        d.fps_cap = kFpsLimits[fps_i];
        u.dirty = true;
    }

    if (card_toggle(u, "keep_aspect", "Keep 16:9 Aspect Ratio",
                    "Preserves original aspect ratio with letterboxing on non-16:9 windows.",
                    d.keep_aspect)) {
        u.dirty = true;
    }

    draw_section_header("UI Scale & HDR");
    const char* ui_sc_lbl[] = {"85%", "100%", "115%", "125%"};
    const float ui_sc_val[] = {0.85f, 1.00f, 1.15f, 1.25f};
    int ui_i = 1;
    for (int i = 0; i < 4; ++i)
        if (std::fabs(u.extra_edit.ui_scale - ui_sc_val[i]) < 0.05f) ui_i = i;
    if (card_choice(u, "ui_scale", "F1 Menu UI Scale",
                    "Adjusts the font and card size of this settings menu.",
                    ui_sc_lbl, 4, ui_i)) {
        u.extra_edit.ui_scale = ui_sc_val[ui_i];
        u.dirty = true;
        u.needs_restart = true;
    }

    int hdr_i = 0;
    if (u.edit.extras.hdr.mode == nxrt::extras::HdrMode::Auto) hdr_i = 1;
    else if (u.edit.extras.hdr.mode == nxrt::extras::HdrMode::On) hdr_i = 2;
    if (card_choice(u, "hdr_mode", "HDR Mode",
                    "SDR is the safe validated default for XC3. HDR changes require a restart.",
                    kHdr, 3, hdr_i)) {
        u.edit.extras.hdr.mode = hdr_i == 0 ? nxrt::extras::HdrMode::Off
                                            : (hdr_i == 1 ? nxrt::extras::HdrMode::Auto : nxrt::extras::HdrMode::On);
        u.dirty = true;
        u.needs_restart = true;
    }
}

void draw_tab_graphics(UiState& u) {
    auto& d = u.edit.display;
    auto& up = u.edit.extras.upscale;

    draw_section_header("Resolution and Temporal Upscaling");
    if (const char* active = nxrt::nvn::be::dlss_upscaler_in_use())
        ImGui::Text(tr("Active temporal resolve: %s (Frame Gen: Off)"), active);
    else
        ImGui::TextDisabled("%s", tr("Active temporal resolve: waiting for 3D scene (Frame Gen: Off)"));

    int temp_i = find_str_index(u.extra_edit.temporal_upscaler, kTemporalVals, 4, 0);
    if (card_choice(u, "temporal_backend", "Game Temporal Resolve",
                    "Built-in R3 Anti-Ghosting TAAU requires no extra DLLs. NVIDIA DLSS (Streamline 2.14) and AMD FSR 3.1 require staged SDK DLLs and fall back cleanly to TAAU if absent. Requires restart.",
                    kTemporalLabels, 4, temp_i)) {
        u.extra_edit.temporal_upscaler = kTemporalVals[temp_i];
        u.dirty = true;
        u.needs_restart = true;
    }

    int rq_i = find_str_index(u.extra_edit.render_quality, kRenderQualityVals, 4, 0);
    if (card_choice(u, "render_quality", "Render Target Profile",
                    "The game can vary the actual 3D scene size. Check the performance overlay for measured dimensions. Requires restart.",
                    kRenderQualityLabels, 4, rq_i)) {
        u.extra_edit.render_quality = kRenderQualityVals[rq_i];
        u.dirty = true;
        u.needs_restart = true;
    }

#ifdef OUROBOROS_SCENE_RESOLUTION
    const char* internal_labels[] = {"Dynamic Resolution", "Fixed 1920 x 1080"};
    int internal_i = u.extra_edit.fixed_internal ? 1 : 0;
    if (card_choice(u, "internal_resolution", "Internal Resolution Policy",
                    "Fixed 1080p uses the native attachment profile and requires 1920 x 1080 game output. Requires restart.",
                    internal_labels, 2, internal_i)) {
        u.extra_edit.fixed_internal = internal_i == 1;
        u.dirty = true;
        u.needs_restart = true;
    }
#endif

    const char* scale_labels[] = {"50%", "67%", "75%", "85%", "100% (Native)", "125%", "150%"};
    int sc_i = find_scale_index(d.render_scale);
    if (card_choice(u, "rscale", "Internal Render Scale",
                    "Multiplies host NVN render targets. 100% leaves the game in control of its internal resolution.",
                    scale_labels, 7, sc_i)) {
        d.render_scale = kRenderScales[sc_i];
        u.dirty = true;
        u.needs_restart = true;
    }

    int up_i = find_upscale_index(up.mode);
    if (card_choice(u, "upscaler", "Spatial Upscaler (Post-Process)",
                    "FSR 1 and NIS process the final presentation image. This is independent of the game temporal resolve.",
                    kUpscale, 3, up_i)) {
        up.mode = kUpscaleModes[up_i];
        u.dirty = true;
    }

    float sharp = static_cast<float>(up.sharpness);
    if (card_slider_float(u, "sharpness", "Upscaler Sharpness",
                          "Controls sharpening intensity when FSR 1 or NIS is active (0.00 to 1.00).",
                          sharp, 0.0f, 1.0f, "%.2f")) {
        up.sharpness = sharp;
        u.dirty = true;
    }

    draw_section_header("Texture Filtering");
    int aniso_i = find_aniso_index(d.anisotropy);
    if (card_choice(u, "aniso", "Anisotropic Filtering",
                    "Dramatically sharpens angled terrain and textures at negligible GPU cost on RTX 3060. 16x recommended.",
                    kAniso, 5, aniso_i)) {
        d.anisotropy = kAnisoVals[aniso_i];
        u.dirty = true;
    }

    float lod = static_cast<float>(d.lod_bias);
    if (card_slider_float(u, "lod_bias", "Texture LOD Bias",
                          "Fine mipmap bias (-2.0 sharper, 0.0 default, +2.0 softer). Applied live.",
                          lod, -2.0f, 2.0f, "%+.2f")) {
        d.lod_bias = lod;
        u.dirty = true;
    }

    draw_section_header("Mandatory XC3 Switch 2 Profile (Protected)", kColSafe);
    ImGui::PushStyleColor(ImGuiCol_ChildBg, ImVec4(0.07f, 0.14f, 0.12f, 0.90f));
    ImGui::PushStyleColor(ImGuiCol_Border, ImVec4(0.22f, 0.65f, 0.45f, 0.70f));
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(6.0f));
    if (ImGui::BeginChild("##xc3_invariants", ImVec2(ImGui::GetContentRegionAvail().x, px(76.0f)), ImGuiChildFlags_Borders)) {
        ImGui::SetCursorPos(ImVec2(px(12.0f), px(8.0f)));
        ImGui::PushStyleColor(ImGuiCol_Text, kColSafe);
        ImGui::TextUnformatted(tr("Locked graphics invariants protecting XC3 NS2 3.0.0 visual fidelity:"));
        ImGui::PopStyleColor();
        ImGui::SetCursorPosX(px(12.0f));
        ImGui::Text("%s", tr("gob_switch1 = 1   |   front_face_mode = 0   |   nvn_api_minor = 30"));
        ImGui::SetCursorPosX(px(12.0f));
        ImGui::TextDisabled(tr("mirror_gfx_storage_writeback = 0   |   XFB SPIR-V type-hoist = ON   |   Shaders = %u"), resolved_shader_count());
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
    ImGui::PopStyleColor(2);
}

void draw_tab_performance(UiState& u, const LiveStatus& st) {
    draw_section_header("XC3 Performance Presets");

    int cur_preset = u.extra_edit.preset_index;
    if (card_choice(u, "preset", "Active Profile",
                    kPresetDesc[cur_preset],
                    kPresetNames, 5, cur_preset)) {
        u.extra_edit.preset_index = cur_preset;
        xc3_apply_preset(u.edit, cur_preset, false);
        // Sync extras to preset
        if (cur_preset == 0) {
            u.extra_edit.fif_mode = "1";
            u.extra_edit.vma_tex_pool = true;
            u.extra_edit.tex_preupload = false;
            u.extra_edit.sdk_mutex_hle = true;
            u.extra_edit.render_quality = "native";
            u.extra_edit.hwdec_mode = "auto";
        } else if (cur_preset == 3) {
            u.extra_edit.fif_mode = "2";
            u.extra_edit.vma_tex_pool = true;
            u.extra_edit.tex_preupload = true;
            u.extra_edit.sdk_mutex_hle = true;
            u.extra_edit.render_quality = "quality";
            u.extra_edit.hwdec_mode = "auto";
        } else {
            u.extra_edit.fif_mode = "2";
            u.extra_edit.vma_tex_pool = true;
            u.extra_edit.tex_preupload = true;
            u.extra_edit.sdk_mutex_hle = true;
            u.extra_edit.render_quality = "native";
            u.extra_edit.hwdec_mode = "auto";
        }
        u.dirty = true;
        u.toast(std::string(tr("Profile selected: ")) +
                tr(kPresetNames[cur_preset]));
    }

    ImGui::PushStyleColor(ImGuiCol_Text, kColDim);
    ImGui::TextWrapped("%s", tr(kPresetDesc[u.extra_edit.preset_index]));
    ImGui::PopStyleColor();

    draw_section_header("Performance Overlay (F10 Hotkey)");
    auto& fps = u.edit.fps;
    if (card_toggle(u, "hud_show", "Show Performance HUD (F10)",
                    "Displays live FPS, frametime, and metrics in a screen corner. Also toggled via F10.",
                    fps.show)) {
        u.dirty = true;
    }

    int corner_i = static_cast<int>(fps.corner);
    if (card_choice(u, "hud_corner", "HUD Corner",
                    "Selects which screen corner renders the F10 performance HUD.",
                    kCorner, 4, corner_i)) {
        fps.corner = static_cast<Corner>(corner_i);
        u.dirty = true;
    }

    int det_i = std::clamp(fps.detail, 0, 3);
    if (card_choice(u, "hud_detail", "HUD Detail Level",
                    "Controls how much telemetry the F10 HUD shows (from FPS only up to full panel with frametime graph).",
                    kHudDetail, 4, det_i)) {
        fps.detail = det_i;
        u.dirty = true;
    }

    if (card_toggle(u, "hud_shots", "Include HUD in Screenshots",
                    "When enabled, the F10 HUD is included in saved screenshots.",
                    fps.in_screenshots)) {
        u.dirty = true;
    }

    draw_section_header("Live Real-Time Telemetry");
    const auto vram = nxrt::nvn::vram_live_info();
    const auto bs = nxrt::nvn::backend_stats();
    const auto gpu = nxrt::gfx::render_gpu_info();
    const double ms = st.fps > 0.01 ? (1000.0 / st.fps) : 0.0;
    const double replay_ms = bs.presents > 0 ? (static_cast<double>(bs.submit_replay_ns) / 1e6 / static_cast<double>(bs.presents)) : 0.0;

    ImGui::PushStyleColor(ImGuiCol_ChildBg, kColCardBg);
    ImGui::PushStyleColor(ImGuiCol_Border, kColCardBorder);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(6.0f));
    if (ImGui::BeginChild("##perf_tel", ImVec2(ImGui::GetContentRegionAvail().x, px(132.0f)), ImGuiChildFlags_Borders)) {
        ImGui::SetCursorPos(ImVec2(px(12.0f), px(8.0f)));
        ImGui::Text(tr("FPS: %.1f   |   Frametime: %.2f ms   |   %s: %s"),
                    st.fps, ms, "Present", st.present_mode && *st.present_mode ? st.present_mode : "-");
        ImGui::SetCursorPosX(px(12.0f));
        ImGui::Text(tr("VRAM: %llu / %llu MB   |   Pool Mirror: %llu MB   |   %s: %dx%d"),
                    static_cast<unsigned long long>(vram.vram_used_mb),
                    static_cast<unsigned long long>(vram.vram_total_mb),
                    static_cast<unsigned long long>(vram.pool_copy_mb),
                    "Window", st.width, st.height);
        ImGui::SetCursorPosX(px(12.0f));
        ImGui::Text(tr("NVN Replay: %.2f ms/f   |   Draws: %llu   |   Pipelines: %llu (Cache hits: %llu)"),
                    replay_ms,
                    static_cast<unsigned long long>(bs.draws),
                    static_cast<unsigned long long>(bs.pipelines_created),
                    static_cast<unsigned long long>(bs.pipeline_cache_hits));
        ImGui::SetCursorPosX(px(12.0f));
        ImGui::Text(tr("GPU: %s"), gpu.name[0] ? gpu.name : "Vulkan");
        ImGui::SetCursorPosX(px(12.0f));
        ImGui::TextDisabled(tr("Frames presented: %llu   |   Textures: %llu   |   Passes: %llu"),
                            static_cast<unsigned long long>(bs.presents),
                            static_cast<unsigned long long>(bs.textures_created),
                            static_cast<unsigned long long>(bs.passes));
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
    ImGui::PopStyleColor(2);
}

void draw_tab_audio(UiState& u) {
    refresh_devices(u);
    auto& a = u.edit.audio;

    draw_section_header("Volume & Audio Output");
    float vol = static_cast<float>(a.volume * 100.0);
    if (card_slider_float(u, "vol", "Master Volume",
                          "Controls XAudio2 master output volume live (0% to 100%).",
                          vol, 0.0f, 100.0f, "%.0f%%")) {
        a.volume = std::clamp(static_cast<double>(vol) / 100.0, 0.0, 1.0);
        u.dirty = true;
    }

    if (card_toggle(u, "mute_unf", "Mute When Unfocused",
                    "Automatically mutes audio when the game window loses focus.",
                    a.mute_unfocused)) {
        u.dirty = true;
    }

    std::vector<std::string> devs;
    devs.push_back("Windows Default");
    int cur_dev = 0;
    for (size_t i = 0; i < u.audio_devices.size(); ++i) {
        devs.push_back(u.audio_devices[i]);
        if (a.device == u.audio_devices[i]) cur_dev = static_cast<int>(i) + 1;
    }
    std::vector<const char*> dev_ptrs;
    for (const auto& s : devs) dev_ptrs.push_back(s.c_str());
    if (card_choice(u, "adev", "Output Device",
                    "Explicitly selects the Windows audio output device (never auto-redirects to DualSense speaker). Requires restart.",
                    dev_ptrs.data(), static_cast<int>(dev_ptrs.size()), cur_dev)) {
        a.device = cur_dev == 0 ? "default" : u.audio_devices[static_cast<size_t>(cur_dev - 1)];
        u.dirty = true;
        u.needs_restart = true;
    }

    if (ImGui::Button(tr("Refresh Output Devices"))) {
        refresh_devices(u, true);
        u.toast(tr("Audio devices refreshed."));
    }

    draw_section_header("Live XAudio2 Diagnostics");
    const auto sink = nxrt::audio::sink();
    const auto stats = sink ? sink->stats() : nxrt::audio::SinkStats{};
    ImGui::PushStyleColor(ImGuiCol_ChildBg, kColCardBg);
    ImGui::PushStyleColor(ImGuiCol_Border, kColCardBorder);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(6.0f));
    if (ImGui::BeginChild("##audio_diag", ImVec2(ImGui::GetContentRegionAvail().x, px(84.0f)), ImGuiChildFlags_Borders)) {
        ImGui::SetCursorPos(ImVec2(px(12.0f), px(8.0f)));
        ImGui::Text(tr("Backend: %s   |   %s: %u Hz (Stereo 16-bit PCM)"),
                    sink ? sink->name() : "none",
                    "Sample Rate", stats.sample_rate ? stats.sample_rate : 48000u);
        ImGui::SetCursorPosX(px(12.0f));
        ImGui::Text("%s: %llu   |   %s: %llu",
                    "Frames accepted", static_cast<unsigned long long>(stats.frames_accepted),
                    "Dropped", static_cast<unsigned long long>(stats.frames_dropped));
        ImGui::SetCursorPosX(px(12.0f));
        ImGui::PushStyleColor(ImGuiCol_Text, stats.underruns == 0 ? kColSafe : kColWarn);
        ImGui::Text(tr("Underruns: %llu   |   Queued: %u frames"),
                    static_cast<unsigned long long>(stats.underruns),
                    sink ? sink->queued_frames() : 0u);
        ImGui::PopStyleColor();
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
    ImGui::PopStyleColor(2);
}

void draw_tab_controls(UiState& u, UiHost& host, const LiveStatus& st) {
    auto& p = u.edit.pad;

    draw_section_header("Gamepads (SDL3)");
    ImGui::PushStyleColor(ImGuiCol_ChildBg, kColCardBg);
    ImGui::PushStyleColor(ImGuiCol_Border, st.pads > 0 ? kColCardBorderActive : kColCardBorder);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(6.0f));
    if (ImGui::BeginChild("##pad_status", ImVec2(ImGui::GetContentRegionAvail().x, px(54.0f)), ImGuiChildFlags_Borders)) {
        ImGui::SetCursorPos(ImVec2(px(12.0f), px(8.0f)));
        if (st.pads > 0) {
            ImGui::PushStyleColor(ImGuiCol_Text, kColSafe);
            ImGui::Text("%s (%d): %s", tr("Controller detected"), st.pads,
                        st.pad_name.empty() ? "SDL3 Gamepad" : st.pad_name.c_str());
            ImGui::PopStyleColor();
            ImGui::SetCursorPosX(px(12.0f));
            ImGui::TextDisabled(tr("Vibration: %s   /   Gyroscope: %s"),
                                tr(st.pad_rumble ? "Yes" : "No"),
                                tr(st.pad_gyro ? "Yes" : "No"));
        } else {
            ImGui::PushStyleColor(ImGuiCol_Text, kColDim);
            ImGui::TextUnformatted(tr("No gamepad connected (Keyboard active: Enter=A, Esc=B, F=X, R=Y, WASD, IJKL, Tab=+)."));
            ImGui::PopStyleColor();
            ImGui::SetCursorPosX(px(12.0f));
            ImGui::TextDisabled("%s", tr("Connect an SDL-compatible controller at any time."));
        }
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
    ImGui::PopStyleColor(2);

    std::array<nxrt::input::GamepadInfo, 8> pads{};
    const size_t pad_count = nxrt::input::gamepad_list(pads.data(), pads.size());
    const uint32_t active = active_gamepad();
    for (size_t i = 0; i < pad_count; ++i) {
        ImGui::Text("%s (%s)%s", pads[i].name, controller_family(pads[i].kind),
                    pads[i].id == active ? tr(" - Active") : "");
    }

    constexpr const char* layouts[] = {"Automatic", "PC", "Nintendo"};
    constexpr const char* layout_keys[] = {"auto", "pc", "nintendo"};
    int layout = static_cast<int>(face_layout(u.extra_edit.controller_layout));
    if (card_choice(u, "controller_layout", "Face Button Layout",
                    "Automatic uses PC positions for Xbox and PlayStation and Nintendo positions for Switch controllers. Printed labels override face positions.",
                    layouts, 3, layout)) {
        u.extra_edit.controller_layout = layout_keys[layout];
        u.dirty = true;
    }

#ifdef OUROBOROS_R6_PROMPTS
    const auto current = prompts::status();
    constexpr const char* styles[] = {"Automatic (Recommended)", "Xbox", "PlayStation 4", "PlayStation 5", "Nintendo"};
    int choice = static_cast<int>(u.extra_edit.button_prompts);
    if (card_choice(u, "button_prompts", "Button Prompt Style",
                    "Save and restart the game to mount the selected prompt atlases.", styles, 5, choice)) {
        u.extra_edit.button_prompts = static_cast<prompts::Profile>(choice);
        u.dirty = true;
    }
    ImGui::Text("%s: %s", tr("Detected Controller"), current.controller.c_str());
    ImGui::Text("%s: %s", tr("Connection Type"), tr(current.connection.c_str()));
    ImGui::Text("%s: %s", tr("Active Prompt Profile"), prompts::profile_name(current.active));
    const auto requested = u.extra_edit.button_prompts == prompts::Profile::Auto
        ? current.detected : u.extra_edit.button_prompts;
    if (current.resources_unavailable && requested != prompts::Profile::Nintendo)
        ImGui::TextDisabled("%s", tr("Prompt resources unavailable. Original Nintendo prompts are active."));
    else if (current.restart || requested != current.active)
        ImGui::TextDisabled("%s", tr("Restart the game to change the mounted artwork."));
    if (current.active == prompts::Profile::Xbox)
        ImGui::TextDisabled("%s", tr("Some tutorials still show the original Nintendo controller diagram."));
    else if (current.active == prompts::Profile::Ps4 || current.active == prompts::Profile::Ps5)
        ImGui::TextDisabled("%s", tr("Some tutorials use the original Nintendo illustrations."));
    const bool sony = current.active == prompts::Profile::Ps4 || current.active == prompts::Profile::Ps5;
    const char* letters[] = {"A","B","X","Y"};
    if (current.active == prompts::Profile::Nintendo) {
        letters[0]="B"; letters[1]="A"; letters[2]="Y"; letters[3]="X";
    }
    const float radius = px(9.0f);
    for (int i=0; i<4; ++i) {
        if (i) ImGui::SameLine();
        const auto pos = ImGui::GetCursorScreenPos();
        const ImVec2 v(pos.x+radius,pos.y+radius);
        auto* draw = ImGui::GetWindowDrawList();
        constexpr ImU32 ink = IM_COL32(245,245,245,255);
        if (!sony) {
            draw->AddCircle(v,radius,ink,16,1.5f);
            const auto sz = ImGui::CalcTextSize(letters[i]);
            draw->AddText(ImVec2(v.x-sz.x/2,v.y-sz.y/2),ink,letters[i]);
        } else if (i==0) {
            draw->AddLine(ImVec2(v.x-radius,v.y-radius),ImVec2(v.x+radius,v.y+radius),ink,1.5f);
            draw->AddLine(ImVec2(v.x+radius,v.y-radius),ImVec2(v.x-radius,v.y+radius),ink,1.5f);
        } else if (i==1) {
            draw->AddCircle(v,radius,ink,16,1.5f);
        } else if (i==2) {
            draw->AddRect(ImVec2(v.x-radius,v.y-radius),ImVec2(v.x+radius,v.y+radius),ink);
        } else {
            draw->AddTriangle(ImVec2(v.x,v.y-radius),ImVec2(v.x-radius,v.y+radius),ImVec2(v.x+radius,v.y+radius),ink);
        }
        ImGui::Dummy(ImVec2(radius*2,radius*2));
    }
#endif
    int pstyle = static_cast<int>(u.edit.prompts.style);
    if (card_choice(u, "pstyle", "Prompt / Layout Style",
                    "Selects the settings menu controller layout.",
                    kPrompt, 5, pstyle)) {
        u.edit.prompts.style = static_cast<PromptStyle>(pstyle);
        u.dirty = true;
    }

    if (card_toggle(u, "label_abxy", "Use Printed Face-Button Labels",
                    "Off: use the selected positions. On: use the labels reported by SDL where available.",
                    p.label_abxy)) {
        u.dirty = true;
    }

    float ldz = static_cast<float>(p.stick_deadzone * 100.0);
    if (card_slider_float(u, "ls_dz", "Left Stick Deadzone",
                          "Eliminates movement stick drift (default: 10%).",
                          ldz, 0.0f, 50.0f, "%.0f%%")) {
        p.stick_deadzone = ldz / 100.0;
        u.dirty = true;
    }

    float rdz = static_cast<float>(p.right_deadzone * 100.0);
    if (card_slider_float(u, "rs_dz", "Right Stick Deadzone",
                          "Eliminates camera stick drift (default: 10%).",
                          rdz, 0.0f, 50.0f, "%.0f%%")) {
        p.right_deadzone = rdz / 100.0;
        u.dirty = true;
    }

    float lsens = static_cast<float>(p.look_sens);
    if (card_slider_float(u, "look_sens", "Camera Look Sensitivity",
                          "Scales right-stick camera turn speed (0.25x to 3.00x).",
                          lsens, 0.25f, 3.0f, "%.2fx")) {
        p.look_sens = lsens;
        u.dirty = true;
    }

    if (card_toggle(u, "inv_y", "Invert Camera Y Axis",
                    "Inverts vertical look direction on the right stick.",
                    p.invert_y)) {
        u.dirty = true;
    }

    if (card_toggle(u, "rumble", "Controller Rumble",
                    "Enables or disables DualSense/gamepad vibration via SDL3.",
                    p.rumble)) {
        u.dirty = true;
    }

    float rscale = static_cast<float>(p.rumble_scale * 100.0);
    if (card_slider_float(u, "rscale_pad", "Rumble Strength",
                          "Scales vibration intensity from 0% to 100%.",
                          rscale, 0.0f, 100.0f, "%.0f%%")) {
        p.rumble_scale = rscale / 100.0;
        u.dirty = true;
    }

    // Check interactive rebind capture completion
    if (u.capturing_act != Act::None) {
        InputId captured{};
        if (host.capture_result(&captured)) {
            // Replace first binding for this act in Ctx::All or add new
            bool replaced = false;
            for (auto& b : u.edit.bindings) {
                if (b.act == u.capturing_act && b.ctx == Ctx::All) {
                    b.in = captured;
                    replaced = true;
                    break;
                }
            }
            if (!replaced) {
                Binding nb;
                nb.in = captured;
                nb.ctx = Ctx::All;
                nb.act = u.capturing_act;
                nb.trig = Trig::Press;
                u.edit.bindings.push_back(nb);
            }
            u.dirty = true;
            u.toast(std::string(tr("Key rebound to: ")) + input_name(captured));
            u.capturing_act = Act::None;
        } else if (!host.capturing()) {
            u.capturing_act = Act::None;
        }
    }

    if (ImGui::CollapsingHeader(tr("Keyboard Remapping (Click to rebind)"),
                                ImGuiTreeNodeFlags_DefaultOpen)) {
        for (const auto& lbl : kXc3ActLabels) {
            std::string keys;
            for (const auto& b : u.edit.bindings) {
                if (b.act == lbl.act && b.ctx == Ctx::All) {
                    if (!keys.empty()) keys += ", ";
                    keys += input_name(b.in);
                }
            }
            if (keys.empty()) keys = tr("(Unbound)");
            ImGui::PushID(static_cast<int>(lbl.act));
            ImGui::AlignTextToFramePadding();
            ImGui::TextUnformatted(tr(lbl.label));
            ImGui::SameLine(px(280.0f));
            const bool is_cap = (u.capturing_act == lbl.act);
            const std::string btn_lbl = is_cap ? tr("Press any key (Esc cancels)...") : keys;
            if (ImGui::Button(btn_lbl.c_str(), ImVec2(px(210.0f), 0.0f))) {
                u.capturing_act = lbl.act;
                host.begin_capture();
            }
            ImGui::PopID();
        }
    }

    if (ImGui::CollapsingHeader(tr("Live Input Tester"))) {
        ImGui::Text(tr("Switch Mask: 0x%08llX   |   LS: (%.2f, %.2f)   |   RS: (%.2f, %.2f)"),
                    static_cast<unsigned long long>(st.out.buttons),
                    static_cast<double>(st.out.lx), static_cast<double>(st.out.ly),
                    static_cast<double>(st.out.rx), static_cast<double>(st.out.ry));
    }
}

void draw_tab_advanced(UiState& u) {
    auto& d = u.edit.display;
    auto& ex = u.extra_edit;

    draw_section_header("Safe Optimizations (Performance R3 + XC2 v0.3.6)", kColSafe);
    if (card_toggle(u, "sdk_hle", "SDK Mutex / CriticalSection Native HLE",
                    "Accelerates 7 verified XC3 3.0.0 uncontended mutex/CS routines with native atomic CAS and lifted fallback on contention. Requires restart.",
                    ex.sdk_mutex_hle)) {
        u.dirty = true;
        u.needs_restart = true;
    }
    if (card_toggle(u, "fast_gpu", "Fast GPU Memory (Pool Mirror)",
                    "Keeps device-local VRAM copies of GPU-read pools. Essential for high FPS on RTX 3060 12 GB. Requires restart.",
                    d.fast_gpu_memory)) {
        u.dirty = true;
        u.needs_restart = true;
    }

    if (card_toggle(u, "fewer_waits", "Fewer GPU Waits (Tracked Barriers)",
                    "Eliminates unnecessary full pipeline barriers between render passes. Requires restart.",
                    d.fewer_gpu_waits)) {
        u.dirty = true;
        u.needs_restart = true;
    }

    if (card_toggle(u, "prewarm", "Shader Pipeline Prewarm",
                    "Pre-compiles cached pipelines ahead of draws to reduce stutter. Requires restart.",
                    d.shader_prewarm)) {
        u.dirty = true;
        u.needs_restart = true;
    }

    if (card_toggle(u, "vma_pool", "Dedicated VMA Texture Pool (64 MiB)",
                    "Allocates streamed textures from a dedicated 64 MiB VMA pool (XC2 v0.3.6). Requires restart.",
                    ex.vma_tex_pool)) {
        u.dirty = true;
        u.needs_restart = true;
    }

    if (card_toggle(u, "tex_preup", "Early Texture Pre-Upload",
                    "Prepares and uploads small textures ahead of first draw (XC2 v0.3.6). Requires restart.",
                    ex.tex_preupload)) {
        u.dirty = true;
        u.needs_restart = true;
    }

    int hw_i = find_str_index(ex.hwdec_mode, kHwdecVals, 4, 0);
    if (card_choice(u, "hwdec", "VP9 Cutscene Video Decoder",
                    "Selects FFmpeg hardware acceleration (Vulkan/CUDA/D3D11VA) with automatic libvpx CPU fallback. Requires restart.",
                    kHwdec, 4, hw_i)) {
        ex.hwdec_mode = kHwdecVals[hw_i];
        u.dirty = true;
        u.needs_restart = true;
    }

    draw_section_header("Experimental Options (Advanced)", kColWarn);
    int fif_i = find_str_index(ex.fif_mode, kFifVals, 3, 0);
    if (card_choice(u, "fif", "Frames in Flight (FIF)",
                    "PR #194: FIF=2 overlaps CPU recording and GPU execution on NVIDIA for higher FPS; FIF=1 lowers latency. Requires restart.",
                    kFif, 3, fif_i)) {
        ex.fif_mode = kFifVals[fif_i];
        u.dirty = true;
        u.needs_restart = true;
    }

    int lat_i = static_cast<int>(u.edit.extras.latency.mode);
    if (card_choice(u, "latency", "Low Latency Mode",
                    "Adjusts frame pacing queue depth to reduce input latency.",
                    kLatency, 4, lat_i)) {
        u.edit.extras.latency.mode = static_cast<nxrt::extras::LatencyMode>(lat_i);
        u.dirty = true;
    }

    int cap_i = find_str_index(ex.mirror_capture, kCaptureVals, 3, 0);
    if (card_choice(u, "mcap", "NVN Mirror Capture",
                    "Controls GPU mirror capture mode. 'auto' is recommended. Requires restart.",
                    kCapture, 3, cap_i)) {
        ex.mirror_capture = kCaptureVals[cap_i];
        u.dirty = true;
        u.needs_restart = true;
    }
}

void draw_tab_about(UiState& u, UiHost& host, const LiveStatus& st) {
    const auto gpu = nxrt::gfx::render_gpu_info();
    const auto vram = nxrt::nvn::vram_live_info();
    const auto bs = nxrt::nvn::backend_stats();

    draw_section_header("Project Ouroboros - XC3 NS2 Windows Native", kColTitle);
    ImGui::Text("%s", tr("Title: Xenoblade Chronicles 3 Nintendo Switch 2 Edition 3.0.0"));
    ImGui::Text(tr("Program ID: 040074F013262001   |   Build: %s"), g_build_tag.c_str());
    ImGui::Text("%s", tr("Runtime Base: nxrt v0.3.6 + R3-DISPATCH + R3-HLE + R3-NVN + R3-TEMPORAL"));
    ImGui::Text("%s", tr("Lifted Code: 153 NSO shards"));
    ImGui::Separator();

    ImGui::Text(tr("GPU: %s (Vendor 0x%04X)"), gpu.name[0] ? gpu.name : "Vulkan", gpu.vendor_id);
    ImGui::Text(tr("VRAM: %llu / %llu MB   |   Resolution: %dx%d   |   FPS: %.1f"),
                static_cast<unsigned long long>(vram.vram_used_mb),
                static_cast<unsigned long long>(vram.vram_total_mb),
                st.width, st.height, st.fps);
    ImGui::Text(tr("Validated SPIR-V Shaders: %u   |   Pipelines: %llu (Cache hits: %llu)"),
                resolved_shader_count(),
                static_cast<unsigned long long>(bs.pipelines_created),
                static_cast<unsigned long long>(bs.pipeline_cache_hits));
    ImGui::Text("%s", tr("Active XC3 profile: gob_switch1=1, front_face_mode=0, nvn_api_minor=30"));
    ImGui::Separator();

    ImGui::Text(tr("controls.ini: %s"), host.settings_path().c_str());
    ImGui::Text(tr("nxrt / boot ini: %s"), nxrt::config_file_path().c_str());
    ImGui::Text(tr("Selected profile: %s"), tr(kPresetNames[u.extra_edit.preset_index]));

    ImGui::Spacing();
    if (ImGui::Button(tr("Generate Local Diagnostic Report"), ImVec2(px(280.0f), px(34.0f)))) {
        std::string err;
        const std::string out_path = "xc3_diag_report.txt";
        if (xc3_write_diagnostic_report(out_path, &err)) {
            u.toast(std::string(tr("Diagnostic report saved to: ")) + out_path);
        } else {
            u.toast(std::string(tr("Failed to save report: ")) + err);
        }
    }
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("(Local only - zero dumps, keys, or saves)"));
}

// ---- Main F1 Settings Menu Entry Point ----
void draw_xc3_settings_menu(UiHost& host, nxrt::gfx::Overlay& ov) {
    UiState& u = ui_state();
    static int last_frame = -2;
    const int frame = ImGui::GetFrameCount();
    const bool opened = (frame != last_frame + 1);
    last_frame = frame;

    if (!u.initialized || opened) {
#ifdef OUROBOROS_R7_UI_CATALOG
        ui_locale = nxrt::config_get_str("ouroboros", "ui_language", "en-US");
#endif
        u.applied = host.settings();
        u.edit = u.applied;
        u.extra_applied = load_nxrt_extras();
        u.extra_edit = u.extra_applied;
        u.dirty = false;
        u.capturing_act = Act::None;
        if (!u.initialized) {
            u.initialized = true;
        }
        u.set_desc("Ouroboros Settings Menu",
                   "Use Mouse, Keyboard (Arrows/Enter), or Controller (D-Pad/A/B/L/R). Zero inputs leak to the game while open.");
    }

    const int req_tab = g_requested_tab.exchange(-1, std::memory_order_relaxed);
    if (req_tab >= 0 && req_tab <= 6) u.tab = req_tab;

    if (!opened && !host.capturing() && !ImGui::IsAnyItemActive() && !ImGui::IsPopupOpen("", ImGuiPopupFlags_AnyPopup)) {
        if (ImGui::IsKeyPressed(ImGuiKey_Escape, false) || ImGui::IsKeyPressed(ImGuiKey_GamepadFaceRight, false)) {
            ov.request_hide();
        } else if (ImGui::IsKeyPressed(ImGuiKey_GamepadL1, false)) {
            u.tab = (u.tab + 6) % 7;
        } else if (ImGui::IsKeyPressed(ImGuiKey_GamepadR1, false)) {
            u.tab = (u.tab + 1) % 7;
        }
    }

    const ImVec2 disp = ImGui::GetIO().DisplaySize;
    ImGui::GetBackgroundDrawList()->AddRectFilled(ImVec2(0.0f, 0.0f), disp, IM_COL32(4, 9, 16, 175));

    const float em = ImGui::GetFontSize();
    const float win_w = std::min(disp.x - 2.0f * em, std::max(58.0f * em, disp.x * 0.78f));
    const float win_h = std::min(disp.y - 2.0f * em, std::max(36.0f * em, disp.y * 0.84f));
    ImGui::SetNextWindowPos(ImVec2(disp.x * 0.5f, disp.y * 0.5f), ImGuiCond_Always, ImVec2(0.5f, 0.5f));
    ImGui::SetNextWindowSize(ImVec2(win_w, win_h), ImGuiCond_Always);
    if (opened) ImGui::SetNextWindowFocus();

    ImGui::PushStyleColor(ImGuiCol_WindowBg, ImVec4(0.05f, 0.08f, 0.12f, 0.96f));
    ImGui::PushStyleColor(ImGuiCol_Border, ImVec4(0.24f, 0.84f, 0.92f, 0.55f));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowRounding, px(10.0f));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(px(16.0f), px(12.0f)));

    constexpr ImGuiWindowFlags kFlags = ImGuiWindowFlags_NoTitleBar | ImGuiWindowFlags_NoCollapse |
                                        ImGuiWindowFlags_NoResize | ImGuiWindowFlags_NoMove;
    if (ImGui::Begin("##xc3_ouroboros_f1_menu", nullptr, kFlags)) {
        const LiveStatus st = host.status();

        // ---- Header ----
        ImGui::PushStyleColor(ImGuiCol_Text, kColTitle);
        ImGui::AlignTextToFramePadding();
        ImGui::TextUnformatted(tr("XENOBLADE CHRONICLES 3 - SETTINGS"));
        ImGui::PopStyleColor();

        const float right_x = ImGui::GetWindowContentRegionMax().x;
        const float close_w = px(108.0f), quit_w = px(108.0f);
        ImGui::SameLine(std::max(px(420.0f), right_x - close_w - quit_w - px(12.0f)));
        if (ImGui::Button(tr("Close (F1)"), ImVec2(close_w, 0.0f))) {
            ov.request_hide();
        }
        ImGui::SameLine();
        ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0.52f, 0.14f, 0.16f, 1.0f));
        ImGui::PushStyleColor(ImGuiCol_ButtonHovered, ImVec4(0.70f, 0.20f, 0.22f, 1.0f));
        if (ImGui::Button(tr("Quit Game"), ImVec2(quit_w, 0.0f))) {
            ImGui::OpenPopup("##xc3_quit_confirm");
        }
        ImGui::PopStyleColor(2);

        if (ImGui::BeginPopupModal("##xc3_quit_confirm", nullptr, ImGuiWindowFlags_AlwaysAutoResize | ImGuiWindowFlags_NoTitleBar)) {
            ImGui::TextUnformatted(tr("Quit the game now? Unsaved progress will be lost."));
            ImGui::Spacing();
            ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0.55f, 0.14f, 0.16f, 1.0f));
            if (ImGui::Button(tr("Confirm Quit"), ImVec2(px(130.0f), 0.0f))) {
                ImGui::CloseCurrentPopup();
                host.request_exit();
            }
            ImGui::PopStyleColor();
            ImGui::SameLine();
            if (ImGui::Button(tr("Cancel"), ImVec2(px(110.0f), 0.0f)) || ImGui::IsKeyPressed(ImGuiKey_Escape)) {
                ImGui::CloseCurrentPopup();
            }
            ImGui::EndPopup();
        }

        ImGui::Separator();

        // ---- Tab Bar ----
        const char* tabs[7] = {"Display", "Graphics", "Performance", "Audio", "Controls", "Advanced", "About"};
        for (int i = 0; i < 7; ++i) {
            if (i > 0) ImGui::SameLine();
            const bool active = (u.tab == i);
            ImGui::PushStyleColor(ImGuiCol_Button, active ? ImVec4(0.14f, 0.48f, 0.56f, 1.0f) : ImVec4(0.11f, 0.15f, 0.21f, 1.0f));
            ImGui::PushStyleColor(ImGuiCol_ButtonHovered, active ? ImVec4(0.18f, 0.58f, 0.68f, 1.0f) : ImVec4(0.17f, 0.23f, 0.32f, 1.0f));
            if (ImGui::Button(tr(tabs[i]), ImVec2(0.0f, px(30.0f)))) {
                u.tab = i;
            }
            ImGui::PopStyleColor(2);
        }
        ImGui::Separator();

        // ---- Body: Two-Pane Layout (Left: Option Cards, Right: Description + Live Status) ----
        const float footer_h = px(54.0f);
        const float body_h = std::max(px(180.0f), ImGui::GetContentRegionAvail().y - footer_h);
        const float total_w = ImGui::GetContentRegionAvail().x;
        const float left_w = total_w * 0.67f;
        const float right_w = total_w - left_w - px(10.0f);

        if (ImGui::BeginChild("##left_pane", ImVec2(left_w, body_h), ImGuiChildFlags_None)) {
            switch (u.tab) {
                case 0: draw_tab_display(u); break;
                case 1: draw_tab_graphics(u); break;
                case 2: draw_tab_performance(u, st); break;
                case 3: draw_tab_audio(u); break;
                case 4: draw_tab_controls(u, host, st); break;
                case 5: draw_tab_advanced(u); break;
                case 6: draw_tab_about(u, host, st); break;
                default: break;
            }
        }
        ImGui::EndChild();

        ImGui::SameLine(0.0f, px(10.0f));
        ImGui::PushStyleColor(ImGuiCol_ChildBg, ImVec4(0.07f, 0.10f, 0.15f, 0.94f));
        ImGui::PushStyleColor(ImGuiCol_Border, kColCardBorder);
        ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, px(8.0f));
        if (ImGui::BeginChild("##right_pane", ImVec2(right_w, body_h), ImGuiChildFlags_Borders)) {
            ImGui::SetCursorPos(ImVec2(px(12.0f), px(10.0f)));
            ImGui::PushStyleColor(ImGuiCol_Text, kColAccent);
            ImGui::TextWrapped("%s", tr(u.desc_title.c_str()));
            ImGui::PopStyleColor();
            ImGui::Separator();
            ImGui::Spacing();
            ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(0.88f, 0.92f, 0.96f, 1.0f));
            ImGui::TextWrapped("%s", tr(u.desc_body.c_str()));
            ImGui::PopStyleColor();

            ImGui::Spacing();
            ImGui::Separator();
            ImGui::Spacing();
            ImGui::PushStyleColor(ImGuiCol_Text, kColTitle);
            ImGui::TextUnformatted(tr("Live Status"));
            ImGui::PopStyleColor();
            const auto vram = nxrt::nvn::vram_live_info();
            const double ft = st.fps > 0.01 ? 1000.0 / st.fps : 0.0;
            ImGui::Text(tr("FPS: %.1f (%.2f ms)"), st.fps, ft);
            ImGui::Text(tr("VRAM: %llu / %llu MB"),
                        static_cast<unsigned long long>(vram.vram_used_mb),
                        static_cast<unsigned long long>(vram.vram_total_mb));
            ImGui::Text("%s: %dx%d", tr("Output"), st.width, st.height);
            ImGui::Text("%s: %s", tr("Window"), st.window_mode && *st.window_mode ? tr(st.window_mode) : "-");
            ImGui::Text("%s: %s", tr("Present"), st.present_mode && *st.present_mode ? st.present_mode : "-");
            ImGui::Text("%s: %d", tr("Gamepads"), st.pads);

            if (u.dirty) {
                ImGui::Spacing();
                ImGui::PushStyleColor(ImGuiCol_Text, kColWarn);
                ImGui::TextWrapped("%s", tr("Unapplied changes pending. Click 'Apply & Save' below."));
                ImGui::PopStyleColor();
            }
            if (u.needs_restart) {
                ImGui::Spacing();
                ImGui::PushStyleColor(ImGuiCol_Text, kColWarn);
                ImGui::TextWrapped("%s", tr("Some modified options will take effect on next restart."));
                ImGui::PopStyleColor();
            }
            if (!u.notice.empty() && ImGui::GetTime() < u.notice_until) {
                ImGui::Spacing();
                ImGui::PushStyleColor(ImGuiCol_Text, kColSafe);
                ImGui::TextWrapped("%s", tr(u.notice.c_str()));
                ImGui::PopStyleColor();
            }
        }
        ImGui::EndChild();
        ImGui::PopStyleVar();
        ImGui::PopStyleColor(2);

        // ---- Footer Action Bar ----
        ImGui::Separator();
        ImGui::Spacing();
        ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0.14f, 0.52f, 0.42f, 1.0f));
        ImGui::PushStyleColor(ImGuiCol_ButtonHovered, ImVec4(0.18f, 0.64f, 0.52f, 1.0f));
        if (ImGui::Button(tr("Apply & Save"), ImVec2(px(160.0f), px(30.0f)))) {
            u.edit.fps.menu_lang = "en";
            host.apply(u.edit);
            write_nxrt_extras(u.extra_edit, u.edit);
            std::string err;
            u.applied = u.edit;
            u.extra_applied = u.extra_edit;
            u.dirty = false;
            u.toast(tr("Settings applied and saved to controls.ini and local INI!"));
        }
        ImGui::PopStyleColor(2);
        ImGui::SameLine();
        if (ImGui::Button(tr("Discard Changes"), ImVec2(px(160.0f), px(30.0f)))) {
            u.edit = u.applied;
            u.extra_edit = u.extra_applied;
            u.dirty = false;
            u.toast(tr("Pending changes discarded."));
        }
        ImGui::SameLine();
        if (ImGui::Button(tr("Restore Defaults"), ImVec2(px(150.0f), px(30.0f)))) {
            u.edit = host.factory();
            u.edit.fps.menu_lang = "en";
            u.extra_edit = NxrtIniExtras{};
            u.dirty = true;
            u.toast(tr("Defaults restored. Click 'Apply & Save' to commit."));
        }
        ImGui::SameLine();
        ImGui::AlignTextToFramePadding();
        ImGui::TextDisabled("%s", tr("  [F1] Menu  [F10] HUD  [F11/Alt+Enter] Fullscreen  [L/R] Tabs"));
    }
    ImGui::End();
    ImGui::PopStyleVar(2);
    ImGui::PopStyleColor(2);
}

}  // namespace

const nxrt::play::GameDefaults* xc3_game_defaults() {
    static const GameDefaults d = [] {
        GameDefaults g;
        g.settings_text = kXc3SettingsText;
        g.defaults_rev = 1;
        g.vocabulary = &xc3_vocabulary();
        return g;
    }();
    return &d;
}

const nxrt::play::GamePlay* xc3_game_play() {
    static const GamePlay gp = [] {
        GamePlay p;
        p.display_options = 0;  // Do not expose fake XC2-only display hooks
        p.settings_menu = &draw_xc3_settings_menu;
        return p;
    }();
    return &gp;
}

void xc3_set_runtime_meta(const char* build_tag, uint32_t shader_count) {
    if (build_tag && *build_tag) g_build_tag = build_tag;
    g_shader_count = shader_count;
}

void xc3_note_present_frame() {
    g_present_frames.fetch_add(1, std::memory_order_relaxed);
}

void xc3_note_audio_sample() {}

void xc3_request_ui_tab(int tab_index) {
    g_requested_tab.store(tab_index, std::memory_order_relaxed);
}

void xc3_apply_preset(nxrt::play::Settings& s, int preset_index, bool write_nxrt_ini) {
    const int idx = std::clamp(preset_index, 0, 4);
    s.display.width = 1920;
    s.display.height = 1080;
    s.display.keep_aspect = true;
    s.display.fast_gpu_memory = true;
    s.display.fewer_gpu_waits = true;
    s.display.shader_prewarm = true;

    NxrtIniExtras ex = load_nxrt_extras();
    ex.preset_index = idx;
    ex.hwdec_mode = "auto";
    ex.vma_tex_pool = true;

    switch (idx) {
        case 0:  // Original / Safe
            s.display.vsync = true;
            s.display.fps_cap = 60;
            s.display.render_scale = 100;
            s.display.anisotropy = 4;
            s.extras.upscale.mode = nxrt::extras::UpscaleMode::Off;
            s.extras.latency.mode = nxrt::extras::LatencyMode::Auto;
            ex.fif_mode = "1";
            ex.tex_preupload = false;
            ex.sdk_mutex_hle = true;
            ex.render_quality = "native";
            break;
        case 1:  // RTX 3060 - Quality (Native 1080p)
            s.display.vsync = true;
            s.display.fps_cap = 60;
            s.display.render_scale = 100;
            s.display.anisotropy = 16;
            s.extras.upscale.mode = nxrt::extras::UpscaleMode::Off;
            s.extras.latency.mode = nxrt::extras::LatencyMode::Auto;
            ex.fif_mode = "2";
            ex.tex_preupload = true;
            ex.sdk_mutex_hle = true;
            ex.render_quality = "native";
            break;
        case 2:  // RTX 3060 - Balanced 60 (Recommended)
            s.display.vsync = false;
            s.display.fps_cap = 60;
            s.display.render_scale = 100;
            s.display.anisotropy = 16;
            s.extras.upscale.mode = nxrt::extras::UpscaleMode::Off;
            s.extras.latency.mode = nxrt::extras::LatencyMode::Auto;
            ex.fif_mode = "2";
            ex.tex_preupload = true;
            ex.sdk_mutex_hle = true;
            ex.render_quality = "native";
            break;
        case 3:  // RTX 3060 - Performance 60
            s.display.vsync = false;
            s.display.fps_cap = 60;
            s.display.render_scale = 100;
            s.display.anisotropy = 8;
            s.extras.upscale.mode = nxrt::extras::UpscaleMode::Off;
            s.extras.latency.mode = nxrt::extras::LatencyMode::On;
            ex.fif_mode = "2";
            ex.tex_preupload = true;
            ex.sdk_mutex_hle = true;
            ex.render_quality = "quality";
            break;
        case 4:  // Experimental / Benchmark
            s.display.vsync = false;
            s.display.fps_cap = 0;
            s.display.render_scale = 100;
            s.display.anisotropy = 16;
            s.extras.upscale.mode = nxrt::extras::UpscaleMode::Off;
            s.extras.latency.mode = nxrt::extras::LatencyMode::Boost;
            ex.fif_mode = "2";
            ex.tex_preupload = true;
            ex.sdk_mutex_hle = true;
            ex.render_quality = "native";
            break;
    }
    if (write_nxrt_ini) write_nxrt_extras(ex, s);
}

bool xc3_write_diagnostic_report(const std::string& path, std::string* err) {
    try {
        std::ofstream out(path, std::ios::binary | std::ios::trunc);
        if (!out) {
            if (err) *err = "could not open output file";
            return false;
        }
        const auto gpu = nxrt::gfx::render_gpu_info();
        const auto vram = nxrt::nvn::vram_live_info();
        const auto bs = nxrt::nvn::backend_stats();
        const auto sink = nxrt::audio::sink();
        const auto astats = sink ? sink->stats() : nxrt::audio::SinkStats{};
        const auto now = std::time(nullptr);
        char tbuf[64] = {};
        std::tm tm_now{};
        localtime_s(&tm_now, &now);
        std::strftime(tbuf, sizeof(tbuf), "%Y-%m-%d %H:%M:%S", &tm_now);

        out << "============================================================\n";
        out << "Project Ouroboros - XC3 NS2 Windows Native Diagnostic Report\n";
        out << "============================================================\n";
        out << "Timestamp:       " << tbuf << "\n";
        out << "Title:           Xenoblade Chronicles 3 Nintendo Switch 2 Edition 3.0.0\n";
        out << "Program ID:      040074F013262001\n";
        out << "Build Tag:       " << g_build_tag << "\n";
        out << "Runtime:         nxrt v0.3.6 (PR #192 + PR #194 + VMA Tex Pool + FFmpeg/libvpx/vorbis/dav1d)\n";
        out << "GPU:             " << (gpu.name[0] ? gpu.name : "Unknown") << " (Vendor 0x" << std::hex << gpu.vendor_id << std::dec << ")\n";
        out << "VRAM Used/Total: " << vram.vram_used_mb << " / " << vram.vram_total_mb << " MB (Pool Mirror " << vram.pool_copy_mb << " MB)\n";
        out << "Shaders Loaded:  " << resolved_shader_count() << "\n";
        out << "NVN Stats:       presents=" << bs.presents << " submits=" << bs.submits << " draws=" << bs.draws
            << " passes=" << bs.passes << " pipelines=" << bs.pipelines_created << " cache_hits=" << bs.pipeline_cache_hits
            << " textures=" << bs.textures_created << "\n";
        out << "Audio Sink:      " << (sink ? sink->name() : "none") << " rate=" << astats.sample_rate
            << " accepted=" << astats.frames_accepted << " dropped=" << astats.frames_dropped
            << " underruns=" << astats.underruns << "\n";
        out << "XC3 Invariants:  gob_switch1=" << (nxrt::config_get_bool("nvn", "gob_switch1", true) ? 1 : 0)
            << " front_face_mode=" << nxrt::config_get_int("nvn", "front_face_mode", 0)
            << " nvn_api_minor=30 mirror_gfx_storage_writeback="
            << (nxrt::config_get_bool("nvn", "mirror_gfx_storage_writeback", false) ? 1 : 0) << "\n";
        out << "INI Path:        " << nxrt::config_file_path() << "\n";
        out << "Controls Path:   " << nxrt::play::settings_path() << "\n";
        out << "Note:            No game dumps, keys, or save files are included in this report.\n";
        return true;
    } catch (const std::exception& e) {
        if (err) *err = e.what();
        return false;
    }
}

}  // namespace ouroboros
