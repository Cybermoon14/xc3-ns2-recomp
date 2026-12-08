"""Generate the UTF-8 settings catalog used by the native F1 window."""

import argparse
import json
from pathlib import Path
import re


LOCALES = ("en-US", "pt-BR", "zh-CN", "ja-JP", "es-ES")
FORMAT = re.compile(r"%%|%[+#0-9.]*(?:ll)?[dsufxX]")


def encode(text):
    return '"' + ''.join(chr(c) if 32 <= c < 127 and c not in (34, 92)
                         else f'\\{c:03o}' for c in text.encode("utf-8")) + '"'


def render(source):
    catalogs = {
        locale: json.loads((source / f"{locale}.json").read_text(encoding="utf-8"))
        for locale in LOCALES
    }
    english = catalogs["en-US"]
    for locale, catalog in catalogs.items():
        unknown = catalog.keys() - english.keys()
        if unknown:
            raise ValueError(f"{locale} has unrecognized messages: {sorted(unknown)}")
        for key, value in catalog.items():
            arguments = FORMAT.findall(key)
            if arguments and value.strip():
                if FORMAT.findall(value) != arguments or "%" in FORMAT.sub("", value):
                    raise ValueError(f"{locale} changes format arguments for {key!r}")
    rows = []
    for key, text in sorted(english.items()):
        messages = []
        for locale in LOCALES:
            translation = catalogs[locale].get(key, "")
            messages.append(encode(translation if translation.strip() else text))
        rows.append("    {" + encode(key) + ", {" + ", ".join(messages) + "}},")
    return """#pragma once
#include <algorithm>
#include <iterator>
#include <string_view>

namespace ouroboros::ui {
struct Message { std::string_view key; const char* words[5]; };
inline constexpr std::string_view locales[] = {"en-US","pt-BR","zh-CN","ja-JP","es-ES"};
inline constexpr Message messages[] = {
""" + "\n".join(rows) + """
};
inline const char* translate(std::string_view locale, const char* english) {
    const auto language = std::find(std::begin(locales), std::end(locales), locale);
    const auto index = language == std::end(locales) ? 0 : language - std::begin(locales);
    const auto message = std::lower_bound(std::begin(messages), std::end(messages), std::string_view(english),
        [](const Message& row, std::string_view key) { return row.key < key; });
    return message != std::end(messages) && message->key == english ? message->words[index] : english;
}
}
"""


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    args.destination.write_text(render(args.source), encoding="ascii", newline="\n")
