#!/usr/bin/env python3
"""
deutsch — one calm TUI for German + English words, verbs, adjectives,
nouns, idioms, phrases and a local Wiktionary layer.

Zero dependencies (stdlib curses only).

    python3 app.py                     # TUI, German + English
    python3 app.py --lang de           # only German
    python3 app.py --type verb         # only verbs
    python3 app.py -q geben            # plain search output
    python3 app.py --check             # validate data/*.json
    python3 app.py --stats             # counts by language/type

Data lives in ./data/<lang>/<type>.json. See data/SCHEMA.md.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path

APP_NAME = "deutsch"
ROOT = Path(__file__).resolve().parent
DEFAULT_DATA = ROOT / "data"

TYPE_ORDER = ["verb", "adjective", "noun", "idiom", "phrase", "wiki"]
LANGS = ["de", "en"]
TYPE_FILE = {
    "verb": "verbs.json",
    "adjective": "adjectives.json",
    "noun": "nouns.json",
    "idiom": "idioms.json",
    "phrase": "phrases.json",
    "wiki": "wiktionary.json",
}

# key, label, input kind, hint
FORM_FIELDS = [
    ("lemma", "Lemma", "text", ""),
    ("lang", "Language", "lang", "← → cycle"),
    ("type", "Type", "type", "← → cycle"),
    ("pos", "POS", "text", ""),
    ("level", "Level", "text", "A1 … C2"),
    ("frequency", "Frequency", "text", ""),
    ("translations", "Translations", "list", "comma separated"),
    ("synonyms", "Synonyms", "list", "comma separated"),
    ("synonyms_en", "Synonyms EN", "list", "comma separated"),
    ("antonyms", "Antonyms", "list", "comma separated"),
    ("definition", "Definition", "text", ""),
    ("definition_en", "Definition EN", "text", ""),
    ("examples", "Examples", "pipes", "separate with |"),
    ("examples_en", "Examples EN", "pipes", "separate with |"),
    ("tags", "Tags", "list", "comma separated"),
    ("origin", "Origin", "text", ""),
    ("notes", "Notes", "text", ""),
]


class Form:
    def __init__(
        self,
        mode: str,
        values: dict[str, str],
        *,
        entry_id: str = "",
        path: Path | None = None,
        raw_index: int = -1,
        raw: dict | None = None,
        extra_meanings: int = 0,
    ):
        self.mode = mode
        self.values = dict(values)
        self.original = dict(values)
        self.entry_id = entry_id
        self.path = path
        self.raw_index = raw_index
        self.raw = raw or {}
        self.extra_meanings = extra_meanings
        self.index = 0
        self.editing = False
        self.buffer = ""
        self.cursor = 0
        self.scroll = 0
        self.error = ""
        self.confirm_discard = False

    def dirty(self) -> bool:
        return self.values != self.original

TYPE_LABEL = {
    "all": "alle",
    "verb": "verben",
    "adjective": "adjektive",
    "noun": "substantive",
    "idiom": "redewendungen",
    "phrase": "phrasen",
    "wiki": "wiktionary",
}
TYPE_SHORT = {
    "all": "alle",
    "verb": "verben",
    "adjective": "adjektive",
    "noun": "substantive",
    "idiom": "redewend.",
    "phrase": "phrasen",
    "wiki": "wiktionary",
}
TYPE_GLYPH = {
    "verb": "v",
    "adjective": "a",
    "noun": "n",
    "idiom": "~",
    "phrase": '"',
    "wiki": "w",
}
TYPE_COLOR = {
    "verb": "green",
    "adjective": "orange",
    "noun": "magenta",
    "idiom": "accent",
    "phrase": "red",
    "wiki": "dim",
}
LANG_COLOR = {"de": "accent", "en": "magenta"}


# ---------------------------------------------------------------------------
# text helpers
# ---------------------------------------------------------------------------

_UMLAUT = str.maketrans({
    "ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
    "Ä": "ae", "Ö": "oe", "Ü": "ue",
})


def fold(text: object) -> str:
    """Lowercase, strip accents — ü -> u, ß -> ss. For searching."""
    s = unicodedata.normalize("NFKD", str(text or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.replace("ß", "ss")


def fold_alt(text: object) -> str:
    """German transliteration — ü -> ue, ß -> ss. For searching."""
    s = str(text or "").translate(_UMLAUT).lower()
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def disp_width(text: str) -> int:
    return sum(char_width(ch) for ch in text)


def clip(text: str, width: int) -> str:
    """Cut text to at most `width` display cells."""
    if width <= 0:
        return ""
    out: list[str] = []
    used = 0
    for ch in text:
        cw = char_width(ch)
        if used + cw > width:
            break
        out.append(ch)
        used += cw
    return "".join(out)


def pad(text: str, width: int) -> str:
    text = clip(text, width)
    return text + " " * max(0, width - disp_width(text))


def window_text(text: str, cursor: int, width: int) -> tuple[str, int]:
    """Return (visible text, cursor offset) for a horizontally scrolled input."""
    if width <= 0:
        return "", 0
    cursor = max(0, min(len(text), cursor))
    start = max(0, cursor - width + 1)
    return clip(text[start:], width), cursor - start


def wrap(text: str, width: int) -> list[str]:
    """Wrap at word boundaries, hard-breaking words that are too long."""
    width = max(1, width)
    lines: list[str] = []
    for para in str(text or "").split("\n"):
        words = para.split()
        if not words:
            lines.append("")
            continue
        current = ""
        for word in words:
            candidate = word if not current else current + " " + word
            if disp_width(candidate) <= width:
                current = candidate
                continue
            if current:
                lines.append(current)
            while disp_width(word) > width:
                part = clip(word, width)
                if not part:
                    break
                lines.append(part)
                word = word[len(part):]
            current = word
        if current:
            lines.append(current)
    return lines or [""]


def slug(text: str) -> str:
    s = fold(text)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "entry"


def split_commas(text: str) -> list[str]:
    return [part.strip() for part in str(text or "").split(",") if part.strip()]


def split_pipes(text: str) -> list[str]:
    return [part.strip() for part in str(text or "").split("|") if part.strip()]


def is_subsequence(needle: str, haystack: str) -> bool:
    it = iter(haystack)
    return all(ch in it for ch in needle)


# ---------------------------------------------------------------------------
# data loading / normalisation
# ---------------------------------------------------------------------------

_TYPE_ALIASES = {
    "verb": "verb", "verben": "verb", "v": "verb",
    "adjective": "adjective", "adjektiv": "adjective", "adj": "adjective", "a": "adjective",
    "noun": "noun", "substantiv": "noun", "nomen": "noun", "n": "noun",
    "idiom": "idiom", "redewendung": "idiom", "redewendungen": "idiom",
    "phrase": "phrase", "phrasen": "phrase", "ausdruck": "phrase",
    "wiki": "wiki", "wiktionary": "wiki", "word": "wiki",
}
_LANG_ALIASES = {
    "de": "de", "deutsch": "de", "german": "de",
    "en": "en", "englisch": "en", "english": "en",
}
_LEGACY_KEYS = (
    "Redewendung", "Bedeutung", "Beispiel Sätze", "Herkunft",
    "Synonyme Redewendungen", "Synonyme Verben",
    "Wie oft wird diese verwendet",
)


def _as_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def _as_meanings(value: object) -> list[dict]:
    if isinstance(value, str):
        value = [{"definition": value}]
    elif isinstance(value, dict):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        if isinstance(item, str):
            item = {"definition": item}
        if not isinstance(item, dict):
            continue
        meaning = {
            "definition": str(
                item.get("definition") or item.get("meaning")
                or item.get("bedeutung") or item.get("gloss") or ""
            ).strip(),
            "definition_en": str(
                item.get("definition_en") or item.get("meaning_en")
                or item.get("english") or ""
            ).strip(),
            "examples": _as_list(
                item.get("examples") or item.get("beispiele") or item.get("example")
            ),
            "examples_en": _as_list(
                item.get("examples_en") or item.get("beispiele_en")
            ),
            "notes": str(item.get("notes") or item.get("note") or "").strip(),
        }
        if any(v for k, v in meaning.items() if k != "notes") or meaning["notes"]:
            out.append(meaning)
    return out


def normalize_entry(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None

    lemma = str(
        raw.get("lemma") or raw.get("word") or raw.get("term")
        or raw.get("Redewendung") or ""
    ).strip()
    lang = _LANG_ALIASES.get(str(raw.get("lang") or raw.get("language") or "").strip().lower())
    etype = _TYPE_ALIASES.get(str(raw.get("type") or raw.get("kind") or "").strip().lower())

    # legacy redewendungen rows carry no type/lang but have "Redewendung"
    if raw.get("Redewendung"):
        lang = lang or "de"
        etype = etype or "idiom"

    if not lemma or not lang or not etype:
        return None

    entry = {
        "id": str(raw.get("id") or f"{lang}-{etype}-{slug(lemma)}"),
        "lang": lang,
        "type": etype,
        "lemma": lemma,
        "pos": str(raw.get("pos") or raw.get("part_of_speech") or "").strip(),
        "level": str(raw.get("level") or raw.get("cefr") or "").strip().upper(),
        "frequency": str(raw.get("frequency") or raw.get("haeufigkeit") or "").strip(),
        "translations": _as_list(raw.get("translations") or raw.get("translation")),
        "synonyms": _as_list(raw.get("synonyms") or raw.get("synonyme")),
        "synonyms_en": _as_list(raw.get("synonyms_en") or raw.get("en_synonyms")),
        "antonyms": _as_list(raw.get("antonyms") or raw.get("gegenteil")),
        "meanings": _as_meanings(raw.get("meanings") or raw.get("bedeutungen")),
        "tags": _as_list(raw.get("tags")),
        "origin": str(raw.get("origin") or raw.get("herkunft") or "").strip(),
        "etymology": str(raw.get("etymology") or raw.get("etymologie") or "").strip(),
        "forms": raw.get("forms") if isinstance(raw.get("forms"), (dict, list)) else {},
        "related": _as_list(raw.get("related")),
        "notes": str(raw.get("notes") or raw.get("anmerkung") or "").strip(),
        "source": str(raw.get("source") or "").strip(),
    }

    # legacy redewendungen shape
    if raw.get("Bedeutung") and not entry["meanings"]:
        entry["meanings"] = _as_meanings([{
            "definition": raw.get("Bedeutung"),
            "examples": raw.get("Beispiel Sätze"),
        }])
        entry["frequency"] = str(raw.get("Wie oft wird diese verwendet") or "").strip()
        entry["origin"] = str(raw.get("Herkunft") or entry["origin"]).strip()
        entry["synonyms"] = list(dict.fromkeys(
            _as_list(raw.get("Synonyme Redewendungen"))
            + _as_list(raw.get("Synonyme Verben"))
            + entry["synonyms"]
        ))

    # precomputed search fields
    parts: list[str] = [
        entry["lemma"], entry["pos"], entry["level"], entry["frequency"],
        entry["origin"], entry["etymology"], entry["source"], entry["notes"],
        *entry["translations"], *entry["synonyms"], *entry["synonyms_en"],
        *entry["antonyms"], *entry["tags"], *entry["related"],
    ]
    if isinstance(entry["forms"], dict):
        for key, value in entry["forms"].items():
            parts.extend([str(key), " ".join(_as_list(value))])
    elif isinstance(entry["forms"], list):
        parts.extend(_as_list(entry["forms"]))
    for meaning in entry["meanings"]:
        parts.extend([
            meaning["definition"], meaning["definition_en"], meaning["notes"],
            *meaning["examples"], *meaning["examples_en"],
        ])

    entry["_lemma"] = fold(entry["lemma"])
    entry["_lemma_alt"] = fold_alt(entry["lemma"])
    entry["_trans"] = [fold(t) for t in entry["translations"]]
    entry["_trans_alt"] = [fold_alt(t) for t in entry["translations"]]
    joined = " \u241f ".join(p for p in parts if p)
    entry["_doc"] = fold(joined) + " " + fold_alt(joined)
    return entry


def load_entries(data_dir: Path) -> tuple[list[dict], list[str]]:
    entries: list[dict] = []
    problems: list[str] = []
    seen: set[str] = set()

    if not data_dir.exists():
        return entries, [f"data dir not found: {data_dir}"]

    for path in sorted(data_dir.rglob("*.json")):
        if path.name.startswith("_"):
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - report and keep loading
            problems.append(f"{path}: {exc}")
            continue

        items = raw.get("entries") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            problems.append(f"{path}: expected a list or {{'entries': [...]}}")
            continue

        for index, item in enumerate(items):
            entry = normalize_entry(item)
            if entry is None:
                problems.append(f"{path}: entry {index}: missing lemma/lang/type")
                continue
            base = entry["id"]
            if base in seen:
                counter = 2
                while f"{base}-{counter}" in seen:
                    counter += 1
                entry["id"] = f"{base}-{counter}"
                problems.append(f"{path}: duplicate id {base!r} -> {entry['id']!r}")
            seen.add(entry["id"])
            entry["_path"] = path
            entry["_index"] = index
            entries.append(entry)

    return entries, problems


# ---------------------------------------------------------------------------
# writing data back (admin: add / edit / delete)
# ---------------------------------------------------------------------------

def target_path(data_dir: Path, lang: str, etype: str) -> Path:
    return data_dir / lang / TYPE_FILE.get(etype, f"{etype}.json")


def read_data_file(path: Path) -> tuple[dict | None, list, bool]:
    """Return (wrapper, items, wrapped). Wrapper is kept for dict files."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = raw.get("entries")
        if not isinstance(items, list):
            raise ValueError("expected {'entries': [...]}")
        return raw, items, True
    if isinstance(raw, list):
        return None, raw, False
    raise ValueError("expected a list or {'entries': [...]}")


