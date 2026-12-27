"""Parity test of the sliding-window firmware path (predict.c) vs Python.

Build the C harness first: see firmware/test_host.py header.
"""
from __future__ import annotations

import argparse
import random
import subprocess
import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))
import complete1c
from model1c import Model
from symbols1c import ID_CHAR, encode_with_case

BIN = ROOT / "firmware" / "test_host"
KEEP = 32
WINDOW_MAX = 64 - 20
WORD = set(range(3, 62)) | set(range(62, 72)) | {88}
model = None


def simulate_window(seq: list[int]) -> list[int]:
    hist: list[int] = []
    for sym in seq:
        if 1 + len(hist) >= WINDOW_MAX:
            hist = hist[-KEEP:]
        hist.append(sym)
    return [1] + hist


def main():
    global model, BIN
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dict", type=Path, default=ROOT / "artifacts" / "dict_hbk" / "dict.json")
    ap.add_argument("--model", type=Path, default=ROOT / "artifacts" / "run2" / "model.bin")
    ap.add_argument("--corpus", type=Path, default=ROOT / "corpus" / "ssl")
    ap.add_argument("--bin", type=Path, default=BIN)
    ap.add_argument("--limit", type=int, default=12000)
    args = ap.parse_args()
    BIN = args.bin
    complete1c.load(args.dict, limit=args.limit)
    model = Model().load_packed(args.model).eval()
    rng = random.Random(11)
    files = sorted(args.corpus.rglob("*.bsl"))
    rng.shuffle(files)
    cases = bad = 0
    for path in files[:60]:
        text = path.read_text("utf8", "replace")
        if text.startswith("\ufeff"):
            text = text[1:]
        ids, upper = encode_with_case(text)
        for _ in range(3):
            if len(ids) < 120:
                break
            end = rng.randrange(70, min(len(ids), 220))
            if ids[end - 1] not in WORD:
                continue
            seq = ids[:end]
            up = upper[:end]
            j = end
            while j > 0 and seq[j - 1] in WORD:
                j -= 1
            k = end - j
            if not 3 <= k <= 32:
                continue
            prefix_ids = seq[j:end]
            prefix = "".join(
                ID_CHAR[s].upper() if up[j + i] else ID_CHAR[s] for i, s in enumerate(prefix_ids)
            )
            prefix_upper = sum((1 << i) for i in range(k) if up[j + i])
            window = simulate_window(seq)
            after_dot = j > 0 and seq[j - 1] == complete1c.CHAR_ID["."]

            def scores_fn(chain, window=window):
                row = window + chain
                if len(row) > 64:
                    return None
                row = row + [0] * (64 - len(row))
                with torch.no_grad():
                    logits = model(torch.tensor([row]))[0]
                return logits[len(window) + len(chain) - 1].log_softmax(-1).tolist()

            os_id = 1 if 3 <= prefix_ids[0] <= 35 else 0
            suffix, conf, reason = complete1c.complete(prefix, scores_fn, threshold=None,
                                                       case_match=True, prefer_shortest=True,
                                                       diverge_conf=0.95, after_dot=after_dot,
                                                       os_layout=os_id)
            if suffix and conf < 0.80:
                suffix = ""
            py_syms, py_up = [], 0
            for i, ch in enumerate(suffix):
                py_syms.append(complete1c.CHAR_ID.get(ch.lower(), 0))
                if ch != ch.lower():
                    py_up |= 1 << i
            text_in = (f"{os_id} {k} {prefix_upper} {int(after_dot)}\n"
                       + " ".join(map(str, seq)) + "\n")
            out = subprocess.run([str(BIN)], input=text_in, capture_output=True, text=True,
                                 check=True).stdout.split("|")
            nums = [int(x) for x in out[0].split()]
            c_syms, c_up = nums[1:1 + nums[0]], int(out[1])
            cases += 1
            if c_syms != py_syms or c_up != py_up:
                bad += 1
                if bad <= 5:
                    print("MISMATCH", path.name, "prefix", prefix, "seq_len", len(seq),
                          "py", suffix, py_syms, py_up, "conf", conf, reason,
                          "c", c_syms, c_up)
    print(f"cases={cases} mismatches={bad}")


if __name__ == "__main__":
    main()
