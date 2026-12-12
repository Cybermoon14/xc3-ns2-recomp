// SPDX-License-Identifier: GPL-3.0-or-later
#ifdef OUROBOROS_SCENE_RESOLUTION
#include "xc3_scene_resolution.h"
#endif
// The host follows the title-independent startup sequence of XC2's xc2_boot.cpp.
#include <windows.h>
#include <bcrypt.h>

#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <filesystem>
#include <fstream>
#include <future>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include <nxrt/config.h>
#include <nxrt/dispatch.h>
#include <nxrt/game.h>
#include <nxrt/kernel.h>
#include <nxrt/log.h>
#include <nxrt/memory.h>
#include <nxrt/module.h>
#include <nxrt/nxmodule.h>
#include <nxrt/runtime.h>
#include <nxrt/services.h>
#include "fs_romfs.h"
#ifdef OUROBOROS_SDK_EXTRA_ENTRIES
namespace ouroboros {
void register_sdk_jpeg_extra_entries();
}
#endif
#ifdef OUROBOROS_VULKAN
#include "vulkan_boot.h"
#ifdef OUROBOROS_R6_PROMPTS
#include "controller_prompts.h"
#endif
#include <nxrt/platform.h>
#endif
#ifdef OUROBOROS_PLAY_UI
#include "xc3_play_ui.h"
#endif
#ifdef OUROBOROS_R3_SDK_HLE
#include "xc3_fast_hle.h"
#endif

#define MODULE(name, index, base, sha) \
    extern "C" const NxModule nxmod_##name; \
    extern "C" const uint32_t nxmod_##name##_abi;
#include "module_table.inc"
#undef MODULE

#ifdef OUROBOROS_OPUS_BRIDGE
extern "C" void xc2_opus301_install();
extern "C" void xc2_audio301_install();
#endif

