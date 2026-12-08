// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
struct Ctx;

namespace ouroboros {
void start_vulkan();
void stop_vulkan();
void pump_window_input();
void trace_nvn_bootstrap(::Ctx* ctx);
}
