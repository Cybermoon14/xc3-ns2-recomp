#!/usr/bin/env python3
"""Extend the pinned NXRT RomFS builder for universal XC3 multi-archive game mods and R6 controller prompts."""
import argparse
from pathlib import Path


def patch(text: str) -> str:
    def replace(old: str, new: str) -> None:
        nonlocal text
        count = text.count(old)
        if count != 1:
            raise ValueError(f"Expected one RomFS patch anchor (found {count}): {old[:100]!r}")
        text = text.replace(old, new, 1)

    text = '#include "controller_prompts.h"\n' + text

    # 1. Accept XC3 Switch 2 / Switch 1 title IDs in mod_romfs_root fallback cleanly alongside legacy entries.
    replace(
        'if (low.rfind("04007ef01f8a", 0) == 0 || low.rfind("0100e9500403", 0) == 0) {',
        'if (low.rfind("040074f01326", 0) == 0 || low.rfind("010074f01326", 0) == 0 ||\n'
        '                low.rfind("04007ef01f8a", 0) == 0 || low.rfind("0100e9500403", 0) == 0) {',
    )

    # 2. Avoid treating raw .arh/.ard filenames in overlay_dir as loose archive overrides inside virtual .ard tails.
    replace(
        'if (key != "bf2.arh" && key != "bf2.ard") {',
        '''auto is_archive_meta_rel = [](const std::string& p) {
                static constexpr const char* kArchiveMeta[] = {
                    "bf3.arh", "bf3.ard",
                    "dlc01/bf3_dlc01.arh", "dlc01/bf3_dlc01.ard",
                    "dlc02/bf3_dlc02.arh", "dlc02/bf3_dlc02.ard",
                    "dlc03/bf3_dlc03.arh", "dlc03/bf3_dlc03.ard",
                    "dlc04/bf3_dlc04.arh", "dlc04/bf3_dlc04.ard",
                    "bf2.arh", "bf2.ard",
                };
                for (const char* item : kArchiveMeta) {
                    if (p == item) return true;
                }
                return false;
            };
            if (!is_archive_meta_rel(key)) {''',
    )

    # 3. Extend TailSlice & Node for PromptBlob and per-archive blob indexing.
    replace(
        '    enum class Kind : uint8_t { RawFile = 0, StoredXbc1 = 1 };',
        '    enum class Kind : uint8_t { RawFile = 0, StoredXbc1 = 1, PromptBlob = 2 };\n'
        '    size_t prompt_blob = 0;         // PromptBlob: index into ArchiveTail::prompt_blobs',
    )
    replace(
        '    bool is_blob = false;',
        '    bool is_blob = false;\n    size_t blob_index = 0;',
    )

    # 4. Generalize apply_mods:
    #    - Default [fs] mods to "mods/game/packages" (isolated from mods/controller-prompts).
    #    - Skip non-mod utility/controller subdirectories if legacy "mods" folder is configured.
    #    - Use to_wide() so UTF-8 Unicode installation & mod paths work regardless of Windows ACP.
    #    - Compose base mods cleanly without failing on missing optional archive layers.
    replace(
        '''    const std::string dir_s = config_get_str("fs", "mods", "mods");
    if (dir_s.empty()) return {};
    const std::filesystem::path dir(dir_s);
    std::error_code ec;
    if (!std::filesystem::is_directory(dir, ec)) {
        NXLOG_I("mods", "mods: no folder at %s", dir_s.c_str());
        return {};
    }
    std::vector<std::string> present;
    for (std::filesystem::directory_iterator it(dir, ec), end; !ec && it != end; it.increment(ec)) {
        std::string name;
        if (!to_utf8(it->path().filename().wstring(), name)) continue;
        if (name.empty() || name[0] == '.') continue;  // skip launcher side-files (.mod_layers.tsv, etc.)
        if (std::filesystem::is_directory(it->symlink_status(ec))) present.push_back(name);
    }''',
        '''    std::string dir_s = config_get_str("fs", "mods", "mods/game/packages");
    if (dir_s.empty()) return {};
    std::wstring dir_w;
    if (!to_wide(dir_s, dir_w)) {
        NXLOG_W("mods", "mods: path is not valid UTF-8: %s", dir_s.c_str());
        return {};
    }
    const std::filesystem::path dir(dir_w);
    std::error_code ec;
    if (!std::filesystem::is_directory(dir, ec)) {
        NXLOG_I("mods", "mods: no folder at %s", dir_s.c_str());
        return {};
    }
    std::vector<std::string> present;
    for (std::filesystem::directory_iterator it(dir, ec), end; !ec && it != end; it.increment(ec)) {
        std::string name;
        if (!to_utf8(it->path().filename().wstring(), name)) continue;
        if (name.empty() || name[0] == '.') continue;  // skip launcher side-files (.mod_layers.tsv, etc.)
        const std::string low_name = lower_ascii(name);
        if (low_name == "controller-prompts" || low_name == "cache" || low_name == "quarantine" || low_name == "staging" || low_name == "game")
            continue;
        if (std::filesystem::is_directory(it->symlink_status(ec))) present.push_back(name);
    }''',
    )
    replace(
        '''        const std::filesystem::path mod_dir = dir / name;
        const std::filesystem::path r = mod_romfs_root(mod_dir);''',
        '''        std::wstring mod_wname;
        if (!to_wide(name, mod_wname)) continue;
        const std::filesystem::path mod_dir = dir / mod_wname;
        const std::filesystem::path r = mod_romfs_root(mod_dir);''',
    )
    replace(
        '''                std::error_code lec;
                const std::filesystem::path opt_dir = mod_dir / std::filesystem::path(rel);''',
        '''                std::error_code lec;
                std::wstring opt_wrel;
                if (!to_wide(rel, opt_wrel)) continue;
                const std::filesystem::path opt_dir = mod_dir / std::filesystem::path(opt_wrel);''',
    )
    replace(
        '''            const std::filesystem::path recs_dir = (dir / name) / ".ard";''',
        '''            const std::filesystem::path recs_dir = mod_dir / ".ard";''',
    )

    # 5. Replace single-archive Layout/Impl state with multi-archive vector (supports bf3 + dlc01..dlc04 + prompts simultaneously).
    replace(
        '''    std::vector<uint8_t> blob;          // optional composed bf2.arh when multiple mods alter bf2.arh / append.bin''',
        '''    std::vector<std::vector<uint8_t>> blobs;        // composed .arh buffers indexed by Node::blob_index / Segment::src''',
    )
    replace(
        '''    std::vector<Segment> segs;          // contiguous, covering [0, size)
    std::vector<FileRec> files;         // in data order
    std::map<std::string, uint32_t> by_path;
    std::map<std::string, std::wstring> ard_recs;   // M2: lower-case name -> <mod>/.ard/<name>.rec
    std::map<uint64_t, std::pair<std::wstring, uint64_t>> ard_prebound;   // M2: bf2.arh exact offset -> (.rec path, size)
    std::vector<TailSlice> ard_tails;               // M2b: concatenated <mod>/.ard/append.bin + loose romfs->ard slices
    uint64_t ard_tail_size = 0;''',
        '''    struct ArchiveTailLayout {
        std::string ard_path;
        uint64_t real_size = 0;
        uint64_t tail_size = 0;
        std::vector<TailSlice> tails;
        std::vector<std::shared_ptr<const std::vector<uint8_t>>> prompt_blobs;
        std::map<uint64_t, std::pair<std::wstring, uint64_t>> prebound;
    };
    std::vector<ArchiveTailLayout> archive_tails;   // virtual .ard tails (base + dlc01..04)
    std::vector<Segment> segs;                      // contiguous, covering [0, size)
    std::vector<FileRec> files;                     // in data order
    std::map<std::string, uint32_t> by_path;
    std::map<std::string, std::wstring> ard_recs;
    uint64_t ard_tail_size = 0;''',
    )

    # 6. Replace single bf2.arh/ard make_layout logic with multi-archive XC3 builder + R6 prompt overlay composition.
    old_make_layout_mod_block = '''    // The overlay is folded in here, before the tables are laid out: one image, no lookup at run time. A .nup serves
    // its own romfs, so mods only apply to the folder route.
    if (packaged) NXLOG_I("mods", "mods: not applied - the romfs comes from a package");
    else {
        std::wstring vanilla_arh;
        uint64_t vanilla_ard_size = 0;
        for (const Node& k : root.kids) {
            if (!k.is_dir && k.name == "bf2.arh") vanilla_arh = k.host;
            if (!k.is_dir && k.name == "bf2.ard") vanilla_ard_size = k.size;
        }
        ModsResult mr = apply_mods(root, abs);
        L.ard_recs = std::move(mr.recs);

        // Decode vanilla bf2.arh once when we have .rec overrides, multiple arh layers, or loose romfs files.
        std::vector<uint8_t> arh_blob;
        bool arh_blob_dirty = false;
        std::map<std::string, ArhEntryInfo> arh_map;
        if (!vanilla_arh.empty() && vanilla_ard_size > 0 &&
            (!L.ard_recs.empty() || !mr.loose.empty() || mr.arh_layers.size() > 1)) {
            if (!mr.arh_layers.empty()) {
                if (compose_arh_layers(vanilla_arh, vanilla_ard_size, mr.arh_layers, arh_blob)) {
                    arh_blob_dirty = (mr.arh_layers.size() > 1);
                }
            } else {
                read_whole_host_file(vanilla_arh, arh_blob);
            }
            if (!arh_blob.empty()) {
                arh_map = decode_arh_path_map(arh_blob);
            }
        }

        // M2 (.ard/*.rec): pre-bind full logical paths directly to their bf2.arh offsets, and warn on unmatched .rec.
        if (!L.ard_recs.empty() && !arh_map.empty()) {
            std::map<std::string, std::wstring> extra_basenames;
            for (const auto& kv : L.ard_recs) {
                auto hit = arh_map.find(kv.first);
                if (hit != arh_map.end()) {
                    std::error_code sz_ec;
                    const uint64_t sz = std::filesystem::file_size(std::filesystem::path(kv.second), sz_ec);
                    if (!sz_ec && sz > 0) {
                        L.ard_prebound[hit->second.offset] = {kv.second, sz};
                        NXLOG_I("mods", "mods: .ard/%s.rec bound to bf2.ard offset 0x%llx (%llu bytes)",
                                kv.first.c_str(), static_cast<unsigned long long>(hit->second.offset),
                                static_cast<unsigned long long>(sz));
                        continue;
                    }
                }
                // Check if basename matches any entry (legacy flat .ard/<name>.rec)
                const size_t slash = kv.first.rfind('/');
                const std::string base = (slash == std::string::npos) ? kv.first : kv.first.substr(slash + 1);
                bool base_matched = false;
                for (const auto& ae : arh_map) {
                    const size_t s2 = ae.first.rfind('/');
                    const std::string b2 = (s2 == std::string::npos) ? ae.first : ae.first.substr(s2 + 1);
                    if (b2 == base) { base_matched = true; break; }
                }
                if (base_matched && slash != std::string::npos) {
                    extra_basenames[base] = kv.second;
                } else if (!base_matched) {
                    NXLOG_W("mods", "mods: .ard/%s.rec matched no entry in bf2.arh (check path or game version)",
                            kv.first.c_str());
                }
            }
            for (auto& kv : extra_basenames) L.ard_recs.emplace(kv.first, std::move(kv.second));
        }

        // M2c (issue #71): loose romfs/<path> files that match a bf2.arh entry automatically override that bf2.ard
        // record via the virtual tail (no manual ard_pack or conflicting bf2.arh needed).
        if (!mr.loose.empty() && !arh_map.empty() && arh_blob.size() >= 0x24) {
            const uint32_t ent_off = uint32_t(arh_blob[0x1C]) | (uint32_t(arh_blob[0x1D]) << 8) |
                                     (uint32_t(arh_blob[0x1E]) << 16) | (uint32_t(arh_blob[0x1F]) << 24);
            auto put32 = [&](size_t pos, uint32_t v) {
                arh_blob[pos + 0] = static_cast<uint8_t>(v & 0xFFu);
                arh_blob[pos + 1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
                arh_blob[pos + 2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
                arh_blob[pos + 3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
            };
            auto put64 = [&](size_t pos, uint64_t v) {
                put32(pos, static_cast<uint32_t>(v & 0xFFFFFFFFull));
                put32(pos + 4, static_cast<uint32_t>(v >> 32));
            };
            for (const auto& kv : mr.loose) {
                if (L.ard_recs.count(kv.first)) continue;   // explicit .rec takes precedence
                auto hit = arh_map.find(kv.first);
                if (hit == arh_map.end()) continue;
                const ArhEntryInfo& ent = hit->second;
                const LooseModFile& lf = kv.second;
                if (lf.size > 0xFFFFFFFFull) continue;
                uint32_t adler = 1;
                uint8_t first4[4] = {};
                if (!compute_file_adler32(lf.path, &adler, first4)) continue;

                TailSlice sl;
                sl.path = lf.path;
                sl.offset = mr.tail_size;
                sl.owner = lf.owner;
                uint32_t new_comp = 0;
                uint32_t new_unc = static_cast<uint32_t>(lf.size);
                const bool raw_entry = (ent.flags == 0) || (std::memcmp(first4, "xbc1", 4) == 0);
                if (raw_entry) {
                    sl.kind = TailSlice::Kind::RawFile;
                    sl.size = lf.size;
                    new_comp = static_cast<uint32_t>(lf.size);
                } else {
                    // Wrap uncompressed loose file as xbc1 + stored-zlib (level 0): zero zlib dependency, zero extra RAM.
                    const uint64_t blocks = (lf.size == 0) ? 1ull : ((lf.size + 65534ull) / 65535ull);
                    const uint64_t comp64 = 2ull + blocks * 5ull + lf.size + 4ull;
                    if (comp64 > 0xFFFFFFFFull) continue;
                    new_comp = static_cast<uint32_t>(comp64);
                    sl.kind = TailSlice::Kind::StoredXbc1;
                    sl.raw_size = lf.size;
                    sl.adler32 = adler;
                    sl.size = 0x30ull + comp64;
                    sl.xbc1_hdr.fill(0);
                    std::memcpy(sl.xbc1_hdr.data(), "xbc1", 4);
                    auto hdr32 = [&](size_t off, uint32_t v) {
                        sl.xbc1_hdr[off + 0] = static_cast<uint8_t>(v & 0xFFu);
                        sl.xbc1_hdr[off + 1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
                        sl.xbc1_hdr[off + 2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
                        sl.xbc1_hdr[off + 3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
                    };
                    hdr32(0x04, 1u);
                    hdr32(0x08, new_unc);
                    hdr32(0x0C, new_comp);
                    hdr32(0x10, 0u);
                    const size_t sp = kv.first.rfind('/');
                    const std::string base = (sp == std::string::npos) ? kv.first : kv.first.substr(sp + 1);
                    std::memcpy(sl.xbc1_hdr.data() + 0x14, base.data(), std::min<size_t>(base.size(), 27));
                }
                const uint64_t new_off = vanilla_ard_size + sl.offset;
                const size_t epos = static_cast<size_t>(ent_off) + static_cast<size_t>(ent.idx) * 24;
                if (epos + 24 <= arh_blob.size()) {
                    put64(epos + 0, new_off);
                    put32(epos + 8, new_comp);
                    put32(epos + 12, new_unc);
                    mr.tail_size += sl.size;
                    mr.tails.push_back(std::move(sl));
                    arh_blob_dirty = true;
                    NXLOG_I("mods", "mods: %s: loose romfs/%s -> bf2.ard (+0x%llx, %llu bytes, %s)",
                            lf.owner.c_str(), kv.first.c_str(), static_cast<unsigned long long>(new_off),
                            static_cast<unsigned long long>(lf.size), raw_entry ? "raw" : "xbc1-stored");
                }
            }
        }

        if (!mr.tails.empty() && mr.tail_size > 0) {
            // The image is ours to build, so the archive file can simply be longer than the archive: the bytes past the
            // real size come from each mod's append.bin / loose-override slice in order. Nothing copies 15 GB.
            bool grew = false;
            for (Node& k : root.kids) {
                if (k.is_dir || k.name != "bf2.ard") continue;
                k.size += mr.tail_size;
                L.ard_tails = std::move(mr.tails);
                L.ard_tail_size = mr.tail_size;
                grew = true;
                NXLOG_I("mods", "mods: bf2.ard grown by %llu byte(s) across %zu tail slice(s)",
                        static_cast<unsigned long long>(mr.tail_size), L.ard_tails.size());
                break;
            }
            if (!grew) NXLOG_W("mods", "mods: append.bin present (%zu slice(s)) but this romfs has no bf2.ard", mr.tails.size());
        }
        if (arh_blob_dirty && !arh_blob.empty()) {
            L.blob = std::move(arh_blob);
            for (Node& k : root.kids) {
                if (k.is_dir || k.name != "bf2.arh") continue;
                k.is_blob = true;
                k.size = L.blob.size();
                break;
            }
        }
    }'''

    new_make_layout_mod_block = '''    // Fold general game mods and R6 controller-prompt overlays into the synthetic RomFS across all XC3 archives.
    if (packaged) NXLOG_I("mods", "mods: not applied - the romfs comes from a package");
    else {
        auto find_node_by_rel = [](Node& root_node, const std::string& rel_path) -> Node* {
            Node* cur = &root_node;
            size_t at = (!rel_path.empty() && rel_path[0] == '/') ? 1 : 0;
            while (at < rel_path.size()) {
                size_t slash = rel_path.find('/', at);
                const std::string seg = rel_path.substr(at, slash == std::string::npos ? std::string::npos : slash - at);
                cur = find_kid(*cur, seg);
                if (!cur) return nullptr;
                if (slash == std::string::npos) return cur;
                at = slash + 1;
            }
            return cur;
        };

        ModsResult mr = apply_mods(root, abs);
        L.ard_recs = std::move(mr.recs);

        struct ArchivePairSpec { const char* arh; const char* ard; };
        static constexpr ArchivePairSpec kArchivePairs[] = {
            {"/bf3.arh", "/bf3.ard"},
            {"/dlc01/bf3_dlc01.arh", "/dlc01/bf3_dlc01.ard"},
            {"/dlc02/bf3_dlc02.arh", "/dlc02/bf3_dlc02.ard"},
            {"/dlc03/bf3_dlc03.arh", "/dlc03/bf3_dlc03.ard"},
            {"/dlc04/bf3_dlc04.arh", "/dlc04/bf3_dlc04.ard"},
            {"/bf2.arh", "/bf2.ard"},
        };

        for (const ArchivePairSpec& spec : kArchivePairs) {
            Node* arh_node = find_node_by_rel(root, spec.arh);
            Node* ard_node = find_node_by_rel(root, spec.ard);
            if (!arh_node || !ard_node || arh_node->is_dir || ard_node->is_dir || ard_node->size == 0) continue;

            const uint64_t vanilla_ard_size = ard_node->size;
            const auto prompt_patch = ouroboros::prompts::load_archive(spec.ard, ard_node->host, arh_node->host, vanilla_ard_size);
            const bool is_primary_base = (std::string(spec.arh) == "/bf3.arh" || std::string(spec.arh) == "/bf2.arh");
            const bool need_decode = !mr.loose.empty() || prompt_patch != nullptr ||
                                     (is_primary_base && (!L.ard_recs.empty() || !mr.arh_layers.empty() || !mr.tails.empty()));
            if (!need_decode) continue;

            std::vector<uint8_t> arh_blob;
            if (!read_whole_host_file(arh_node->host, arh_blob) || arh_blob.size() < 0x28) continue;
            const std::vector<uint8_t> vanilla_arh = arh_blob;
            bool arh_dirty = false;

            const std::map<std::string, ArhEntryInfo> arh_map = decode_arh_path_map(arh_blob);
            Layout::ArchiveTailLayout tail_layout;
            tail_layout.ard_path = spec.ard;
            tail_layout.real_size = vanilla_ard_size;

            // Compose legacy base .arh layers + append.bin if present
            if (is_primary_base) {
                if (!mr.arh_layers.empty()) {
                    std::vector<uint8_t> merged;
                    if (compose_arh_layers(arh_node->host, vanilla_ard_size, mr.arh_layers, merged) && merged.size() == arh_blob.size()) {
                        arh_blob = std::move(merged);
                        arh_dirty = true;
                    }
                }
                for (TailSlice& legacy_sl : mr.tails) {
                    legacy_sl.offset = tail_layout.tail_size;
                    tail_layout.tail_size += legacy_sl.size;
                    tail_layout.tails.push_back(std::move(legacy_sl));
                }
                mr.tails.clear();
                if (!L.ard_recs.empty() && !arh_map.empty()) {
                    for (const auto& kv : L.ard_recs) {
                        auto hit = arh_map.find(kv.first);
                        if (hit == arh_map.end()) continue;
                        std::error_code sz_ec;
                        const uint64_t sz = std::filesystem::file_size(std::filesystem::path(kv.second), sz_ec);
                        if (!sz_ec && sz > 0) tail_layout.prebound[hit->second.offset] = {kv.second, sz};
                    }
                }
            }

            // Apply R6 controller prompts first so prompt entries stay compatible alongside game mods.
            if (prompt_patch && !prompt_patch->tail.empty() && prompt_patch->index.size() == arh_blob.size()) {
                const uint32_t ent_off = uint32_t(arh_blob[0x1C]) | (uint32_t(arh_blob[0x1D]) << 8) |
                                         (uint32_t(arh_blob[0x1E]) << 16) | (uint32_t(arh_blob[0x1F]) << 24);
                const uint32_t ent_cnt = uint32_t(arh_blob[0x20]) | (uint32_t(arh_blob[0x21]) << 8) |
                                         (uint32_t(arh_blob[0x22]) << 16) | (uint32_t(arh_blob[0x23]) << 24);
                auto get64p = [](const uint8_t* p) -> uint64_t {
                    uint64_t v = 0;
                    for (int b = 0; b < 8; ++b) v |= uint64_t(p[b]) << (8 * b);
                    return v;
                };
                uint32_t prompt_patched = 0;
                const uint64_t prompt_base = tail_layout.tail_size;
                for (uint32_t i = 0; i < ent_cnt; ++i) {
                    const size_t pos = static_cast<size_t>(ent_off) + static_cast<size_t>(i) * 24;
                    if (pos + 24 > arh_blob.size()) break;
                    if (std::memcmp(prompt_patch->index.data() + pos, vanilla_arh.data() + pos, 24) == 0) continue;
                    std::memcpy(arh_blob.data() + pos, prompt_patch->index.data() + pos, 24);
                    uint64_t off = get64p(prompt_patch->index.data() + pos);
                    if (prompt_base > 0 && off >= vanilla_ard_size) {
                        off += prompt_base;
                        for (int b = 0; b < 8; ++b) arh_blob[pos + b] = static_cast<uint8_t>(off >> (8 * b));
                    }
                    prompt_patched++;
                }
                TailSlice ps;
                ps.kind = TailSlice::Kind::PromptBlob;
                ps.offset = prompt_base;
                ps.size = prompt_patch->tail.size();
                ps.prompt_blob = tail_layout.prompt_blobs.size();
                ps.owner = "controller-prompts";
                tail_layout.prompt_blobs.emplace_back(prompt_patch, &prompt_patch->tail);
                tail_layout.tail_size += ps.size;
                tail_layout.tails.push_back(std::move(ps));
                arh_dirty = true;
                NXLOG_I("mods", "mods: %s: composed %u controller-prompt override(s) (+%llu tail bytes)",
                        spec.ard, prompt_patched, static_cast<unsigned long long>(prompt_patch->tail.size()));
            }

            // Apply matching loose game mod files into this archive's virtual tail (higher priority game mods win cleanly).
            if (!mr.loose.empty() && !arh_map.empty()) {
                const uint32_t ent_off = uint32_t(arh_blob[0x1C]) | (uint32_t(arh_blob[0x1D]) << 8) |
                                         (uint32_t(arh_blob[0x1E]) << 16) | (uint32_t(arh_blob[0x1F]) << 24);
                auto put32 = [&](size_t pos, uint32_t v) {
                    arh_blob[pos + 0] = static_cast<uint8_t>(v & 0xFFu);
                    arh_blob[pos + 1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
                    arh_blob[pos + 2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
                    arh_blob[pos + 3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
                };
                auto put64 = [&](size_t pos, uint64_t v) {
                    put32(pos, static_cast<uint32_t>(v & 0xFFFFFFFFull));
                    put32(pos + 4, static_cast<uint32_t>(v >> 32));
                };
                uint32_t loose_patched = 0;
                for (const auto& kv : mr.loose) {
                    if (is_primary_base && L.ard_recs.count(kv.first)) continue;
                    auto hit = arh_map.find(kv.first);
                    if (hit == arh_map.end()) continue;
                    const ArhEntryInfo& ent = hit->second;
                    const LooseModFile& lf = kv.second;
                    if (lf.size > 0xFFFFFFFFull) continue;
                    uint32_t adler = 1;
                    uint8_t first12[12] = {};
                    {
                        HANDLE hchk = CreateFileW(lf.path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                                  nullptr, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr);
                        if (hchk == INVALID_HANDLE_VALUE) continue;
                        DWORD got12 = 0;
                        if (lf.size >= 12) (void)ReadFile(hchk, first12, 12, &got12, nullptr);
                        else if (lf.size > 0) (void)ReadFile(hchk, first12, static_cast<DWORD>(lf.size), &got12, nullptr);
                        CloseHandle(hchk);
                    }
                    const bool mod_is_xbc1 = (lf.size >= 0x30 && std::memcmp(first12, "xbc1", 4) == 0);
                    const bool raw_entry = (ent.flags == 0) || mod_is_xbc1;
                    TailSlice sl;
                    sl.path = lf.path;
                    sl.offset = tail_layout.tail_size;
                    sl.owner = lf.owner;
                    uint32_t new_comp = 0;
                    uint32_t new_unc = 0;
                    if (raw_entry) {
                        sl.kind = TailSlice::Kind::RawFile;
                        sl.size = lf.size;
                        new_comp = static_cast<uint32_t>(lf.size);
                        if (mod_is_xbc1) {
                            new_unc = uint32_t(first12[8]) | (uint32_t(first12[9]) << 8) |
                                      (uint32_t(first12[10]) << 16) | (uint32_t(first12[11]) << 24);
                        } else {
                            new_unc = (ent.flags == 0) ? 0u : static_cast<uint32_t>(lf.size);
                        }
                    } else {
                        uint8_t dummy4[4] = {};
                        if (!compute_file_adler32(lf.path, &adler, dummy4)) continue;
                        const uint64_t blocks = (lf.size == 0) ? 1ull : ((lf.size + 65534ull) / 65535ull);
                        const uint64_t comp64 = 2ull + blocks * 5ull + lf.size + 4ull;
                        if (comp64 > 0xFFFFFFFFull) continue;
                        new_comp = static_cast<uint32_t>(comp64);
                        new_unc = static_cast<uint32_t>(lf.size);
                        sl.kind = TailSlice::Kind::StoredXbc1;
                        sl.raw_size = lf.size;
                        sl.adler32 = adler;
                        sl.size = 0x30ull + comp64;
                        sl.xbc1_hdr.fill(0);
                        std::memcpy(sl.xbc1_hdr.data(), "xbc1", 4);
                        auto hdr32 = [&](size_t off, uint32_t v) {
                            sl.xbc1_hdr[off + 0] = static_cast<uint8_t>(v & 0xFFu);
                            sl.xbc1_hdr[off + 1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
                            sl.xbc1_hdr[off + 2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
                            sl.xbc1_hdr[off + 3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
                        };
                        hdr32(0x04, 1u);
                        hdr32(0x08, new_unc);
                        hdr32(0x0C, new_comp);
                        hdr32(0x10, 0u);
                        const size_t sp = kv.first.rfind('/');
                        const std::string base = (sp == std::string::npos) ? kv.first : kv.first.substr(sp + 1);
                        std::memcpy(sl.xbc1_hdr.data() + 0x14, base.data(), std::min<size_t>(base.size(), 27));
                    }
                    const uint64_t new_off = vanilla_ard_size + sl.offset;
                    const size_t epos = static_cast<size_t>(ent_off) + static_cast<size_t>(ent.idx) * 24;
                    if (epos + 24 <= arh_blob.size()) {
                        put64(epos + 0, new_off);
                        put32(epos + 8, new_comp);
                        put32(epos + 12, new_unc);
                        tail_layout.tail_size += sl.size;
                        tail_layout.tails.push_back(std::move(sl));
                        arh_dirty = true;
                        loose_patched++;
                        NXLOG_I("mods", "mods: %s: loose romfs/%s -> %s (+0x%llx, %llu bytes, %s)",
                                lf.owner.c_str(), kv.first.c_str(), spec.ard,
                                static_cast<unsigned long long>(new_off),
                                static_cast<unsigned long long>(lf.size), raw_entry ? "raw" : "xbc1-stored");
                    }
                }
                if (loose_patched > 0) {
                    NXLOG_I("mods", "mods: %s: %u entry override(s), virtual tail +%llu byte(s)",
                            spec.ard, loose_patched, static_cast<unsigned long long>(tail_layout.tail_size));
                }
            }

            if (tail_layout.tail_size > 0 || !tail_layout.prebound.empty() || arh_dirty) {
                if (tail_layout.tail_size > 0) {
                    ard_node->size = vanilla_ard_size + tail_layout.tail_size;
                    L.ard_tail_size += tail_layout.tail_size;
                    L.archive_tails.push_back(std::move(tail_layout));
                } else if (!tail_layout.prebound.empty()) {
                    L.archive_tails.push_back(std::move(tail_layout));
                }
                if (arh_dirty) {
                    arh_node->is_blob = true;
                    arh_node->blob_index = L.blobs.size();
                    arh_node->size = arh_blob.size();
                    L.blobs.push_back(std::move(arh_blob));
                }
            }
        }
    }'''
    replace(old_make_layout_mod_block, new_make_layout_mod_block)

    # 7. Emit Segment::src = f->blob_index for kBlob segments
    replace(
        '''        if (f->size > 0) {
            const Segment::Kind sk = f->is_blob ? Segment::Kind::kBlob : Segment::Kind::kFile;
            L.segs.push_back({img, f->size, sk, f->is_blob ? 0 : f->src, idx});
        }''',
        '''        if (f->size > 0) {
            const Segment::Kind sk = f->is_blob ? Segment::Kind::kBlob : Segment::Kind::kFile;
            const uint64_t seg_src = f->is_blob ? static_cast<uint64_t>(f->blob_index) : f->src;
            L.segs.push_back({img, f->size, sk, seg_src, idx});
        }''',
    )

    # 8. Update Impl + RomfsImage::build + read() to serve multiple ArchiveTail entries + PromptBlob slices
    replace(
        '''    size_t ard_index = static_cast<size_t>(-1);          // the file index of bf2.ard, when the romfs holds one
    std::map<std::string, std::wstring> ard_recs;         // lower-case logical name -> <mod>/.ard/<name>.rec
    mutable std::map<uint64_t, ArdRec> ard_at;            // record offset -> .rec + byte size, learned when its header is read
    std::vector<TailSlice> ard_tails;                     // sorted by .offset, served past the real archive
    uint64_t ard_tail_size = 0;
    uint64_t ard_real_size = 0;                          // the on-disk archive size, before growning for the tail
    mutable std::mutex ard_mu;''',
        '''    struct ArchiveRuntime {
        size_t ard_index = static_cast<size_t>(-1);
        uint64_t real_size = 0;
        uint64_t tail_size = 0;
        std::vector<TailSlice> tails;
        std::vector<std::shared_ptr<const std::vector<uint8_t>>> prompt_blobs;
        std::map<uint64_t, ArdRec> prebound_at;
    };
    size_t ard_index = static_cast<size_t>(-1);
    std::map<std::string, std::wstring> ard_recs;
    mutable std::map<uint64_t, ArdRec> ard_at;
    std::vector<ArchiveRuntime> archives;
    mutable std::mutex ard_mu;''',
    )
    replace(
        '''        LARGE_INTEGER li;
        li.QuadPart = static_cast<LONGLONG>(at);
        bool ok = SetFilePointerEx(h, li, nullptr, FILE_BEGIN) != 0;
        if (ok) {
            DWORD got = 0;
            ok = ReadFile(h, dst, static_cast<DWORD>(len), &got, nullptr) != 0 && got == len;
        }''',
        '''        const mem::ww::OsWriteScope ws(dst, len);
        LARGE_INTEGER li;
        li.QuadPart = static_cast<LONGLONG>(at);
        bool ok = SetFilePointerEx(h, li, nullptr, FILE_BEGIN) != 0;
        if (ok) {
            DWORD got = 0;
            ok = ReadFile(h, dst, static_cast<DWORD>(len), &got, nullptr) != 0 && got == len;
        }''',
    )
    replace(
        '''    bool read_tail(uint64_t at, uint8_t* dst, uint64_t len) const {
        if (at > ard_tail_size || len > ard_tail_size - at || ard_tails.empty()) return false;
        while (len > 0) {
            auto it = std::upper_bound(ard_tails.begin(), ard_tails.end(), at,
                                       [](uint64_t v, const TailSlice& s) { return v < s.offset; });
            if (it == ard_tails.begin()) return false;
            --it;
            const uint64_t in_slice = at - it->offset;
            if (in_slice >= it->size) return false;
            const uint64_t chunk = std::min(len, it->size - in_slice);
            const bool ok = (it->kind == TailSlice::Kind::StoredXbc1)
                ? read_stored_xbc1(*it, in_slice, dst, chunk)
                : read_rec(it->path, in_slice, dst, chunk);
            if (!ok) return false;
            dst += chunk;
            at += chunk;
            len -= chunk;
        }
        return true;
    }''',
        '''    bool read_archive_tail(const ArchiveRuntime& ar, uint64_t at, uint8_t* dst, uint64_t len) const {
        if (at > ar.tail_size || len > ar.tail_size - at || ar.tails.empty()) return false;
        while (len > 0) {
            auto it = std::upper_bound(ar.tails.begin(), ar.tails.end(), at,
                                       [](uint64_t v, const TailSlice& s) { return v < s.offset; });
            if (it == ar.tails.begin()) return false;
            --it;
            const uint64_t in_slice = at - it->offset;
            if (in_slice >= it->size) return false;
            const uint64_t chunk = std::min(len, it->size - in_slice);
            bool ok = false;
            if (it->kind == TailSlice::Kind::PromptBlob) {
                if (it->prompt_blob < ar.prompt_blobs.size()) {
                    const auto& blob = *ar.prompt_blobs[it->prompt_blob];
                    if (in_slice + chunk <= blob.size()) {
                        std::memcpy(dst, blob.data() + in_slice, static_cast<size_t>(chunk));
                        ok = true;
                    }
                }
            } else if (it->kind == TailSlice::Kind::StoredXbc1) {
                ok = read_stored_xbc1(*it, in_slice, dst, chunk);
            } else {
                ok = read_rec(it->path, in_slice, dst, chunk);
            }
            if (!ok) return false;
            dst += chunk;
            at += chunk;
            len -= chunk;
        }
        return true;
    }''',
    )
    replace(
        '''    p_->ard_recs = std::move(p_->l.ard_recs);
    p_->ard_tails = std::move(p_->l.ard_tails);
    p_->ard_tail_size = p_->l.ard_tail_size;
    p_->ard_index = static_cast<size_t>(-1);
    p_->ard_real_size = 0;
    {
        std::lock_guard<std::mutex> ard_lk(p_->ard_mu);
        p_->ard_at.clear();
        for (const auto& kv : p_->l.ard_prebound) {
            p_->ard_at[kv.first] = Impl::ArdRec{kv.second.first, kv.second.second};
        }
    }
    if (ok) {
        auto it = p_->l.by_path.find("/bf2.ard");
        if (it != p_->l.by_path.end()) {
            p_->ard_index = it->second;
            // The real size is the grown size minus the tail; the on-disk file stops there.
            p_->ard_real_size = p_->l.files[p_->ard_index].size - p_->ard_tail_size;
        }
    }''',
        '''    p_->ard_recs = std::move(p_->l.ard_recs);
    p_->archives.clear();
    p_->ard_index = static_cast<size_t>(-1);
    {
        std::lock_guard<std::mutex> ard_lk(p_->ard_mu);
        p_->ard_at.clear();
    }
    if (ok) {
        for (auto& atl : p_->l.archive_tails) {
            auto it = p_->l.by_path.find(atl.ard_path);
            if (it == p_->l.by_path.end()) continue;
            Impl::ArchiveRuntime ar;
            ar.ard_index = it->second;
            ar.real_size = atl.real_size;
            ar.tail_size = atl.tail_size;
            ar.tails = std::move(atl.tails);
            ar.prompt_blobs = std::move(atl.prompt_blobs);
            for (const auto& kv : atl.prebound) {
                ar.prebound_at[kv.first] = Impl::ArdRec{kv.second.first, kv.second.second};
                if (atl.ard_path == "/bf3.ard" || atl.ard_path == "/bf2.ard") {
                    std::lock_guard<std::mutex> ard_lk(p_->ard_mu);
                    p_->ard_at[kv.first] = Impl::ArdRec{kv.second.first, kv.second.second};
                }
            }
            if (atl.ard_path == "/bf3.ard" || atl.ard_path == "/bf2.ard") {
                p_->ard_index = ar.ard_index;
            }
            p_->archives.push_back(std::move(ar));
        }
    }''',
    )
    replace(
        '''            case Segment::Kind::kBlob:
                p_->note_read(g.file);
                if (g.src + within + n > L.blob.size()) return false;
                std::memcpy(out, L.blob.data() + g.src + within, n);
                break;
            case Segment::Kind::kFile:
                p_->note_read(g.file);
                if (g.file == p_->ard_index && p_->ard_tail_size > 0) {
                    const uint64_t file_off = g.src + within;
                    if (file_off >= p_->ard_real_size) {
                        const uint64_t at = file_off - p_->ard_real_size;
                        if (!p_->read_tail(at, out, n)) return false;
                        static std::atomic<uint32_t> tail_logged{0};
                        if (tail_logged.fetch_add(1, std::memory_order_relaxed) < 8)
                            NXLOG_I("mods", "mods: ard: tail read at +0x%llx, %llu byte(s)", static_cast<unsigned long long>(at),
                                    static_cast<unsigned long long>(n));
                        break;
                    }
                    if (file_off + n > p_->ard_real_size) {
                        n = p_->ard_real_size - file_off;
                        advance = false;
                    }
                }
                if (g.file == p_->ard_index && !p_->ard_recs.empty() && p_->serve_ard(g.src + within, out, n)) break;
                if (!p_->read_host(g.file, g.src + within, out, n)) return false;
                break;''',
        '''            case Segment::Kind::kBlob: {
                p_->note_read(g.file);
                if (g.src >= L.blobs.size()) return false;
                const auto& blob = L.blobs[static_cast<size_t>(g.src)];
                if (within + n > blob.size()) return false;
                std::memcpy(out, blob.data() + within, n);
                break;
            }
            case Segment::Kind::kFile: {
                p_->note_read(g.file);
                const Impl::ArchiveRuntime* ar_hit = nullptr;
                for (const auto& ar : p_->archives) {
                    if (ar.ard_index == g.file) {
                        ar_hit = &ar;
                        break;
                    }
                }
                if (ar_hit && ar_hit->tail_size > 0) {
                    const uint64_t file_off = g.src + within;
                    if (file_off >= ar_hit->real_size) {
                        const uint64_t at = file_off - ar_hit->real_size;
                        if (!p_->read_archive_tail(*ar_hit, at, out, n)) return false;
                        static std::atomic<uint32_t> tail_logged{0};
                        if (tail_logged.fetch_add(1, std::memory_order_relaxed) < 8)
                            NXLOG_I("mods", "mods: ard: tail read at +0x%llx, %llu byte(s)", static_cast<unsigned long long>(at),
                                    static_cast<unsigned long long>(n));
                        break;
                    }
                    if (file_off + n > ar_hit->real_size) {
                        n = ar_hit->real_size - file_off;
                        advance = false;
                    }
                }
                if (g.file == p_->ard_index && !p_->ard_recs.empty() && p_->serve_ard(g.src + within, out, n)) break;
                if (!p_->read_host(g.file, g.src + within, out, n)) return false;
                break;
            }''',
    )
    return text


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("target", type=Path)
    args = cli.parse_args()
    args.target.write_text(patch(args.source.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
