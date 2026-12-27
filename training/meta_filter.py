"""Filter a parse_config.py output directory down to selected record kinds and
build a compact training corpus from it (no module texts needed).

Outputs:
  names.jsonl       all valid identifiers of the selected kinds (training)
  dict_names.jsonl  the subset usable by the firmware dictionary (4..36 chars)
  owners.json       owner -> methods index for those records
  corpus.txt        synthetic dot-access lines for training:
                    "ОбщийМодуль.Имя", "Имя.Метод", "Имя.Метод();"
  stats.json
"""
from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDENT_RE = re.compile(r"[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*\Z")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--kinds", default="commonModule,exportMethod")
    ap.add_argument("--dict-min-len", type=int, default=4)
    ap.add_argument("--dict-max-len", type=int, default=36)
    ap.add_argument("--min-freq", type=int, default=1)
    args = ap.parse_args()
    kinds = {k.strip() for k in args.kinds.split(",") if k.strip()}

    names = []
    rejected = collections.Counter()
    with (args.src / "names.jsonl").open() as fh:
        for line in fh:
            r = json.loads(line)
            if r["kind"] not in kinds:
                continue
            if not IDENT_RE.match(r["name"]):
                rejected["invalid"] += 1
                continue
            if r.get("freq", 0) < args.min_freq:
                rejected["freq"] += 1
                continue
            r["synonym"] = ""
            names.append(r)

    owners_all = json.loads((args.src / "owners.json").read_text())
    owners = {}
    for k, v in owners_all.items():
        o = {"kind": v.get("kind"), "ru_kind": v.get("ru_kind")}
        if v.get("methods"):
            o["methods"] = v["methods"]
        owners[k] = o

    args.out.mkdir(parents=True, exist_ok=True)
    names.sort(key=lambda r: (r["low"], r["kind"], r["owner"]))
    (args.out / "names.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in names) + "\n")

    def in_dict_window(r: dict) -> bool:
        return args.dict_min_len <= len(r["name"]) <= args.dict_max_len

    dict_names = [r for r in names if in_dict_window(r)]
    (args.out / "dict_names.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in dict_names) + "\n")
    (args.out / "owners.json").write_text(json.dumps(owners, ensure_ascii=False, indent=1) + "\n")

    corpus = []
    mods = sorted({r["name"] for r in names if r["kind"] == "commonModule"})
    by_owner = collections.defaultdict(list)
    for r in names:
        if r["kind"] == "exportMethod":
            by_owner[r["owner"]].append(r["name"])
    for m in mods:
        corpus.append(f"ОбщийМодуль.{m}")
        corpus.append(m)
        for meth in sorted(set(by_owner.get(f"ОбщийМодуль.{m}", []))):
            corpus.append(f"{m}.{meth}")
            corpus.append(f"{m}.{meth}();")
    (args.out / "corpus.txt").write_text("\n".join(dict.fromkeys(corpus)) + "\n")

    kinds_count = collections.Counter(r["kind"] for r in names)
    lows = {k: len({r["low"] for r in names if r["kind"] == k}) for k in sorted(kinds_count)}
    dict_lows = {k: len({r["low"] for r in dict_names if r["kind"] == k})
                 for k in sorted({r["kind"] for r in dict_names})}
    stats = {
        "records": len(names),
        "kinds": dict(kinds_count),
        "unique_low": lows,
        "dict_records": len(dict_names),
        "dict_unique_low": dict_lows,
        "long_names": sum(1 for r in names if len(r["name"]) > args.dict_max_len),
        "short_names": sum(1 for r in names if len(r["name"]) < args.dict_min_len),
        "rejected": dict(rejected),
        "modules": len(mods),
        "corpus_lines": len(dict.fromkeys(corpus)),
    }
    (args.out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(stats, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
