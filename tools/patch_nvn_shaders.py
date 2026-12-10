#!/usr/bin/env python3
"""Patch NXRT's nvn_shaders.cpp so ShaderCache loads a secondary mod shader cache without altering the base pack."""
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

    # 2. Initialize mod_shaders() whenever ShaderCache opens (or as fallback if primary cache failed/already opened).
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

    # 3. Fallback read_spv -> mod_shaders().read_spv when primary pack & dir lack hash.spv
    replace(
        '''    pre_from_files_.fetch_add(1, std::memory_order_relaxed);
    return read_file(dir_ + "/" + hash + ".spv", out);''',
        '''    pre_from_files_.fetch_add(1, std::memory_order_relaxed);
    if (read_file(dir_ + "/" + hash + ".spv", out)) return true;
    return mod_shaders().read_spv(hash, out);''',
    )

    # 4. In ShaderCache::find(), fall back to mod_shaders().lookup() if hash is absent from primary lines_
    replace(
        '''            if (auto ln = lines_.find(hash); ln != lines_.end()) {
                record = column_text(std::string_view(results_.data() + ln->second.first, ln->second.second), resources_col_);
                have_record = true;
            }''',
        '''            if (auto ln = lines_.find(hash); ln != lines_.end()) {
                record = column_text(std::string_view(results_.data() + ln->second.first, ln->second.second), resources_col_);
                have_record = true;
            } else {
                have_record = mod_shaders().lookup(hash, record);
            }''',
    )

    return text


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("target", type=Path)
    args = cli.parse_args()
    args.target.write_text(patch(args.source.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
