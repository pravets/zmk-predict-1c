"""Simulate the firmware offer logic on a typed text snippet.

Mirrors adapter/session/complete behavior: the model context is continuous
(Enter/Tab become SPACE, whitespace runs collapse), the current word is the
trailing run of word symbols; an offer is evaluated after every typed word
character (prefix length 3..32) using the firmware gates.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))
import complete1c
from model1c import Model
from symbols1c import ID_CHAR, encode_with_case

WORD = set(range(3, 62)) | set(range(62, 72)) | {88}  # letters, digits, '_'
KEEP = 32  # predict.c rebuilds the window with the newest KEEP symbols
WINDOW_MAX = 64 - 20  # MS_CONTEXT - RP_SUFFIX_MAX


def scores_fn(model, window):
    # window is BOS + history + current prefix (the model's live context)
    def fn(chain):
        row = window + chain
        if len(row) > 64:
            return None
        row = row + [0] * (64 - len(row))
        with torch.no_grad():
            logits = model(torch.tensor([row]))[0]
        return logits[len(window) + len(chain) - 1].log_softmax(-1).tolist()
    return fn


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", type=Path, default=ROOT / "artifacts" / "run2" / "model.bin")
    ap.add_argument("--dict", type=Path, default=ROOT / "artifacts" / "dict_hbk" / "dict.json")
    ap.add_argument("--threshold", type=float, default=0.80)
    ap.add_argument("--diverge-conf", type=float, default=1.01)
    ap.add_argument("--text", type=Path, help="file to type; default: the user snippet")
    ap.add_argument("--warm", action="store_true", help="continuous context across lines (new firmware)")
    ap.add_argument("--limit", type=int, default=12000, help="dictionary entries packed into firmware")
    args = ap.parse_args()
    complete1c.load(args.dict, limit=args.limit)
    model = Model().load_packed(args.model).eval()
    text = args.text.read_text() if args.text else (
        "Процедура СделатьХорошо Экспорт\n"
        "\tа = 100\n"
        "\tПока а > 0 Цикл\n"
        "\t\tСпр = Справочник.Номенклатура.СоздатьЭлемент();\n"
        "\t\tРеквизиты = ОбщегоНазначени"
    )
    lines = text.split("\n")
    window: list[int] = [1]  # BOS + history + current prefix (sliding window)
    hist: list[int] = []
    prefix: list[int] = []
    prefix_upper = 0
    overlong = False
    after_dot = False
    for li, line in enumerate(lines):
        if not args.warm:
            window = [1]
            hist = []
            prefix = []
            line = line.lstrip("\t")
        l_ids, l_up = encode_with_case(line)
        for sym, up in zip(l_ids, l_up):
            if 1 + len(hist) >= WINDOW_MAX:  # predict.c: ms_length() >= RP_WINDOW_MAX
                hist = hist[-KEEP:]
                window = [1] + hist
            hist.append(sym)
            window.append(sym)
            if sym in WORD:
                if not overlong and len(prefix) < complete1c.PREFIX_MAX:
                    if up:
                        prefix_upper |= 1 << len(prefix)
                    else:
                        prefix_upper &= ~(1 << len(prefix))
                    prefix.append(sym)
                else:
                    overlong = True
            else:
                prefix = []
                prefix_upper = 0
                overlong = False
                after_dot = sym == complete1c.CHAR_ID["."]
            if sym not in WORD or overlong or len(prefix) < 3:
                continue
            prefix_raw = "".join(
                ID_CHAR[s].upper() if (prefix_upper >> k) & 1 else ID_CHAR[s]
                for k, s in enumerate(prefix)
            )
            suffix, conf, reason = complete1c.complete(prefix_raw, scores_fn(model, window),
                                                       threshold=None, case_match=True,
                                                       prefer_shortest=True,
                                                       diverge_conf=args.diverge_conf,
                                                       after_dot=after_dot)
            offer = bool(suffix) and conf >= args.threshold
            print(f"  {prefix_raw!r:22} {'OFFER ' + repr(suffix) if offer else 'no    '} "
                  f"conf={conf:.3f} {reason}")
        print(f"line {li}: {line!r}")


if __name__ == "__main__":
    main()
