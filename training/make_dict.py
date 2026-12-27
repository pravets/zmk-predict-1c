"""Build a completion dictionary: platform/help entries plus names parsed from
your own 1C configuration (common modules and exported API methods).

Private configuration names stay local: do not commit dictionaries trained on
proprietary configurations to a public repository."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def variants_for(word: str) -> list[str]:
    low = word.lower()
    title = low[:1].upper() + low[1:]
    return list(dict.fromkeys([word, title, low, word.upper()]))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", type=Path, default=ROOT / "artifacts/dict_hbk/dict.json")
    ap.add_argument("--meta", type=Path, default=ROOT / "artifacts/meta_mods/dict_names.jsonl")
    ap.add_argument("--out", type=Path, default=ROOT / "artifacts/dict_custom")
    ap.add_argument("--kinds", default="commonModule,exportMethod")
    ap.add_argument("--max-methods", type=int, default=0, help="0 = all methods (for simulation only)")
    ap.add_argument("--max-new-methods", type=int, default=0,
                    help="keep top N unique methods not already present in platform dict")
    args = ap.parse_args()
    kinds = {k.strip() for k in args.kinds.split(",") if k.strip()}

    by_low = {}
    for e in json.loads(args.platform.read_text()):
        e.setdefault("variants", [[e["canonical"], e["count"]]])
        e.setdefault("corpus", False)
        by_low[e["low"]] = e

    recs = []
    for line in args.meta.open():
        r = json.loads(line)
        if r["kind"] in kinds:
            recs.append(r)
    if args.max_new_methods:
        seen = set()
        picked = []
        for r in sorted((r for r in recs if r["kind"] == "exportMethod"),
                        key=lambda r: -r.get("freq", 0)):
            if r["low"] in by_low or r["low"] in seen:
                continue
            seen.add(r["low"])
            picked.append(r)
            if len(picked) >= args.max_new_methods:
                break
        mods = [r for r in recs if r["kind"] == "commonModule"]
        recs = mods + picked
    elif args.max_methods:
        methods = sorted((r for r in recs if r["kind"] == "exportMethod"),
                         key=lambda r: -r.get("freq", 0))[: args.max_methods]
        mods = [r for r in recs if r["kind"] == "commonModule"]
        recs = mods + methods

    added = bumped = 0
    for r in recs:
        low = r["low"]
        e = by_low.get(low)
        is_top = r["kind"] == "commonModule"
        if e is None:
            by_low[low] = {
                "low": low, "canonical": r["name"], "count": max(1, r.get("freq", 1)),
                "tier": 2, "variants": [[v, max(1, r.get("freq", 1))] for v in variants_for(r["name"])],
                "corpus": False, "member": not is_top, "top": is_top,
            }
            added += 1
        else:
            vs = [v[0] for v in e["variants"]]
            for v in variants_for(r["name"]):
                if v not in vs:
                    vs.append(v)
            e["variants"] = [[v, e["count"]] for v in vs]
            if is_top:
                e["top"] = True
            else:
                e["member"] = True
            e["tier"] = max(e["tier"], 2)
            bumped += 1

    merged = sorted(by_low.values(), key=lambda e: -e["count"])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "dict.json").write_text(json.dumps(merged, ensure_ascii=False) + "\n")
    print(json.dumps({"entries": len(merged), "added": added, "bumped": bumped}))


if __name__ == "__main__":
    main()