namespace {
struct Descriptor {
    const char* name;
    unsigned index;
    uint64_t base;
    const char* digest;
    const NxModule* module;
    const uint32_t* abi;
};
constexpr Descriptor descriptors[] = {
#define MODULE(name, index, base, sha) {#name, index, base, sha, &nxmod_##name, &nxmod_##name##_abi},
#include "module_table.inc"
#undef MODULE
};

constexpr char npdm_digest[] = "a124fd58964ff9a5173ceaa1b0aaeb0cfce9804f0734766854b655b8bd0e8e6e";
constexpr char upgrade_romfs[] = "aoc/010074f013263009/romfs";
constexpr uint64_t program_id = 0x040074F013262001ULL;
std::atomic<unsigned> phase{};
nxrt::GuestFn original_main_start = nullptr;
nxrt::GuestFn original_nnmain = nullptr;

void verify_relr(bool require_exact);
nxrt::GuestFn original_sdk_start = nullptr;
nxrt::GuestFn original_tls_resolver = nullptr;
nxrt::GuestFn original_open_file = nullptr;
std::array<nxrt::GuestFn, 3> original_mounts{};
std::atomic<unsigned> traced_files{};
std::atomic<unsigned> traced_save_files{};
std::atomic<bool> logged_save_env{false};

std::string active_save_account_uid() {
    const auto& prof = nxrt::services::profile();
    char buf[33]{};
    auto append_le_bytes = [&](uint64_t val, int out_off) {
        for (int i = 0; i < 8; ++i) {
            std::snprintf(buf + out_off + i * 2, 3, "%02x", static_cast<unsigned>((val >> (i * 8)) & 0xFFu));
        }
    };
    append_le_bytes(prof.user_uid_hi, 0);
    append_le_bytes(prof.user_uid_lo, 16);
    return std::string(buf, 32);
}

std::string label_at(uint64_t address) {
    std::string text;
    while (text.size() < 384 && nxrt::mem::is_mapped(address, 1)) {
        const auto byte = *reinterpret_cast<const char*>(address++);
        if (!byte) return text;
        text += byte >= 32 && byte < 127 ? byte : '?';
    }
    return text + "<truncated>";
}

void trace_open_file(::Ctx* ctx) {
    const auto path = label_at(ctx->x[1]);
    const bool is_save = path.rfind("save:", 0) == 0;
    if (is_save) {
        if (!logged_save_env.exchange(true, std::memory_order_relaxed)) {
            const auto save_root = nxrt::config_get_str("fs", "save_dir", "");
            const auto uid = active_save_account_uid();
            const auto acct_dir = std::filesystem::u8path(save_root) / "account" / uid;
            std::error_code ec;
            const bool dir_ok = std::filesystem::is_directory(acct_dir, ec);
            const bool meta_ok = std::filesystem::is_regular_file(std::filesystem::u8path(acct_dir.string() + ".meta"), ec);
            NXLOG_I("save", "save environment: save_dir='%s' account='account/%s' dir=%d meta=%d",
                    save_root.c_str(), uid.c_str(), dir_ok ? 1 : 0, meta_ok ? 1 : 0);
        }
        if (traced_save_files.fetch_add(1, std::memory_order_relaxed) < 128) {
            const auto caller = static_cast<unsigned long long>(ctx->x[30]);
            original_open_file(ctx);
            const auto res = static_cast<unsigned>(ctx->x[0]);
            std::string rel = path.size() > 5 ? path.substr(5) : std::string();
            while (!rel.empty() && rel.front() == '/') rel.erase(rel.begin());
            const auto save_root = nxrt::config_get_str("fs", "save_dir", "");
            const auto uid = active_save_account_uid();
            const auto host = std::filesystem::u8path(save_root) / "account" / uid / std::filesystem::u8path(rel);
            std::error_code ec;
            const auto fsz = std::filesystem::is_regular_file(host, ec) ? static_cast<long long>(std::filesystem::file_size(host, ec)) : -1LL;
            NXLOG_I("save", "OpenSaveFile '%s' mode=0x%x result=0x%x host_size=%lld resolved='account/%s/%s' caller=0x%llx",
                    path.c_str(), static_cast<unsigned>(ctx->x[2]), res, fsz, uid.c_str(), rel.c_str(), caller);
            return;
        }
    }
    if (traced_files.fetch_add(1, std::memory_order_relaxed) >= 100) {
        original_open_file(ctx);
        return;
    }
    const auto caller = static_cast<unsigned long long>(ctx->x[30]);
    NXLOG_I("ouroboros", "OpenFile '%s' mode=0x%x caller=0x%llx", path.c_str(),
            static_cast<unsigned>(ctx->x[2]), caller);
    original_open_file(ctx);
    NXLOG_I("ouroboros", "OpenFile '%s' result=0x%x", path.c_str(), static_cast<unsigned>(ctx->x[0]));
}

template<size_t Index>
void trace_mount(::Ctx* ctx) {
    const auto name = label_at(ctx->x[0]);
    const auto caller = static_cast<unsigned long long>(ctx->x[30]);
    NXLOG_I("ouroboros", "mount request '%s' kind=%zu caller=0x%llx", name.c_str(), Index, caller);
    original_mounts[Index](ctx);
    NXLOG_I("ouroboros", "mount '%s' kind=%zu result=0x%x", name.c_str(), Index, static_cast<unsigned>(ctx->x[0]));
}

void trace_tls_resolver(::Ctx* ctx) {
    const auto descriptor = ctx->x[0];
    const auto caller = ctx->x[30];
    original_tls_resolver(ctx);
    const auto* module = nxrt::module_by_name("subsdk1");
    if (descriptor == module->base() + 0x962698)
        NXLOG_I("ouroboros", "guest called TLSDESC resolver: caller=0x%llx offset=0x%llx tp=0x%llx",
                static_cast<unsigned long long>(caller), static_cast<unsigned long long>(ctx->x[0]),
                static_cast<unsigned long long>(ctx->tpidr));
}

void install_probe(const char* symbol, nxrt::GuestFn probe, nxrt::GuestFn& original) {
    const auto address = nxrt::nxmodule_find_export(symbol);
    original = nxrt::fn_lookup(address);
    if (!original) throw std::runtime_error(std::string("missing probe target ") + symbol);
    nxrt::fn_register(address, probe);
}

void trace_tlsdesc(const char* stage) {
    const auto* module = nxrt::module_by_name("subsdk1");
    std::array<uint64_t, 2> descriptor{};
    std::memcpy(descriptor.data(), reinterpret_cast<const void*>(module->base() + 0x962698), sizeof(descriptor));
    NXLOG_I("ouroboros", "TLSDESC subsdk1+0x962698 at %s: resolver=0x%llx arg=0x%llx",
            stage, static_cast<unsigned long long>(descriptor[0]), static_cast<unsigned long long>(descriptor[1]));
}


// The runtime serializes calls to its log sink, including calls from workers.
void capture_events(nxrt::LogLevel level, const char* line, void*) {
    static std::deque<std::string> recent;
    if (recent.size() == 160) recent.pop_front();
    recent.emplace_back(line);
    const bool terminal = level == nxrt::LogLevel::Error &&
                          (std::strstr(line, "GUEST TRAP") || std::strstr(line, "HOST EXCEPTION") ||
                           std::strstr(line, "svcBreak") || std::strstr(line, "ouroboros: "));
    if (terminal || std::strstr(line, "ouroboros: phase=") || std::strstr(line, "ouroboros: heartbeat")) {
        std::ofstream file("recent.log", std::ios::binary | std::ios::trunc);
        for (const auto& event : recent) file << event << '\n';
    }
}

void milestone(const char* event, unsigned sequence) {
    phase.store(sequence, std::memory_order_release);
    NXLOG_I("ouroboros", "phase=%u %s", sequence, event);
}

void trace_sdk_start(::Ctx* ctx) {
    milestone("original nn::init::Start", 7);
    verify_relr(false);
    trace_tlsdesc("SDK entry");
    original_sdk_start(ctx);
}

void main_start(::Ctx* context) {
    milestone("original main image entry", 8);
    original_main_start(context);
}

void nnmain(::Ctx* context) {
    milestone("original nnMain", 9);
    verify_relr(false);
    trace_tlsdesc("nnMain entry");
    original_nnmain(context);
}

std::vector<uint8_t> load_verified(const std::filesystem::path& path, const char* expected) {
    auto size = std::filesystem::file_size(path);
    if (!size || size > 128 * 1024 * 1024)
        throw std::runtime_error("image outside accepted size: " + path.string());
    std::vector<uint8_t> data(static_cast<size_t>(size));
    std::ifstream in(path, std::ios::binary);
    if (!in.read(reinterpret_cast<char*>(data.data()), data.size()))
        throw std::runtime_error("could not read " + path.string());
    BCRYPT_ALG_HANDLE sha = nullptr;
    if (BCryptOpenAlgorithmProvider(&sha, BCRYPT_SHA256_ALGORITHM, nullptr, 0) < 0)
        throw std::runtime_error("could not open SHA-256 provider");
    std::array<unsigned char, 32> digest{};
    auto status = BCryptHash(sha, nullptr, 0, data.data(), static_cast<ULONG>(size),
                             digest.data(), static_cast<ULONG>(digest.size()));
    BCryptCloseAlgorithmProvider(sha, 0);
    if (status < 0) throw std::runtime_error("SHA-256 failed");
    constexpr char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < digest.size(); ++i) {
        if (expected[i * 2] != hex[digest[i] >> 4] || expected[i * 2 + 1] != hex[digest[i] & 15])
            throw std::runtime_error("SHA-256 rejected " + path.string());
    }
    return data;
}

