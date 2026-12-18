#!/usr/bin/env python3
"""allsafe — kleines TUI zum Füllen von data/de/*.json.

Start:  python3 allsafe/fill.py
Tasten: 1/2/3 Typ · ←/→ Modus · ↑/↓ Limit · s Start · q Ende

Keys stehen in allsafe/.env (gitignored),.amazonaws sonst in env-Variablen.
"""

from __future__ import annotations

import curses
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "de"
ARCHIVE = ROOT / "archive"
ENV_FILE = ROOT / "allsafe" / ".env"

TYPES = {
    "verb": DATA / "verbs.json",
    "adjective": DATA / "adjectives.json",
    "noun": DATA / "nouns.json",
}
POS = {"verb": "Verb", "adjective": "Adjektiv", "noun": "Substantiv"}
MODES = ["offline", "gemini", "groq", "openrouter"]
MODELS = {
    "gemini": "gemini-2.5-flash",
    "groq": "qwen/qwen3.8-27b",
    "openrouter": "openai/gpt-4o-mini",
}
KEY_NAMES = {
    "gemini": ["GEMINI_API_KEY", "GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3"],
    "groq": ["GROQ_API_KEY", "GROQ_API_KEY_1", "GROQ_API_KEY_2", "GROQ_API_KEY_3"],
    "openrouter": ["OPENROUTER_API_KEY", "OPENROUTER_API_KEY_1", "OPENROUTER_API_KEY_2", "OPENROUTER_API_KEY_3"],
}


def fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def slug(text: str) -> str:
    value = fold(text).replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-") or "eintrag"


