"""Mine the 1C Syntax Assistant (shcntx_ru.hbk -> extracted HTML tree).

Outputs artifacts/hbk/:
  identifiers.json  one record per page: names RU/EN, kind, type, syntax, description
  samples.bsl       code samples (p.V8SH_codesample) as a plain-text BSL-like stream
  identifiers.txt   newline-separated unique identifiers (RU) for dictionary import
"""
from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TITLE_RE = re.compile(r'<h1[^>]*class="V8SH_pagetitle"[^>]*>(.*?)</h1>', re.S)
SUBTITLE_RE = re.compile(r'<p class="V8SH_title">(.*?)</p>', re.S)
CHAPTER_RE = re.compile(r'<p class="V8SH_chapter">(.*?)</p>', re.S)
SAMPLE_RE = re.compile(r'<p class="V8SH_codesample">(.*?)</p>', re.S)
TAG_RE = re.compile(r"<[^>]+>")
NAME_RE = re.compile(r"^(.*?)\s*\(([^()]+)\)\s*$")

MEMBERS = {"methods": "method", "properties": "property", "events": "event", "ctors": "ctor"}


def clean(s: str) -> str:
    s = s.replace("&nbsp;", " ").replace("\xa0", " ")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = TAG_RE.sub("", s)
    s = html.unescape(s)
    return s.strip()


def chapter_sections(raw: str) -> dict[str, str]:
    """Split the page body into V8SH_chapter sections."""
    out: dict[str, str] = {}
    marks = list(CHAPTER_RE.finditer(raw))
    for i, m in enumerate(marks):
        name = clean(m.group(1)).rstrip(":").strip()
        start = m.end()
        end = marks[i + 1].start() if i + 1 < len(marks) else len(raw)
        out.setdefault(name, clean(raw[start:end]))
    return out


def split_name(title: str) -> tuple[str, str]:
    title = clean(title)
    m = NAME_RE.match(title)
    if not m:
        return title, title
    return m.group(1).strip(), m.group(2).strip()


def extract(src: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    records = []
    samples = []
    kinds = Counter()
    for path in sorted(src.rglob("*.html")):
        raw = path.read_text("utf-8", "replace").lstrip("\ufeff")
        if raw.startswith("{"):
            continue  # __categories__ metadata
        tm = TITLE_RE.search(raw)
        if not tm:
            continue
        title = clean(tm.group(1))
        sub = SUBTITLE_RE.search(raw)
        subtitle = clean(sub.group(1)) if sub else ""
        parts = path.relative_to(src).parts
        kind = "page"
        type_en = type_ru = ""
        for i, p in enumerate(parts):
            if p in MEMBERS:
                kind = MEMBERS[p]
                type_en = parts[i - 1] if i >= 1 else ""
                break
        else:
            if (path.parent / path.stem).is_dir():
                kind = "type"
                type_en = path.stem
        if subtitle:
            type_ru, _ = split_name(subtitle)
        rec = {
            "path": str(path.relative_to(src)),
            "kind": kind,
            "title": title,
            "subtitle": subtitle,
            "type": type_en,
        }
        if kind == "type":
            rec["name"], rec["name_en"] = split_name(title)
        elif kind in MEMBERS.values():
            ru, en = split_name(title)
            rec["name"], rec["name_en"] = ru, en
            if subtitle:
                rec["type_ru"], _ = split_name(subtitle)
            if "." in ru:
                rec["member"] = ru.split(".", 1)[1]
            if "." in en:
                rec["member_en"] = en.split(".", 1)[1]
        else:
            rec["name"] = title
        raw_samples = SAMPLE_RE.findall(raw)
        if raw_samples:
            rec["samples"] = [clean(s) for s in raw_samples if clean(s)]
            samples.extend(rec["samples"])
        secs = chapter_sections(raw)
        if "Синтаксис" in secs:
            rec["syntax"] = secs["Синтаксис"]
        if "Описание" in secs:
            rec["description"] = secs["Описание"]
        if "Параметры" in secs:
            rec["params"] = secs["Параметры"]
        if "Возвращаемое значение" in secs:
            rec["returns"] = secs["Возвращаемое значение"]
        kinds[kind] += 1
        records.append(rec)

    with open(out / "identifiers.json", "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False)
    with open(out / "samples.bsl", "w", encoding="utf-8") as f:
        f.write("\n".join(samples))
    idents = set()
    ident_re = re.compile(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9_]{1,40}")

    def add_ident(tok: str) -> None:
        if "." in tok:
            tok = tok.rsplit(".", 1)[1]
        if ident_re.fullmatch(tok):
            idents.add(tok)

    for r in records:
        if r["kind"] in ("type", "page"):
            if r.get("name"):
                add_ident(r["name"])
        else:
            ru = r.get("name", "")
            if "." in ru:
                add_ident(ru.split(".", 1)[0])  # type identifier
            add_ident(r.get("member") or ru)
            type_ru = r.get("type_ru", "")
            if " " not in type_ru:
                add_ident(type_ru)
    with open(out / "identifiers.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(idents)))
    print("pages:", len(records), dict(kinds))
    print("types:", sum(1 for r in records if r["kind"] == "type"))
    print("samples:", len(samples), "chars:", sum(len(s) for s in samples))
    print("unique identifiers:", len(idents))
    with_samples = sum(1 for r in records if r.get("samples"))
    print("pages with samples:", with_samples)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", type=Path, required=True, help="unpacked objects HTML tree")
    ap.add_argument("--out", type=Path, default=ROOT / "artifacts" / "hbk")
    args = ap.parse_args()
    extract(args.src, args.out)


if __name__ == "__main__":
    main()
