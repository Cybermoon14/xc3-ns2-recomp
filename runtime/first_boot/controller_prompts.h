// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <cstdint>
#include <filesystem>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

namespace ouroboros::prompts {

enum class Profile { Auto, Xbox, Ps4, Ps5, Nintendo };
Profile parse(std::string_view style);
const char* profile_key(Profile style);
const char* profile_name(Profile style);

struct Status {
    Profile active = Profile::Nintendo;
    Profile detected = Profile::Nintendo;
    std::string controller;
    std::string connection;
    bool restart = false;
    bool resources_unavailable = false;
};

void start(const std::filesystem::path& game_content);
void observe(std::uint32_t id);
Status status();

struct ArchivePatch {
    std::vector<std::uint8_t> index;
    std::vector<std::uint8_t> tail;
};

std::vector<std::string> archive_paths(const std::filesystem::path& root);
std::shared_ptr<const ArchivePatch> load_archive(std::string_view ard_path,
                          const std::filesystem::path& ard, const std::filesystem::path& arh,
                          std::uint64_t ard_size);
} // namespace ouroboros::prompts
