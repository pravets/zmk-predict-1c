"""Score the 1C model: top-1/top-3 next-character accuracy on held-out modules."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch

from model1c import Model
from symbols1c import BOS, CYR, DIGITS, ID_CHAR, LAT, PUNCT, SPACE, SYMBOLS, encode

CANDIDATES = torch.tensor(list(range(2, SYMBOLS)))  # no pad/BOS
GROUPS = {
    "all": None,
    "cyrillic": set(range(3, 3 + len(CYR))),
    "latin": set(range(3 + len(CYR), 3 + len(CYR) + len(LAT))),
    "digits": set(range(3 + len(CYR) + len(LAT), 3 + len(CYR) + len(LAT) + len(DIGITS))),
    "punct": set(range(3 + len(CYR) + len(LAT) + len(DIGITS), SYMBOLS)),
    "space": {SPACE},
}


def metrics(hit, mask):
    examples = hit[mask]
    n = int(examples.shape[0])
    if not n:
        return {"n": 0}
    hits1 = int(examples[:, 0].sum())
    hits3 = int(examples.any(1).sum())
    return dict(n=n, top1=round(100 * hits1 / n, 3), top3=round(100 * hits3 / n, 3))


@torch.inference_mode()
def score(model, rows, device, batch=128):
    candidates = CANDIDATES.to(device)
    hit_parts, target_rows = [], []
    for start in range(0, len(rows), batch):
        ids = torch.as_tensor(rows[start:start + batch], device=device, dtype=torch.long)
        scores = model(ids[:, :-1], emulate_kv=True)
        predictions = candidates[scores.index_select(-1, candidates).topk(3).indices]
        hit_parts.append((predictions == ids[:, 1:, None]).cpu().numpy())
        target_rows.append(ids[:, 1:].cpu().numpy())
    hit = np.concatenate(hit_parts)
    targets = np.concatenate(target_rows)
    valid = targets > 0
    result = {"all": metrics(hit, valid)}
    for name, ids in GROUPS.items():
        if ids is None:
            continue
        mask = valid & np.isin(targets, list(ids))
        result[name] = metrics(hit, mask)
    result["evaluated_symbols"] = int(valid.sum())
    return result


@torch.inference_mode()
def examples(model, device):
    samples = ["процеду", "если ", "конец", "сообщи", "справочник", "табли", "знач", "накл", "строка",
               "возврат ", "массив", "структур", "вызватьисключен", "истин", "неопредел"]
    out = {}
    for s in samples:
        ids = [BOS] + encode(s)[-63:]
        logits = model(torch.tensor([ids], device=device), emulate_kv=True)[0, -1]
        top = logits[CANDIDATES].topk(3).indices
        out[s] = "".join(ID_CHAR[int(CANDIDATES[i])] for i in top)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[1] / "artifacts" / "data")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--device", default="cpu")
    args = ap.parse_args()
    torch.set_float32_matmul_precision("highest")
    model = Model().load_packed(args.model).eval().to(args.device)
    val = np.load(args.data / "data.npz")["val"]
    result = {"model": str(args.model), "sha256": hashlib.sha256(args.model.read_bytes()).hexdigest(),
              "val_windows": int(len(val)), "metrics": score(model, val, args.device),
              "examples": examples(model, args.device)}
    print(json.dumps(result["metrics"], indent=1))
    print(json.dumps(result["examples"], ensure_ascii=False))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
