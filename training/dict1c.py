"""Build the 1C completion dictionary from the training part of the corpus."""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import struct
from pathlib import Path

from symbols1c import CHAR_ID, SPACE

ROOT = Path(__file__).resolve().parents[1]
TOKEN_RE = re.compile(r"[А-Яа-яЁёA-Za-z_][А-Яа-яЁёA-Za-z0-9_]*")


def val_files(entries: list[Path], val_mod: int = 20):
    seen = {}
    for path in entries:
        text = path.read_text("utf8", "replace")
        if text.startswith("\ufeff"):
            text = text[1:]
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        digest = hashlib.sha256(text.encode()).hexdigest()
        if digest not in seen:
            seen[digest] = int(digest[:8], 16) % val_mod == 0
        yield path, seen[digest]


def tier_of(count: int) -> int:
    return sum(count >= n for n in (250, 1000, 4000))


def build(corpus: Path, limit: int):
    forms: collections.Counter[str] = collections.Counter()  # lowercase -> count
    display: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for path, is_val in val_files(sorted(corpus.rglob("*.bsl"))):
        if is_val:
            continue
        for token in TOKEN_RE.findall(path.read_text("utf8", "replace")):
            low = token.lower()
            if not 4 <= len(low) <= 32:
                continue
            if not set(low) <= set(CHAR_ID):
                continue
            forms[low] += 1
            display[low][token] += 1
    ranked = forms.most_common(limit)
    entries = []
    for low, count in ranked:
        if count < 2:
            break
        forms_for_low = display[low]
        canonical = forms_for_low.most_common(1)[0][0]
        variants = [[form, n] for form, n in forms_for_low.most_common(6)]
        entries.append({"low": low, "canonical": canonical, "count": count,
                        "tier": tier_of(count), "variants": variants})
    return entries


def pack_estimate(entries: list[dict]) -> bytes:
    """Front-coded lowercase list with 2-bit tiers; rough analogue of RUK2 packing."""
    alphabet = "".join(sorted({c for e in entries for c in e["low"]}))
    index = {c: i for i, c in enumerate(alphabet)}
    bits = size = 0

    def put(value: int, width: int) -> None:
        nonlocal bits, size
        bits |= value << size
        size += width

    previous = ""
    for e in sorted(entries, key=lambda e: e["low"]):
        word = e["low"]
        shared = 0
        for a, b in zip(previous, word):
            if a != b:
                break
            shared += 1
        tail = word[shared:]
        put(shared, 5)
        put(len(tail) - 1, 5)
        put(e["tier"], 2)
        for ch in tail:
            put(index[ch], 7)
        previous = word
    return bits.to_bytes((size + 7) // 8, "little")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpus", type=Path, default=ROOT / "corpus" / "ssl")
    ap.add_argument("--out", type=Path, default=ROOT / "artifacts" / "dict")
    ap.add_argument("--limit", type=int, default=15000)
    args = ap.parse_args()
    entries = build(args.corpus, args.limit)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "dict.json").write_text(json.dumps(entries, ensure_ascii=False) + "\n")
    blob = pack_estimate(entries)
    (args.out / "dict_estimate.bin").write_bytes(blob)
    tiers = collections.Counter(e["tier"] for e in entries)
    stats = {
        "entries": len(entries),
        "tiers": dict(sorted(tiers.items())),
        "packed_bytes": len(blob),
        "sha256_dict_json": hashlib.sha256((args.out / "dict.json").read_bytes()).hexdigest(),
        "top": entries[:20],
    }
    print(json.dumps(stats, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
