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

bool mod_vs_zprepass_align_enabled() {
    static const bool on = nxrt::config_get_bool("nvn", "mod_vs_zprepass_align", true);
    return on;
}

// Align Switch 1 NVN1 mod vertex shader gl_Position dot-product FMA order ((x, y, z, w) -> (y, x, z, w))
// to match XC3 Switch 2 NVN2 Z-prepass (e.g. dd7552fe43e1c68d) for bit-exact VK_COMPARE_OP_EQUAL depth.
// In-place operand swap only; preserves word count, SSA IDs, NoContraction, and is idempotent.
size_t align_nvn1_mod_vs_glpos(std::vector<uint32_t>& words) {
    if (words.size() < 5 || words[0] != 0x07230203u) return 0;

    constexpr uint32_t kOpName = 5, kOpMemberName = 6;
    constexpr uint32_t kOpExtInstImport = 11, kOpExtInst = 12, kOpEntryPoint = 15;
    constexpr uint32_t kOpTypePointer = 32, kOpConstant = 43;
    constexpr uint32_t kOpVariable = 59, kOpLoad = 61, kOpStore = 62, kOpAccessChain = 65;
    constexpr uint32_t kOpDecorate = 71, kOpMemberDecorate = 72;
    constexpr uint32_t kOpFAdd = 129, kOpFMul = 133;
    constexpr uint32_t kStorageInput = 1, kStorageUniform = 2, kStorageOutput = 3;
    constexpr uint32_t kGlslFma = 50;

    struct Inst {
        size_t off;
        uint32_t op;
        uint32_t wc;
    };
    std::vector<Inst> insts;
    insts.reserve(words.size() / 4);
    for (size_t pos = 5; pos < words.size();) {
        const uint32_t wc = words[pos] >> 16;
        const uint32_t op = words[pos] & 0xFFFFu;
        if (wc == 0 || pos + wc > words.size()) return 0;
        insts.push_back({pos, op, wc});
        pos += wc;
    }

    auto op_word = [&](const Inst& in, uint32_t i) -> uint32_t { return words[in.off + 1 + i]; };

    bool is_vertex = false;
    std::unordered_set<uint32_t> glsl_ext, pos_types, pos_vars, input_vars, uniform_vars;
    std::unordered_map<uint32_t, std::pair<uint32_t, uint32_t>> ptrs;
    std::unordered_map<uint32_t, uint32_t> int_consts;

    for (const Inst& in : insts) {
        const uint32_t nops = in.wc - 1;
        if (in.op == kOpEntryPoint && nops >= 1 && op_word(in, 0) == 0u) {
            is_vertex = true;
        } else if (in.op == kOpExtInstImport && nops >= 2) {
            std::string name;
            for (uint32_t i = 1; i < nops; ++i) {
                const uint32_t w = op_word(in, i);
                for (int b = 0; b < 4; ++b) {
                    const char ch = static_cast<char>((w >> (8 * b)) & 0xFFu);
                    if (ch == '\\0') { i = nops; break; }
                    name.push_back(ch);
                }
            }
            if (name == "GLSL.std.450") glsl_ext.insert(op_word(in, 0));
        } else if (in.op == kOpMemberDecorate && nops >= 4 &&
                   op_word(in, 1) == 0u && op_word(in, 2) == 11u && op_word(in, 3) == 0u) {
            pos_types.insert(op_word(in, 0));
        } else if (in.op == kOpTypePointer && nops >= 3) {
            ptrs[op_word(in, 0)] = {op_word(in, 1), op_word(in, 2)};
        } else if (in.op == kOpVariable && nops >= 3) {
            const uint32_t sc = op_word(in, 2);
            if (sc == kStorageOutput) {
                auto it = ptrs.find(op_word(in, 0));
                if (it != ptrs.end() && pos_types.count(it->second.second)) pos_vars.insert(op_word(in, 1));
            } else if (sc == kStorageInput) {
                input_vars.insert(op_word(in, 1));
            } else if (sc == kStorageUniform) {
                uniform_vars.insert(op_word(in, 1));
            }
        } else if (in.op == kOpConstant && nops == 3) {
            int_consts[op_word(in, 1)] = op_word(in, 2);
        }
    }
    if (!is_vertex || glsl_ext.empty() || pos_vars.empty()) return 0;

    std::unordered_map<uint32_t, size_t> def_i;
    std::unordered_map<uint32_t, uint32_t> uses;
    std::unordered_map<uint32_t, std::vector<std::pair<size_t, uint32_t>>> stores;
    struct AccessChainInfo { uint32_t base; std::vector<uint32_t> idxs; };
    std::unordered_map<uint32_t, AccessChainInfo> acs;

    for (size_t idx = 0; idx < insts.size(); ++idx) {
        const Inst& in = insts[idx];
        const uint32_t nops = in.wc - 1;
        if (in.op == kOpName || in.op == kOpMemberName || in.op == kOpDecorate ||
            in.op == kOpMemberDecorate || in.op == kOpEntryPoint)
            continue;
        if ((in.op == kOpLoad || in.op == kOpAccessChain || in.op == kOpFMul ||
             in.op == kOpFAdd || in.op == kOpExtInst || in.op == kOpVariable) && nops >= 2) {
            def_i[op_word(in, 1)] = idx;
            const uint32_t start = (in.op == kOpExtInst) ? 4u : 2u;
            for (uint32_t i = start; i < nops; ++i) ++uses[op_word(in, i)];
            if (in.op == kOpAccessChain && nops >= 4) {
                AccessChainInfo info;
                info.base = op_word(in, 2);
                info.idxs.reserve(nops - 3);
                for (uint32_t i = 3; i < nops; ++i) info.idxs.push_back(op_word(in, i));
                acs.emplace(op_word(in, 1), std::move(info));
            }
        } else if (in.op == kOpStore && nops >= 2) {
            stores[op_word(in, 0)].push_back({idx, op_word(in, 1)});
            ++uses[op_word(in, 0)];
            ++uses[op_word(in, 1)];
        } else {
            for (uint32_t i = 0; i < nops; ++i) ++uses[op_word(in, i)];
        }
    }

    auto get_const = [&](uint32_t id, uint32_t& out) -> bool {
        auto it = int_consts.find(id);
        if (it == int_consts.end()) return false;
        out = it->second;
        return true;
    };

    std::unordered_map<uint32_t, std::pair<uint32_t, uint32_t>> in_comp_var;
    for (const auto& [ptr, sl] : stores) {
        if (sl.size() != 1) continue;
        auto di = def_i.find(sl[0].second);
        if (di == def_i.end()) continue;
        const Inst& vin = insts[di->second];
        if (vin.op == kOpLoad && vin.wc >= 4) {
            auto ac = acs.find(op_word(vin, 2));
            if (ac != acs.end() && input_vars.count(ac->second.base) && ac->second.idxs.size() == 1) {
                uint32_t c = 0;
                if (get_const(ac->second.idxs[0], c) && (c == 0u || c == 1u))
                    in_comp_var[ptr] = {ac->second.base, c};
            }
        }
    }

    struct OperandTag {
        int kind = 0;  // 1 = ubo, 2 = input
        uint32_t base = 0;
        std::vector<uint32_t> prefix;
        uint32_t comp = 0;
        bool same_source(const OperandTag& o) const {
            return kind != 0 && kind == o.kind && base == o.base && prefix == o.prefix;
        }
    };

    auto operand_tag = [&](uint32_t val_id) -> OperandTag {
        auto di = def_i.find(val_id);
        if (di == def_i.end()) return {};
        const Inst& in = insts[di->second];
        if (in.op != kOpLoad || in.wc < 4) return {};
        const uint32_t ptr = op_word(in, 2);
        auto ac = acs.find(ptr);
        if (ac != acs.end()) {
            const auto& info = ac->second;
            if (uniform_vars.count(info.base) && info.idxs.size() >= 2) {
                uint32_t c = 0;
                if (get_const(info.idxs.back(), c) && (c == 0u || c == 1u)) {
                    OperandTag t;
                    t.kind = 1;
                    t.base = info.base;
                    t.comp = c;
                    t.prefix.reserve(info.idxs.size() - 1);
                    for (size_t i = 0; i + 1 < info.idxs.size(); ++i) {
                        uint32_t cv = 0;
                        t.prefix.push_back(get_const(info.idxs[i], cv) ? cv : info.idxs[i]);
                    }
                    return t;
                }
            }
            if (input_vars.count(info.base) && info.idxs.size() == 1) {
                uint32_t c = 0;
                if (get_const(info.idxs[0], c) && (c == 0u || c == 1u))
                    return OperandTag{2, info.base, {}, c};
            }
        }
        auto iv = in_comp_var.find(ptr);
        if (iv != in_comp_var.end()) return OperandTag{2, iv->second.first, {}, iv->second.second};
        return {};
    };

    std::vector<uint32_t> stack;
    for (const auto& [aid, info] : acs) {
        if (!pos_vars.count(info.base) || info.idxs.size() != 2) continue;
        uint32_t m0 = 0, comp = 0;
        if (get_const(info.idxs[0], m0) && m0 == 0u && get_const(info.idxs[1], comp) && comp <= 3u) {
            auto st = stores.find(aid);
            if (st != stores.end())
                for (const auto& entry : st->second) stack.push_back(entry.second);
        }
    }

    struct PendingSwap {
        size_t mul_off;
        size_t fma_off;
        uint32_t a0, b0, a1, b1;
    };
    std::vector<PendingSwap> pending;
    std::unordered_set<uint32_t> visited, swapped;
    while (!stack.empty()) {
        const uint32_t vid = stack.back();
        stack.pop_back();
        if (!visited.insert(vid).second) continue;
        auto di = def_i.find(vid);
        if (di == def_i.end()) continue;
        const size_t idx = di->second;
        const Inst& in = insts[idx];
        const uint32_t nops = in.wc - 1;
        if (in.op == kOpLoad && nops >= 3) {
            auto st = stores.find(op_word(in, 2));
            if (st != stores.end() && st->second.size() == 1 && st->second[0].first < idx)
                stack.push_back(st->second[0].second);
        } else if ((in.op == kOpFAdd || in.op == kOpFMul) && nops >= 4) {
            stack.push_back(op_word(in, 2));
            stack.push_back(op_word(in, 3));
        } else if (in.op == kOpExtInst && nops >= 7 && glsl_ext.count(op_word(in, 2)) && op_word(in, 3) == kGlslFma) {
            const uint32_t a1 = op_word(in, 4), b1 = op_word(in, 5), acc = op_word(in, 6);
            stack.push_back(a1);
            stack.push_back(b1);
            stack.push_back(acc);
            auto mi_it = def_i.find(acc);
            auto use_it = uses.find(acc);
            if (mi_it != def_i.end() && !swapped.count(acc) && use_it != uses.end() && use_it->second == 1u) {
                const size_t mi = mi_it->second;
                const Inst& min = insts[mi];
                auto da1 = def_i.find(a1), db1 = def_i.find(b1);
                if (min.op == kOpFMul && min.wc >= 5 && mi < idx &&
                    da1 != def_i.end() && da1->second < mi && db1 != def_i.end() && db1->second < mi) {
                    const uint32_t a0 = op_word(min, 2), b0 = op_word(min, 3);
                    OperandTag t0 = operand_tag(a0);
                    if (t0.kind == 0) t0 = operand_tag(b0);
                    OperandTag t1 = operand_tag(a1);
                    if (t1.kind == 0) t1 = operand_tag(b1);
                    if (t0.same_source(t1) && t0.comp == 0u && t1.comp == 1u) {
                        pending.push_back({min.off, in.off, a0, b0, a1, b1});
                        swapped.insert(acc);
                    }
                }
            }
        }
    }
    for (const PendingSwap& ps : pending) {
        words[ps.mul_off + 3] = ps.a1;
        words[ps.mul_off + 4] = ps.b1;
        words[ps.fma_off + 5] = ps.a0;
        words[ps.fma_off + 6] = ps.b0;
    }
    return swapped.size();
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
    bool from_mod = false;
    std::vector<uint32_t> words;''',
    )
    replace(
        '''        if (!read_spv(hash, bytes) || bytes.empty() || bytes.size() % 4) {
            dump_missing_block(hash, code, control, code_size);
            return miss("no usable " + dir_ + "/" + hash + ".spv");
        }
        words.resize(bytes.size() / 4);
        std::memcpy(words.data(), bytes.data(), bytes.size());''',
        '''        if (!read_spv(hash, bytes) || bytes.empty() || bytes.size() % 4) {
            if (record_ptr || !mod_shaders().lookup(hash, mod_record) ||
                !mod_shaders().read_spv(hash, bytes) || bytes.empty() || bytes.size() % 4) {
                dump_missing_block(hash, code, control, code_size);
                return miss("no usable " + dir_ + "/" + hash + ".spv");
            }
            record_ptr = &mod_record;
            from_mod = true;
        }
        words.resize(bytes.size() / 4);
        std::memcpy(words.data(), bytes.data(), bytes.size());
        if (from_mod && !read_control(control).nvn2 && mod_vs_zprepass_align_enabled()) {
            const size_t swaps = align_nvn1_mod_vs_glpos(words);
            if (swaps > 0)
                NXLOG_I("nvn", "aligned Switch 1 mod VS %s gl_Position FMA order (%zu swaps) for NVN2 Z-prepass invariance",
                        hash.c_str(), swaps);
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