uint32_t u32(const std::vector<uint8_t>& bytes, size_t offset) {
    uint32_t value;
    if (offset > bytes.size() || bytes.size() - offset < sizeof(value))
        throw std::runtime_error("truncated metadata");
    std::memcpy(&value, bytes.data() + offset, sizeof(value));
    return value;
}

void require_registered(nxrt::Module* image, const Descriptor& descriptor) {
    if (image->base() != descriptor.base ||
        descriptor.module->base != descriptor.base ||
        descriptor.module->index != descriptor.index)
        throw std::runtime_error(std::string("wrong compiled mapping for ") + descriptor.name);
    auto result = nxrt::nxmodule_register(image, descriptor.module, *descriptor.abi);
    if (!result.ok())
        throw std::runtime_error(std::string(descriptor.name) + ": " + result.message);
    NXLOG_I("ouroboros", "module=%s base=0x%llx size=0x%llx functions=%zu abi=%u",
            descriptor.name, static_cast<unsigned long long>(image->base()),
            static_cast<unsigned long long>(image->size()), result.functions, *descriptor.abi);
}

void verify_romfs(const std::filesystem::path& content) {
    const auto root = content / upgrade_romfs;
    nxrt::services::fs::RomfsImage image;
    std::string error;
    if (!image.build(root.string(), &error))
        throw std::runtime_error("runtime RomFS build: " + error);
    uint64_t p = 0, size = 0;
    std::array<char, 16> actual{}, disk{};
    if (!image.file_extent("/bf3.arh", &p, &size) || size != 4247728 ||
        !image.read(p, actual.data(), actual.size()) ||
        std::memcmp(actual.data(), "arh1", 4))
        throw std::runtime_error("runtime RomFS read of bf3.arh failed");
    if (!image.file_extent("/bf3.ard", &p, &size) || size != 10665030737ULL)
        throw std::runtime_error("runtime RomFS extent of bf3.ard differs");
    std::ifstream stream(root / "bf3.ard", std::ios::binary);
    stream.seekg(static_cast<std::streamoff>(size - disk.size()));
    if (!stream.read(disk.data(), disk.size()) ||
        !image.read(p + size - disk.size(), actual.data(), actual.size()) || actual != disk)
        throw std::runtime_error("runtime RomFS partial read beyond 4 GiB failed");
    if (image.file_extent("/.ouroboros-missing-resource-test", &p, &size) ||
        image.read(image.size(), actual.data(), 1))
        throw std::runtime_error("runtime RomFS unexpectedly answered a missing or invalid read");
    NXLOG_I("ouroboros", "RomFS builder served %u files, verified ARH and partial ARD read past 4 GiB",
            image.stats().files);
}


