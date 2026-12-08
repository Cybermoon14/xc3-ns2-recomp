#!/usr/bin/env python3
"""Wire the R6 overlay into the pinned synthetic AOC RomFS builder."""
import argparse
from pathlib import Path


def patch(text):
    def replace(old,new):
        nonlocal text
        if text.count(old)!=1:
            raise ValueError(f"Expected one RomFS patch anchor: {old[:100]!r}")
        text=text.replace(old,new,1)

    text='#include "controller_prompts.h"\n'+text
    replace("kHeader, kTables, kZero, kFile, kBlob", "kHeader, kTables, kZero, kFile, kBlob, kPrompt")
    replace("    std::vector<Segment> segs;", "    std::vector<std::shared_ptr<const std::vector<uint8_t>>> prompt_blobs;\n    std::vector<Segment> segs;")
    replace("    // Entry offsets in the two tables (root first: its path is empty).", '''    // Tie the archive index and virtual tail to the same synthetic RomFS.
    struct PromptSegment { uint64_t original_size; size_t blob; };
    std::map<const Node*, PromptSegment> prompt_segments;
    if (!packaged) {
        for (const auto& ard_path : ouroboros::prompts::archive_paths(abs)) {
            const auto arh_path = ard_path.substr(0,ard_path.size()-1) + "h";
            const auto find = [&](const auto& path) {
                return std::find_if(files.begin(),files.end(),[&](const Node* f) { return f->path == path; });
            };
            const auto ai = find(ard_path);
            const auto hi = find(arh_path);
            if (ai == files.end() || hi == files.end()) continue;
            Node* a = *ai;
            Node* h = *hi;
            if (a->is_blob || h->is_blob) continue;
            const auto patch = ouroboros::prompts::load_archive(ard_path,a->host,h->host,a->size);
            if (!patch || patch->tail.empty() || patch->index.size() != h->size) continue;
            prompt_segments.emplace(a,PromptSegment{a->size,L.prompt_blobs.size()});
            a->size += patch->tail.size();
            L.prompt_blobs.emplace_back(patch, &patch->tail);
            prompt_segments.emplace(h,PromptSegment{0,L.prompt_blobs.size()});
            L.prompt_blobs.emplace_back(patch, &patch->index);
        }
    }

    // Entry offsets in the two tables (root first: its path is empty).''')
    replace('''        if (f->size > 0) {
            const Segment::Kind sk = f->is_blob ? Segment::Kind::kBlob : Segment::Kind::kFile;''','''        if (const auto hit = prompt_segments.find(f); hit != prompt_segments.end()) {
            const auto& p = hit->second;
            if (p.original_size)
                L.segs.push_back({img, p.original_size, Segment::Kind::kFile, f->src, idx});
            L.segs.push_back({img + p.original_size, f->size - p.original_size, Segment::Kind::kPrompt, p.blob, idx});
        } else if (f->size > 0) {
            const Segment::Kind sk = f->is_blob ? Segment::Kind::kBlob : Segment::Kind::kFile;''')
    replace('            case Segment::Kind::kBlob:\n                p_->note_read(g.file);','''            case Segment::Kind::kPrompt:
                p_->note_read(g.file);
                std::memcpy(out, L.prompt_blobs[g.src]->data() + within, n);
                break;
            case Segment::Kind::kBlob:
                p_->note_read(g.file);''')
    return text


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("target",type=Path)
    args=cli.parse_args()
    args.target.write_text(patch(args.source.read_text(encoding="utf-8")),encoding="utf-8",newline="\n")
