"""Symbol table for the 1C (BSL) next-key model.

Character-level, case-folded. The model sees characters, not keys; at firmware
level the keyboard maps (HID usage, shift, layer) to these characters.
"""
from __future__ import annotations

import numpy as np

CYR = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
LAT = "abcdefghijklmnopqrstuvwxyz"
DIGITS = "0123456789"
PUNCT = ".,;:()\"'=+-/*<>?_[]{}&|%#@$\\"
assert len(CYR) == 33 and len(LAT) == 26 and len(DIGITS) == 10
assert len(set(CYR + LAT + DIGITS + PUNCT)) == len(CYR + LAT + DIGITS + PUNCT)

PAD, BOS, SPACE = 0, 1, 2
FIRST = 3
CHARS = CYR + LAT + DIGITS + PUNCT
CHAR_ID = {c: FIRST + i for i, c in enumerate(CHARS)}
ID_CHAR = {v: k for k, v in CHAR_ID.items()}
ID_CHAR[SPACE] = " "
SYMBOLS = FIRST + len(CHARS)
assert SYMBOLS == 100 and SYMBOLS <= 255

SPACE_CHARS = set(" \t\n\r\x0b\x0c\xa0")


def encode_with_case(text: str) -> tuple[list[int], list[bool]]:
    """Like encode(), plus one uppercase flag per symbol.

    Whitespace runs collapse to one SPACE (flag False); characters outside the
    table (rare symbols, box drawing in comments) are skipped.
    """
    out: list[int] = []
    upper: list[bool] = []
    for ch in text:
        if ch in SPACE_CHARS:
            if not out or out[-1] != SPACE:
                out.append(SPACE)
                upper.append(False)
            continue
        low = ch.lower()
        if low in CHAR_ID:
            out.append(CHAR_ID[low])
            upper.append(ch != low)
    return out, upper


def encode(text: str) -> list[int]:
    """Lowercase text to symbol ids; whitespace runs collapse to one SPACE."""
    return encode_with_case(text)[0]


def windows(ids: list[int], chunk: int = 63) -> list[list[int]]:
    """Split a stream into model rows: [BOS] + chunk symbols, zero padded."""
    rows = []
    pad = 0
    for start in range(0, len(ids), chunk):
        piece = ids[start:start + chunk]
        rows.append([BOS] + piece + [pad] * (chunk - len(piece)))
    return rows


def pack_windows(*streams: list[int]) -> np.ndarray:
    rows = []
    for ids in streams:
        rows.extend(windows(ids))
    return np.asarray(rows, dtype=np.uint8).reshape(-1, 64)
