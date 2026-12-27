"""Compare the firmware C completion with the Python prototype on real prefixes.

Build the C harness first (from the module root):

    gcc -O2 -std=c99 -I include -I src -I src/gen \\
        firmware/test_host.c src/model.c src/predict.c src/words.c \\
        src/complete.c src/gen/assets_1c.c -lm -o firmware/test_host

Then run: python firmware/test_host.py --dict <dict.json> --model <model.bin> \\
         --corpus <dir with .bsl files>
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
model = None


def logp_after(ids: list[int], chain: list[int]):
    row = [1] + ids + chain
    if len(row) > 64:
        return None
    while len(row) < 64:
        row.append(0)
    with torch.no_grad():
        logits = model(torch.tensor([row]))[0]
    return logits[len(ids) + len(chain)].log_softmax(-1).tolist()


def c_complete(os_id: int, seq: list[int], prefix_len: int, prefix_upper: int = 0,
               after_dot: bool = False):
    text = (f"{os_id} {prefix_len} {prefix_upper} {int(after_dot)}\n"
            + " ".join(str(s) for s in seq) + "\n")
    out = subprocess.run([str(BIN)], input=text, capture_output=True, text=True, check=True).stdout
    parts = out.strip().split("|")
    nums = [int(x) for x in parts[0].split()]
    r = nums[0]
    syms = nums[1:1 + r]
    return syms, int(parts[1].strip())


def main():
    global model, BIN
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dict", type=Path, default=ROOT / "artifacts" / "dict_hbk" / "dict.json")
    ap.add_argument("--model", type=Path, default=ROOT / "artifacts" / "run2" / "model.bin")
    ap.add_argument("--corpus", type=Path, default=ROOT / "corpus" / "ssl")
    ap.add_argument("--bin", type=Path, default=BIN)
    ap.add_argument("--limit", type=int, default=12000)
    ap.add_argument("--cases", type=int, default=150)
    args = ap.parse_args()
    BIN = args.bin
    complete1c.load(args.dict, limit=args.limit)
    model = Model().load_packed(args.model).eval()
    rng = random.Random(7)
    files = sorted(args.corpus.rglob("*.bsl"))
    rng.shuffle(files)
    cases = 0
    upper_cases = 0
    bad = 0
    for path in files[:40]:
        text = path.read_text("utf8", "replace")
        if text.startswith("\ufeff"):
            text = text[1:]
        ids, upper = encode_with_case(text)
        # find prefix opportunities: positions where last 3-4 ids are letters
        for _ in range(12):
            if len(ids) < 45:
                break
            end = rng.randrange(20, len(ids) - 1)
            if not all(ID_CHAR[ids[end - k]] != " " and ids[end - k] >= 3 for k in range(4)):
                continue
            ctx_start = max(0, end - 40)
            seq = ids[ctx_start:end + 1]
            if len(seq) < 20:
                continue
            k = rng.choice([3, 4, 5])
            if k >= len(seq) or not all(3 <= s <= 61 for s in seq[-k:]):
                continue
            prefix_ids = seq[-k:]
            c_upper = sum(1 if upper[ctx_start + len(seq) - k + i] else 0 for i in range(k))
            prefix_chars = []
            for i, sid in enumerate(prefix_ids):
                ch = ID_CHAR[sid]
                if (c_upper >> i) & 1:
                    ch = ch.upper()
                prefix_chars.append(ch)
            prefix = "".join(prefix_chars)
            os_id = 1 if 3 <= prefix_ids[0] <= 35 else 0
            py_ids = seq  # model sees lowercase ids only
            after_dot = len(seq) > k and seq[-k - 1] == complete1c.CHAR_ID["."]

            def scores_at(chain, py_ids=py_ids):
                return logp_after(py_ids, chain)

            suffix, conf, reason = complete1c.complete(prefix, scores_at, threshold=None,
                                                       case_match=True, prefer_shortest=True,
                                                       diverge_conf=0.95, after_dot=after_dot,
                                                       os_layout=os_id)
            if suffix and conf < 0.80:
                suffix = ""  # the firmware gate runs before the divergence shortcut
            py_syms = []
            py_up = 0
            if suffix:
                for i, ch in enumerate(suffix):
                    sid = complete1c.CHAR_ID.get(ch.lower(), 0)
                    py_syms.append(sid)
                    if ch != ch.lower():
                        py_up |= 1 << i
            c_syms, c_up = c_complete(os_id, py_ids, k, c_upper, after_dot)
            cases += 1
            upper_cases += 1 if c_upper else 0
            if c_syms != py_syms or c_up != py_up:
                bad += 1
                if bad <= 10:
                    print("MISMATCH", path.name, "prefix=", prefix, "os", os_id,
                          "py=", suffix, py_syms, py_up, "c=", c_syms, c_up)
            if cases >= args.cases and upper_cases >= 40:
                break
        if cases >= args.cases and upper_cases >= 40:
            break
    print(f"cases={cases} upper_cases={upper_cases} mismatches={bad}")


if __name__ == "__main__":
    main()
