"""Train an MKS1 next-character model on 1C BSL text."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from model1c import Model, SYMBOLS


def loss_for(model, rows):
    logits = model(rows[:, :-1])
    return F.cross_entropy(logits.reshape(-1, SYMBOLS), rows[:, 1:].reshape(-1), ignore_index=0)


@torch.no_grad()
def validation(model, rows):
    total = sum(loss_for(model, r) * (r[:, 1:] > 0).sum() for r in rows.split(128))
    return (total / (rows[:, 1:] > 0).sum()).item()


def main(args):
    out = args.out
    out.mkdir(exist_ok=True, parents=True)
    if (out / "train.json").exists():
        raise FileExistsError("Use a new run directory to preserve previous results")
    torch.manual_seed(args.seed)
    device = torch.device(args.device)
    data = np.load(args.data / "data.npz", allow_pickle=False)
    train = torch.as_tensor(data["train"], device=device, dtype=torch.long)
    val = torch.as_tensor(data["val"], device=device, dtype=torch.long)
    val_eval = val[: args.val_subset] if args.val_subset else val
    model = Model()
    if args.init:
        model.load_packed(args.init)
    model.to(device)

    def batch(n):
        return train[torch.randint(len(train), (n,), device=device)]

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, betas=(.9, .98), weight_decay=.02)
    train_loss = torch.zeros((), device=device)

    def step():
        opt.zero_grad(set_to_none=True)
        loss = loss_for(model, batch(args.batch))
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.)
        opt.step()
        train_loss.copy_(loss.detach())

    meta = dict(device=str(device), torch=torch.__version__, seed=args.seed, batch=args.batch,
                steps=args.steps, lr=args.lr,
                parameters=sum(p.numel() for p in model.parameters()), history=[])
    print({k: v for k, v in meta.items() if k != "history"}, flush=True)
    start = time.perf_counter()
    for _ in range(5):
        step()
    meta["setup_seconds"] = round(time.perf_counter() - start, 3)

    start = time.perf_counter()
    best = math.inf
    warmup = min(200, args.steps // 10)
    for i in range(1, args.steps + 1):
        frac = (i - warmup) / max(1, args.steps - warmup)
        scale = i / warmup if i <= warmup else .06 + .94 * .5 * (1 + math.cos(math.pi * frac))
        for g in opt.param_groups:
            g["lr"] = args.lr * scale
        step()
        if i in (1, 100, args.steps) or i % args.eval_every == 0:
            tl = train_loss.item()
            v = validation(model, val_eval)
            row = dict(step=i, loss=round(tl, 4), val=round(v, 4),
                       seconds=round(time.perf_counter() - start, 3))
            if not all(map(math.isfinite, (v, tl))):
                raise ValueError("Non-finite training loss")
            if v < best:
                best = v
                meta["best_step"] = i
                torch.save(model.state_dict(), out / "best.pt")
                model.export(out / "model.bin")
                meta["best_val"] = round(v, 4)
            print(row, flush=True)
            meta["history"].append(row)
    meta["training_seconds"] = round(time.perf_counter() - start, 3)
    meta["sha256"] = hashlib.sha256((out / "model.bin").read_bytes()).hexdigest()
    print({k: v for k, v in meta.items() if k != "history"}, flush=True)
    (out / "train.json").write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--init", type=Path)
    p.add_argument("--steps", type=int, default=6000)
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--lr", type=float, default=.003)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--eval-every", type=int, default=500)
    p.add_argument("--val-subset", type=int, default=8192)
    p.add_argument("--device", default="cpu")
    main(p.parse_args())