def write_data_file(path: Path, wrapper: dict | None, items: list, wrapped: bool) -> None:
    data: object = items
    if wrapped:
        data = dict(wrapper or {})
        data["entries"] = items
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def append_item(path: Path, item: dict) -> None:
    """Append one raw entry to path, keeping a {'entries': [...]} wrapper intact."""
    if path.exists():
        wrapper, items, wrapped = read_data_file(path)
    else:
        wrapper, items, wrapped = {"entries": []}, [], True
    items.append(item)
    write_data_file(path, wrapper, items, wrapped)


# ---------------------------------------------------------------------------
# search / filtering
# ---------------------------------------------------------------------------

def order_key(entry: dict) -> tuple:
    lang = LANGS.index(entry["lang"]) if entry["lang"] in LANGS else 9
    etype = TYPE_ORDER.index(entry["type"]) if entry["type"] in TYPE_ORDER else 9
    return (lang, etype, entry["_lemma"])


def search_score(entry: dict, query: str) -> int | None:
    queries = [q for q in dict.fromkeys((fold(query).strip(), fold_alt(query).strip())) if q]
    if not queries:
        return 1

    score = 0
    lemmas = (entry["_lemma"], entry["_lemma_alt"])
    docs = entry["_doc"]

    for query in queries:
        for lemma in lemmas:
            if lemma == query:
                score = max(score, 1000)
            elif lemma.startswith(query):
                score = max(score, 900 - min(100, len(lemma) - len(query)))
            elif query in lemma:
                score = max(score, 750)

        for translation in entry["_trans"] + entry["_trans_alt"]:
            if translation == query:
                score = max(score, 950)
            elif translation.startswith(query):
                score = max(score, 800 - min(100, len(translation)))
            elif query in translation:
                score = max(score, 650)

        tokens = query.split()
        if tokens and all(token in docs for token in tokens):
            score = max(score, 500)
            if any(
                docs.startswith(token)
                or (" " + token) in docs
                or ("-" + token) in docs
                for token in tokens
            ):
                score += 80

        if score == 0 and any(
            is_subsequence(query.replace(" ", ""), lemma.replace(" ", ""))
            for lemma in lemmas
        ):
            score = 150

    return score or None


def filter_entries(
    entries: list[dict],
    lang: str,
    etype: str,
    query: str,
    fav_only: bool = False,
    favorites: set[str] | None = None,
) -> list[dict]:
    favorites = favorites or set()
    hits: list[tuple[int, dict]] = []
    for entry in entries:
        if lang != "both" and entry["lang"] != lang:
            continue
        if etype != "all" and entry["type"] != etype:
            continue
        if fav_only and entry["id"] not in favorites:
            continue
        score = search_score(entry, query)
        if score is None:
            continue
        hits.append((score, entry))

    if query.strip():
        hits.sort(key=lambda item: (-item[0], order_key(item[1])))
    else:
        hits.sort(key=lambda item: order_key(item[1]))
    return [entry for _, entry in hits]


# ---------------------------------------------------------------------------
# state / clipboard
# ---------------------------------------------------------------------------

