"""Corpus statistics for 1C BSL modules (ssl_3_1)."""
from __future__ import annotations

import collections
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus" / "ssl"


def norm(text: str) -> str:
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def bsl_files() -> list[Path]:
    return sorted(CORPUS.rglob("*.bsl"))


def main() -> None:
    files = bsl_files()
    chars = collections.Counter()
    total = 0
    file_hashes = collections.defaultdict(list)
    lines = 0
    line_seen = set()
    dup_lines = 0
    words = collections.Counter()
    ident_re = re.compile(r"[А-Яа-яЁёA-Za-z_][А-Яа-яЁёA-Za-z0-9_]*")
    for path in files:
        text = norm(path.read_text("utf8", "replace"))
        total += len(text)
        chars.update(text.lower())
        file_hashes[hashlib.sha256(text.encode()).hexdigest()].append(str(path.relative_to(CORPUS)))
        for line in text.split("\n"):
            lines += 1
            key = line.rstrip()
            if key in line_seen:
                dup_lines += 1
            else:
                line_seen.add(key)
            words.update(ident_re.findall(line))
    dups = {h: p for h, p in file_hashes.items() if len(p) > 1}
    acc = 0
    cover = {}
    for i, (ch, n) in enumerate(chars.most_common(), 1):
        acc += n
        cover[i] = acc / total
    out = {
        "files": len(files),
        "chars": total,
        "distinct_lower_chars": len(chars),
        "lines": lines,
        "duplicate_line_share": dup_lines / lines,
        "duplicate_file_groups": len(dups),
        "tokens": sum(words.values()),
        "distinct_tokens": len(words),
        "coverage": {str(k): round(cover[k], 5) for k in (40, 50, 60, 70, 80, 90, 100) if k in cover},
        "top_chars": [[ch, n] for ch, n in chars.most_common(120)],
        "top_tokens": words.most_common(60),
    }
    (ROOT / "artifacts").mkdir(exist_ok=True)
    (ROOT / "artifacts" / "corpus_stats.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k not in ("top_chars", "top_tokens")}, ensure_ascii=False, indent=1))
    print("chars:", "".join(ch if ch.isprintable() and ch != " " else {" ": "␣", "\n": "⏎", "\t": "→"}.get(ch, "?") for ch, _ in chars.most_common(120)))


if __name__ == "__main__":
    main()
