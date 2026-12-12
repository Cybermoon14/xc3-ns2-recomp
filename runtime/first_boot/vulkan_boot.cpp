// SPDX-License-Identifier: GPL-3.0-or-later
#include "vulkan_boot.h"

#include <windows.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdlib>
#include <chrono>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <string>

#include <nxrt/abi.h>
#include <nxrt/config.h>
#ifdef OUROBOROS_RUNTIME_V036
#include <nxrt/diag.h>
#endif
#include <nxrt/dispatch.h>
#include <nxrt/gfx.h>
#include <nxrt/log.h>
#include <nxrt/input.h>
#include <nxrt/input_source.h>
#include <nxrt/nvn.h>
#include <nxrt/nvn_backend.h>
#include <nxrt/platform.h>
#include <nxrt/tt.h>
#ifdef OUROBOROS_PLAY_UI
#include <cmath>
#include <nxrt/frame_limiter.h>
#include <nxrt/gfx_tuning.h>
#include <nxrt/play.h>
#include "xc3_play_ui.h"
#include "xc3_pad_layout.h"
#ifdef OUROBOROS_R6_PROMPTS
#include "controller_prompts.h"
#endif
#endif

// The pinned NVN loader uses the same named HLE hook.
namespace nxrt { void hle_mark_needs_name(HleFn fn); }
#ifdef OUROBOROS_R3_PGO_GEN
extern "C" int __llvm_profile_write_file(void);
#endif