def state_file() -> Path:
    if os.name == "nt":
        base = Path(os.getenv("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    else:
        base = Path(os.getenv("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
    return base / "deutsch-tui" / "state.json"


def load_state() -> dict:
    path = state_file()
    data: dict = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:  # noqa: BLE001
            data = {}
    favorites = data.get("favorites")
    data["favorites"] = {str(x) for x in favorites} if isinstance(favorites, list) else set()
    return data


def save_state(state: dict) -> bool:
    path = state_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        out = dict(state)
        out["favorites"] = sorted(out.get("favorites", []))
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception:  # noqa: BLE001
        return False


def migrate_old_favorites(entries: list[dict], favorites: set[str]) -> set[str]:
    """Import favourites from the old RedewendungenApp once, if present."""
    if favorites:
        return favorites
    if os.name == "nt":
        base = Path(os.getenv("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    else:
        base = Path(os.getenv("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
    old = base / "RedewendungenApp" / "favorites.json"
    if not old.exists():
        return favorites
    try:
        phrases = json.loads(old.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return favorites
    if not isinstance(phrases, list):
        return favorites
    by_lemma: dict[str, str] = {}
    for entry in entries:
        if entry["type"] == "idiom":
            by_lemma.setdefault(entry["_lemma"], entry["id"])
    for phrase in phrases:
        key = fold(phrase)
        if key in by_lemma:
            favorites.add(by_lemma[key])
    return favorites


def copy_clipboard(text: str) -> bool:
    commands = [
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
        ["pbcopy"],
        ["clip"],
    ]
    payload = text.encode("utf-8")
    for command in commands:
        try:
            result = subprocess.run(
                command, input=payload,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=2, check=False,
            )
            if result.returncode == 0:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def public_entry(entry: dict) -> dict:
    return {key: value for key, value in entry.items() if not key.startswith("_")}


# ---------------------------------------------------------------------------
# plain CLI
# ---------------------------------------------------------------------------

def print_plain(entries: list[dict], limit: int = 40) -> None:
    if not entries:
        print("keine treffer")
        return
    shown = entries[:limit] if limit and limit > 0 else entries
    header = ("LANG", "TYPE", "LEMMA", "TRANSLATION")
    widths = (4, 10, 28, 44)
    print("  ".join(pad(cell, width) for cell, width in zip(header, widths)))
    print("  ".join("-" * width for width in widths))
    for entry in shown:
        translation = ", ".join(entry["translations"][:3])
        if not translation and entry["meanings"]:
            translation = entry["meanings"][0]["definition"]
        row = (
            entry["lang"].upper(),
            entry["type"],
            entry["lemma"],
            translation,
        )
        print("  ".join(pad(cell, width) for cell, width in zip(row, widths)))
    if limit and len(entries) > limit:
        print(f"\n... {len(entries) - limit} more (use --limit 0 for all)")


def do_stats(entries: list[dict]) -> None:
    print(f"{APP_NAME}: {len(entries)} entries")
    for lang in LANGS:
        subset = [entry for entry in entries if entry["lang"] == lang]
        print(f"\n{lang.upper()}  {len(subset)}")
        for etype in TYPE_ORDER:
            count = sum(1 for entry in subset if entry["type"] == etype)
            if count:
                print(f"  {TYPE_LABEL[etype]:<14}{count:>6}")


def do_check(data_dir: Path, entries: list[dict], problems: list[str]) -> int:
    errors = list(problems)
    ids = Counter(entry["id"] for entry in entries)
    for entry_id, count in ids.items():
        if count > 1:
            errors.append(f"duplicate id: {entry_id}")
    for entry in entries:
        if not entry["lemma"].strip():
            errors.append(f"{entry['id']}: empty lemma")
        if entry["lang"] not in LANGS:
            errors.append(f"{entry['id']}: bad language {entry['lang']!r}")
        if entry["type"] not in TYPE_ORDER:
            errors.append(f"{entry['id']}: bad type {entry['type']!r}")

    print(f"data:    {data_dir}")
    print(f"entries: {len(entries)}")
    for lang in LANGS:
        print(f"  {lang}: {sum(1 for entry in entries if entry['lang'] == lang)}")
    if errors:
        print()
        for error in errors:
            print(f"ERROR  {error}")
        return 1
    print("\nOK")
    return 0


def dump_items(text: str) -> list[dict]:
    """Parse a dump: one object, a list of objects, or {"entries": [...]}."""
    if not text.strip():
        raise ValueError("no JSON pasted")
    try:
        data = json.loads(text)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"invalid JSON: {exc}") from exc
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        items = data["entries"]
    elif isinstance(data, list):
        items = data
    else:
        items = [data]
    if not items:
        raise ValueError("no entries")
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"item {index} is not a JSON object")
    return items


def prepare_dump(
    data_dir: Path, items: list[dict], entries: list[dict], taken: set[str] | None = None
) -> list[tuple[Path, dict, str]]:
    """Route each item to its file and give it a free id — no field rewriting."""
    if taken is None:
        taken = {entry["id"] for entry in entries}
    prepared: list[tuple[Path, dict, str]] = []
    for index, item in enumerate(items):
        lang = _LANG_ALIASES.get(
            str(item.get("lang") or item.get("language") or "").strip().lower()
        )
        etype = _TYPE_ALIASES.get(
            str(item.get("type") or item.get("kind") or "").strip().lower()
        )
        if not lang or not etype:
            raise ValueError(f"item {index} needs 'lang' (de/en) and 'type'")
        lemma = str(item.get("lemma") or item.get("word") or "").strip()
        base_id = str(item.get("id") or "").strip() or f"{lang}-{etype}-{slug(lemma)}"
        entry_id = base_id
        suffix = 2
        while entry_id in taken:
            entry_id = f"{base_id}-{suffix}"
            suffix += 1
        item["id"] = entry_id
        taken.add(entry_id)
        prepared.append((target_path(data_dir, lang, etype), item, lemma or entry_id))
    return prepared


def write_dump(prepared: list[tuple[Path, dict, str]]) -> None:
    for path, item, _label in prepared:
        append_item(path, item)


def do_add(data_dir: Path, source: str, entries: list[dict]) -> int:
    """Dump raw JSON into data/<lang>/<type>.json — no form, no comma rules."""
    if source in ("", "-"):
        if sys.stdin.isatty():
            print("paste JSON, Ctrl-D when done", file=sys.stderr)
        try:
            text = sys.stdin.read()
        except Exception as exc:  # noqa: BLE001
            print(f"error: cannot read stdin: {exc}", file=sys.stderr)
            return 1
    else:
        try:
            text = Path(source).read_text(encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            print(f"error: cannot read {source}: {exc}", file=sys.stderr)
            return 1

    try:
        prepared = prepare_dump(data_dir, dump_items(text), entries)
        write_dump(prepared)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"error: could not write: {exc}", file=sys.stderr)
        return 1

    for path, _item, label in prepared:
        shown = path.relative_to(data_dir.parent) if data_dir.parent in path.parents else path
        print(f"added '{label}' → {shown}")
    print(f"{len(prepared)} added")
    return 0


# ---------------------------------------------------------------------------
# TUI
# ---------------------------------------------------------------------------

class TUI:
    def __init__(self, entries: list[dict], args: argparse.Namespace):
        self.entries = entries
        self.data_dir = Path(args.data_dir)
        self.lang = args.lang
        self.type = args.type_
        self.query = args.query or ""
        self.fav_only = bool(args.favorites)
        self.search_mode = False
        self.selected = 0
        self.list_scroll = 0
        self.detail_scroll = 0
        self.detail_focus = False
        self.pending_delete: str | None = None
        self.form: Form | None = None
        self._form_cursor: tuple[int, int] | None = None
        self.study = False
        self.reveal = False
        self.message = ""
        self.pairs: dict[str, int] = {}

        state = load_state()
        self.favorites = set(state["favorites"])
        if not state.get("legacy_migrated"):
            self.favorites = migrate_old_favorites(entries, self.favorites)
            state["favorites"] = self.favorites
            state["legacy_migrated"] = True
            save_state(state)

        self.filtered: list[dict] = []
        self.recompute(reset=True)

    # -- data views ---------------------------------------------------------

    def current(self) -> dict | None:
        if self.filtered and 0 <= self.selected < len(self.filtered):
            return self.filtered[self.selected]
        return None

    def recompute(self, reset: bool = False) -> None:
        self.filtered = filter_entries(
            self.entries, self.lang, self.type, self.query,
            self.fav_only, self.favorites,
        )
        if reset:
            self.selected = 0
            self.list_scroll = 0
            self.detail_scroll = 0
        if self.filtered:
            self.selected = max(0, min(self.selected, len(self.filtered) - 1))
        else:
            self.selected = 0

    def move(self, delta: int) -> None:
        if not self.filtered:
            return
        self.selected = max(0, min(len(self.filtered) - 1, self.selected + delta))
        self.detail_scroll = 0

    def cycle_lang(self) -> None:
        order = ["de", "en", "both"]
        self.lang = order[(order.index(self.lang) + 1) % len(order)]
        self.message = f"language: {self.lang.upper()}"
        self.recompute(reset=True)

    def cycle_type(self) -> None:
        order = ["all", *TYPE_ORDER]
        self.type = order[(order.index(self.type) + 1) % len(order)]
        self.message = f"type: {TYPE_LABEL.get(self.type, self.type)}"
        self.recompute(reset=True)

    def toggle_favorite(self) -> None:
        entry = self.current()
        if not entry:
            return
        if entry["id"] in self.favorites:
            self.favorites.discard(entry["id"])
            self.message = "favorite removed"
        else:
            self.favorites.add(entry["id"])
            self.message = "★ favorite saved"
        state = load_state()
        state["favorites"] = self.favorites
        save_state(state)
        if self.fav_only:
            self.recompute(reset=True)

    def toggle_study(self) -> None:
        self.study = not self.study
        self.reveal = False
        self.message = "study mode on — space reveals" if self.study else "study mode off"

    def copy_current(self) -> None:
        entry = self.current()
        if not entry:
            return
        text = entry["lemma"]
        if entry["translations"]:
            text += " — " + ", ".join(entry["translations"][:3])
        self.message = "copied" if copy_clipboard(text) else "clipboard unavailable"

    def random_entry(self) -> None:
        if self.filtered:
            self.selected = random.randrange(len(self.filtered))
            self.detail_scroll = 0

    # -- admin: add / edit / delete ----------------------------------------

    def reload(self, select_id: str | None = None) -> None:
        entries, problems = load_entries(self.data_dir)
        self.entries = entries
        self.pending_delete = None
        self.recompute()
        if select_id:
            for index, entry in enumerate(self.filtered):
                if entry["id"] == select_id:
                    self.selected = index
                    self.detail_scroll = 0
                    break
        if problems:
            self.message = f"data warning: {problems[0]}"[:120]

    def append_entry(self, path: Path, item: dict) -> None:
        append_item(path, item)

    def edit_json(self, payload: dict) -> dict | None:
        """Open the entry in $EDITOR and parse it back."""
        import curses

        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
        if not editor:
            for candidate in ("nano", "vi", "vim"):
                if shutil.which(candidate):
                    editor = candidate
                    break
        if not editor:
            self.message = "no editor found — set $EDITOR"
            return None

        fd, name = tempfile.mkstemp(prefix="deutsch-", suffix=".json")
        os.close(fd)
        path = Path(name)
        try:
            path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            before = path.read_text(encoding="utf-8")
            suspended = False
            try:
                curses.def_prog_mode()
                curses.endwin()
                suspended = True
                result = subprocess.run(
                    [*shlex.split(editor), str(path)], check=False
                )
            except Exception as exc:  # noqa: BLE001
                self.message = f"editor failed: {exc}"[:120]
                return None
            finally:
                if suspended:
                    try:
                        curses.reset_prog_mode()
                        self.stdscr.refresh()
                    except Exception:  # noqa: BLE001
                        pass

            if result.returncode != 0:
                self.message = f"editor exited {result.returncode} — not saved"
                return None
            text = path.read_text(encoding="utf-8")
            if text == before:
                self.message = "unchanged"
                return None
            try:
                data = json.loads(text)
            except Exception as exc:  # noqa: BLE001
                self.message = f"invalid JSON — {exc}"[:120]
                return None
            if not isinstance(data, dict):
                self.message = "entry must be a JSON object"
                return None
            return data
        finally:
            path.unlink(missing_ok=True)

    def form_values_from_entry(self, entry: dict) -> dict[str, str]:
        primary = entry["meanings"][0] if entry["meanings"] else {}
        return {
            "lemma": entry["lemma"],
            "lang": entry["lang"],
            "type": entry["type"],
            "pos": entry["pos"],
            "level": entry["level"],
            "frequency": entry["frequency"],
            "translations": ", ".join(entry["translations"]),
            "synonyms": ", ".join(entry["synonyms"]),
            "synonyms_en": ", ".join(entry["synonyms_en"]),
            "antonyms": ", ".join(entry["antonyms"]),
            "definition": str(primary.get("definition") or ""),
            "definition_en": str(primary.get("definition_en") or ""),
            "examples": " | ".join(primary.get("examples") or []),
            "examples_en": " | ".join(primary.get("examples_en") or []),
            "tags": ", ".join(entry["tags"]),
            "origin": entry["origin"],
            "notes": entry["notes"],
        }

    def open_form(self, mode: str) -> None:
        if mode == "edit":
            entry = self.current()
            if not entry:
                self.message = "no entry selected"
                return
            index = entry.get("_index", -1)
            try:
                _wrapper, items, _wrapped = read_data_file(entry["_path"])
            except Exception as exc:  # noqa: BLE001
                self.message = f"cannot read {entry['_path'].name}: {exc}"[:120]
                return
            if not isinstance(index, int) or not 0 <= index < len(items):
                self.message = "entry moved — reload and try again"
                return
            raw = items[index] if isinstance(items[index], dict) else {}
            self.form = Form(
                "edit",
                self.form_values_from_entry(entry),
                entry_id=entry["id"],
                path=entry["_path"],
                raw_index=index,
                raw=raw,
                extra_meanings=max(0, len(entry["meanings"]) - 1),
            )
        else:
            lang = self.lang if self.lang in LANGS else "de"
            etype = self.type if self.type in TYPE_ORDER else "verb"
            values = {key: "" for key, _label, _kind, _hint in FORM_FIELDS}
            values["lang"] = lang
            values["type"] = etype
            self.form = Form("add", values)
            self.form.editing = True
            self.form.buffer = ""
            self.form.cursor = 0
        self.message = ""

    def form_move(self, delta: int) -> None:
        form = self.form
        if not form:
            return
        if form.editing:
            self.form_commit()
        form.index = max(0, min(len(FORM_FIELDS) - 1, form.index + delta))
        form.error = ""
        form.confirm_discard = False

    def form_cycle(self, delta: int) -> None:
        form = self.form
        if not form:
            return
        key, _label, kind, _hint = FORM_FIELDS[form.index]
        if kind == "lang":
            order = LANGS
        elif kind == "type":
            order = TYPE_ORDER
        else:
            return
        current = form.values.get(key, "")
        index = order.index(current) if current in order else (0 if delta < 0 else -1)
        form.values[key] = order[(index + delta) % len(order)]
        form.error = ""
        form.confirm_discard = False

    def form_start_edit(self) -> None:
        form = self.form
        if not form:
            return
        key, _label, kind, _hint = FORM_FIELDS[form.index]
        if kind in ("lang", "type"):
            self.form_cycle(1)
            return
        form.editing = True
        form.buffer = form.values.get(key, "")
        form.cursor = len(form.buffer)
        form.error = ""

    def form_commit(self) -> None:
        form = self.form
        if not form or not form.editing:
            return
        key = FORM_FIELDS[form.index][0]
        form.values[key] = form.buffer.strip()
        form.editing = False
        form.buffer = ""
        form.cursor = 0
        form.error = ""
        form.confirm_discard = False

    def form_backspace(self) -> None:
        form = self.form
        if not form or not form.editing:
            return
        if form.cursor > 0:
            form.buffer = form.buffer[:form.cursor - 1] + form.buffer[form.cursor:]
            form.cursor -= 1

    def form_delete(self) -> None:
        form = self.form
        if not form or not form.editing:
            return
        form.buffer = form.buffer[:form.cursor] + form.buffer[form.cursor + 1:]

    def form_close(self) -> None:
        form = self.form
        if not form:
            return
        if form.dirty() and not form.confirm_discard:
            form.confirm_discard = True
            form.error = "unsaved changes — Esc again to discard"
            return
        mode = form.mode
        self.form = None
        self.message = "edit cancelled" if mode == "edit" else "add cancelled"

    def form_raw_fallback(self) -> None:
        form = self.form
        if not form:
            return
        if form.dirty() and not form.confirm_discard:
            form.confirm_discard = True
            form.error = "unsaved form changes — E again for raw JSON"
            return
        mode = form.mode
        self.form = None
        if mode == "edit":
            self.edit_current_raw()
        else:
            self.add_entry_raw()

    def save_form(self) -> None:
        form = self.form
        if not form:
            return
        if form.editing:
            self.form_commit()

        values = form.values
        lemma = values["lemma"].strip()
        if not lemma:
            form.error = "lemma is required"
            return
        lang = values["lang"]
        etype = values["type"]
        if lang not in LANGS:
            form.error = f"invalid language: {lang}"
            return
        if etype not in TYPE_ORDER:
            form.error = f"invalid type: {etype}"
            return

        merged = {k: v for k, v in form.raw.items() if not k.startswith("_")}
        for key in _LEGACY_KEYS:
            merged.pop(key, None)
        merged.update({
            "lemma": lemma,
            "lang": lang,
            "type": etype,
            "pos": values["pos"].strip(),
            "level": values["level"].strip().upper(),
            "frequency": values["frequency"].strip(),
            "translations": split_commas(values["translations"]),
            "synonyms": split_commas(values["synonyms"]),
            "synonyms_en": split_commas(values["synonyms_en"]),
            "antonyms": split_commas(values["antonyms"]),
            "tags": split_commas(values["tags"]),
            "origin": values["origin"].strip(),
            "notes": values["notes"].strip(),
        })

        raw_meanings = form.raw.get("meanings")
        if isinstance(raw_meanings, list) and raw_meanings:
            meanings = [dict(item) if isinstance(item, dict) else {} for item in raw_meanings]
        else:
            meanings = [{}]
        primary = meanings[0]
        primary["definition"] = values["definition"].strip()
        primary["definition_en"] = values["definition_en"].strip()
        primary["examples"] = split_pipes(values["examples"])
        primary["examples_en"] = split_pipes(values["examples_en"])
        meanings[0] = primary
        if len(meanings) == 1 and not any(
            primary.get(key) for key in
            ("definition", "definition_en", "examples", "examples_en", "notes")
        ):
            meanings = []
        merged["meanings"] = meanings
        if not str(merged.get("source") or "").strip():
            merged["source"] = "user"

        entry_id = form.entry_id.strip()
        if not entry_id:
            entry_id = f"{lang}-{etype}-{slug(lemma)}"
        if form.mode == "add":
            taken = {entry["id"] for entry in self.entries}
            base_id = entry_id
            suffix = 2
            while entry_id in taken:
                entry_id = f"{base_id}-{suffix}"
                suffix += 1
        merged["id"] = entry_id

        saved = normalize_entry(merged)
        if saved is None:
            form.error = "invalid entry — check lang, type and lemma"
            return

        try:
            if form.mode == "add":
                self.append_entry(target_path(self.data_dir, saved["lang"], saved["type"]), merged)
            else:
                if form.path is None:
                    form.error = "missing source file"
                    return
                wrapper, items, wrapped = read_data_file(form.path)
                index = form.raw_index
                if not 0 <= index < len(items):
                    form.error = "entry moved — Esc and reopen"
                    return
                new_path = target_path(self.data_dir, saved["lang"], saved["type"])
                if new_path == form.path:
                    items[index] = merged
                    write_data_file(form.path, wrapper, items, wrapped)
                else:
                    items.pop(index)
                    write_data_file(form.path, wrapper, items, wrapped)
                    self.append_entry(new_path, merged)
        except Exception as exc:  # noqa: BLE001
            form.error = f"save failed: {exc}"[:120]
            return

        mode = form.mode
        self.form = None
        self.reload(select_id=entry_id)
        self.message = (
            f"saved '{saved['lemma']}'" if mode == "edit"
            else f"added '{saved['lemma']}'"
        )

    def handle_form(self, ch) -> bool:
        import curses

        form = self.form
        if not form:
            return True
        if not (isinstance(ch, str) and ch in ("\x1b", "E")):
            form.confirm_discard = False

        if not isinstance(ch, str):
            if ch == curses.KEY_RESIZE:
                return True
            if ch == getattr(curses, "KEY_BTAB", -1):
                self.form_move(-1)
            elif ch == curses.KEY_UP:
                self.form_move(-1)
            elif ch == curses.KEY_DOWN:
                self.form_move(1)
            elif ch == curses.KEY_PPAGE:
                self.form_move(-5)
            elif ch == curses.KEY_NPAGE:
                self.form_move(5)
            elif ch == curses.KEY_LEFT:
                if form.editing:
                    form.cursor = max(0, form.cursor - 1)
                else:
                    self.form_cycle(-1)
            elif ch == curses.KEY_RIGHT:
                if form.editing:
                    form.cursor = min(len(form.buffer), form.cursor + 1)
                else:
                    self.form_cycle(1)
            elif ch == curses.KEY_HOME:
                if form.editing:
                    form.cursor = 0
                else:
                    form.index = 0
                    form.scroll = 0
            elif ch == curses.KEY_END:
                if form.editing:
                    form.cursor = len(form.buffer)
                else:
                    form.index = len(FORM_FIELDS) - 1
            elif ch == curses.KEY_BACKSPACE:
                self.form_backspace()
            elif ch == curses.KEY_DC:
                self.form_delete()
            elif ch == curses.KEY_ENTER:
                if form.editing:
                    self.form_commit()
                else:
                    self.form_start_edit()
            return True

        if form.editing:
            if ch == "\x1b":
                form.editing = False
                form.buffer = ""
                form.cursor = 0
                form.error = ""
            elif ch in ("\n", "\r"):
                self.form_commit()
            elif ch == "\x13":
                self.form_commit()
                self.save_form()
            elif ch in ("\x7f", "\b"):
                self.form_backspace()
            elif ch == "\x15":
                form.buffer = ""
                form.cursor = 0
            elif ch == "\t":
                self.form_commit()
                self.form_move(1)
            elif ch.isprintable():
                form.buffer = (
                    form.buffer[:form.cursor] + ch + form.buffer[form.cursor:]
                )
                form.cursor += 1
            return True

        if ch == "\x1b":
            self.form_close()
        elif ch == "\x13":
            self.save_form()
        elif ch == "\t":
            self.form_move(1)
        elif ch in ("\n", "\r"):
            self.form_start_edit()
        elif ch == "j":
            self.form_move(1)
        elif ch == "k":
            self.form_move(-1)
        elif ch == "h":
            self.form_cycle(-1)
        elif ch == "l":
            self.form_cycle(1)
        elif ch == "E":
            self.form_raw_fallback()
        return True

    def edit_current_raw(self) -> None:
        entry = self.current()
        if not entry:
            self.message = "no entry selected"
            return
        try:
            wrapper, items, wrapped = read_data_file(entry["_path"])
        except Exception as exc:  # noqa: BLE001
            self.message = f"cannot read {entry['_path'].name}: {exc}"[:120]
            return

        index = entry.get("_index", -1)
        raw = items[index] if isinstance(index, int) and 0 <= index < len(items) else {}
        if not isinstance(raw, dict):
            raw = {}

        edited = self.edit_json(public_entry(entry))
        if edited is None:
            return

        merged = {**raw, **edited}
        for key in _LEGACY_KEYS:
            merged.pop(key, None)
        merged = {k: v for k, v in merged.items() if not k.startswith("_")}
        saved = normalize_entry(merged)
        if saved is None:
            self.message = "not saved — lemma, lang and type are required"
            return
        if not str(merged.get("id") or "").strip():
            merged["id"] = saved["id"]

        new_path = target_path(self.data_dir, saved["lang"], saved["type"])
        try:
            if new_path == entry["_path"]:
                items[index] = merged
                write_data_file(entry["_path"], wrapper, items, wrapped)
            else:
                items.pop(index)
                write_data_file(entry["_path"], wrapper, items, wrapped)
                self.append_entry(new_path, merged)
        except Exception as exc:  # noqa: BLE001
            self.message = f"save failed: {exc}"[:120]
            return

        self.reload(select_id=saved["id"])
        self.message = f"saved '{saved['lemma']}'"

    def add_entry_raw(self) -> None:
        lang = self.lang if self.lang in LANGS else "de"
        etype = self.type if self.type in TYPE_ORDER else "verb"
        template = {
            "id": "",
            "lang": lang,
            "type": etype,
            "lemma": "",
            "pos": "",
            "level": "",
            "frequency": "",
            "translations": [],
            "synonyms": [],
            "synonyms_en": [],
            "antonyms": [],
            "meanings": [{
                "definition": "",
                "definition_en": "",
                "examples": [],
                "examples_en": [],
                "notes": "",
            }],
            "tags": [],
            "origin": "",
            "etymology": "",
            "forms": {},
            "related": [],
            "notes": "",
            "source": "user",
        }

        edited = self.edit_json(template)
        if edited is None:
            return
        saved = normalize_entry(edited)
        if saved is None:
            self.message = "not saved — lemma, lang and type are required"
            return

        entry_id = str(edited.get("id") or "").strip() or saved["id"]
        taken = {entry["id"] for entry in self.entries}
        base_id = entry_id
        suffix = 2
        while entry_id in taken:
            entry_id = f"{base_id}-{suffix}"
            suffix += 1
        edited["id"] = entry_id
        saved = normalize_entry(edited)
        if saved is None:
            self.message = "not saved — invalid entry"
            return

        path = target_path(self.data_dir, saved["lang"], saved["type"])
        try:
            self.append_entry(path, edited)
        except Exception as exc:  # noqa: BLE001
            self.message = f"save failed: {exc}"[:120]
            return

        self.reload(select_id=entry_id)
        self.message = f"added '{saved['lemma']}'"

    def dump_raw(self) -> None:
        """Leave curses, paste raw JSON (1–3 entries, Ctrl-D), file it away."""
        import curses

        curses.def_prog_mode()
        curses.endwin()
        try:
            print("paste JSON (one or several entries), Ctrl-D when done · Ctrl-C cancels", flush=True)
            try:
                text = sys.stdin.read()
            except KeyboardInterrupt:
                text = ""
        finally:
            curses.reset_prog_mode()
            self.stdscr.refresh()
        if not text.strip():
            self.message = "dump cancelled"
            return
        try:
            prepared = prepare_dump(self.data_dir, dump_items(text), self.entries)
            write_dump(prepared)
        except ValueError as exc:
            self.message = f"dump failed: {exc}"[:120]
            return
        except Exception as exc:  # noqa: BLE001
            self.message = f"dump failed: {exc}"[:120]
            return
        self.reload(select_id=prepared[0][1]["id"])
        count = len(prepared)
        self.message = f"dumped {count} entr{'y' if count == 1 else 'ies'}"

    def delete_current(self) -> None:
        entry = self.current()
        if not entry:
            self.message = "no entry selected"
            return
        if self.pending_delete != entry["id"]:
            self.pending_delete = entry["id"]
            self.message = f"press d again to delete '{entry['lemma']}'"
            return

        self.pending_delete = None
        try:
            wrapper, items, wrapped = read_data_file(entry["_path"])
        except Exception as exc:  # noqa: BLE001
            self.message = f"cannot read {entry['_path'].name}: {exc}"[:120]
            return
        index = entry.get("_index", -1)
        if not isinstance(index, int) or not 0 <= index < len(items):
            self.message = "delete failed — entry moved, try again"
            return

        items.pop(index)
        try:
            write_data_file(entry["_path"], wrapper, items, wrapped)
        except Exception as exc:  # noqa: BLE001
            self.message = f"delete failed: {exc}"[:120]
            return

        if entry["id"] in self.favorites:
            self.favorites.discard(entry["id"])
            state = load_state()
            state["favorites"] = self.favorites
            save_state(state)
        self.reload()
        self.message = f"deleted '{entry['lemma']}'"

    # -- rendering helpers --------------------------------------------------

    def attr(self, name: str, extra: int = 0) -> int:
        if name == "title":
            import curses

            extra |= curses.A_BOLD
            name = "accent"
        return self.pairs.get(name, 0) | extra

    def sel_attr(self) -> int:
        import curses

        pair = self.pairs.get("sel", 0)
        if pair:
            return pair | curses.A_BOLD
        return curses.A_REVERSE | curses.A_BOLD

    def put(self, y: int, x: int, text: str, attr: int = 0, maxw: int | None = None) -> None:
        screen = self.stdscr
        height, width = screen.getmaxyx()
        if y < 0 or y >= height or x >= width or not text:
            return
        if x < 0:
            text = text[-x:]
            x = 0
        available = width - x
        if maxw is not None:
            available = min(available, maxw)
        if available <= 0:
            return
        text = clip(text, available)
        if not text:
            return
        try:
            screen.addstr(y, x, text, attr)
        except Exception:  # noqa: BLE001 - bottom-right corner etc.
            pass

    def fill(self, y: int, x: int, height: int, width: int, attr: int = 0) -> None:
        row = " " * max(0, width)
        for yy in range(y, min(y + height, self.stdscr.getmaxyx()[0])):
            self.put(yy, x, row, attr, maxw=width)

    def box(self, y: int, x: int, height: int, width: int, title: str = "", attr: int = 0) -> None:
        if height < 2 or width < 2:
            return
        self.fill(y, x, height, width, 0)
        border = self.attr("dim") | attr
        tl, tr, bl, br, hz, vt = "┌", "┐", "└", "┘", "─", "│"
        self.put(y, x, tl, border)
        self.put(y, x + width - 1, tr, border)
        self.put(y + height - 1, x, bl, border)
        self.put(y + height - 1, x + width - 1, br, border)
        for i in range(1, width - 1):
            self.put(y, x + i, hz, border)
            self.put(y + height - 1, x + i, hz, border)
        for i in range(1, height - 1):
            self.put(y + i, x, vt, border)
            self.put(y + i, x + width - 1, vt, border)
        if title and width > 6:
            self.put(y, x + 2, f" {title} ", border | self.attr("accent"), maxw=width - 4)

    # -- colour setup -------------------------------------------------------

    def setup_colors(self) -> None:
        import curses

        self.pairs = {}
        if not curses.has_colors():
            return
        try:
            curses.start_color()
        except Exception:  # noqa: BLE001
            return
        try:
            curses.use_default_colors()
            default_bg = -1
        except Exception:  # noqa: BLE001
            default_bg = 0

        if curses.COLORS >= 256:
            spec = {
                "accent": (111, default_bg),
                "green": (114, default_bg),
                "orange": (179, default_bg),
                "magenta": (141, default_bg),
                "red": (203, default_bg),
                "dim": (60, default_bg),
                "fg": (189, default_bg),
                "blue": (75, default_bg),
                "sel": (231, 237),
            }
        else:
            spec = {
                "accent": (curses.COLOR_CYAN, default_bg),
                "green": (curses.COLOR_GREEN, default_bg),
                "orange": (curses.COLOR_YELLOW, default_bg),
                "magenta": (curses.COLOR_MAGENTA, default_bg),
                "red": (curses.COLOR_RED, default_bg),
                "dim": (curses.COLOR_WHITE, default_bg),
                "fg": (curses.COLOR_WHITE, default_bg),
                "blue": (curses.COLOR_BLUE, default_bg),
                "sel": (curses.COLOR_BLACK, curses.COLOR_CYAN),
            }

        for index, (name, (fg, bg)) in enumerate(spec.items(), start=1):
            try:
                curses.init_pair(index, fg, bg)
            except Exception:  # noqa: BLE001
                try:
                    curses.init_pair(index, fg, 0)
                except Exception:  # noqa: BLE001
                    continue
            self.pairs[name] = curses.color_pair(index)

    # -- layout -------------------------------------------------------------

    def draw(self) -> None:
        import curses

        screen = self.stdscr
        height, width = screen.getmaxyx()
        screen.erase()

        if height < 12 or width < 64:
            self.put(
                0, 0,
                clip("terminal too small — need >= 64x12 (q quits)", max(1, width - 1)),
                self.attr("red", curses.A_BOLD),
            )
            try:
                curses.curs_set(0)
            except Exception:  # noqa: BLE001
                pass
            screen.refresh()
            return

        accent = self.attr("accent", curses.A_BOLD)
        dim = self.attr("dim")

        # header
        self.put(0, 0, "▌ DEUTSCH", accent)
        if width > 34:
            self.put(0, 10, "german · english · idioms", dim)
        right = f"{len(self.entries)} entries"
        if width > 58:
            self.put(0, max(0, width - disp_width(right) - 1), right, dim)

        # search line
        self.put(1, 0, " / ", accent)
        state = f"{self.lang.upper()} · {TYPE_SHORT.get(self.type, self.type)}"
        state_x = max(3, width - disp_width(state) - 2)
        query_width = max(5, state_x - 3)
        if self.query:
            self.put(1, 3, clip(self.query, query_width), self.attr("fg", curses.A_BOLD))
        else:
            self.put(1, 3, clip("type to search…", query_width), dim)
        if width > 52:
            self.put(1, state_x, state, self.attr("blue"))
        if self.study:
            badge = "STUDY"
            badge_x = max(3, state_x - disp_width(badge) - 3)
            self.put(1, badge_x, badge, self.attr("orange", curses.A_BOLD))

        self.put(2, 0, "─" * max(1, width - 1), dim)

        top = 3
        footer = height - 1
        body_height = footer - top

        if self.detail_focus:
            self.draw_detail(top, 0, body_height, width)
        elif width >= 104:
            left_w = 22
            list_w = max(36, int((width - left_w) * 0.42))
            detail_w = width - left_w - list_w
            self.draw_left(top, 0, body_height, left_w)
            self.draw_list(top, left_w, body_height, list_w)
            self.draw_detail(top, left_w + list_w, body_height, detail_w)
        elif width >= 78:
            left_w = 18
            list_w = max(34, int((width - left_w) * 0.45))
            detail_w = width - left_w - list_w
            self.draw_left(top, 0, body_height, left_w)
            self.draw_list(top, left_w, body_height, list_w)
            self.draw_detail(top, left_w + list_w, body_height, detail_w)
        else:
            list_w = max(30, int(width * 0.44))
            detail_w = width - list_w
            self.draw_list(top, 0, body_height, list_w)
            self.draw_detail(top, list_w, body_height, detail_w)

        # footer (row below the panels; no separator so it never fights the keys)
        if self.message:
            help_text = self.message
            help_attr = self.attr("orange", curses.A_BOLD)
        else:
            if width >= 110:
                help_text = "j/k move  / search  l lang  t type  s study  f fav  p detail  e edit  a add  A dump  d d del  ? help  q quit"
            elif width >= 88:
                help_text = "j/k  /  l lang  t type  s study  p detail  e edit  a add  A dump  ? help  q quit"
            else:
                help_text = "j/k  /  l  t  s  p  e  a  A  ?  q"
            help_attr = dim
        position = f"{self.selected + 1 if self.filtered else 0}/{len(self.filtered)}"
        position_x = max(0, width - disp_width(position) - 1)
        self.put(footer, 0, clip(help_text, max(1, position_x - 1)), help_attr)
        self.put(footer, position_x, position, dim)

        if self.form is not None:
            self.draw_form()

        if self.form is not None and self.form.editing and self._form_cursor:
            try:
                curses.curs_set(1)
                screen.move(*self._form_cursor)
            except Exception:  # noqa: BLE001
                pass
        elif self.search_mode:
            try:
                curses.curs_set(1)
                screen.move(1, min(width - 2, 3 + disp_width(self.query)))
            except Exception:  # noqa: BLE001
                pass
        else:
            try:
                curses.curs_set(0)
            except Exception:  # noqa: BLE001
                pass

        screen.refresh()

    def draw_left(self, y: int, x: int, height: int, width: int) -> None:
        self.box(y, x, height, width, title="FILTER")
        inner = width - 2
        lang_counts = Counter(entry["lang"] for entry in self.entries)
        base = [entry for entry in self.entries if self.lang == "both" or entry["lang"] == self.lang]
        type_counts = Counter(entry["type"] for entry in base)

        lines: list[tuple[str, str]] = [("LANG", "dim")]
        for lang in ("de", "en", "both"):
            count = len(self.entries) if lang == "both" else lang_counts.get(lang, 0)
            mark = "›" if self.lang == lang else " "
            lines.append((f" {mark} {lang.upper():<4}{count:>6}", "accent" if self.lang == lang else "fg"))

        lines.append(("", "fg"))
        lines.append(("TYPE", "dim"))
        label_width = max(5, inner - 8)
        for etype in ("all", *TYPE_ORDER):
            count = len(base) if etype == "all" else type_counts.get(etype, 0)
            if etype != "all" and count == 0:
                continue
            mark = "›" if self.type == etype else " "
            label = TYPE_SHORT.get(etype, etype)[:label_width]
            lines.append((f" {mark} {label:<{label_width}}{count:>5}",
                          "accent" if self.type == etype else "fg"))

        lines.append(("", "fg"))
        lines.append((f" FAVS   {'on' if self.fav_only else 'off'}",
                      "orange" if self.fav_only else "dim"))
        lines.append((f" STUDY  {'on' if self.study else 'off'}",
                      "orange" if self.study else "dim"))

        for index, (text, style) in enumerate(lines):
            if index >= height - 2:
                break
            self.put(y + 1 + index, x + 1, pad(clip(text, inner), inner), self.attr(style))

    # list rows
    def row_parts(self, entry: dict, width: int) -> tuple[str, str, str, str, int]:
        badge = entry["lang"].upper().ljust(2)
        glyph = TYPE_GLYPH.get(entry["type"], "·")
        translation = self.translation_text(entry)
        fixed = 7
        available = max(0, width - fixed)
        if translation and available > 8:
            lemma_w = max(8, int(available * 0.58))
            trans_w = max(0, available - lemma_w)
        else:
            lemma_w = available
            trans_w = 0
        lemma = pad(clip(entry["lemma"], max(1, lemma_w - 1)), lemma_w)
        trans = pad(clip(translation, max(0, trans_w - 1)), trans_w) if trans_w else ""
        return badge, glyph, lemma, trans, lemma_w

    def translation_text(self, entry: dict) -> str:
        if self.study and not self.reveal:
            return "•••"
        if entry["translations"]:
            return " · ".join(entry["translations"][:3])
        if entry["meanings"]:
            return entry["meanings"][0]["definition"]
        return ""

    def row_text(self, entry: dict, width: int) -> str:
        badge, glyph, lemma, trans, _ = self.row_parts(entry, width)
        return "▌ " + badge + " " + glyph + " " + lemma + trans

    def row_segments(self, y: int, x: int, width: int, entry: dict) -> None:
        badge, glyph, lemma, trans, lemma_w = self.row_parts(entry, width)
        self.put(y, x, "  ")
        self.put(y, x + 2, badge, self.attr(LANG_COLOR.get(entry["lang"], "fg"), 0))
        self.put(y, x + 4, " ")
        self.put(y, x + 5, glyph, self.attr(TYPE_COLOR.get(entry["type"], "fg"), 0))
        self.put(y, x + 6, " ")
        self.put(y, x + 7, lemma, self.attr("fg"))
        if trans:
            self.put(y, x + 7 + lemma_w, trans, self.attr("dim"))

    def draw_list(self, y: int, x: int, height: int, width: int) -> None:
        title = f"{TYPE_SHORT.get(self.type, 'alle')} · {len(self.filtered)}"
        self.box(y, x, height, width, title=title)
        inner_h = height - 2
        inner_w = width - 2
        if not self.filtered:
            self.put(y + 1, x + 1, pad("  keine treffer", inner_w), self.attr("dim"))
            return

        if self.selected < self.list_scroll:
            self.list_scroll = self.selected
        if self.selected >= self.list_scroll + inner_h:
            self.list_scroll = self.selected - inner_h + 1
        max_scroll = max(0, len(self.filtered) - inner_h)
        self.list_scroll = max(0, min(self.list_scroll, max_scroll))

        for index in range(inner_h):
            item_index = self.list_scroll + index
            if item_index >= len(self.filtered):
                break
            entry = self.filtered[item_index]
            if item_index == self.selected:
                self.put(
                    y + 1 + index, x + 1,
                    pad(self.row_text(entry, inner_w), inner_w),
                    self.sel_attr(),
                )
            else:
                self.row_segments(y + 1 + index, x + 1, inner_w, entry)

    # detail
    def detail_lines(self, entry: dict) -> list[tuple[str, str]]:
        hidden = self.study and not self.reveal
        lines: list[tuple[str, str]] = []

        lines.append((entry["lemma"], "title"))
        lines.append(("", "text"))

        meta = [TYPE_LABEL.get(entry["type"], entry["type"]).upper()]
        if entry["pos"]:
            meta.append(entry["pos"])
        meta.append(entry["lang"].upper())
        if entry["level"]:
            meta.append(entry["level"])
        if entry["frequency"]:
            meta.append(entry["frequency"])
        lines.append((" · ".join(meta), "meta"))
        lines.append(("", "text"))

        if hidden:
            lines.append(("[ study · translations hidden — space to reveal ]", "warn"))
            lines.append(("", "text"))
        else:
            if entry["translations"]:
                lines.append(("EN" if entry["lang"] == "de" else "DE", "label"))
                lines.append((", ".join(entry["translations"]), "green"))
            if entry["synonyms_en"]:
                lines.append(("EN synonyms", "label"))
                lines.append((", ".join(entry["synonyms_en"]), "green"))
            if entry["synonyms"]:
                lines.append(("Synonyme", "label"))
                lines.append((", ".join(entry["synonyms"]), "text"))
            if entry["antonyms"]:
                lines.append(("Gegenteil", "label"))
                lines.append((", ".join(entry["antonyms"]), "text"))

        if entry["tags"]:
            lines.append(("Tags: " + ", ".join(entry["tags"]), "dim"))
        if entry["origin"]:
            lines.append(("Herkunft: " + entry["origin"], "dim"))
        if entry["etymology"]:
            lines.append(("Etymologie: " + entry["etymology"], "dim"))

        if isinstance(entry["forms"], dict) and entry["forms"]:
            for key, value in entry["forms"].items():
                rendered = ", ".join(_as_list(value)) if not isinstance(value, str) else value
                if rendered:
                    lines.append((f"{key}: {rendered}", "dim"))
        elif isinstance(entry["forms"], list) and entry["forms"]:
            lines.append(("Formen: " + ", ".join(_as_list(entry["forms"])), "dim"))

        if lines and lines[-1][0]:
            lines.append(("", "text"))

        for index, meaning in enumerate(entry["meanings"], start=1):
            definition = meaning["definition"] or "…"
            lines.append((f"{index}. {definition}", "text"))
            if meaning["definition_en"] and not hidden:
                lines.append((f"   EN: {meaning['definition_en']}", "dim"))
            for example in meaning["examples"]:
                lines.append((f"   • {example}", "example"))
            if not hidden:
                for example in meaning["examples_en"]:
                    lines.append((f"   ↳ {example}", "example_en"))
            if meaning["notes"]:
                lines.append((f"   {meaning['notes']}", "dim"))
            lines.append(("", "text"))

        if entry["notes"]:
            lines.append(("Notiz", "label"))
            lines.append((entry["notes"], "dim"))
            lines.append(("", "text"))
        if entry["related"]:
            lines.append(("Verwandt: " + ", ".join(entry["related"]), "dim"))

        if not entry["meanings"]:
            lines.append(("no definition yet", "dim"))
        return lines

    def detail_phys(self, entry: dict, width: int) -> list[tuple[str, str]]:
        physical: list[tuple[str, str]] = []
        for text, style in self.detail_lines(entry):
            if not text:
                physical.append(("", style))
                continue
            wrapped = wrap(text, max(10, width))
            physical.append((wrapped[0], style))
            for continuation in wrapped[1:]:
                physical.append(("  " + continuation, style))
        return physical

    def draw_detail(self, y: int, x: int, height: int, width: int) -> None:
        entry = self.current()
        title = f"DETAIL · {entry['lang'].upper()}" if entry else "DETAIL"
        self.box(y, x, height, width, title=title)
        if not entry:
            self.put(y + 1, x + 1, pad("  wähle einen eintrag", width - 2), self.attr("dim"))
            return

        content_width = max(10, width - 3)
        physical = self.detail_phys(entry, content_width)
        inner_h = height - 2
        max_scroll = max(0, len(physical) - inner_h)
        self.detail_scroll = max(0, min(self.detail_scroll, max_scroll))

        for index in range(inner_h):
            item_index = self.detail_scroll + index
            if item_index >= len(physical):
                break
            text, style = physical[item_index]
            self.put(y + 1 + index, x + 1, clip(text, content_width), self.attr(style))

        if max_scroll > 0 and width > 6:
            for index in range(inner_h):
                self.put(y + 1 + index, x + width - 2, "│", self.attr("dim"))
            bar_h = max(1, int(inner_h * inner_h / max(1, len(physical))))
            bar_y = y + 1 + int((inner_h - bar_h) * self.detail_scroll / max(1, max_scroll))
            for index in range(bar_h):
                if bar_y + index < y + height - 1:
                    self.put(bar_y + index, x + width - 2, "█", self.attr("accent"))

    # form overlay

    def form_display(self, key: str, value: str, kind: str) -> str:
        if key == "lang":
            return value.upper()
        if key == "type":
            return TYPE_LABEL.get(value, value)
        return value

    def draw_form(self) -> None:
        import curses

        form = self.form
        self._form_cursor = None
        if not form:
            return

        height, width = self.stdscr.getmaxyx()
        box_w = min(84, max(44, width - 6))
        box_h = min(len(FORM_FIELDS) + 6, max(10, height - 4))
        y = max(0, (height - box_h) // 2)
        x = max(0, (width - box_w) // 2)

        label = "EDIT" if form.mode == "edit" else "NEW"
        meta = f"{form.values['lang'].upper()} {TYPE_SHORT.get(form.values['type'], form.values['type'])}"
        title = f"{label} · {meta}"
        if form.extra_meanings:
            plural = "s" if form.extra_meanings != 1 else ""
            title += f" · +{form.extra_meanings} meaning{plural} kept"

        self.box(y, x, box_h, box_w, title=title, attr=self.attr("accent"))
        rows_h = max(1, box_h - 3)
        label_w = min(18, max(12, box_w // 4))
        label_x = x + 2
        value_x = label_x + label_w + 1
        value_w = max(4, x + box_w - 1 - value_x)

        if form.index < form.scroll:
            form.scroll = form.index
        if form.index >= form.scroll + rows_h:
            form.scroll = form.index - rows_h + 1
        form.scroll = max(0, min(form.scroll, max(0, len(FORM_FIELDS) - rows_h)))

        for row in range(rows_h):
            index = form.scroll + row
            if index >= len(FORM_FIELDS):
                break
            key, field_label, kind, _hint = FORM_FIELDS[index]
            selected = index == form.index
            editing = selected and form.editing
            row_y = y + 1 + row

            raw_value = form.buffer if editing else form.values.get(key, "")
            display = self.form_display(key, raw_value, kind)
            if not display:
                display = "—"
            marker = "› " if selected else "  "
            label_text = pad(marker + field_label, label_w)

            if selected:
                line = pad(" " + label_text + " " + display, box_w - 2)
                self.put(row_y, x + 1, line, self.sel_attr())
                if editing:
                    visible, cursor = window_text(display, form.cursor, value_w)
                    self.put(row_y, value_x, pad(visible, value_w), self.sel_attr())
                    self._form_cursor = (row_y, min(value_x + cursor, x + box_w - 2))
            else:
                self.put(row_y, label_x, label_text, self.attr("dim"))
                self.put(row_y, value_x, clip(display, value_w), self.attr("fg"))

        if form.editing:
            hint = "Enter commit · Esc cancel field · Ctrl-S save"
            hint_attr = self.attr("dim")
        elif form.error:
            hint = form.error
            hint_attr = self.attr("orange", curses.A_BOLD)
        else:
            field_hint = FORM_FIELDS[form.index][3]
            hint = "Tab move · Enter edit · Ctrl-S save · Esc cancel · E raw JSON"
            if field_hint:
                hint = f"{field_hint} · {hint}"
            hint_attr = self.attr("dim")
        self.put(y + box_h - 2, x + 1, pad(" " + hint, box_w - 2), hint_attr)

    # help
    def help_overlay(self) -> None:
        import curses

        height, width = self.stdscr.getmaxyx()
        box_h = min(24, height - 4)
        box_w = min(62, width - 4)
        y = max(0, (height - box_h) // 2)
        x = max(0, (width - box_w) // 2)

        rows = [
            ("j / k  ↑ ↓", "move selection"),
            ("g / G", "top / bottom"),
            ("J / K", "scroll detail one line"),
            ("PgUp / PgDn", "scroll detail one page"),
            ("/", "search (Esc clears, Enter keeps)"),
            ("l", "language: DE → EN → BOTH"),
            ("t", "type: all → verbs → adjectives → …"),
            ("s", "study mode (hide translations)"),
            ("space", "reveal in study mode"),
            ("f / F", "favorite / favorites only"),
            ("c", "copy word + translation"),
            ("r", "random entry"),
            ("p", "full-width detail panel"),
            ("e / a", "edit / add entry (form)"),
            ("E", "edit the raw JSON in $EDITOR"),
            ("A", "dump raw JSON (paste, Ctrl-D) — one or several entries"),
            ("d d", "delete entry (twice)"),
            ("?", "this help"),
            ("q", "quit"),
        ]

        while True:
            self.box(y, x, box_h, box_w, title="KEYS", attr=self.attr("accent"))
            for index, (key, description) in enumerate(rows):
                if index >= box_h - 2:
                    break
                self.put(y + 1 + index, x + 2, pad(key, 13), self.attr("accent", curses.A_BOLD))
                self.put(y + 1 + index, x + 16, clip(description, box_w - 18), self.attr("fg"))
            self.put(y + box_h - 1, x + 2, " any key closes ", self.attr("dim"))
            self.stdscr.refresh()
            try:
                ch = self.stdscr.get_wch()
            except Exception:  # noqa: BLE001
                return
            if ch == curses.KEY_RESIZE:
                height, width = self.stdscr.getmaxyx()
                box_h = min(24, height - 4)
                box_w = min(62, width - 4)
                y = max(0, (height - box_h) // 2)
                x = max(0, (width - box_w) // 2)
                continue
            return

    # -- input --------------------------------------------------------------

    def handle(self, ch) -> bool:
        import curses

        self.message = ""
        if self.pending_delete and not (isinstance(ch, str) and ch == "d"):
            self.pending_delete = None
        if self.form is not None:
            return self.handle_form(ch)

        if isinstance(ch, int):
            if ch == curses.KEY_RESIZE:
                return True
            if ch == curses.KEY_BACKSPACE:
                if self.search_mode and self.query:
                    self.query = self.query[:-1]
                    self.recompute(reset=True)
                return True
            if ch == curses.KEY_UP:
                self.move(-1)
                return True
            if ch == curses.KEY_DOWN:
                self.move(1)
                return True
            if ch == curses.KEY_PPAGE:
                self.detail_scroll = max(0, self.detail_scroll - max(1, self.stdscr.getmaxyx()[0] - 6))
                return True
            if ch == curses.KEY_NPAGE:
                self.detail_scroll += max(1, self.stdscr.getmaxyx()[0] - 6)
                return True
            if ch == curses.KEY_HOME:
                self.selected = 0
                self.detail_scroll = 0
                return True
            if ch == curses.KEY_END:
                self.selected = max(0, len(self.filtered) - 1)
                self.detail_scroll = 0
                return True
            if ch in (curses.KEY_ENTER,):
                self.search_mode = False
                return True
            return True

        if not isinstance(ch, str):
            return True

        if self.search_mode:
            if ch == "\x1b":
                self.query = ""
                self.search_mode = False
                self.recompute(reset=True)
            elif ch in ("\n", "\r"):
                self.search_mode = False
            elif ch in ("\x7f", "\b"):
                if self.query:
                    self.query = self.query[:-1]
                    self.recompute(reset=True)
            elif ch == "\x15":  # Ctrl-U
                self.query = ""
                self.recompute(reset=True)
            elif ch.isprintable():
                self.query += ch
                self.recompute(reset=True)
            return True

        if ch == "q":
            return False
        if ch == "/":
            self.search_mode = True
        elif ch in ("j",):
            self.move(1)
        elif ch in ("k",):
            self.move(-1)
        elif ch == "g":
            self.selected = 0
            self.detail_scroll = 0
        elif ch == "G":
            self.selected = max(0, len(self.filtered) - 1)
            self.detail_scroll = 0
        elif ch == "l":
            self.cycle_lang()
        elif ch == "t":
            self.cycle_type()
        elif ch == "f":
            self.toggle_favorite()
        elif ch == "F":
            self.fav_only = not self.fav_only
            self.message = "favorites only" if self.fav_only else "all entries"
            self.recompute(reset=True)
        elif ch == "s":
            self.toggle_study()
        elif ch == " ":
            if self.study:
                self.reveal = not self.reveal
                self.message = "revealed" if self.reveal else "hidden"
            else:
                self.study = True
                self.reveal = False
                self.message = "study mode on — space reveals"
        elif ch == "c":
            self.copy_current()
        elif ch == "r":
            self.random_entry()
        elif ch == "p":
            self.detail_focus = not self.detail_focus
            self.detail_scroll = 0
            self.message = "detail panel: full width" if self.detail_focus else "detail panel: normal"
        elif ch == "J":
            self.detail_scroll += 1
        elif ch == "K":
            self.detail_scroll = max(0, self.detail_scroll - 1)
        elif ch == "e":
            self.open_form("edit")
        elif ch == "a":
            self.open_form("add")
        elif ch == "A":
            self.dump_raw()
        elif ch == "E":
            self.edit_current_raw()
        elif ch == "d":
            self.delete_current()
        elif ch == "?":
            self.help_overlay()
        return True

    # -- entry point --------------------------------------------------------

    def run(self) -> None:
        try:
            import curses
        except Exception as exc:  # noqa: BLE001
            raise SystemExit(
                f"TUI needs the curses module ({exc}). "
                "Use --plain for non-interactive output; on Windows: pip install windows-curses"
            ) from exc

        if os.name != "nt":
            os.environ.setdefault("ESCDELAY", "25")

        def _inner(screen):
            self.stdscr = screen
            self.setup_colors()
            if os.name != "nt":
                try:
                    import termios

                    attrs = termios.tcgetattr(sys.stdin.fileno())
                    attrs[0] &= ~(termios.IXON | termios.IXOFF)
                    termios.tcsetattr(
                        sys.stdin.fileno(), termios.TCSANOW, attrs
                    )
                except Exception:  # noqa: BLE001
                    pass
            try:
                curses.curs_set(0)
            except Exception:  # noqa: BLE001
                pass
            screen.keypad(True)
            while True:
                self.draw()
                try:
                    ch = screen.get_wch()
                except KeyboardInterrupt:
                    break
                except Exception:  # noqa: BLE001
                    continue
                if not self.handle(ch):
                    break

        curses.wrapper(_inner)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="Calm TUI for German/English verbs, adjectives, nouns, idioms, phrases and Wiktionary.",
    )
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA,
                        help=f"data directory (default: {DEFAULT_DATA})")
    parser.add_argument("--lang", choices=["de", "en", "both"], default="both",
                        help="language filter (default: both)")
    parser.add_argument("--type", "-t", dest="type_",
                        choices=["all", *TYPE_ORDER], default="all",
                        help="entry type filter (default: all)")
    parser.add_argument("--query", "-q", default="",
                        help="search query; runs plain output instead of the TUI")
    parser.add_argument("--limit", type=int, default=40,
                        help="plain output limit, 0 = all (default: 40)")
    parser.add_argument("--json", action="store_true", help="print matching entries as JSON")
    parser.add_argument("--plain", action="store_true", help="print a table instead of the TUI")
    parser.add_argument("--tui", action="store_true", help="force the TUI even with --query")
    parser.add_argument("--favorites", action="store_true", help="only favorites")
    parser.add_argument("--check", action="store_true", help="validate data and exit")
    parser.add_argument("--stats", action="store_true", help="print counts and exit")
    parser.add_argument(
        "--add", "--dump", dest="add", nargs="?", const="-", metavar="FILE",
        help="dump raw JSON from stdin or FILE into data and exit (no form, no comma rules)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    entries, problems = load_entries(args.data_dir)

    if args.add is not None:
        return do_add(args.data_dir, args.add, entries)
    if args.check:
        return do_check(args.data_dir, entries, problems)
    if args.stats:
        do_stats(entries)
        return 0

    favorites = load_state()["favorites"] if args.favorites else set()
    if args.favorites:
        favorites = migrate_old_favorites(entries, set(favorites))

    filtered = filter_entries(
        entries, args.lang, args.type_, args.query, args.favorites, favorites
    )

    non_tty = not (sys.stdin.isatty() and sys.stdout.isatty())
    cli_mode = not args.tui and (
        args.plain or args.json or bool(args.query) or args.check or args.stats or non_tty
    )

    if cli_mode:
        if problems:
            for problem in problems[:10]:
                print(f"warning: {problem}", file=sys.stderr)
        if args.json:
            limit = args.limit if args.limit > 0 else None
            print(json.dumps([public_entry(entry) for entry in filtered[:limit]],
                             ensure_ascii=False, indent=2))
        else:
            print_plain(filtered, args.limit)
        return 0

    TUI(entries, args).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
