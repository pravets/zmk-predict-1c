"""Offline simulation of completion offers on held-out BSL modules.

Sweeps the confidence threshold and records accuracy, harmless-offer rates and
typical wrong offers for later inspection.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import time
from collections import Counter
from pathlib import Path

import torch

import complete1c
from model1c import Model
from symbols1c import BOS, CHAR_ID, CYR, DIGITS, ID_CHAR, LAT, encode_with_case

ROOT = Path(__file__).resolve().parents[1]
WORD_SYMBOLS = (
    set(range(CHAR_ID[CYR[0]], CHAR_ID[LAT[-1]] + 1))
    | set(range(CHAR_ID[DIGITS[0]], CHAR_ID[DIGITS[-1]] + 1))
    | {CHAR_ID["_"]}
)
THRESHOLDS = [round(0.40 + 0.05 * i, 2) for i in range(11)]
LAST_CONTEXT_POS = 62
CASE_AWARE = False
SHORTEST_FIRST = False
DIVERGE = None


class Scorer:
    """Score completions against a precomputed log-probability row."""

    def __init__(self, model: Model, row: list[int], logp: list[list[float]], anchor: int):
        self.model = model
        self.row = row
        self.logp = logp
        self.anchor = anchor

    def __call__(self, continuation: list[int]):
        length = len(continuation)
        if self.row[self.anchor + 1:self.anchor + 1 + length] == continuation:
            if self.anchor + length <= LAST_CONTEXT_POS:
                return self.logp[self.anchor + length]
        seq = self.row[:self.anchor + 1] + continuation
        if len(seq) > 63:
            return None
        with torch.no_grad():
            logits = self.model(torch.tensor([seq]))[0, -1]
        return logits.log_softmax(-1).tolist()


def val_paths(corpus: Path, val_mod: int = 20):
    paths = []
    for path in sorted(corpus.rglob("*.bsl")):
        text = path.read_text("utf8", "replace").lstrip("\ufeff")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        digest = hashlib.sha256(text.encode()).hexdigest()
        if int(digest[:8], 16) % val_mod == 0:
            paths.append(path)
    return paths


def process_file(model: Model, path: Path, stats: Counter, reasons: Counter, records: list):
    ids, upper = encode_with_case(path.read_text("utf8", "replace"))
    chunk_len = 63
    chunks = [
        (ids[i:i + chunk_len], upper[i:i + chunk_len])
        for i in range(0, len(ids), chunk_len)
    ]
    chunks = [(c, u) for c, u in chunks if c]
    if not chunks:
        return
    rows = [[BOS] + ids for ids, _ in chunks]
    width = max(len(row) for row in rows)
    tensor = torch.zeros((len(rows), width), dtype=torch.long)
    for i, row in enumerate(rows):
        tensor[i, :len(row)] = torch.tensor(row)
    with torch.no_grad():
        logits = model(tensor[:, :width])

    for i, ((ids, upper), row) in enumerate(zip(chunks, rows)):
        logp = logits[i, :len(row) - 1].log_softmax(-1).tolist()
        end_of_file = len(ids)
        pos = 0
        while pos < end_of_file:
            if ids[pos] not in WORD_SYMBOLS:
                pos += 1
                continue
            start = pos
            while pos < end_of_file and ids[pos] in WORD_SYMBOLS:
                pos += 1
            end = pos
            if start == 0 or end == end_of_file or end - start < 4:
                continue
            low_word = "".join(ID_CHAR[s] for s in ids[start:end])
            raw_word = "".join(
                ID_CHAR[ids[p]].upper() if upper[p] else ID_CHAR[ids[p]]
                for p in range(start, end)
            )
            word_len = len(low_word)
            for k in range(3, min(complete1c.PREFIX_MAX, word_len - 1) + 1):
                anchor = start + k
                if anchor > LAST_CONTEXT_POS or anchor >= len(logp):
                    stats["skipped_context"] += 1
                    continue
                prefix = raw_word[:k]
                suffix, confidence, reason = complete1c.complete(
                    prefix,
                    Scorer(model, row, logp, anchor),
                    case_match=CASE_AWARE,
                    prefer_shortest=SHORTEST_FIRST,
                    diverge_conf=DIVERGE,
                )
                stats["prefixes"] += 1
                reasons[reason] += 1
                records.append((
                    prefix,
                    low_word[k:],
                    raw_word[k:],
                    suffix,
                    round(confidence, 3),
                    reason,
                    complete1c._DICT.candidate_count(prefix),
                ))


def wrong_kind(prefix: str, actual_low: str, offered_low: str) -> str:
    dictionary = complete1c._DICT
    base = prefix.lower()
    actual = dictionary.index(base + actual_low) is not None
    offered = dictionary.index(base + offered_low) is not None
    if actual and offered:
        if offered_low.startswith(actual_low) or actual_low.startswith(offered_low):
            return "extension-conflict"
        return "sibling-token"
    if not actual:
        return "actual-not-in-dict"
    return "other"


def main():
    global CASE_AWARE, SHORTEST_FIRST, DIVERGE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus" / "ssl")
    parser.add_argument("--model", type=Path, default=ROOT / "artifacts" / "run1" / "model.bin")
    parser.add_argument("--dict", type=Path, default=ROOT / "artifacts" / "dict" / "dict.json")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "step3")
    parser.add_argument("--limit", type=int, default=0, help="number of val files (0 = all)")
    parser.add_argument("--every", type=int, default=1, help="take every Nth validation file")
    parser.add_argument("--case-aware", action="store_true")
    parser.add_argument("--max-options", type=int, default=40)
    parser.add_argument("--prefer-shortest", action="store_true")
    parser.add_argument("--diverge-conf", type=float, default=None)
    args = parser.parse_args()

    CASE_AWARE = args.case_aware
    SHORTEST_FIRST = args.prefer_shortest
    DIVERGE = args.diverge_conf
    complete1c.MAX_OPTIONS = args.max_options
    complete1c.load(args.dict)
    model = Model().load_packed(args.model).eval()

    paths = val_paths(args.corpus)[::args.every]
    if args.limit:
        paths = paths[:args.limit]
    stats: Counter = Counter()
    reasons: Counter = Counter()
    records: list = []
    started = time.perf_counter()
    for index, path in enumerate(paths, 1):
        process_file(model, path, stats, reasons, records)
        if index % 10 == 0:
            print(
                f"{index}/{len(paths)} files, {stats['prefixes']} prefixes, "
                f"{time.perf_counter() - started:.1f}s",
                flush=True,
            )

    summary = {
        "model": str(args.model),
        "dict": str(args.dict),
        "files": len(paths),
        "case_aware": CASE_AWARE,
        "prefixes": stats["prefixes"],
        "reasons": dict(reasons),
        "thresholds": [],
    }
    for threshold in THRESHOLDS:
        kinds: Counter = Counter()
        offers = exact = ci_match = harmless = saved = 0
        for prefix, actual_low, actual_raw, suffix, confidence, _reason, _cands in records:
            if not suffix or confidence < threshold:
                continue
            offers += 1
            correct_ci = suffix.lower() == actual_low
            correct_exact = suffix == actual_raw
            safe = actual_low.startswith(suffix.lower())
            exact += correct_exact
            ci_match += correct_ci
            harmless += safe
            if correct_exact:
                saved += len(actual_low)
            if not safe:
                kinds[wrong_kind(prefix, actual_low, suffix.lower())] += 1
            elif not correct_exact and not correct_ci:
                kinds["case-mismatch"] += 1
        total_records = len(records)
        summary["thresholds"].append({
            "threshold": threshold,
            "offers": offers,
            "correct": exact,
            "correct_ci": ci_match,
            "harmless": harmless,
            "precision": round(100 * exact / offers, 2) if offers else 0.0,
            "precision_harmless": round(100 * harmless / offers, 2) if offers else 0.0,
            "precision_ci": round(100 * ci_match / offers, 2) if offers else 0.0,
            "coverage": round(100 * offers / total_records, 3) if total_records else 0.0,
            "keystrokes_saved": saved,
            "wrong_kinds": dict(kinds),
        })
    summary["seconds"] = round(time.perf_counter() - started, 1)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "simulation.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + "\n"
    )

    threshold = 0.8
    buckets: dict[str, list] = collections.defaultdict(list)
    seen = set()
    for prefix, actual_low, actual_raw, suffix, confidence, _reason, _cands in records:
        if not suffix or confidence < threshold:
            continue
        key = (prefix, actual_low)
        if key in seen:
            continue
        if suffix == actual_raw:
            bucket = "correct"
            entry = {
                "typed": prefix,
                "offered": suffix,
                "word": prefix + actual_raw,
                "conf": confidence,
            }
            limit = 25
        else:
            kind = (
                "case-mismatch"
                if suffix.lower() == actual_low
                else wrong_kind(prefix, actual_low, suffix.lower())
            )
            bucket = "wrong:" + kind
            entry = {
                "typed": prefix,
                "offered": suffix,
                "offered_word": prefix + suffix,
                "actual_word": prefix + actual_raw,
                "conf": confidence,
            }
            limit = 10
        if len(buckets[bucket]) < limit:
            buckets[bucket].append(entry)
            seen.add(key)
        if sum(len(items) for items in buckets.values()) >= 60:
            break
    (args.out / "samples.json").write_text(
        json.dumps(
            {"threshold": threshold, "case_aware": CASE_AWARE, "buckets": dict(buckets)},
            ensure_ascii=False,
            indent=1,
        ) + "\n"
    )
    print(json.dumps(
        {k: v for k, v in summary.items() if k != "thresholds"},
        ensure_ascii=False,
        indent=1,
    ))
    for row in summary["thresholds"]:
        print(row)


if __name__ == "__main__":
    main()
