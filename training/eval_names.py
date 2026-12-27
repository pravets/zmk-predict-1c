"""Compare models on the private names corpus (cross-entropy per char)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))
from model1c import Model, SYMBOLS  # noqa: E402
from symbols1c import encode, pack_windows  # noqa: E402


def loss_of(model, text: str, max_rows: int = 4000) -> float:
    rows = pack_windows(encode(text))
    if len(rows) > max_rows:
        rng = np.random.default_rng(0)
        rows = rows[rng.choice(len(rows), max_rows, replace=False)]
    total = 0.0
    n = 0
    with torch.no_grad():
        for chunk in np.array_split(rows, max(1, len(rows) // 256)):
            chunk = torch.tensor(chunk, dtype=torch.long)
            logits = model(chunk[:, :-1])
            tgt = chunk[:, 1:]
            total += F.cross_entropy(logits.reshape(-1, SYMBOLS), tgt.reshape(-1),
                                     reduction="sum", ignore_index=0).item()
            n += int((tgt > 0).sum())
    return total / max(1, n)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", type=Path, required=True)
    ap.add_argument("--model", action="append", required=True)
    args = ap.parse_args()
    text = args.text.read_text("utf8", "replace")[:500_000]
    for spec in args.model:
        name, _, path = spec.partition("=")
        m = Model().load_packed(Path(path)).eval()
        print(f"{name:8s} loss/char = {loss_of(m, text):.4f}")


if __name__ == "__main__":
    main()