void verify_relr(bool require_exact) {
    std::ifstream expected("relr.tsv");
    if (!expected) {
        if (require_exact) throw std::runtime_error("link audit requires the independently generated relr.tsv");
        return;
    }
    std::string name;
    uint64_t offset, value;
    size_t count = 0, differences = 0;
    while (expected >> name >> std::hex >> offset >> value) {
        const auto* image = nxrt::module_by_name(name.c_str());
        if (!image || image->size() < 8 || offset > image->size() - 8 || offset & 7)
            throw std::runtime_error("RELR manifest offset outside " + name);
        uint64_t mapped = 0;
        std::memcpy(&mapped, reinterpret_cast<const void*>(image->base() + offset), sizeof(mapped));
        if (mapped != value) {
            ++differences;
            if (require_exact)
                throw std::runtime_error("mapped RELR value differs " + name + " offset " + std::to_string(offset));
            if (differences <= 3)
                NXLOG_I("ouroboros", "RELR changed at %s+0x%llx: observed=0x%llx expected=0x%llx",
                        name.c_str(), static_cast<unsigned long long>(offset),
                        static_cast<unsigned long long>(mapped), static_cast<unsigned long long>(value));
        }
        ++count;
    }
    if (!expected.eof() || count != 121042) throw std::runtime_error("invalid RELR manifest");
    NXLOG_I("ouroboros", "%s RELR: %zu of %zu mapped words match the independent manifest",
            require_exact ? "host" : "guest", count - differences, count);
}

struct ThreadProbe {
    uint64_t tp = 0, tlr = 0;
    uint32_t handle = 0;
    bool consistent = false;
};
std::array<ThreadProbe, 2> probes;
constexpr uint64_t test_thread_entry = 0x7000000000ULL;

