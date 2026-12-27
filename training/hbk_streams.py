"""Build extra training streams from the 1C Syntax Assistant extraction.

Outputs:
  artifacts/hbk/idents_stream.bsl  identifiers in pseudo-random token order
  artifacts/hbk/syntax_stream.bsl  syntax signatures, one per line
"""
from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hbk", type=Path, default=ROOT / "artifacts" / "hbk")
    args = ap.parse_args()
    hbk = args.hbk
    hbk.mkdir(parents=True, exist_ok=True)
    recs = json.loads((hbk / "identifiers.json").read_text())
    idents = [w.strip() for w in (hbk / "identifiers.txt").read_text().splitlines() if w.strip()]
    # token stream: shuffle deterministically so neighbours are unrelated identifiers
    rng = random.Random(1)
    rng.shuffle(idents)
    (hbk / "idents_stream.bsl").write_text("\n".join(idents) + "\n")

    syntax = []
    seen = set()
    for r in recs:
        s = (r.get("syntax") or "").strip()
        if not s or len(s) > 200:
            continue
        s = re.sub(r"\s+", " ", s)
        if s in seen or not re.search(r"[А-Яа-яA-Za-z]", s):
            continue
        seen.add(s)
        syntax.append(s)
    (hbk / "syntax_stream.bsl").write_text("\n".join(syntax) + "\n")
    print("idents:", len(idents), "chars:", sum(map(len, idents)) + len(idents))
    print("syntax:", len(syntax), "chars:", sum(map(len, syntax)) + len(syntax))


if __name__ == "__main__":
    main()
