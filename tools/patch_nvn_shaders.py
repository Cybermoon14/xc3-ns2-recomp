#!/usr/bin/env python3
"""Generate the XC3 shader cache with isolated mod shaders and lossless base-pack updates."""
import argparse
from pathlib import Path


def patch(text: str) -> str:
    def replace(old: str, new: str) -> None:
        nonlocal text
        count = text.count(old)
        if count != 1:
            raise ValueError(f"Expected one nvn_shaders patch anchor (found {count}): {old[:100]!r}")
        text = text.replace(old, new, 1)

    # 1. File-static secondary mod shader cache store (keeps nvn_shaders.h ABI 100% unchanged).
    helper_block = '''
namespace {

struct ModShaderStore {
    std::mutex mu;
    bool open = false;
    std::string dir;
    std::string results;
    int resources_col = -1;
    std::unordered_map<std::string, std::pair<size_t, size_t>> lines;

    static std::string col_text(std::string_view line, int col) {
        size_t start = 0;
        for (int i = 0; i < col; i++) {
            size_t tab = line.find('\\t', start);
            if (tab == std::string_view::npos) return {};
            start = tab + 1;
        }
        size_t tab = line.find('\\t', start);
        return std::string(line.substr(start, tab == std::string_view::npos ? std::string_view::npos : tab - start));
    }

    static bool read_bytes(const std::string& p, std::string& out) {
        const int n = MultiByteToWideChar(CP_UTF8, 0, p.data(), static_cast<int>(p.size()), nullptr, 0);
        std::wstring wp(static_cast<size_t>(n > 0 ? n : 0), L'\\0');
        if (n > 0) MultiByteToWideChar(CP_UTF8, 0, p.data(), static_cast<int>(p.size()), wp.data(), n);
        std::ifstream f(std::filesystem::path(wp), std::ios::binary);
        if (!f) return false;
        std::ostringstream s;
        s << f.rdbuf();
        out = s.str();
        return true;
    }

    void open_configured() {
        std::lock_guard lk(mu);
        if (open) return;
        std::string cfg = nxrt::config_get_str("nvn", "mod_shader_cache", "mods/game/shaders/spirv");
        if (cfg.empty()) return;
        std::string text;
        if (!read_bytes(cfg + "/results.tsv", text)) return;
        int res_col = -1;
        bool header = true;
        size_t pos = 0;
        std::unordered_map<std::string, std::pair<size_t, size_t>> parsed;
        while (pos < text.size()) {
            size_t nl = text.find('\\n', pos);
            size_t next = nl == std::string::npos ? text.size() : nl + 1;
            size_t end = nl == std::string::npos ? text.size() : nl;
            if (end > pos && text[end - 1] == '\\r') end--;
            std::string_view line(text.data() + pos, end - pos);
            if (header) {
                header = false;
                int col = 0;
                for (size_t start = 0;; col++) {
                    size_t tab = line.find('\\t', start);
                    if (line.substr(start, tab == std::string_view::npos ? std::string_view::npos : tab - start) == "resources") {
                        res_col = col;
                        break;
                    }
                    if (tab == std::string_view::npos) break;
                    start = tab + 1;
                }
                if (res_col < 0) return;
            } else if (!line.empty()) {
                std::string hash(line.substr(0, line.find('\\t')));
                if (!hash.empty()) parsed.emplace(std::move(hash), std::make_pair(pos, end - pos));
            }
            pos = next;
        }
        results = std::move(text);
        resources_col = res_col;
        lines = std::move(parsed);
        dir = std::move(cfg);
        open = true;
        NXLOG_I("nvn", "mod shader cache %s: %zu records", dir.c_str(), lines.size());
    }

    bool lookup(const std::string& hash, std::string& record_out) {
        std::lock_guard lk(mu);
        if (!open) return false;
        auto it = lines.find(hash);
        if (it == lines.end()) return false;
        record_out = col_text(std::string_view(results.data() + it->second.first, it->second.second), resources_col);
        return true;
    }

    bool read_spv(const std::string& hash, std::string& out) {
        std::string d;
        {
            std::lock_guard lk(mu);
            if (!open) return false;
            d = dir;
        }
        return read_bytes(d + "/" + hash + ".spv", out);
    }
};

ModShaderStore& mod_shaders() {
    static ModShaderStore store;
    return store;
}

}  // namespace
'''

    replace(
        '// ---- the runtime cache ----------------------------------------------------------------------------------------------',
        helper_block + '\n// ---- the runtime cache ----------------------------------------------------------------------------------------------',
    )

    # Snapshot the mod index before the base preload starts.
    replace(
        '''    dir_ = dir;
    open_ = true;
    NXLOG_I("nvn", "shader cache %s: %zu records", dir.c_str(), lines_.size());
    pack_open();''',
        '''    dir_ = dir;
    open_ = true;
    NXLOG_I("nvn", "shader cache %s: %zu records", dir.c_str(), lines_.size());
    mod_shaders().open_configured();
    pack_open();''',
    )

    # On a cold miss, a mod module and its resources record must come from the same store.
    replace(
        '''    std::unique_ptr<Preloaded> pre = take_preloaded(hash);   // waits for a worker that is reading this file: one read, not two
    std::vector<uint32_t> words;''',
        '''    std::unique_ptr<Preloaded> pre = take_preloaded(hash);   // waits for the base preload if one is in flight
    std::string mod_record;
    std::vector<uint32_t> words;''',
    )
    replace(
        '''        if (!read_spv(hash, bytes) || bytes.empty() || bytes.size() % 4) {
            dump_missing_block(hash, code, control, code_size);
            return miss("no usable " + dir_ + "/" + hash + ".spv");
        }''',
        '''        if (!read_spv(hash, bytes) || bytes.empty() || bytes.size() % 4) {
            if (record_ptr || !mod_shaders().lookup(hash, mod_record) ||
                !mod_shaders().read_spv(hash, bytes) || bytes.empty() || bytes.size() % 4) {
                dump_missing_block(hash, code, control, code_size);
                return miss("no usable " + dir_ + "/" + hash + ".spv");
            }
            record_ptr = &mod_record;
        }''',
    )

    # Discard no data from existing installs. Ignore unfinished updates written by older,
    # potentially lossy runtimes and publish corrected updates under a distinct suffix.
    text = text.replace("preload.pack.new", "preload.pack.next")
    replace('fresh = widen(pack_path(dir_, ".new"))', 'fresh = widen(pack_path(dir_, ".next"))')
    replace('out = widen(pack_path(dir_, ".new"))', 'out = widen(pack_path(dir_, ".next"))')

    # Keep a receipt-pinned pack read-only when requested.
    replace(
        '''uint64_t fnv1a64(std::string_view s) {''',
        '''bool pack_writable() {
    static const bool on = nxrt::config_get_bool("nvn", "shader_pack_write", true);
    return on;
}

uint64_t fnv1a64(std::string_view s) {''',
    )
    replace(
        '''    if (GetFileAttributesW(fresh.c_str()) != INVALID_FILE_ATTRIBUTES && !MoveFileExW(fresh.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING))''',
        '''    if (pack_writable() && GetFileAttributesW(fresh.c_str()) != INVALID_FILE_ATTRIBUTES &&
        !MoveFileExW(fresh.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING))''',
    )

    # The preload order is a usage sample. It can omit valid base shaders and contain mod-only hashes.
    replace(
        '''    if (pack_enabled()) {
        size_t missing = 0;
        for (const std::string& h : pre_list_)
            if (!pack_.count(h)) missing++;''',
        '''    if (pack_enabled() && pack_writable()) {
        size_t missing = 0;
        for (const std::string& h : pre_list_)
            if (lines_.count(h) && !pack_.count(h) && file_mtime(dir_ + "/" + h + ".spv")) missing++;''',
    )
    replace(
        '''    std::vector<PackDiskEntry> idx;
    idx.reserve(pre_list_.size());
    std::unordered_set<std::string> seen;''',
        '''    std::vector<std::string> keys = pre_list_;
    keys.reserve(keys.size() + pack_.size());
    for (const auto& entry : pack_) keys.push_back(entry.first);
    // Retain cold entries in their original physical order after the hot sequence.
    std::sort(keys.begin() + pre_list_.size(), keys.end(), [this](const auto& a, const auto& b) {
        return pack_.at(a).offset < pack_.at(b).offset;
    });
    std::vector<PackDiskEntry> idx;
    idx.reserve(keys.size());
    std::unordered_set<std::string> seen;''',
    )
    replace(
        '''    for (const std::string& hash : pre_list_) {''',
        '''    for (const std::string& hash : keys) {''',
    )
    replace(
        '''            if (!read_at(pack_file_, it->second.offset, comp.data(), it->second.csize)) {
                skipped++;
                continue;
            }''',
        '''            if (!read_at(pack_file_, it->second.offset, comp.data(), it->second.csize)) {
                ok = false;
                break;
            }''',
    )
    replace(
        '''    ok = ok && cc && !idx.empty();''',
        '''    ok = ok && cc && reused == pack_.size() && compressed != 0;''',
    )

    return text


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("target", type=Path)
    args = cli.parse_args()
    args.target.write_text(patch(args.source.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
