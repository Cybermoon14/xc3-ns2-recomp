// SPDX-License-Identifier: GPL-3.0-or-later
#include "controller_prompts.h"
#include "xc3_pad_layout.h"

#include <SDL3/SDL.h>
#include <windows.h>
#include <bcrypt.h>
#include <nxrt/config.h>
#include <nxrt/log.h>
#include <nxrt/play.h>

#include <algorithm>
#include <atomic>
#include <array>
#include <cstring>
#include <fstream>
#include <map>
#include <mutex>
#include <set>

namespace ouroboros::prompts {
namespace {
using Bytes = std::vector<std::uint8_t>;
using Digest = std::array<std::uint8_t,32>;
namespace fs = std::filesystem;
constexpr std::string_view paths[] = {
    "/bf3.ard", "/dlc01/bf3_dlc01.ard", "/dlc02/bf3_dlc02.ard",
    "/dlc03/bf3_dlc03.ard", "/dlc04/bf3_dlc04.ard"};
constexpr std::string_view permitted[] = {
    "font_icon.wilay", "icon_button.wilay", "icon_button_y.wilay",
    "mnu104_cont02.wilay", "mnu403_cont01.wilay", "mnu613_cont.wilay",
    "mnu613_l.wilay", "mnu613_lr.wilay", "mnu613_lunder00.wilay", "mnu613_lunder01.wilay",
    "mnu613_lzl.wilay", "mnu613_runder02.wilay", "mnu613_zl.wilay"};
struct Device {
    Profile profile = Profile::Nintendo;
    std::string label = "No SDL gamepad";
    std::string transport = "Unavailable";
    nxrt::input::PadKind kind = nxrt::input::PadKind::Other;
    uint8_t face_labels[4]{255,255,255,255};
};

struct State {
    std::mutex mutex;
    std::mutex cache_mutex;
    std::map<std::string, std::shared_ptr<const ArchivePatch>, std::less<>> archives;
    std::atomic<std::uint32_t> id{};
    Device device;
    Profile active = Profile::Nintendo;
    Profile requested = Profile::Auto;
    fs::path root;
    fs::path directory;
    bool pc = true;
    bool mounted = false;
    bool resources_unavailable = false;
};

State& state() {
    static State value;
    return value;
}

Device identify(SDL_JoystickID id) {
    Device d;
    if (!id) return d;
    const char* name = SDL_GetGamepadNameForID(id);
    if (!name) return d;
    const auto real = SDL_GetRealGamepadTypeForID(id);
    const auto type = real != SDL_GAMEPAD_TYPE_UNKNOWN ? real : SDL_GetGamepadTypeForID(id);
    const auto vendor = SDL_GetGamepadVendorForID(id);
    const auto product = SDL_GetGamepadProductForID(id);
    using Kind = nxrt::input::PadKind;
    d.label = name;
    if (type == SDL_GAMEPAD_TYPE_PS5 || (vendor == 0x054c && (product == 0x0ce6 || product == 0x0df2))) {
        d.profile = Profile::Ps5;
        d.kind = Kind::PlayStation;
        d.label += product == 0x0df2 ? " (DualSense Edge)" : " (DualSense family)";
    } else if (type == SDL_GAMEPAD_TYPE_PS4 || (vendor == 0x054c && (product == 0x05c4 || product == 0x09cc))) {
        d.profile = Profile::Ps4;
        d.kind = Kind::PlayStation;
        d.label += " (DualShock 4 family)";
    } else if (type == SDL_GAMEPAD_TYPE_XBOX360 || type == SDL_GAMEPAD_TYPE_XBOXONE) {
        d.profile = Profile::Xbox;
        d.kind = Kind::Xbox;
        d.label += type == SDL_GAMEPAD_TYPE_XBOX360 ? " (Xbox 360-compatible)" : " (Xbox One / Series-compatible)";
    } else if (type == SDL_GAMEPAD_TYPE_NINTENDO_SWITCH_PRO) {
        d.kind = Kind::Switch;
        d.label += " (Switch Pro family)";
    }
    auto* handle = SDL_GetGamepadFromID(id);
    const bool release = !handle;
    if (!handle) handle = SDL_OpenGamepad(id);
    if (handle) {
        if (SDL_GetGamepadConnectionState(handle) == SDL_JOYSTICK_CONNECTION_WIRED) d.transport = "Wired";
        else if (SDL_GetGamepadConnectionState(handle) == SDL_JOYSTICK_CONNECTION_WIRELESS)
            d.transport = "Wireless (SDL)";
        else d.transport = "Unknown or virtual";
    } else {
        d.transport = "Unknown or virtual";
    }
    for (int i = 0; i < 4; ++i) {
        const auto face = static_cast<SDL_GamepadButton>(SDL_GAMEPAD_BUTTON_SOUTH + i);
        const auto label = handle ? SDL_GetGamepadButtonLabel(handle,face) : SDL_GetGamepadButtonLabelForType(type,face);
        if (label >= SDL_GAMEPAD_BUTTON_LABEL_A && label <= SDL_GAMEPAD_BUTTON_LABEL_Y)
            d.face_labels[i] = static_cast<uint8_t>(label - SDL_GAMEPAD_BUTTON_LABEL_A);
    }
    if (release && handle) SDL_CloseGamepad(handle);
    return d;
}

bool using_pc(const Device& d) {
    const auto layout = face_layout(nxrt::config_get_str("ouroboros","controller_layout","auto"));
    return map_face_buttons(1, d.face_labels, d.kind, layout, nxrt::play::live_pad_config().label_abxy)
           == nxrt::hid::btn(nxrt::hid::kBtnA);
}

bool regular_local(const fs::path& path, bool directory) {
    const DWORD flags = GetFileAttributesW(path.c_str());
    if (flags == INVALID_FILE_ATTRIBUTES || (flags & FILE_ATTRIBUTE_REPARSE_POINT)) return false;
    return static_cast<bool>(flags & FILE_ATTRIBUTE_DIRECTORY) == directory;
}

bool read_bounded(const fs::path& path, std::uint64_t limit, Bytes& bytes) {
    std::error_code ec;
    const auto length = fs::file_size(path, ec);
    if (ec || length < 1 || length > limit) return false;
    std::ifstream stream(path,std::ios::binary);
    if (!stream) return false;
    bytes.resize(static_cast<size_t>(length));
    return static_cast<bool>(stream.read(reinterpret_cast<char*>(bytes.data()),bytes.size()));
}

bool hash_matches(const std::uint8_t* data, size_t length, const std::uint8_t* expected) {
    BCRYPT_ALG_HANDLE alg = nullptr;
    BCRYPT_HASH_HANDLE hash = nullptr;
    Digest result{};
    if (BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,nullptr,0) < 0) return false;
    bool ok = BCryptCreateHash(alg,&hash,nullptr,0,nullptr,0,0) >= 0;
    if (ok) ok = BCryptHashData(hash,const_cast<PUCHAR>(data),static_cast<ULONG>(length),0) >= 0;
    if (ok) ok = BCryptFinishHash(hash,result.data(),static_cast<ULONG>(result.size()),0) >= 0;
    if (hash) BCryptDestroyHash(hash);
    BCryptCloseAlgorithmProvider(alg,0);
    return ok && std::memcmp(result.data(),expected,result.size()) == 0;
}

template<class T> T get(const std::uint8_t* p) {
    T out{};
    std::memcpy(&out,p,sizeof(T));
    return out;
}
template<class T> void put(std::uint8_t* p,T value) {
    std::memcpy(p,&value,sizeof(T));
}

bool allowed_resource(const char* name) {
    const auto* end = static_cast<const char*>(std::memchr(name,0,28));
    if (!end) return false;
    return std::find(std::begin(permitted),std::end(permitted),std::string_view(name,end)) != std::end(permitted);
}
}