void test_thread(::Ctx* ctx) {
    const auto index = ctx->x[0];
    if (index >= probes.size() || !ctx->tpidr || !ctx->tpidrro) return;
    auto& result = probes[index];
    result.tp = ctx->tpidr;
    result.tlr = ctx->tpidrro;
    result.handle = nxrt::kernel::current_thread()->handle;
    result.consistent =
        *reinterpret_cast<const uint64_t*>(result.tlr + 0x1f0) == result.tp &&
        *reinterpret_cast<const uint32_t*>(result.tlr + 0x110) == result.handle;
}

void probe_tls_threads(uint32_t stack_size) {
    const auto main = nxrt::kernel::main_thread_adopt(stack_size, "relocation audit main");
    const auto* ctx = nxrt::kernel::current_ctx();
    if (!main || !ctx || !ctx->tpidr || !ctx->tpidrro)
        throw std::runtime_error("main TLS allocation test failed");
    nxrt::fn_register(test_thread_entry, test_thread);
    for (size_t i = 0; i < probes.size(); ++i) {
        nxrt::kernel::ThreadParams options;
        options.entry = test_thread_entry;
        options.arg = i;
        options.name = "Ouroboros TLS probe";
        if (const auto h = nxrt::kernel::thread_create(options)) {
            if (nxrt::kernel::thread_start(h) || !nxrt::kernel::thread_join(h, 3000))
                throw std::runtime_error("TLS audit worker failed to complete");
            nxrt::kernel::handle_close(h);
        } else {
            throw std::runtime_error("TLS audit worker creation failed");
        }
        auto const& probe = probes[i];
        if (!probe.consistent || probe.tp == ctx->tpidr || probe.tlr == ctx->tpidrro || probe.handle == main)
            throw std::runtime_error("worker TLS aliases main or has invalid TLR fields");
    }
    if (probes[0].tp == probes[1].tp || probes[0].tlr == probes[1].tlr)
        throw std::runtime_error("worker TLS allocations alias");
    NXLOG_I("ouroboros", "main and two NXRT guest threads have distinct TPIDR/TLR and correct TLR fields");
    nxrt::kernel::main_thread_release();
}


#ifndef OUROBOROS_VULKAN
void stop_if_called(::Ctx* context) {
    nxrt::trap("headless graphics boundary: nvnBootstrapLoader", context->x[30]);
}
#endif

