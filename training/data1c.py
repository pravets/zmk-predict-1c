"""Build train/val windows for the 1C model from the ssl_3_1 .bsl corpus."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from symbols1c import encode, pack_windows

ROOT = Path(__file__).resolve().parents[1]


def files(corpus: Path) -> list[Path]:
    return sorted(corpus.rglob("*.bsl"))


def norm(text: str) -> str:
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpus", type=Path, default=ROOT / "corpus" / "ssl")
    ap.add_argument("--out", type=Path, default=ROOT / "artifacts" / "data")
    ap.add_argument("--val-mod", type=int, default=20, help="1 out of N files goes to validation by content hash")
    ap.add_argument("--extra", action="append", default=[],
                    help="extra train-only stream 'path:repeat' (text file, whitespace-normalized)")
    args = ap.parse_args()

    train_rows, val_rows = [], []
    seen: dict[str, bool] = {}
    counts = {"files": 0, "train_files": 0, "val_files": 0, "train_windows": 0, "val_windows": 0,
              "dropped_chars": 0}
    for path in files(args.corpus):
        counts["files"] += 1
        text = norm(path.read_text("utf8", "replace"))
        digest = hashlib.sha256(text.encode()).hexdigest()
        if digest not in seen:
            seen[digest] = int(digest[:8], 16) % args.val_mod == 0
        is_val = seen[digest]
        ids = encode(text)
        rows = pack_windows(ids)
        if is_val:
            val_rows.append(rows)
            counts["val_files"] += 1
        else:
            train_rows.append(rows)
            counts["train_files"] += 1
    counts["extra_windows"] = 0
    for spec in args.extra:
        path_s, _, rep_s = spec.partition(":")
        repeat = int(rep_s or "1")
        ids = encode(norm(Path(path_s).read_text("utf8", "replace")))
        rows = pack_windows(ids)
        for _ in range(repeat):
            train_rows.append(rows)
        counts["extra_windows"] += len(rows) * repeat
    train = np.concatenate(train_rows)
    val = np.concatenate(val_rows)
    counts["train_windows"] = len(train)
    counts["val_windows"] = len(val)
    args.out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.out / "data.npz", train=train, val=val)
    (args.out / "meta.json").write_text(json.dumps(counts, indent=2) + "\n")
    print(json.dumps(counts, indent=2))
    print("train bytes", (args.out / "data.npz").stat().st_size)


if __name__ == "__main__":
    main()