Profile parse(std::string_view style) {
    for (auto p : {Profile::Xbox, Profile::Ps4, Profile::Ps5, Profile::Nintendo})
        if (style == profile_key(p)) return p;
    return Profile::Auto;
}
const char* profile_key(Profile style) {
    constexpr const char* keys[]{"auto","xbox","ps4","ps5","nintendo"};
    return keys[static_cast<unsigned>(style)];
}
const char* profile_name(Profile style) {
    constexpr const char* names[]{"Automatic","Xbox","PlayStation 4","PlayStation 5","Nintendo"};
    return names[static_cast<unsigned>(style)];
}

void observe(std::uint32_t id) {
    auto& s = state();
    if (id == s.id.load(std::memory_order_relaxed)) return;
    std::lock_guard lock(s.mutex);
    if (id == s.id.load(std::memory_order_relaxed)) return;
    s.device = identify(id);
    s.id.store(id,std::memory_order_relaxed);
    NXLOG_I("prompts","SDL device %u: %s, %s; current atlases remain mounted",
            id,s.device.label.c_str(),s.device.transport.c_str());
}

void start(const fs::path& game_content) {
    auto& s = state();
    int count = 0;
    auto* ids = SDL_GetGamepads(&count);
    const auto first = ids && count > 0 ? ids[0] : 0;
    SDL_free(ids);
    observe(first);
    std::lock_guard lock(s.mutex);
    s.requested = parse(nxrt::config_get_str("controls","button_prompts","auto"));
    s.active = s.requested == Profile::Auto ? s.device.profile : s.requested;
    s.pc = using_pc(s.device);
    s.root = (game_content / L"aoc" / L"010074f013263009" / L"romfs").lexically_normal();
    const auto mods = fs::path(L"mods");
    const auto base = mods / L"controller-prompts";
    const auto family = base / profile_key(s.active);
    s.directory = family / (s.pc ? L"pc" : L"nintendo");
    if (s.active != Profile::Nintendo &&
        (!regular_local(mods,true) || !regular_local(base,true) || !regular_local(family,true) ||
         !regular_local(s.directory,true) || !regular_local(s.directory / L"bf3.bin",false))) {
        NXLOG_W("prompts","%s resources unavailable; using Nintendo artwork",profile_name(s.active));
        s.resources_unavailable = true;
        s.active = Profile::Nintendo;
    }
    NXLOG_I("prompts","startup profile: %s (%s), %s",profile_name(s.active),
            s.pc ? "PC guest face positions" : "Nintendo guest face positions",s.device.label.c_str());
}

