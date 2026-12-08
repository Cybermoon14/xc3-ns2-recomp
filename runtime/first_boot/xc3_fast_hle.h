// SPDX-License-Identifier: GPL-3.0-or-later
// Project Ouroboros — Performance Edition R3
// Verified native uncontended CAS fast-paths for hot XC3 3.0.0 SDK mutex routines.
#pragma once

namespace ouroboros {

// Installs verified native uncontended fast-paths for XC3 3.0.0 sdk mutex/critical-section
// routines, falling back to the original lifted implementations on contention or error paths.
// Controlled by [ouroboros] sdk_mutex_hle (default: 1).
void install_sdk_mutex_hle();

}  // namespace ouroboros
