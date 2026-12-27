"""Extract BSL language keywords (shlang_ru.hbk) and query language keywords
(shquery_ru.hbk) from the unpacked help trees into artifacts/hbk_keywords.json."""
from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STR_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
TOK_RE = re.compile(r"[А-Яа-яЁё][А-Яа-яЁё]{1,30}")
TAG_RE = re.compile(r"<[^>]+>")


def tokens(text: str) -> set[str]:
    return {t for t in TOK_RE.findall(text) if len(t) >= 2}


def norm_variants(word: str) -> list[str]:
    low = word.lower()
    title = low[:1].upper() + low[1:]
    return list(dict.fromkeys([word, title, low, word.upper()]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lang", type=Path, required=True, help="unpacked shlang_ru.hbk tree")
    ap.add_argument("--query", type=Path, required=True, help="unpacked shquery_ru.hbk tree")
    ap.add_argument("--out", type=Path, default=ROOT / "artifacts" / "hbk_keywords.json")
    args = ap.parse_args()
    lang = Counter()
    for p in sorted(args.lang.rglob("*")):
        if not p.is_file() or p.name.startswith("__"):
            continue
        raw = p.read_text("utf-8", "replace").lstrip("\ufeff")
        if p.suffix == ".st":
            for s in STR_RE.findall(raw):
                if not re.search("[А-Яа-яЁё]", s):
                    continue
                for t in tokens(s):
                    if t.lower() in {
                        "выражение", "условие", "оператор", "выражения", "оператор1",
                        "оператор2", "операция", "значение", "имя", "процедуры", "функции",
                        "описание", "синтаксис", "выполнить", "результат",
                    }:
                        continue
                    lang[t] += 1
    print("lang tokens:", len(lang))
    print(sorted(lang.items(), key=lambda x: -x[1])[:120])

    query = Counter()
    for p in sorted(args.query.rglob("*")):
        if not p.is_file() or p.name.startswith("__"):
            continue
        raw = p.read_text("utf-8", "replace").lstrip("\ufeff")
        if p.suffix == ".st":
            for s in STR_RE.findall(raw):
                for t in re.findall(r"\b[А-ЯЁ]{2,30}\b", s):
                    query[t] += 1
            continue
        title = re.search(r"<H1[^>]*>(.*?)</H1>", raw, re.S | re.I)
        if title:
            for t in re.findall(r"\b[А-ЯЁ]{2,30}\b", html.unescape(TAG_RE.sub(" ", title.group(1)))):
                query[t] += 1
        for strong in re.findall(r"<STRONG[^>]*>(.*?)</STRONG>", raw, re.S | re.I):
            for t in re.findall(r"\b[А-ЯЁ]{2,30}\b", html.unescape(TAG_RE.sub(" ", strong))):
                query[t] += 1
    print("query tokens:", len(query))
    print(sorted(query.items(), key=lambda x: -x[1])[:150])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "lang": sorted(lang),
        "query": sorted(query),
    }, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
