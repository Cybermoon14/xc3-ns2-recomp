#pragma once

#include <cstdint>

namespace ouroboros {

constexpr std::uint32_t graphics_stage_mask = 0x1f;
constexpr std::uint32_t compute_stage_mask = 0x20;

// A null program explicitly unbinds the requested slots. A failed program leaves
// those slots unlinked until the guest replaces or unbinds them.
template <class State, class Program>
bool apply_program_mask(State& state, const Program* program, std::uint32_t stage_mask) {
    const std::uint32_t stages = stage_mask & (graphics_stage_mask | compute_stage_mask);
    const bool failed = program && !program->linked;
    const auto prior_failed = state.failed_program_stages;
    state.failed_program_stages = (prior_failed & ~stages) | (failed ? stages : 0);
    bool changed = prior_failed != state.failed_program_stages;
    for (int stage = 0; stage < 6; ++stage) {
        if (stages & (1u << stage)) {
            const auto* next = program && !failed ? program->stage[stage] : nullptr;
            if (state.stage[stage] != next) {
                state.stage[stage] = next;
                changed = true;
            }
        }
    }
    return changed;
}

}  // namespace ouroboros