Status status() {
    auto& s = state();
    std::lock_guard lock(s.mutex);
    const auto detected = s.device.profile;
    const auto target = s.requested == Profile::Auto ? detected : s.requested;
    return {s.mounted ? s.active : Profile::Nintendo,detected,s.device.label,s.device.transport,
            s.active != target || (s.active != Profile::Nintendo && s.pc != using_pc(s.device)),
            s.resources_unavailable};
}

std::vector<std::string> archive_paths(const fs::path& root) {
    const auto& s = state();
    if (s.active == Profile::Nintendo || root.lexically_normal() != s.root) return {};
    return {std::begin(paths),std::end(paths)};
}

std::shared_ptr<const ArchivePatch> load_archive(std::string_view ard_path, const fs::path& ard,
                          const fs::path& arh, std::uint64_t ard_size) {
    auto& s = state();
    std::lock_guard archive_lock(s.cache_mutex);
    if (const auto existing = s.archives.find(ard_path); existing != s.archives.end())
        return existing->second;
    const bool primary = ard_path == "/bf3.ard";
    if (!primary) {
        const auto base = s.archives.find("/bf3.ard");
        if (base == s.archives.end() || !base->second) return {};
    }
    const auto name = fs::path(ard_path).stem().wstring() + L".bin";
    const auto bundle = s.directory / name;
    if (!regular_local(bundle,false)) {
        s.archives.emplace(std::string(ard_path), nullptr);
        return {};
    }
    const auto invalid = [&]{
        if (primary) {
            std::lock_guard lock(s.mutex);
            s.resources_unavailable = true;
        }
        NXLOG_W("prompts","%.*s overlay rejected; original resources selected",
                static_cast<int>(ard_path.size()),ard_path.data());
        s.archives.emplace(std::string(ard_path), nullptr);
        return std::shared_ptr<const ArchivePatch>{};
    };
    Bytes bytes;
    ArchivePatch result;
    if (!read_bounded(bundle,32u<<20,bytes) || bytes.size()<60 ||
        std::memcmp(bytes.data(),"XCPR6A1",8) || get<std::uint64_t>(&bytes[8])!=ard_size ||
        !read_bounded(arh,32u<<20,result.index) || result.index.size()<40 ||
        get<std::uint64_t>(&bytes[16]) != result.index.size() ||
        !hash_matches(result.index.data(),result.index.size(),&bytes[24]) ||
        std::memcmp(result.index.data(),"arh1",4)) return invalid();
    const auto first = get<std::uint32_t>(&result.index[28]);
    const auto count = get<std::uint32_t>(&result.index[32]);
    const auto replacements = get<std::uint32_t>(&bytes[56]);
    if (first < 40 || first > result.index.size() || count > (result.index.size()-first)/24 ||
        !replacements || replacements > std::size(permitted)) return invalid();
    size_t at = 60;
    std::set<std::uint32_t> used;
    std::ifstream original(ard,std::ios::binary);
    for (std::uint32_t i = 0; i < replacements; ++i) {
        if (bytes.size()-at < 64) return invalid();
        const auto row = get<std::uint32_t>(&bytes[at]);
        const auto length = get<std::uint32_t>(&bytes[at+28]);
        const auto previous = &bytes[at+4];
        if (row < first || (row-first)%24 || (row-first)/24 >= count || !used.insert(row).second ||
            std::memcmp(&result.index[row],previous,24) || length < 48 || length > bytes.size()-at-64)
            return invalid();
        const auto* payload = &bytes[at+64];
        const auto offset = get<std::uint64_t>(previous);
        const auto old_packed = get<std::uint32_t>(previous+8);
        const auto decoded = get<std::uint32_t>(previous+12);
        const auto codec = get<std::uint32_t>(payload+4);
        char header[48]{};
        if (offset > ard_size || ard_size-offset < 48 || !(get<std::uint32_t>(previous+16)&2) ||
            !original.seekg(offset) || !original.read(header,48) ||
            std::memcmp(header,"xbc1",4) || std::memcmp(payload,"xbc1",4) ||
            get<std::uint32_t>(reinterpret_cast<const uint8_t*>(header)+4) != codec ||
            get<std::uint32_t>(reinterpret_cast<const uint8_t*>(header)+12) != old_packed ||
            (codec!=1 && codec!=3) || get<std::uint32_t>(payload+8)!=decoded ||
            get<std::uint32_t>(payload+12)!=length-48 ||
            !allowed_resource(header+20) || std::memcmp(header+20,payload+20,28) ||
            !hash_matches(payload,length,&bytes[at+32])) return invalid();
        const auto pos = ard_size+result.tail.size();
        result.tail.resize(result.tail.size()+((16-pos%16)%16));
        put<std::uint64_t>(&result.index[row],ard_size+result.tail.size());
        put<std::uint32_t>(&result.index[row+8],length-48);
        result.tail.insert(result.tail.end(),payload,payload+length);
        at += 64+length;
    }
    if (at!=bytes.size()) return invalid();
    if (primary) {
        std::lock_guard lock(s.mutex);
        s.mounted = true;
    }
    NXLOG_I("prompts","%.*s: %u verified %s resources mounted (%zu appended bytes)",
            static_cast<int>(ard_path.size()),ard_path.data(),replacements,profile_name(s.active),result.tail.size());
    auto data = std::make_shared<const ArchivePatch>(std::move(result));
    s.archives.emplace(std::string(ard_path), data);
    return data;
}
} // namespace ouroboros::prompts
