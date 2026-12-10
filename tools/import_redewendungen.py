#!/usr/bin/env python3
"""
Import the legacy redewendungen data into data/de/idioms.json.

Run from anywhere:

    python3 tools/import_redewendungen.py

The old file is a list of AI-generated rows with keys like "Redewendung",
"Bedeutung", "Synonyme Redewendungen", ... Rows that only contain an error
(for example a 503 from the generator) are skipped.

Safe to re-run: output is sorted and de-duplicated by lemma.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "redewendungen" / "Redewendungen_filled.json"
TARGET = ROOT / "data" / "de" / "idioms.json"


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.replace("ß", "ss")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-") or "idiom"


def as_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def convert(row: dict) -> dict | None:
    lemma = str(row.get("Redewendung") or "").strip()
    meaning = str(row.get("Bedeutung") or "").strip()
    if not lemma or not meaning:
        return None

    synonyms = list(dict.fromkeys(
        as_list(row.get("Synonyme Redewendungen"))
        + as_list(row.get("Synonyme Verben"))
    ))

    return {
        "id": f"de-idiom-{slug(lemma)}",
        "lang": "de",
        "type": "idiom",
        "lemma": lemma,
        "pos": "Redewendung",
        "level": "",
        "frequency": str(row.get("Wie oft wird diese verwendet") or "").strip(),
        "translations": [],
        "synonyms": synonyms,
        "synonyms_en": [],
        "antonyms": [],
        "meanings": [{
            "definition": meaning,
            "definition_en": "",
            "examples": as_list(row.get("Beispiel Sätze")),
            "examples_en": [],
            "notes": "",
        }],
        "tags": [],
        "origin": str(row.get("Herkunft") or "").strip(),
        "etymology": "",
        "forms": {},
        "related": [],
        "notes": "",
        "source": "redewendungen",
    }


def main() -> int:
    if not SOURCE.exists():
        print(f"missing source: {SOURCE}", file=sys.stderr)
        return 1

    raw = json.loads(SOURCE.read_text(encoding="utf-8"))
    rows = raw.get("redewendungen") if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        print(f"unexpected source shape: {type(rows).__name__}", file=sys.stderr)
        return 1

    entries: list[dict] = []
    seen: set[str] = set()
    used_ids: set[str] = set()
    skipped = 0

    for row in rows:
        if not isinstance(row, dict):
            skipped += 1
            continue
        entry = convert(row)
        if entry is None:
            skipped += 1
            continue
        key = fold(entry["lemma"])
        if key in seen:
            skipped += 1
            continue
        seen.add(key)

        base_id = entry["id"]
        suffix = 2
        while entry["id"] in used_ids:
            entry["id"] = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(entry["id"])
        entries.append(entry)

    entries.sort(key=lambda item: fold(item["lemma"]))

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(
        json.dumps({"entries": entries}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"source:  {SOURCE.relative_to(ROOT)}  ({len(rows)} rows)")
    print(f"target:  {TARGET.relative_to(ROOT)}  ({len(entries)} entries)")
    print(f"skipped: {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