namespace ouroboros {
namespace {
std::unique_ptr<nxrt::gfx::Device> device;
std::unique_ptr<nxrt::gfx::Renderer> renderer;
nxrt::HleFn bootstrap = nullptr;
std::atomic<unsigned> traced_requests{};
std::atomic<unsigned> present_requests{};
bool capture_frames = false;
bool input_probe = false;
std::shared_ptr<nxrt::hid::ManualInputSource> live_input;
#ifdef OUROBOROS_PLAY_UI
std::atomic<uint32_t> active_pad{};

void push_synthetic_key(int32_t scancode, int32_t keycode) {
    nxrt::input::Event down{};
    down.type = nxrt::input::EventType::KeyDown;
    down.u.key.scancode = scancode;
    down.u.key.keycode = keycode;
    nxrt::input::queue_push(down);
    nxrt::input::Event up = down;
    up.type = nxrt::input::EventType::KeyUp;
    nxrt::input::queue_push(up);
}

class Xc3LiveInput : public nxrt::hid::InputSource {
public:
    void poll(nxrt::hid::InputSnapshot& out) override {
        using namespace nxrt::hid;
        auto& pad = out.npad[0];
        pad.connected = true;
        pad.style = NpadStyle::FullKey;
        out.npad[9].connected = true;
        out.npad[9].style = NpadStyle::Handheld;

        const bool blocked = nxrt::play::overlay_blocks_game();
        const uint64_t now = nxrt::FrameLimiter::now_ns();

        // 1. Keyboard bindings managed by nxrt::play (remappable in F1)
        uint64_t kb_btns = 0;
        float klx = 0.f, kly = 0.f, krx = 0.f, kry = 0.f;
        if (!blocked && nxrt::platform::focused()) {
            nxrt::play::binding_output(now, &kb_btns, &klx, &kly, &krx, &kry);
        }

        // 2. SDL3 Gamepad / DualSense polling (with live F1 deadzones, invert Y, sensitivity)
        uint64_t pad_btns = 0;
        int plx = 0, ply = 0, prx = 0, pry = 0;
        const auto cfg = nxrt::play::live_pad_config();
        std::array<nxrt::input::GamepadInfo, 8> pads{};
        const auto count = nxrt::input::gamepad_list(pads.data(), pads.size());
        static const auto layout = face_layout(nxrt::config_get_str("ouroboros", "controller_layout", "auto"));
        auto active = active_pad.load(std::memory_order_relaxed);
        if (std::none_of(pads.begin(), pads.begin()+count, [active](const auto& item) { return item.id == active; }))
            active = 0;
        const auto apply_stick = [](int raw_x, int raw_y, float dz, float max_scale, float sens, bool inv_y, int& ox, int& oy) {
            double x = std::clamp(static_cast<double>(raw_x) / 32767.0, -1.0, 1.0);
            double y = std::clamp(static_cast<double>(-raw_y) / 32767.0, -1.0, 1.0);
            if (inv_y) y = -y;
            const double mag = std::sqrt(x * x + y * y);
            if (mag <= dz || mag < 1e-6) { ox = 0; oy = 0; return; }
            const double span = (std::max)(0.05, static_cast<double>(max_scale) - static_cast<double>(dz));
            const double norm = std::clamp((mag - dz) / span, 0.0, 1.0) * static_cast<double>(sens);
            const double s = std::clamp(norm, 0.0, 1.0) / mag;
            ox = std::clamp(static_cast<int>(std::lround(x * s * 32767.0)), -32767, 32767);
            oy = std::clamp(static_cast<int>(std::lround(y * s * 32767.0)), -32767, 32767);
        };
        for (size_t i = 0; i < count; ++i) {
            nxrt::platform::GamepadRaw raw;
            if (!nxrt::platform::gamepad_poll(pads[i].id, &raw)) continue;
            const uint32_t b = raw.buttons;
            pad_btns |= map_face_buttons(b, raw.face_label, pads[i].kind, layout, cfg.label_abxy);
            if (b & (1u << 4)) pad_btns |= btn(kBtnMinus);
            if (b & (1u << 6)) pad_btns |= btn(kBtnPlus);
            if (b & (1u << 7)) pad_btns |= btn(kBtnStickL);
            if (b & (1u << 8)) pad_btns |= btn(kBtnStickR);
            if (b & (1u << 9)) pad_btns |= btn(kBtnL);
            if (b & (1u << 10)) pad_btns |= btn(kBtnR);
            if (b & (1u << 11)) pad_btns |= btn(kBtnUp);
            if (b & (1u << 12)) pad_btns |= btn(kBtnDown);
            if (b & (1u << 13)) pad_btns |= btn(kBtnLeft);
            if (b & (1u << 14)) pad_btns |= btn(kBtnRight);
            if (raw.axes[4] > 8000) pad_btns |= btn(kBtnZL);
            if (raw.axes[5] > 8000) pad_btns |= btn(kBtnZR);
            if (i == 0) {
                nxrt::play::publish_raw_left_stick(static_cast<float>(raw.axes[0]) / 32767.f,
                                                   static_cast<float>(-raw.axes[1]) / 32767.f);
                nxrt::play::publish_raw_right_stick(static_cast<float>(raw.axes[2]) / 32767.f,
                                                    static_cast<float>(-raw.axes[3]) / 32767.f);
            }
            int lx = 0, ly = 0, rx = 0, ry = 0;
            apply_stick(raw.axes[0] - cfg.ls_center_x, raw.axes[1] + cfg.ls_center_y,
                        cfg.stick_deadzone, cfg.stick_max, 1.0f, false, lx, ly);
            apply_stick(raw.axes[2] - cfg.rs_center_x, raw.axes[3] + cfg.rs_center_y,
                        cfg.right_deadzone, 1.0f, cfg.look_sens, cfg.invert_y, rx, ry);
            if (b || raw.axes[4] > 8000 || raw.axes[5] > 8000
                    || (std::max)({std::abs(lx), std::abs(ly), std::abs(rx), std::abs(ry)}) > 8192)
                active = pads[i].id;
            if (std::abs(lx) > std::abs(plx)) plx = lx;
            if (std::abs(ly) > std::abs(ply)) ply = ly;
            if (std::abs(rx) > std::abs(prx)) prx = rx;
            if (std::abs(ry) > std::abs(pry)) pry = ry;
        }

        active_pad.store(active, std::memory_order_relaxed);
#ifdef OUROBOROS_R6_PROMPTS
        prompts::observe(active ? active : (count ? pads[0].id : 0));
#endif
        if (!count) {
            nxrt::play::publish_raw_left_stick(0, 0);
            nxrt::play::publish_raw_right_stick(0, 0);
        }

        // Feed mapped gamepad into F1 menu navigation & get suppression mask (prevents stuck buttons after close)
        const uint64_t hold_mask = nxrt::play::note_external_pad(pad_btns, plx, ply, prx, pry);

        if (!blocked) {
            pad.buttons = (pad_btns & ~hold_mask) | kb_btns;
            auto combine = [](int p, float k) -> int32_t {
                return std::clamp<int32_t>(static_cast<int32_t>(std::lround(p + static_cast<double>(k) * 32767.0)), -32767, 32767);
            };
            pad.left = {combine(plx, klx), combine(ply, kly)};
            pad.right = {combine(prx, krx), combine(pry, kry)};
        }

        // 3. Automated diagnostic / benchmark input probe (XC3_INPUT_PROBE=1)
        if (input_probe) {
            using Clock = std::chrono::steady_clock;
            static unsigned last_sequence = 0;
            static std::string active;
            static Clock::time_point expiration;
            std::ifstream stream("input-probe.txt");
            unsigned sequence = 0;
            std::string action;
            unsigned hold_ms = 350;
            if ((stream >> sequence >> action) && sequence > last_sequence) {
                if (!(stream >> hold_ms)) hold_ms = 350;
                hold_ms = std::clamp(hold_ms, 50u, 5000u);
                last_sequence = sequence;
                if (action.rfind("SHOT:", 0) == 0 && renderer) {
                    const std::string shot_name = action.substr(5);
                    if (!shot_name.empty()) {
                        renderer->request_screenshot(shot_name);
                        NXLOG_I("ouroboros", "diagnostic screenshot %u '%s' requested at guest present %u",
                                sequence, shot_name.c_str(), present_requests.load(std::memory_order_relaxed));
                    }
                    active.clear();
                    expiration = Clock::now();
                } else if (action == "F1") {
                    push_synthetic_key(58, 0x4000003A);  // SDL_SCANCODE_F1
                    NXLOG_I("ouroboros", "diagnostic synthetic F1 toggle %u", sequence);
                    active.clear();
                    expiration = Clock::now();
                } else if (action == "F10") {
                    push_synthetic_key(67, 0x40000043);  // SDL_SCANCODE_F10
                    NXLOG_I("ouroboros", "diagnostic synthetic F10 toggle %u", sequence);
                    active.clear();
                    expiration = Clock::now();
                } else if (action == "F11") {
                    push_synthetic_key(68, 0x40000044);  // SDL_SCANCODE_F11
                    NXLOG_I("ouroboros", "diagnostic synthetic F11 toggle %u", sequence);
                    active.clear();
                    expiration = Clock::now();
                } else if (action == "ESC") {
                    push_synthetic_key(41, 27);  // SDL_SCANCODE_ESCAPE
                    active.clear();
                    expiration = Clock::now();
                } else if (action.rfind("TAB:", 0) == 0) {
                    const int tab = std::atoi(action.c_str() + 4);
                    xc3_request_ui_tab(tab);
                    NXLOG_I("ouroboros", "diagnostic F1 tab switch %u -> tab %d", sequence, tab);
                    active.clear();
                    expiration = Clock::now();
                } else if (action.rfind("DIAG:", 0) == 0) {
                    const std::string out_path = action.substr(5);
                    std::string err;
                    const bool ok = xc3_write_diagnostic_report(out_path.empty() ? "xc3_diag_report.txt" : out_path, &err);
                    NXLOG_I("ouroboros", "diagnostic report '%s' ok=%d err='%s'", out_path.c_str(), ok ? 1 : 0, err.c_str());
                    active.clear();
                    expiration = Clock::now();
#ifdef OUROBOROS_R3_PGO_GEN
                } else if (action == "PGO_FLUSH") {
                    const int rc = __llvm_profile_write_file();
                    NXLOG_I("ouroboros", "LLVM PGO profile flushed rc=%d", rc);
                    active.clear();
                    expiration = Clock::now();
#endif
                } else {
                    active = action;
                    expiration = Clock::now() + std::chrono::milliseconds(hold_ms);
                    NXLOG_I("ouroboros", "diagnostic HID input %u '%s' (%u ms) at guest present %u",
                            sequence, active.c_str(), hold_ms, present_requests.load(std::memory_order_relaxed));
                }
            }
            if (!blocked && Clock::now() < expiration) {
                if (active == "A") pad.buttons |= btn(kBtnA);
                else if (active == "B") pad.buttons |= btn(kBtnB);
                else if (active == "X") pad.buttons |= btn(kBtnX);
                else if (active == "Y") pad.buttons |= btn(kBtnY);
                else if (active == "PLUS") pad.buttons |= btn(kBtnPlus);
                else if (active == "MINUS") pad.buttons |= btn(kBtnMinus);
                else if (active == "UP") pad.buttons |= btn(kBtnUp);
                else if (active == "DOWN") pad.buttons |= btn(kBtnDown);
                else if (active == "LEFT") pad.buttons |= btn(kBtnLeft);
                else if (active == "RIGHT") pad.buttons |= btn(kBtnRight);
                else if (active == "WALK" || active == "WALK_FWD") pad.left.y = 32767;
                else if (active == "WALK_BACK") pad.left.y = -32767;
                else if (active == "WALK_LEFT") pad.left.x = -32767;
                else if (active == "WALK_RIGHT") pad.left.x = 32767;
                else if (active == "CAMERA" || active == "CAMERA_RIGHT") pad.right.x = 32767;
                else if (active == "CAMERA_LEFT") pad.right.x = -32767;
                else if (active == "CAMERA_UP") pad.right.y = 32767;
                else if (active == "CAMERA_DOWN") pad.right.y = -32767;
            }
        }
    }
};
std::shared_ptr<Xc3LiveInput> play_live_input;
#endif
constexpr std::array<unsigned, 12> capture_numbers{1, 10, 20, 120, 480, 960, 1200, 1800, 2400, 3600, 7200, 10800};
constexpr std::array<const char*, 5> observed_calls{
    "nvnDeviceInitialize", "nvnQueueInitialize", "nvnCommandBufferBeginRecording",
    "nvnQueueSubmitCommands", "nvnQueuePresentTexture"
};
std::array<nxrt::HleFn, observed_calls.size()> originals{};
std::array<std::atomic_flag, observed_calls.size()> seen{};

template<size_t Index>
void trace_nvn_call(::Ctx* ctx) {
    const auto lr = ctx->x[30];
    if constexpr (Index == 4) {
        if (device && device->device_lost()) return;
#ifdef OUROBOROS_PLAY_UI
        nxrt::play::frame_boundary_tick();
        xc3_note_present_frame();
#endif
        if (capture_frames) {
            const auto frame = present_requests.fetch_add(1, std::memory_order_relaxed) + 1;
            if (std::ranges::find(capture_numbers, frame) != capture_numbers.end()
                    && !renderer->capture_pending())
                renderer->request_screenshot("frame-" + std::to_string(frame) + ".png");
        }
    }
    originals[Index](ctx);
    if constexpr (Index == 4) {
        static const bool test_frames = nxrt::tt::enabled();
        if (test_frames) nxrt::tt::frame_boundary(ctx);
    }
    if (!seen[Index].test_and_set(std::memory_order_relaxed)) {
        if constexpr (Index < 2)
            NXLOG_I("ouroboros", "%s result=0x%x caller=0x%llx", observed_calls[Index],
                    static_cast<unsigned>(ctx->x[0]), static_cast<unsigned long long>(lr));
        else
            NXLOG_I("ouroboros", "%s completed caller=0x%llx", observed_calls[Index],
                    static_cast<unsigned long long>(lr));
    }
}

void install_observers() {
    constexpr std::array<nxrt::HleFn, observed_calls.size()> probes{
        trace_nvn_call<0>, trace_nvn_call<1>, trace_nvn_call<2>, trace_nvn_call<3>, trace_nvn_call<4>
    };
    for (size_t index = 0; index < observed_calls.size(); ++index) {
        const auto* name = observed_calls[index];
        if (!nxrt::nvn::is_implemented(name)) continue;
        originals[index] = nxrt::hle_lookup(name);
        if (!originals[index]) throw std::runtime_error(std::string("Missing NVN implementation ") + name);
        nxrt::hle_register(name, probes[index]);
    }
}


void unimplemented_nvn(::Ctx* ctx) {
    const char* name = nxrt::hle_current_name();
    nxrt::trap(name ? name : "unimplemented NVN function", ctx->x[30]);
}

}

#ifdef OUROBOROS_PLAY_UI
uint32_t active_gamepad() { return active_pad.load(std::memory_order_relaxed); }
#endif

#ifdef OUROBOROS_RUNTIME_V036
[[noreturn]] void exit_after_device_loss() {
    // Device::note_device_lost has already persisted the first fault. Avoid further
    // Vulkan calls or a save commit during teardown. Existing save journals recover
    // decided commits when the game is reopened.
    nxrt::diag_set_exiting();
    NXLOG_E("ouroboros", "Vulkan device lost. Restart the game and load the last saved progress.");
    nxrt::log_flush();
    std::_Exit(0x4F42); // reported as a graphics failure by the launcher
}
#endif

void start_vulkan() {
    capture_frames = std::getenv("XC3_CAPTURE") != nullptr;
    input_probe = std::getenv("XC3_INPUT_PROBE") != nullptr;
    nxrt::nvn::install();
    bootstrap = nxrt::hle_lookup("nvnBootstrapLoader");
    if (!bootstrap) throw std::runtime_error("Pinned NVN bootstrap handler is missing");

    std::string error;
    nxrt::gfx::DeviceDesc device_options;
    const bool windowed = std::getenv("XC3_WINDOWED") != nullptr;
#ifdef OUROBOROS_PLAY_UI
    nxrt::play::load();
    const nxrt::play::DisplayConfig play_disp = nxrt::play::display();
    bool start_borderless = (play_disp.window_mode == "borderless");
    bool start_exclusive = (play_disp.window_mode == "exclusive");
#endif
    if (windowed) {
        nxrt::platform::WindowDesc window;
#ifdef OUROBOROS_PLAY_UI
        window.title = "Xenoblade Chronicles 3 — Windows Native (Performance R3)";
        int64_t cfg_w = nxrt::config_get_int("gfx", "window_width", 0);
        int64_t cfg_h = nxrt::config_get_int("gfx", "window_height", 0);
        if (cfg_w <= 0 || cfg_h <= 0) {
            cfg_w = (play_disp.width >= 320) ? play_disp.width : 1920;
            cfg_h = (play_disp.height >= 240) ? play_disp.height : 1080;
        }
#else
        window.title = "XC3 Switch 2 - Windows Native (First Gameplay Recovery)";
        const int64_t cfg_w = nxrt::config_get_int("gfx", "window_width", 1920);
        const int64_t cfg_h = nxrt::config_get_int("gfx", "window_height", 1080);
#endif
        if (cfg_w >= 320 && cfg_w <= 7680 && cfg_h >= 240 && cfg_h <= 4320) {
            window.width = static_cast<int>(cfg_w);
            window.height = static_cast<int>(cfg_h);
        }
        if (!nxrt::platform::init() || !nxrt::platform::create_window(window))
            throw std::runtime_error("Cannot create the native Windows Vulkan window");
#ifndef OUROBOROS_PLAY_UI
        live_input = std::make_shared<nxrt::hid::ManualInputSource>();
        pump_window_input();
        nxrt::hid::set_input_source(live_input);
#endif
    }
    device_options.headless = !windowed;
    device = nxrt::gfx::Device::create(device_options, &error);
    if (!device) throw std::runtime_error("Vulkan device: " + error);

    nxrt::gfx::RendererDesc renderer_options;
    renderer_options.headless_width = 1280;
    renderer_options.headless_height = 720;
    renderer = nxrt::gfx::Renderer::create(*device, renderer_options, &error);
    if (!renderer) throw std::runtime_error("Vulkan renderer: " + error);

#ifdef OUROBOROS_PLAY_UI
    if (windowed) {
        if (start_borderless) nxrt::platform::set_fullscreen(nxrt::platform::FullscreenMode::Borderless);
        else if (start_exclusive) nxrt::platform::set_fullscreen(nxrt::platform::FullscreenMode::Exclusive);
    }
#endif

    nxrt::nvn::BackendDesc backend;
    backend.device = device.get();
    backend.renderer = renderer.get();
#ifdef OUROBOROS_PLAY_UI
    backend.limiter = nxrt::play::limiter();
    backend.keep_aspect = play_disp.keep_aspect;
#endif
    if (!nxrt::nvn::install_backend(backend))
        throw std::runtime_error("Pinned NVN2 backend failed to start");
#ifdef OUROBOROS_PLAY_UI
    nxrt::play::StartOptions po;
    po.device = device.get();
    po.renderer = renderer.get();
    po.window = windowed;
    po.overlay = windowed;
    po.external_frame_boundary = true;
    nxrt::play::start(po);
    if (windowed) {
        play_live_input = std::make_shared<Xc3LiveInput>();
        nxrt::hid::set_input_source(play_live_input);
    }
#endif
    nxrt::nvn::set_unknown_policy(nxrt::nvn::UnknownPolicy::Null);
    nxrt::hle_mark_needs_name(unimplemented_nvn);
    for (size_t index = 0; index < nxrt::nvn::entry_count(); ++index) {
        const char* name = nxrt::nvn::entry_at(index).name;
        if (!nxrt::nvn::is_implemented(name)) nxrt::hle_register(name, unimplemented_nvn);
    }
    install_observers();
    NXLOG_I("ouroboros", "Vulkan %s device, renderer and NVN backend initialized",
            windowed ? "Win32 swapchain" : "offscreen");
}

void pump_window_input() {
    using namespace nxrt::hid;
    InputSnapshot snapshot{};
    auto& pad = snapshot.npad[0];
    pad.connected = true;
    if (nxrt::platform::focused()) {
        const auto key = [](int vk) { return (GetAsyncKeyState(vk) & 0x8000) != 0; };
        const std::array keyboard{
            std::pair{VK_RETURN, kBtnA}, std::pair{VK_ESCAPE, kBtnB},
            std::pair{int('F'), kBtnX}, std::pair{int('R'), kBtnY},
            std::pair{int('Q'), kBtnL}, std::pair{int('E'), kBtnR},
            std::pair{int('1'), kBtnZL}, std::pair{int('3'), kBtnZR},
            std::pair{VK_TAB, kBtnPlus}, std::pair{VK_BACK, kBtnMinus},
            std::pair{VK_LEFT, kBtnLeft}, std::pair{VK_RIGHT, kBtnRight},
            std::pair{VK_UP, kBtnUp}, std::pair{VK_DOWN, kBtnDown},
        };
        for (const auto& [vk, button] : keyboard)
            if (key(vk)) pad.buttons |= btn(button);
        pad.left = {32767 * (key('D') - key('A')), 32767 * (key('W') - key('S'))};
        pad.right = {32767 * (key('L') - key('J')), 32767 * (key('I') - key('K'))};

        std::array<nxrt::input::GamepadInfo, 8> pads{};
        const auto count = nxrt::input::gamepad_list(pads.data(), pads.size());
        constexpr std::array pad_map{
            std::pair{0, kBtnB}, std::pair{1, kBtnA}, std::pair{2, kBtnY}, std::pair{3, kBtnX},
            std::pair{4, kBtnMinus}, std::pair{6, kBtnPlus}, std::pair{7, kBtnStickL}, std::pair{8, kBtnStickR},
            std::pair{9, kBtnL}, std::pair{10, kBtnR}, std::pair{11, kBtnUp}, std::pair{12, kBtnDown},
            std::pair{13, kBtnLeft}, std::pair{14, kBtnRight},
        };
        const auto axis = [](int32_t& destination, int source) {
            if (std::abs(source) > (std::max)(4800, std::abs(destination)))
                destination = std::clamp(source, -32767, 32767);
        };
        for (size_t i = 0; i < count; ++i) {
            nxrt::platform::GamepadRaw raw;
            if (!nxrt::platform::gamepad_poll(pads[i].id, &raw)) continue;
            for (const auto& [bit, button] : pad_map)
                if ((raw.buttons & (1u << bit)) != 0) pad.buttons |= btn(button);
            if (raw.axes[4] > 8000) pad.buttons |= btn(kBtnZL);
            if (raw.axes[5] > 8000) pad.buttons |= btn(kBtnZR);
            axis(pad.left.x, raw.axes[0]);
            axis(pad.left.y, -raw.axes[1]);
            axis(pad.right.x, raw.axes[2]);
            axis(pad.right.y, -raw.axes[3]);
        }
    }
    if (input_probe) {
        using Clock = std::chrono::steady_clock;
        static unsigned last_sequence = 0;
        static std::string active;
        static Clock::time_point expiration;
        std::ifstream stream("input-probe.txt");
        unsigned sequence = 0;
        std::string action;
        unsigned hold_ms = 350;
        if ((stream >> sequence >> action) && sequence > last_sequence) {
            if (!(stream >> hold_ms)) hold_ms = 350;
            hold_ms = std::clamp(hold_ms, 50u, 5000u);
            last_sequence = sequence;
            if (action.rfind("SHOT:", 0) == 0 && renderer) {
                const std::string shot_name = action.substr(5);
                if (!shot_name.empty()) {
                    renderer->request_screenshot(shot_name);
                    NXLOG_I("ouroboros", "diagnostic screenshot %u '%s' requested at guest present %u",
                            sequence, shot_name.c_str(), present_requests.load(std::memory_order_relaxed));
                }
                active.clear();
                expiration = Clock::now();
            } else {
                active = action;
                expiration = Clock::now() + std::chrono::milliseconds(hold_ms);
                NXLOG_I("ouroboros", "diagnostic HID input %u '%s' (%u ms) at guest present %u",
                        sequence, active.c_str(), hold_ms, present_requests.load(std::memory_order_relaxed));
            }
        }
        if (Clock::now() < expiration) {
            if (active == "A") pad.buttons |= btn(kBtnA);
            else if (active == "B") pad.buttons |= btn(kBtnB);
            else if (active == "X") pad.buttons |= btn(kBtnX);
            else if (active == "Y") pad.buttons |= btn(kBtnY);
            else if (active == "PLUS") pad.buttons |= btn(kBtnPlus);
            else if (active == "MINUS") pad.buttons |= btn(kBtnMinus);
            else if (active == "UP") pad.buttons |= btn(kBtnUp);
            else if (active == "DOWN") pad.buttons |= btn(kBtnDown);
            else if (active == "LEFT") pad.buttons |= btn(kBtnLeft);
            else if (active == "RIGHT") pad.buttons |= btn(kBtnRight);
            else if (active == "WALK" || active == "WALK_FWD") pad.left.y = 32767;
            else if (active == "WALK_BACK") pad.left.y = -32767;
            else if (active == "WALK_LEFT") pad.left.x = -32767;
            else if (active == "WALK_RIGHT") pad.left.x = 32767;
            else if (active == "CAMERA" || active == "CAMERA_RIGHT") pad.right.x = 32767;
            else if (active == "CAMERA_LEFT") pad.right.x = -32767;
            else if (active == "CAMERA_UP") pad.right.y = 32767;
            else if (active == "CAMERA_DOWN") pad.right.y = -32767;
        }
    }
    live_input->set(snapshot);
}

void stop_vulkan() {
#ifdef OUROBOROS_PLAY_UI
    if (play_live_input) {
        nxrt::hid::set_input_source(nullptr);
        play_live_input.reset();
    }
    nxrt::play::stop();
    nxrt::nvn::backend_flush_caches();
#endif
    nxrt::nvn::shutdown_backend();
    renderer.reset();
    device.reset();
    if (live_input) {
        nxrt::hid::set_input_source(nullptr);
        live_input.reset();
    }
    if (nxrt::platform::initialised()) nxrt::platform::shutdown();
}

void trace_nvn_bootstrap(::Ctx* ctx) {
    const auto caller = static_cast<unsigned long long>(ctx->x[30]);
    const auto* symbol = reinterpret_cast<const char*>(ctx->x[0]);
    bootstrap(ctx);
    if (traced_requests.fetch_add(1, std::memory_order_relaxed) < 40)
        NXLOG_I("ouroboros", "NVN bootstrap %s returned 0x%llx to guest caller 0x%llx",
                symbol ? symbol : "(null)", static_cast<unsigned long long>(ctx->x[0]), caller);
}
}
