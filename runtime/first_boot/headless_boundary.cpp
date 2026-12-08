// SPDX-License-Identifier: GPL-3.0-or-later
// These are the references from nxrt core to the graphical backend. This
// profile has no active GPU queue, compositor, or screenshot writer.
#include <cstdint>
#include <nxrt/dispatch.h>
#include <nxrt/extras.h>

namespace {
[[noreturn]] void unavailable(const char* feature) {
    nxrt::trap(feature, 0);
}
}

namespace nxrt::extras {
void hdr_note_layer_luminance(bool, unsigned, unsigned) {
    unavailable("headless boundary: layer HDR metadata");
}
}

namespace nxrt::nvn::be {
void film_texture_begin_film() {
    unavailable("headless boundary: film textures");
}
void textures_cpu_wrote(const void*, uint64_t) {
    unavailable("headless boundary: video texture write");
}
}

namespace nxrt::nvn::be::gpu {
uint64_t last_serial() {
    unavailable("headless boundary: GPU serial");
}
bool serial_done(uint64_t) {
    unavailable("headless boundary: GPU serial completion");
}
}

namespace nxrt::gfx {
void wait_screenshot_writes() {
    unavailable("headless boundary: screenshot writer");
}
}
