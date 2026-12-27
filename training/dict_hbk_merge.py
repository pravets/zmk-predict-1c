"""Merge 1C Syntax Assistant identifiers (artifacts/hbk) into the corpus dictionary.

Every entry gets context flags used by the completion engine:
  member  - a platform member name (method/property/event/constructor)
  top     - a top-level identifier (BSL keyword, platform type, global context)
  corpus  - appeared in the BSP corpus dictionary

After a dot only member names (plus corpus words) are realistic; after a space
only top-level / corpus words are.  Tiers: top -> 3, member -> 2.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDENT_RE = re.compile(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9_]{3,40}")
CHAR_OK = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюяabcdefghijklmnopqrstuvwxyz0123456789_")

# BSL built-in language keywords.  Preprocessor directives and symbols below
# come from the "Инструкции препроцессора" page of shlang_ru.hbk.
KEYWORDS = [
    "Процедура", "КонецПроцедуры", "Функция", "КонецФункции", "Перем", "Перейти",
    "Возврат", "Если", "Тогда", "ИначеЕсли", "Иначе", "КонецЕсли", "Пока", "Цикл",
    "КонецЦикла", "Для", "Каждого", "Продолжить", "Прервать", "Попытка", "Исключение",
    "КонецПопытки", "ВызватьИсключение", "Новый", "Истина", "Ложь", "Неопределено",
    "Null", "Undefined", "Экспорт", "Знач", "Выполнить", "Вычислить", "Ждать",
]
PREPROCESSOR = [
    "Область", "КонецОбласти", "Вставка", "КонецВставки", "Удаление", "КонецУдаления",
]
PREPROCESSOR_SYMBOLS = [
    "Сервер", "НаСервере", "Клиент", "НаКлиенте", "ТонкийКлиент", "МобильныйКлиент",
    "ВебКлиент", "ВнешнееСоединение", "ТолстыйКлиентУправляемоеПриложение",
    "ТолстыйКлиентОбычноеПриложение", "МобильныйАвтономныйСервер",
    "МобильноеПриложениеКлиент", "МобильноеПриложениеСервер",
]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", type=Path, default=ROOT / "artifacts" / "dict" / "dict.json",
                    help="corpus dictionary, used only with --with-corpus")
    ap.add_argument("--hbk", type=Path, default=ROOT / "artifacts" / "hbk" / "identifiers.json")
    ap.add_argument("--keywords", type=Path, default=ROOT / "artifacts" / "hbk_keywords.json")
    ap.add_argument("--out", type=Path, default=ROOT / "artifacts" / "dict_hbk")
    ap.add_argument("--with-corpus", action="store_true",
                    help="also merge the BSP corpus dictionary (off by default: platform help only)")
    ap.add_argument("--limit", type=int, default=30000)
    args = ap.parse_args()

    by_low = {}
    if args.with_corpus:
        base = json.loads(args.base.read_text())
        for e in base:
            e.setdefault("variants", [[e["canonical"], e["count"]]])
            e["corpus"] = True
            e["member"] = False
            e["top"] = False
            by_low[e["low"]] = e

    # low -> (canonical, tier, count, is_top, variants)
    platform: dict[str, tuple[str, int, int, bool, list[str]]] = {}

    def variants_for(word: str) -> list[str]:
        low = word.lower()
        title = low[:1].upper() + low[1:]
        return list(dict.fromkeys([word, title, low, word.upper()]))

    def offer(word: str, is_top: bool, tier: int, count: int, variants: list[str] | None = None) -> None:
        if not IDENT_RE.fullmatch(word):
            return
        low = word.lower()
        if not 4 <= len(low) <= 36 or not set(low) <= CHAR_OK:
            return
        vv = variants or [word]
        cand = platform.get(low)
        if cand is None:
            platform[low] = (word, tier, count, is_top, vv)
            return
        # a name seen in both classes stays top if any source says so
        merged_variants = list(dict.fromkeys(cand[4] + vv))
        if is_top and not cand[3]:
            platform[low] = (cand[0], max(cand[1], tier), count, True, merged_variants)
        elif tier > cand[1]:
            platform[low] = (cand[0], tier, count, cand[3], merged_variants)
        elif merged_variants != cand[4]:
            platform[low] = (cand[0], cand[1], cand[2], cand[3], merged_variants)

    for w in KEYWORDS:
        offer(w, True, 3, 50000, variants_for(w))
    for w in PREPROCESSOR:
        offer(w, True, 3, 45000, variants_for(w))
    for w in PREPROCESSOR_SYMBOLS:
        offer(w, True, 2, 3500, variants_for(w))

    kw_path = args.keywords
    if kw_path.exists():
        kw = json.loads(kw_path.read_text())
        for w in kw.get("lang", []):
            offer(w, True, 3, 50000, variants_for(w))
        for w in kw.get("query", []):
            offer(w, True, 2, 4000, variants_for(w))

    recs = json.loads(args.hbk.read_text())
    for r in recs:
        kind = r["kind"]
        if kind in ("type", "page"):
            offer(r.get("name", ""), True, 3, 20000)
        elif r.get("type") == "Global context":
            offer(r.get("member") or r.get("name", ""), True, 3, 20000)
        else:
            ws = r.get("member") or ""
            if ws:
                offer(ws, False, 2, 3000)

    added = bumped = 0
    for low, (canonical, tier, count, is_top, variants) in platform.items():
        e = by_low.get(low)
        if e is not None:
            e["variants"] = list(dict.fromkeys(
                [v[0] for v in e["variants"]] + variants))
            e["variants"] = [[v, e["count"]] for v in e["variants"]]
            if is_top:
                e["top"] = True
                e["tier"] = max(e["tier"], tier)
            else:
                e["member"] = True
                e["tier"] = max(e["tier"], 3 if is_top else 2) if not e["corpus"] \
                    else max(e["tier"], tier)
            bumped += 1
        else:
            by_low[low] = {"low": low, "canonical": canonical, "count": count,
                           "tier": tier, "variants": [[v, count] for v in variants],
                           "corpus": False, "member": not is_top, "top": is_top}
            added += 1

    merged = sorted(by_low.values(), key=lambda e: -e["count"])[: args.limit]
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "dict.json").write_text(json.dumps(merged, ensure_ascii=False) + "\n")
    stats = {
        "platform": len(platform), "added": added, "bumped": bumped,
        "total": len(merged),
        "corpus": sum(e["corpus"] for e in merged),
        "member": sum(e["member"] for e in merged),
        "top": sum(e["top"] for e in merged),
        "both": sum(e["member"] and e["top"] for e in merged),
        "tiers": dict(sorted(collections.Counter(e["tier"] for e in merged).items())),
    }
    print(json.dumps(stats, ensure_ascii=False))
    for prefix in ("проц", "справо", "номен"):
        after_dot = [e["canonical"] for e in merged if e["low"].startswith(prefix)
                     and e["member"]][:6]
        after_space = [e["canonical"] for e in merged if e["low"].startswith(prefix)
                       and not e["member"]][:6]
        print(prefix, "after dot:", after_dot)
        print(prefix, "after sp :", after_space)


if __name__ == "__main__":
    main()