int run(const std::filesystem::path& exefs, const std::filesystem::path& content, bool audit_only) {
    const auto npdm = load_verified(exefs / "main.npdm", npdm_digest);
    if (u32(npdm, 0) != 0x4154454d) throw std::runtime_error("invalid META");
    const auto aci = u32(npdm, 0x70);
    const uint64_t id = u32(npdm, aci + 0x10) | (uint64_t{u32(npdm, aci + 0x14)} << 32);
    if (id != program_id) throw std::runtime_error("program does not match");
    const uint32_t stack_size = u32(npdm, 0x1c);
    const uint32_t system_size = u32(npdm, 0x14);
    if (stack_size < 0x4000 || stack_size > 0x4000000 || stack_size & 0xfff)
        throw std::runtime_error("invalid META main thread stack");

    static const nxrt::game::Info info{
        .id = "xc3ns2", .title = "Xenoblade Chronicles 3",
        .product = "XC3 NS2 Windows Native — Performance R3", .program_id = program_id,
        .version = "3.0.0", .platform = nxrt::game::Platform::Switch2,
        .nvn_api_minor = 30,

        .save_folder = "OuroborosFirstBoot",
#ifdef OUROBOROS_MEDIA
        .movie_video_decoder = true,
#endif
#ifdef OUROBOROS_PLAY_UI
        .play_defaults = ouroboros::xc3_game_defaults(),
        .play = ouroboros::xc3_game_play(),
#endif
    };
    nxrt::game::set_current(&info);
    // init() loads config before installing the FS services.
    _putenv_s("NXRT_FS_ROMFS", (content / upgrade_romfs).string().c_str());
    _putenv_s("NXRT_AOC_DIR", (content / "aoc").string().c_str());
    _putenv_s("NXRT_FS_SAVE_DIR", (std::filesystem::current_path() / "save").string().c_str());
    _putenv_s("NXRT_BOOT_GUEST_RELINKS", audit_only ? "0" : "1");
    _putenv_s("NXRT_PROCESS_PROGRAM_ID", "0x040074f013262001");
    // The NACP application/save owner and the running Program 1 are separate IDs.
    _putenv_s("NXRT_TITLE_PROGRAM_ID", "0x010074f013262000");
    _putenv_s("NXRT_TITLE_DISPLAY_VERSION", info.version);
    _putenv_s("NXRT_TITLE_SAVE_OWNER_ID", "0x010074f013262000");
    _putenv_s("NXRT_TITLE_ACCOUNT_SAVE_SIZE", "0x1400000");
    _putenv_s("NXRT_TITLE_ACCOUNT_SAVE_JOURNAL", "0xA00000");
    _putenv_s("NXRT_DLSS_FRAME_GEN", "off");
    _putenv_s("NXRT_TITLE_SUPPORTED_LANGUAGES", "BritishEnglish,Japanese,French,German,Spanish,Italian,Korean,TraditionalChinese,SimplifiedChinese");
    _putenv_s("NXRT_TITLE_SYSTEM_RESOURCE_SIZE", std::to_string(system_size).c_str());
    nxrt::InitOptions options;
    options.ini_path = std::filesystem::exists("nxrt.ini") ? "nxrt.ini" : "first_boot.ini";
    options.log_path = "boot.log";
    // Default to the game's English resources without masking an explicit guest-language selection.
    nxrt::config_load_file(options.ini_path);
    if (!nxrt::config_has("system", "language"))
        _putenv_s("NXRT_SYSTEM_LANGUAGE", "BritishEnglish");
    nxrt::log_set_sink(capture_events, nullptr);
    if (!nxrt::init(options)) throw std::runtime_error("XC2 nxrt initialization failed");
    auto set_default = [](const char* section, const char* key, const char* value) {
        if (!nxrt::config_has(section, key)) nxrt::config_set(section, key, value);
    };
    // XC3 Switch 2 Edition 3.0.0 stores textures in Switch 1 (Tegra X1) GOB order and expects front_face_mode=0 (xc3-linux-port).
    set_default("nvn", "gob_switch1", "1");
    set_default("nvn", "front_face_mode", "0");
    set_default("nvn", "mirror_capture", "auto");
    set_default("nvn", "snapshot_instances", "auto");
    set_default("nvn", "present_ahead", "auto");
    set_default("nvn", "mirror_gfx_storage_writeback", "0");
    set_default("nvn", "mirror_valid_s", "20");
    set_default("nvn", "gpl_cold", "0");
    set_default("nvn", "gpl_async", "0");
    set_default("gfx", "guard_buffer_ranges", "1");
    set_default("gfx", "fault_address_bindings", "0");
    milestone("initialized XC2 nxrt", 1);
    NXLOG_I("ouroboros", "nvn profile: gob_switch1=%d front_face_mode=%lld mirror_capture=%s xfb_fix=%d",
            nxrt::config_get_bool("nvn", "gob_switch1", false) ? 1 : 0,
            static_cast<long long>(nxrt::config_get_int("nvn", "front_face_mode", 1)),
            nxrt::config_get_str("nvn", "mirror_capture", "off").c_str(),
#ifdef OUROBOROS_SPIRV_XFB_FIX
            1
#else
            0
#endif
    );
    const auto& title = nxrt::services::profile();
    NXLOG_I("ouroboros", "application display version='%s' save owner=0x%016llx",
            title.display_version.c_str(), static_cast<unsigned long long>(title.save_data_owner_id));
    NXLOG_I("ouroboros", "program=0x%016llx version=3.0.0 stack=0x%x system=0x%x",
            static_cast<unsigned long long>(id), stack_size, system_size);

    for (auto const& descriptor : descriptors) {
        auto data = load_verified(exefs / descriptor.name, descriptor.digest);
        nxrt::LoadOptions load;
        load.name = descriptor.name;
        load.base = descriptor.base;
        std::string error;
        auto* image = nxrt::module_load_nso_memory(data.data(), data.size(), load, &error);
        if (!image) throw std::runtime_error(std::string(descriptor.name) + ": " + error);
        require_registered(image, descriptor);
    }
    milestone("all seven NSO mapped and registered", 2);
    const auto main = nxrt::module_by_name("main");
#ifdef OUROBOROS_SCENE_RESOLUTION
    // Decide the guest policy before the renderer can cache its attachment scales.
    ouroboros::scene_resolution::apply_guest_policy(*main);
    if (audit_only && ouroboros::scene_resolution::fixed_requested() &&
        !ouroboros::scene_resolution::fixed_applied())
        throw std::runtime_error("fixed 1080p scene policy was requested but did not apply");
#else
    if (audit_only && nxrt::config_get_str("upscale", "internal_resolution", "dynamic") == "fixed_1080p")
        throw std::runtime_error("fixed 1080p scene policy is missing from this executable");
#endif
#ifdef OUROBOROS_VULKAN
    if (!audit_only) {
        ouroboros::start_vulkan();
#ifdef OUROBOROS_R6_PROMPTS
        ouroboros::prompts::start(content);
#endif
    }
    const auto nvn_bootstrap = ouroboros::trace_nvn_bootstrap;
#else
    const auto nvn_bootstrap = stop_if_called;
#endif
    nxrt::hle_register("nvnBootstrapLoader", nvn_bootstrap);
    nxrt::module_override_symbol("nvnBootstrapLoader");
    if (const auto address = nxrt::nxmodule_find_export("nvnBootstrapLoader"))
        nxrt::fn_register(address, nvn_bootstrap);

#ifdef OUROBOROS_OPUS_BRIDGE
    if (!audit_only && !std::getenv("XC3_DISABLE_OPUS_BRIDGE")) xc2_opus301_install();
    if (!audit_only && !std::getenv("XC3_DISABLE_OUTPUT_BRIDGE")) xc2_audio301_install();
#endif
    if (!nxrt::module_link_all()) throw std::runtime_error("nxrt module_link_all failed");
#ifdef OUROBOROS_SDK_EXTRA_ENTRIES
    ouroboros::register_sdk_jpeg_extra_entries();
#endif
    milestone(audit_only ? "host relocation completed" : "host relocation audited, rtld owns relink", 3);
    for (const auto* image : nxrt::modules()) {
        auto const& stats = image->stats();
        NXLOG_I("ouroboros", "link %s relative=%zu cross=%zu weak=%zu fallback=%zu unsupported=%zu range=%zu",
                image->name().c_str(), stats.relative, stats.to_other_module, stats.to_weak_null,
                stats.to_stub, stats.unhandled, stats.out_of_range);
    }
    if (audit_only) {
        verify_relr(true);
        probe_tls_threads(stack_size);
        verify_romfs(content);
        nxrt::shutdown();
        return 0;
    }

    const auto rtld = nxrt::module_by_name("rtld");
    const auto address = main->find_symbol("nnMain");
    original_main_start = nxrt::fn_lookup(main->base());
    original_nnmain = nxrt::fn_lookup(address);
    if (!address || !original_nnmain || !nxrt::fn_lookup(rtld->base()))
        throw std::runtime_error("rtld or nnMain entry descriptor missing");
    if (original_main_start) nxrt::fn_register(main->base(), main_start);
    else NXLOG_W("ouroboros", "no lifted dispatch at the main image base");
    nxrt::fn_register(address, nnmain);
    install_probe("_ZN2nn4init5StartEmmPFvvES2_S2_", trace_sdk_start, original_sdk_start);
    install_probe("_ZN2nn2fs8OpenFileEPNS0_10FileHandleEPKci", trace_open_file, original_open_file);
    install_probe("_ZN2nn2fs8MountRomEPKcPvm", trace_mount<0>, original_mounts[0]);
    install_probe("_ZN2nn2fs8MountRomEPKciPvm", trace_mount<1>, original_mounts[1]);
    install_probe("_ZN2nn2fs17MountAddOnContentEPKciPvm", trace_mount<2>, original_mounts[2]);
    const auto resolver = nxrt::module_by_name("sdk")->base() + 0xb6940;
    original_tls_resolver = nxrt::fn_lookup(resolver);
    if (!original_tls_resolver) throw std::runtime_error("missing TLS resolver probe target");
    nxrt::fn_register(resolver, trace_tls_resolver);
#ifdef OUROBOROS_R3_SDK_HLE
    ouroboros::install_sdk_mutex_hle();
#endif
    nxrt::import_cache_invalidate();

    auto guest_main = [&] {
        const auto handle = nxrt::kernel::main_thread_adopt(stack_size, "xc3 main");
        auto* ctx = nxrt::kernel::current_ctx();
        if (!handle || !ctx || !ctx->tpidr || !ctx->tpidrro)
            throw std::runtime_error("failed to allocate main thread TLS");
        NXLOG_I("ouroboros", "thread=%x sp=0x%llx TP=0x%llx TLR=0x%llx", handle,
                static_cast<unsigned long long>(ctx->x[31]),
                static_cast<unsigned long long>(ctx->tpidr), static_cast<unsigned long long>(ctx->tpidrro));
        milestone("main context and TLS allocation", 4);
        const auto interval = nxrt::config_get_int("ouroboros", "heartbeat_seconds", 5);
        std::jthread heartbeat([interval](std::stop_token token) {
            unsigned tenth = 0;
            while (!token.stop_requested() && interval > 0 && interval <= 60) {
                std::this_thread::sleep_for(std::chrono::milliseconds(100));
                if (++tenth == static_cast<unsigned>(interval) * 10) {
                    tenth = 0;
                    NXLOG_I("ouroboros", "heartbeat phase=%u", phase.load(std::memory_order_acquire));
                }
            }
        });
        trace_tlsdesc("before rtld");
        ctx->x[1] = handle;
        milestone("dispatch into original rtld", 5);
        nxrt::dispatch_call(ctx, rtld->base());
        const auto result = static_cast<int>(ctx->x[0] & 0xff);
        milestone("guest entry returned", 10);
        heartbeat.request_stop();
        heartbeat.join();
        nxrt::kernel::main_thread_release();
        return result;
    };
#ifdef OUROBOROS_VULKAN
    int result;
#ifdef OUROBOROS_PLAY_UI
    // With nxrt::play active, run guest_main on the window owner thread (same model as xc2_boot.cpp)
    // so play's busy_pump and kernel blocked_hook pump SDL events, F1/F10/F11, and rumble every 8 ms.
    result = guest_main();
#else
    if (nxrt::platform::has_window()) {
        auto guest = std::async(std::launch::async, guest_main);
        while (guest.wait_for(std::chrono::milliseconds(0)) != std::future_status::ready) {
            nxrt::platform::pump_events(true, 12);
            ouroboros::pump_window_input();
            if (nxrt::platform::quit_requested()) {
                NXLOG_I("ouroboros", "Window closed by user; ending isolated diagnostic run");
                nxrt::log_flush();
                std::_Exit(0);
            }
        }
        result = guest.get();
    } else {
        result = guest_main();
    }
#endif
    ouroboros::stop_vulkan();
#else
    const int result = guest_main();
#endif
    nxrt::shutdown();
    return result;
}
}

int main(int argc, char** argv) {
    if (argc < 3 || argc > 4 || (argc == 4 && std::strcmp(argv[3], "--link-audit"))) {
        std::fprintf(stderr, "Usage: XC3_NS2_FIRST_BOOT.exe <verified-exefs> <staged-content> [--link-audit]\n");
        return 2;
    }
    try {
        return run(argv[1], argv[2], argc == 4);
    } catch (const std::exception& error) {
        NXLOG_E("ouroboros", "%s", error.what());
        nxrt::log_flush();
        std::fprintf(stderr, "Ouroboros: %s\n", error.what());
        std::fflush(stderr);
        ExitProcess(2);
    }
}