def load_env() -> None:
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_json(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return {"entries": raw}
    raw.setdefault("entries", [])
    return raw


def save_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def source_lemmas(kind: str) -> list[str]:
    if kind == "verb":
        files = [ARCHIVE / "Verben" / "Verben_unregelmaeßig_Infinitiv.txt",
                 ARCHIVE / "Verben" / "Verben_regelmaesig.txt"]
        lemmas = [w for p in files if p.exists() for w in read_words(p)]
        lemmas += ["brechen", "fahren"]
    elif kind == "adjective":
        p = ARCHIVE / "Adjektive" / "Adjektive.txt"
        lemmas = read_words(p) if p.exists() else []
    else:
        lemmas = []
        for name, article in [("substantiv_singular_der.txt", "der"),
                              ("substantiv_singular_die.txt", "die"),
                              ("substantiv_singular_das.txt", "das")]:
            p = ARCHIVE / "Substantive" / name
            if p.exists():
                lemmas += [f"{article} {w}" for w in read_words(p)
                           if not w.lower().startswith(("der ", "die ", "das "))]
    seen, out = set(), []
    for w in lemmas:
        k = fold(w)
        if k and k not in seen:
            seen.add(k)
            out.append(w)
    return out


def read_words(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()
            if line.strip() and not line.startswith("#")]


def schema_hint(kind: str) -> str:
    base = {
        "lang": "de", "type": kind, "lemma": "...", "pos": POS[kind],
        "level": "A2", "frequency": "mittel", "translations": ["..."],
        "synonyms": [], "synonyms_en": [], "antonyms": [],
        "meanings": [{"definition": "...", "definition_en": "...",
                      "examples": ["..."], "examples_en": ["..."], "notes": ""}],
        "tags": [], "origin": "", "etymology": "", "related": [], "notes": "",
        "source": "allsafe",
    }
    if kind == "verb":
        base["forms"] = {"Präsens": "...", "Präteritum": "...", "Perfekt": "hat ..."}
    elif kind == "adjective":
        base["forms"] = {"Komparativ": "...", "Superlativ": "am ..."}
    else:
        base["forms"] = {"Plural": "die ..."}
    return json.dumps([base], ensure_ascii=False, indent=2)


def prompt(kind: str, lemmas: list[str]) -> str:
    return f"""Du erzeugst deutsche Vokabeln für eine Lern-App.
Antworte NUR mit einem JSON-Array, einem Objekt pro Lemma in derselben Reihenfolge.
Schema pro Objekt:
{schema_hint(kind)}
Regeln: lang="de", type="{kind}", pos="{POS[kind]}", source="allsafe".
- translations: 1-3 englische Übersetzungen.
- meanings: mindestens 1 mit definition (de), definition_en, 1-2 examples (de), 1-2 examples_en.
- Bei Verben forms mit Präsens/Präteritum/Perfekt. Bei Nomen Artikel im lemma behalten.
- Unsicher: Feld leer lassen statt erfinden. Keine Erklärungen, kein Markdown.

Lemmas: {json.dumps(lemmas, ensure_ascii=False)}"""


def parse_json(text: str) -> list:
    text = re.sub(r"^```(?:json)?\s*", "", text.strip())
    text = re.sub(r"\s*```$", "", text)
    obj = json.loads(text)
    return obj if isinstance(obj, list) else obj.get("entries", [])


def api_call(mode: str, key: str, model: str, question: str, timeout: int = 90) -> str:
    headers_base = {"User-Agent": "allsafe/1.0"}
    if mode == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        body = json.dumps({"contents": [{"parts": [{"text": question}]}],
                           "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8192}}).encode()
        req = urllib.request.Request(url, data=body, headers={**headers_base, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())["candidates"][0]["content"]["parts"][0]["text"]
    if mode == "groq":
        body = json.dumps({"model": model, "temperature": 0.2,
                           "messages": [{"role": "user", "content": question}]}).encode()
        req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", data=body,
                                     headers={**headers_base, "Authorization": f"Bearer {key}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"]
    body = json.dumps({"model": model, "temperature": 0.2,
                       "messages": [{"role": "user", "content": question}]}).encode()
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=body,
                                 headers={**headers_base, "Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())["choices"][0]["message"]["content"]


def keys_for(mode: str) -> list[str]:
    if mode == "offline":
        return []
    keys = [os.environ[n] for n in KEY_NAMES[mode] if os.environ.get(n)]
    return list(dict.fromkeys(keys))


def normalize(kind: str, raw: dict, fallback: str) -> dict:
    lemma = str(raw.get("lemma") or fallback).strip() or fallback
    meanings = raw.get("meanings") or []
    if not isinstance(meanings, list):
        meanings = []
    clean_meanings = []
    for m in meanings:
        if not isinstance(m, dict):
            continue
        clean_meanings.append({
            "definition": str(m.get("definition") or ""),
            "definition_en": str(m.get("definition_en") or ""),
            "examples": [str(x) for x in (m.get("examples") or []) if str(x).strip()],
            "examples_en": [str(x) for x in (m.get("examples_en") or []) if str(x).strip()],
            "notes": str(m.get("notes") or ""),
        })
    if not clean_meanings:
        clean_meanings = [{"definition": "", "definition_en": "",
                           "examples": [], "examples_en": [], "notes": ""}]
    return {
        "id": "",  # wird beim Speichern gesetzt
        "lang": "de", "type": kind, "lemma": lemma, "pos": POS[kind],
        "level": str(raw.get("level") or ""), "frequency": str(raw.get("frequency") or ""),
        "translations": [str(x) for x in (raw.get("translations") or []) if str(x).strip()],
        "synonyms": [str(x) for x in (raw.get("synonyms") or []) if str(x).strip()],
        "synonyms_en": [str(x) for x in (raw.get("synonyms_en") or []) if str(x).strip()],
        "antonyms": [str(x) for x in (raw.get("antonyms") or []) if str(x).strip()],
        "meanings": clean_meanings,
        "tags": [str(x) for x in (raw.get("tags") or []) if str(x).strip()],
        "origin": str(raw.get("origin") or ""), "etymology": str(raw.get("etymology") or ""),
        "forms": raw.get("forms") if isinstance(raw.get("forms"), (dict, list)) else {},
        "related": [str(x) for x in (raw.get("related") or []) if str(x).strip()],
        "notes": str(raw.get("notes") or ""),
        "source": str(raw.get("source") or "allsafe"),
    }


def append_entries(kind: str, entries: list[dict]) -> tuple[int, int]:
    """Schreibt direkt in data/de/<typ>.json. Nur neue Lemmas, keine Überschreibungen."""
    path = TYPES[kind]
    payload = load_json(path)
    existing = payload["entries"]
    index = {fold(str(e.get("lemma", ""))) for e in existing if isinstance(e, dict)}
    used = {str(e.get("id") or "") for e in existing if isinstance(e, dict)}
    added = skipped = 0
    for raw in entries:
        e = normalize(kind, raw, str(raw.get("lemma") or ""))
        key = fold(e["lemma"])
        if not key or key in index:
            skipped += 1
            continue
        base = f"de-{kind}-{slug(e['lemma'])}"
        eid, n = base, 2
        while eid in used:
            eid, n = f"{base}-{n}", n + 1
        e["id"] = eid
        used.add(eid)
        existing.append(e)
        index.add(key)
        added += 1
    if added:
        save_json(path, payload)
    return added, skipped


def generate(kind: str, mode: str, limit: int, batch: int, log) -> None:
    lemmas = source_lemmas(kind)
    payload = load_json(TYPES[kind])
    have = {fold(str(e.get("lemma", ""))) for e in payload["entries"] if isinstance(e, dict)}
    todo = [w for w in lemmas if fold(w) not in have][:limit]
    log(f"{kind}: {len(todo)} neue Lemmas, Modus {mode}")
    if not todo:
        return
    keys = keys_for(mode)
    if mode != "offline" and not keys:
        log("Keine Keys in allsafe/.env — Modus 'offline' nutzen oder Keys eintragen.")
        return
    ki = 0
    for start in range(0, len(todo), batch):
        chunk = todo[start:start + batch]
        if mode == "offline":
            items = [{"lemma": w, "source": "allsafe", "meanings": []} for w in chunk]
        else:
            key = keys[ki % len(keys)]
            try:
                items = parse_json(api_call(mode, key, MODELS[mode], prompt(kind, chunk)))
            except Exception as e:
                ki += 1
                log(f"Fehler bei Batch {start//batch+1} ({key[:8]}…): {str(e)[:90]}")
                continue
            ki += 1
        added, skipped = append_entries(kind, items if isinstance(items, list) else [])
        log(f"Batch {start//batch+1}: +{added} gespeichert, {skipped} übersprungen")
        if mode != "offline":
            time.sleep(1)


def draw(stdscr, cfg: dict, log: list[str]) -> None:
    stdscr.clear()
    h, w = stdscr.getmaxyx()
    def line(y: int, text: str) -> None:
        if 0 <= y < h:
            stdscr.addnstr(y, 0, text, w - 1)
    line(0, " allsafe — Daten für app.py  (q = Ende, s = Start, 1/2/3 = Typ, ←/→ = Modus, ↑/↓ = Limit)")
    line(1, " " + "─" * min(w - 2, 70))
    line(3, f"  Typ     :  {cfg['type']}")
    line(4, f"  Modus   :  {cfg['mode']}")
    line(5, f"  Limit   :  {cfg['limit']}   (Batch {cfg['batch']})")
    line(6, f"  Ziel    :  {TYPES[cfg['type']].relative_to(ROOT)}")
    line(8, "  Log:")
    for i, msg in enumerate(log[-8:]):
        line(9 + i, "    " + msg)
    stdscr.refresh()


def main(stdscr) -> None:
    load_env()
    curses.curs_set(0)
    stdscr.keypad(True)
    cfg = {"type": "verb", "mode": "offline", "limit": 50, "batch": 10}
    log = ["Bereit. Keys aus allsafe/.env geladen."]
    while True:
        draw(stdscr, cfg, log)
        key = stdscr.getch()
        if key in (ord("q"), 27):
            return
        if key in (ord("1"), ord("2"), ord("3")):
            cfg["type"] = ["verb", "adjective", "noun"][int(chr(key)) - 1]
        elif key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            i = MODES.index(cfg["mode"])
            i = (i + (1 if key == curses.KEY_RIGHT else -1)) % len(MODES)
            cfg["mode"] = MODES[i]
        elif key in (curses.KEY_UP, curses.KEY_DOWN):
            cfg["limit"] = max(1, cfg["limit"] + (10 if key == curses.KEY_UP else -10))
        elif key == ord("s"):
            try:
                generate(cfg["type"], cfg["mode"], cfg["limit"], cfg["batch"], log.append)
            except Exception as e:
                log.append(f"Abbruch: {str(e)[:120]}")


if __name__ == "__main__":
    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        pass
