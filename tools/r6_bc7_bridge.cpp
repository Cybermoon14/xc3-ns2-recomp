// Offline bridge to the pinned Apache-2.0 BC7 encoder in the local reference.
#include <cstdint>
#include <vector>
#include "bc7e_cpp.h"

extern "C" __declspec(dllexport)
void r6_encode_bc7(uint32_t count, uint64_t* output, const uint32_t* rgba) {
    using namespace bc7e_cpp;
    static const auto options = [] {
        scalar::bc7e_compress_block_init();
        bc7e_compress_block_params p{};
        scalar::bc7e_compress_block_params_init_veryfast(&p, true);
        return p;
    }();
    scalar::bc7e_compress_blocks(count, output, rgba, &options);
}
