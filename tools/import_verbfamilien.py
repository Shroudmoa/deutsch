#!/usr/bin/env python3
"""
Import the markdown word-family notes under verben/ into the JSON data files.

Run from anywhere:

    python3 tools/import_verbfamilien.py
    python3 tools/import_verbfamilien.py --dry-run

The notes use a few different layouts (Wortfamilie pages, numbered lists,
tables and bullet lists).  This importer only extracts the structured parts:
lemmas, meanings, synonyms, examples, frequency and (for nouns) the article.
English translations are kept when an entry already exists; new entries start
empty and can be filled in the TUI later.

Safe to re-run: entries are merged by (type, lemma), meanings are de-duplicated
and existing ids / translations / conjugation forms are preserved.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "verben"
TARGETS = {
    "verb": ROOT / "data" / "de" / "verbs.json",
    "noun": ROOT / "data" / "de" / "nouns.json",
    "adjective": ROOT / "data" / "de" / "adjectives.json",
}

MEANING_START = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*\.?\s*)?Bedeutung(?:\s*\d+)?"
    r"(?:\s*\(([^)]*)\))?\s*[—:-]\s*(.*)$",
    re.IGNORECASE,
)
FREQUENCY_WORDS = (
    "sehr häufig",
    "sehr üblich",
    "weniger häufig",
    "nicht gebräuchlich",
    "umgangssprachlich",
    "gebräuchlich",
    "häufig",
    "üblich",
    "selten",
    "formell",
)


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.replace("ß", "ss")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-") or "entry"


def clean(text: str) -> str:
    text = str(text or "").replace("\u00ad", "").replace("\\!", "!")
    text = text.replace("\\-", "-").replace("\\*", "*")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip().strip("*").strip()


def split_list(text: str) -> list[str]:
    parts = re.split(r"[,;]", text)
    out: list[str] = []
    for part in parts:
        item = clean(part).rstrip(".")
        if item and item not in out:
            out.append(item)
    return out


def normalize_frequency(text: str) -> str:
    low = fold(text)
    if not low:
        return ""
    if "sehr häufig" in low or "sehr üblich" in low:
        return "sehr häufig"
    if "weniger häufig" in low:
        return "weniger häufig"
    if "nicht gebräuchlich" in low:
        return "selten"
    if "umgangssprachlich" in low:
        return "umgangssprachlich"
    if "häufig" in low:
        return "häufig"
    if "üblich" in low:
        return "häufig"
    if "selten" in low:
        return "selten"
    if "formell" in low:
        return "formell"
    return ""


def split_heading(raw: str, section: str, family: str) -> tuple[str, str, str, str] | None:
    """Return (lemma, type, pos, frequency) or None when this is not an entry."""
    text = raw.strip()
    if not text:
        return None
    text = re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", text)
    text = text.strip().strip("*")

    if re.search(r"\(siehe oben\)", text, re.IGNORECASE):
        return None

    note = ""
    match = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", text)
    if match and any(word in fold(match.group(2)) for word in FREQUENCY_WORDS):
        text, note = match.group(1).strip(), match.group(2).strip()
    elif match and "mit einem gegenstand" in fold(match.group(2)):
        text, note = match.group(1).strip(), match.group(2).strip()

    pos_hint = fold(section)
    low = fold(text)
    if low == "halt" or "ausruf" in fold(note):
        return None
    if low.startswith(("der ", "die ", "das ")):
        kind, pos = "noun", "Substantiv"
    elif "nomen" in pos_hint or "substantiv" in pos_hint:
        kind, pos = "noun", "Substantiv"
    elif "adjektiv" in pos_hint:
        kind, pos = "adjective", "Adjektiv"
    elif "verb" in pos_hint:
        kind, pos = "verb", "Verb"
    elif low.endswith(("bar", "mäßig", "ig", "lich", "isch")):
        kind, pos = "adjective", "Adjektiv"
    elif low.endswith(("haltung", "ung", "heit", "keit", "schaft", "tum")):
        kind, pos = "noun", "Substantiv"
    else:
        kind, pos = "verb", "Verb"

    if kind == "noun" and not low.startswith(("der ", "die ", "das ")):
        text = f"die {text}"

    frequency = normalize_frequency(note) or normalize_frequency(text)
    lemma = clean(text)
    if not lemma or lemma.lower() in {"verben", "nomen", "adjektive"}:
        return None
    return lemma, kind, pos, frequency


def add_example(entry: dict, example: str) -> None:
    example = clean(example).strip(" -")
    if example and example not in entry["examples"]:
        entry["examples"].append(example)


def add_synonym(entry: dict, synonym: str) -> None:
    synonym = clean(synonym).rstrip(".")
    if synonym and synonym not in entry["synonyms"]:
        entry["synonyms"].append(synonym)


def split_meaning_blocks(body: str) -> tuple[str, list[str]]:
    text = body.replace("\r\n", "\n")
    # Some "geben"/"wählen" notes have "Sehr häufig1. Bedeutung" on one line.
    text = re.sub(
        r"(?<=[a-zäöüß])(\d+\.\s*Bedeutung\b)",
        r"\n\1",
        text,
        flags=re.IGNORECASE,
    )
    matches = list(MEANING_START.finditer(text))
    if not matches:
        return "", []
    prefix = text[: matches[0].start()]
    blocks: list[str] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        blocks.append(text[match.start():end])
    return prefix, blocks


def parse_meaning(block: str) -> dict | None:
    lines = block.splitlines()
    first = ""
    definition = ""
    label = ""
    start_index = 0
    for index, line in enumerate(lines):
        match = MEANING_START.match(line)
        if match:
            label = clean(match.group(1))
            definition = clean(match.group(2))
            first = line
            start_index = index + 1
            break
    if not definition:
        for line in lines[start_index:]:
            if clean(line):
                definition = clean(line)
                start_index = lines.index(line) + 1
                break
    if not definition:
        return None

    meaning = {
        "definition": "",
        "definition_en": "",
        "examples": [],
        "examples_en": [],
        "notes": "",
    }
    synonyms: list[str] = []
    notes: list[str] = []

    # A trailing "(sehr üblich)" belongs to the usage, not the definition.
    trailing = re.search(r"\s*\(([^()]*)\)\s*\.?$", definition)
    if trailing and any(word in fold(trailing.group(1)) for word in FREQUENCY_WORDS):
        meaning_note = clean(trailing.group(1))
        if meaning_note:
            notes.append(f"({meaning_note})")
        definition = definition[: trailing.start()].strip()

    if " / " in definition:
        left, right = definition.split(" / ", 1)
        if len(left) >= 15:
            definition = left.strip()
            for item in re.split(r"[,;]", right):
                add_synonym({"synonyms": synonyms}, item)

    definition = clean(definition).strip(" .")
    if not definition:
        return None
    meaning["definition"] = definition
    if label:
        notes.append(f"({label})")

    mode = ""
    for line in lines[start_index:]:
        text = clean(line)
        if not text or text == "---":
            continue
        low = fold(text)

        if text.startswith("(") and text.endswith(")"):
            meaning["_frequency"] = normalize_frequency(text)
            notes.append(text)
            continue

        match = re.match(r"^Synonyme?\s*:\s*(.*)$", text, re.IGNORECASE)
        if match:
            mode = "synonym"
            if match.group(1):
                for item in split_list(match.group(1)):
                    synonyms.append(item)
            continue

        match = re.match(r"^(?:Beispiele?|Beispielsätze?)\s*:\s*(.*)$", text, re.IGNORECASE)
        if match:
            mode = "example"
            if match.group(1):
                add_example(meaning, match.group(1))
            continue

        match = re.match(r"^Übliche Verwendung\s*:\s*(.*)$", text, re.IGNORECASE)
        if match:
            mode = "notes"
            if match.group(1):
                notes.append(clean(match.group(1)))
            continue

        if text.startswith(("- ", "* ", "• ")):
            item = clean(text[2:])
            if mode == "synonym":
                synonyms.append(item)
            elif mode == "example":
                add_example(meaning, item)
            elif mode == "notes":
                notes.append(item)
            continue

        if text.startswith(("Synonym", "Beispiel")):
            continue
        if mode in ("", "notes"):
            notes.append(text)
        elif mode == "example":
            add_example(meaning, text)

    meaning["_synonyms"] = list(dict.fromkeys(synonyms))
    if label:
        meaning["_frequency"] = normalize_frequency(label) or meaning.get("_frequency", "")
    meaning["notes"] = clean(" ".join(dict.fromkeys(notes)))
    return meaning


def parse_body(body: str) -> tuple[dict, list[dict]]:
    prefix, blocks = split_meaning_blocks(body)
    meanings: list[dict] = []
    for block in blocks:
        meaning = parse_meaning(block)
        if meaning:
            meanings.append(meaning)
    return {"prefix": prefix, "meanings": meanings}, blocks


def merge_meaning(into: dict, meaning: dict) -> None:
    key = fold(meaning["definition"])
    for existing in into["meanings"]:
        if fold(existing["definition"]) == key:
            for example in meaning["examples"]:
                if example not in existing["examples"]:
                    existing["examples"].append(example)
            for synonym in meaning.get("_synonyms", []):
                if synonym not in existing.get("_synonyms", []):
                    existing.setdefault("_synonyms", []).append(synonym)
            if meaning["notes"] and meaning["notes"] not in existing["notes"]:
                existing["notes"] = clean(existing["notes"] + " " + meaning["notes"])
            return
    into["meanings"].append(meaning)


def entry_from_body(
    lemma: str,
    kind: str,
    pos: str,
    frequency: str,
    body: str,
    family: str,
    source_file: Path,
) -> dict:
    parsed, _blocks = parse_body(body)
    entry = {
        "id": "",
        "lang": "de",
        "type": kind,
        "lemma": lemma,
        "pos": pos,
        "level": "",
        "frequency": frequency,
        "translations": [],
        "synonyms": [],
        "synonyms_en": [],
        "antonyms": [],
        "meanings": [],
        "tags": ["wortfamilie", family],
        "origin": "",
        "etymology": "",
        "forms": {},
        "related": [],
        "notes": "",
        "source": "verbfamilien",
        "_source_file": str(source_file.relative_to(ROOT)),
    }
    for meaning in parsed["meanings"]:
        merge_meaning(entry, meaning)
    if not entry["frequency"]:
        entry["frequency"] = normalize_frequency(parsed["prefix"])
    if not entry["frequency"]:
        for meaning in entry["meanings"]:
            if meaning.get("_frequency"):
                entry["frequency"] = meaning["_frequency"]
                break
    for meaning in entry["meanings"]:
        for synonym in meaning.get("_synonyms", []):
            add_synonym(entry, synonym)
    if kind == "noun":
        article = lemma.split(" ", 1)[0]
        if article in {"der", "die", "das"}:
            entry["forms"]["Artikel"] = article
    if not entry["meanings"]:
        entry["notes"] = "Keine strukturierte Bedeutung gefunden."
    return entry


def parse_table_entry(line: str, family: str, source_file: Path) -> dict | None:
    cells = [clean(cell) for cell in line.strip().strip("|").split("|")]
    if len(cells) < 2:
        return None
    lemma, definition = cells[0], cells[1]
    if not re.match(r"^(der|die|das)\s+", lemma, re.IGNORECASE):
        return None
    entry = entry_from_body(
        lemma,
        "noun",
        "Substantiv",
        "",
        f"Bedeutung: {definition}",
        family,
        source_file,
    )
    return entry


def parse_noun_bullet(line: str, family: str, source_file: Path) -> dict | None:
    text = clean(line.lstrip("-*• "))
    if not re.match(r"^(der|die|das)\s+", text, re.IGNORECASE):
        return None
    text = text.rstrip(".")
    if " – " in text:
        lemma, definition = text.split(" – ", 1)
    elif " - " in text:
        lemma, definition = text.split(" - ", 1)
    elif ":" in text:
        lemma, definition = text.split(":", 1)
    else:
        return None

    synonyms: list[str] = []
    examples: list[str] = []
    syn_match = re.search(
        r"Synonyme?\s*:\s*(.*?)(?=\s+(?:Beispiele?|Übliche Verwendung)\s*:|$)",
        definition,
        re.IGNORECASE | re.DOTALL,
    )
    ex_match = re.search(
        r"Beispiele?\s*:\s*(.*?)(?=\s+(?:Synonyme?|Übliche Verwendung)\s*:|$)",
        definition,
        re.IGNORECASE | re.DOTALL,
    )
    cut = len(definition)
    if syn_match:
        synonyms.extend(split_list(syn_match.group(1)))
        cut = min(cut, syn_match.start())
    if ex_match:
        examples.append(clean(ex_match.group(1)))
        cut = min(cut, ex_match.start())
    definition = definition[:cut].strip()

    entry = entry_from_body(
        clean(lemma),
        "noun",
        "Substantiv",
        "",
        f"Bedeutung: {definition}",
        family,
        source_file,
    )
    for synonym in synonyms:
        add_synonym(entry, synonym)
    if entry["meanings"]:
        for example in examples:
            add_example(entry["meanings"][0], example)
    return entry


def parse_adjective_bullet(line: str, family: str, source_file: Path) -> dict | None:
    text = clean(line.lstrip("-*• "))
    if ":" not in text:
        return None
    lemma, definition = text.split(":", 1)
    lemma = clean(lemma)
    if not lemma or " " in lemma:
        return None
    examples: list[str] = []
    match = re.search(r"\(z\.\s*B\.\s*([^)]*)\)", definition, re.IGNORECASE)
    if match:
        examples.append(clean(match.group(1)))
        definition = definition[: match.start()].strip()
    entry = entry_from_body(
        lemma,
        "adjective",
        "Adjektiv",
        "",
        f"Bedeutung: {definition}",
        family,
        source_file,
    )
    if entry["meanings"]:
        for example in examples:
            add_example(entry["meanings"][0], example)
    return entry


def collect_from_markdown(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    family = path.stem
    if family == "tretten":
        family = "treten"
    entries: list[dict] = []
    section = ""
    top_section = ""
    index = 0

    # The "treten" page starts with a prose base word before the # 2 heading.
    if path.name == "tretten.md":
        base_start = next(
            (i for i, line in enumerate(lines) if line.strip().lower().startswith("das verb:")),
            None,
        )
        if base_start is not None:
            end = next(
                (i for i in range(base_start + 1, len(lines)) if lines[i].startswith("# 2.")),
                len(lines),
            )
            body = "\n".join(lines[base_start + 1:end])
            entries.append(
                entry_from_body("treten", "verb", "Verb", "", body, family, path)
            )

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped.startswith("# "):
            top_section = stripped[2:].strip()
            section = top_section
            index += 1
            continue
        if stripped.startswith("## "):
            heading = stripped[3:].strip()
            if re.match(r"^\d+(?:\.\d+)*\.?\s+", heading):
                body_start = index + 1
                body_end = body_start
                while body_end < len(lines):
                    candidate = lines[body_end]
                    if candidate.startswith("## ") or candidate.startswith("# "):
                        break
                    body_end += 1
                parsed = split_heading(heading, section, family)
                if parsed:
                    lemma, kind, pos, frequency = parsed
                    body = "\n".join(lines[body_start:body_end])
                    entry = entry_from_body(
                        lemma, kind, pos, frequency, body, family, path
                    )
                    entries.append(entry)
                index = body_end
                continue
            section = heading
            index += 1
            continue
        if stripped.startswith("### "):
            heading = stripped[4:].strip()
            body_start = index + 1
            body_end = body_start
            while body_end < len(lines):
                candidate = lines[body_end]
                if candidate.startswith("### ") or candidate.startswith("## ") or candidate.startswith("# "):
                    break
                body_end += 1
            parsed = split_heading(heading, section, family)
            if parsed:
                lemma, kind, pos, frequency = parsed
                body = "\n".join(lines[body_start:body_end])
                entry = entry_from_body(
                    lemma, kind, pos, frequency, body, family, path
                )
                entries.append(entry)
            index = body_end
            continue

        # Tables and bullet lists in "Weitere ..." sections.
        if stripped.startswith("|") and "|" in stripped:
            entry = parse_table_entry(stripped, family, path)
            if entry:
                entries.append(entry)
        elif stripped.startswith(("- ", "* ")):
            low_section = fold(section)
            entry = None
            if "adjektiv" in low_section:
                entry = parse_adjective_bullet(stripped, family, path)
            elif any(word in low_section for word in ("nomen", "zusammensetzung", "wörter")):
                entry = parse_noun_bullet(stripped, family, path)
            if entry:
                entries.append(entry)

        index += 1

    return entries


def strip_private(entry: dict) -> None:
    for meaning in entry.get("meanings", []):
        meaning.pop("_synonyms", None)
        meaning.pop("_frequency", None)
    entry.pop("_source_file", None)
    entry.pop("_source_files", None)


def merge_entries(entries: list[dict]) -> list[dict]:
    merged: dict[tuple[str, str], dict] = {}
    for entry in entries:
        if not entry["meanings"]:
            continue
        key = (entry["type"], fold(entry["lemma"]))
        if key not in merged:
            merged[key] = entry
            continue
        target = merged[key]
        for meaning in entry["meanings"]:
            merge_meaning(target, meaning)
        for synonym in entry["synonyms"]:
            add_synonym(target, synonym)
        for tag in entry["tags"]:
            if tag not in target["tags"]:
                target["tags"].append(tag)
        if not target["frequency"]:
            target["frequency"] = entry["frequency"]
        target["forms"].update(entry["forms"])
        if entry.get("_source_file") and entry["_source_file"] not in target.get("_source_files", []):
            target.setdefault("_source_files", []).append(entry["_source_file"])
    return list(merged.values())


def load_existing(path: Path) -> tuple[dict, list[dict], bool]:
    if not path.exists():
        return {"entries": []}, [], False
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        return data, data["entries"], True
    if isinstance(data, list):
        return {"entries": data}, data, False
    raise SystemExit(f"unexpected shape in {path}")


def merge_with_existing(imported: dict, existing: dict) -> dict:
    old_meanings = existing.get("meanings") or []
    for index, meaning in enumerate(imported["meanings"]):
        if index < len(old_meanings):
            old = old_meanings[index]
            if not meaning.get("definition_en"):
                meaning["definition_en"] = str(old.get("definition_en") or "")
            if not meaning.get("examples_en"):
                meaning["examples_en"] = list(old.get("examples_en") or [])
    for meaning in imported["meanings"]:
        meaning.pop("_synonyms", None)

    merged = dict(existing)
    merged["meanings"] = imported["meanings"]
    merged["synonyms"] = list(dict.fromkeys(
        list(existing.get("synonyms") or []) + imported["synonyms"]
    ))
    merged["tags"] = list(dict.fromkeys(
        list(existing.get("tags") or []) + imported["tags"]
    ))
    if not merged.get("frequency"):
        merged["frequency"] = imported["frequency"]
    merged["forms"] = {**imported.get("forms", {}), **existing.get("forms", {})}
    source = str(existing.get("source") or "").strip()
    if "verbfamilien" not in source:
        merged["source"] = f"{source}+verbfamilien" if source else "verbfamilien"
    else:
        merged["source"] = source
    for key, value in imported.items():
        if key.startswith("_") or key in merged:
            continue
        merged[key] = value
    return merged


def write_json(path: Path, payload: dict) -> None:
    payload["entries"].sort(key=lambda item: (item["type"], fold(item["lemma"])))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="report counts only")
    args = parser.parse_args()

    files = sorted(SOURCE.glob("*/*.md"))
    imported: list[dict] = []
    for path in files:
        if path.stat().st_size == 0:
            continue
        imported.extend(collect_from_markdown(path))
    imported = merge_entries(imported)
    for entry in imported:
        strip_private(entry)

    by_type: dict[str, list[dict]] = {}
    for entry in imported:
        by_type.setdefault(entry["type"], []).append(entry)

    total_new = 0
    total_merged = 0
    for kind, target in TARGETS.items():
        payload, existing, wrapped = load_existing(target)
        index = {(item.get("type"), fold(item.get("lemma", ""))): item for item in existing}
        used_ids = {str(item.get("id") or "") for item in existing}
        added = 0
        merged = 0
        for entry in by_type.get(kind, []):
            key = (entry["type"], fold(entry["lemma"]))
            if key in index:
                index[key].update(merge_with_existing(entry, index[key]))
                merged += 1
                continue
            base_id = f"de-{kind}-{slug(entry['lemma'])}"
            entry_id = base_id
            suffix = 2
            while entry_id in used_ids:
                entry_id = f"{base_id}-{suffix}"
                suffix += 1
            entry["id"] = entry_id
            entry.pop("_source_file", None)
            entry.pop("_source_files", None)
            used_ids.add(entry_id)
            existing.append(entry)
            index[key] = entry
            added += 1
        total_new += added
        total_merged += merged
        print(f"{kind:10s} {target.relative_to(ROOT)}  +{added:3d}  merged {merged:3d}")
        if not args.dry_run:
            payload["entries"] = existing
            write_json(target, payload)
    print(f"total      +{total_new}  merged {total_merged}")
    if args.dry_run:
        print("dry-run: no files written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
