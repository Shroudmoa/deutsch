#!/usr/bin/env python3
"""
Low-risk bulk data filler for deutsch/app.py.

Reads source lemmas, asks an LLM (Gemini / Groq / OpenRouter) to produce
schema-shaped entries, writes resumable progress + draft JSON, and can merge
into data/de/*.json.

API keys come from allsafe/.env (gitignored), env vars, or --keys-file.
Default provider: gemini (same as github/redewendungen/allsafe.py).

Examples:
  python3 allsafe/fill.py generate --type verb --limit 50
  python3 allsafe/fill.py generate --type adjective --limit 100 --provider groq
  python3 allsafe/fill.py merge --type verb --in allsafe/out/verbs_filled.json
  python3 allsafe/fill.py status
"""
from __future__ import annotations

import argparse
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
ALLSAFE = ROOT / "allsafe"
OUT = ALLSAFE / "out"
PROGRESS = ALLSAFE / "progress"

TYPE_TO_FILE = {
    "verb": DATA / "verbs.json",
    "adjective": DATA / "adjectives.json",
    "noun": DATA / "nouns.json",
}

POS = {"verb": "Verb", "adjective": "Adjektiv", "noun": "Substantiv"}

ENV_FILE = ALLSAFE / ".env"
DEFAULT_PROVIDER = os.environ.get("ALLSAFE_PROVIDER", "gemini")
DEFAULT_MODEL = os.environ.get("ALLSAFE_MODEL", "gemini-2.5-flash")


def load_env_file(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, no dependencies."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_env_file(ENV_FILE)


def fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def slug(text: str) -> str:
    value = fold(text).replace("ß", "ss")
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "entry"


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        raw = json.load(f)
    if isinstance(raw, list):
        return {"entries": raw}
    if not isinstance(raw, dict):
        raise SystemExit(f"unsupported JSON shape: {path}")
    raw.setdefault("entries", [])
    return raw


def save_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def existing_lemmas(kind: str) -> set[str]:
    payload = load_json(TYPE_TO_FILE[kind])
    out = set()
    for e in payload.get("entries", []):
        if str(e.get("type")) == kind:
            out.add(fold(str(e.get("lemma", "")).strip()))
    return out


def read_lines(path: Path) -> list[str]:
    items: list[str] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # strip leading article for noun lists like "der Hund"
        items.append(line)
    return items


def builtin_source(kind: str) -> list[str]:
    if kind == "verb":
        lemmas: list[str] = []
        for name in ["Verben_unregelmaeßig_Infinitiv.txt", "Verben_regelmaesig.txt"]:
            p = ARCHIVE / "Verben" / name
            if p.exists():
                lemmas.extend(read_lines(p))
        # include README-mentioned missing targets
        for extra in ["brechen", "fahren"]:
            lemmas.append(extra)
        # dedupe preserve order
        seen = set()
        out = []
        for x in lemmas:
            k = fold(x)
            if not k or k in seen:
                continue
            seen.add(k)
            out.append(x)
        return out
    if kind == "adjective":
        p = ARCHIVE / "Adjektive" / "Adjektive.txt"
        return read_lines(p) if p.exists() else []
    if kind == "noun":
        out: list[str] = []
        for name in ["substantiv_singular_der.txt", "substantiv_singular_die.txt", "substantiv_singular_das.txt"]:
            p = ARCHIVE / "Substantive" / name
            if not p.exists():
                continue
            article = {"substantiv_singular_der.txt": "der", "substantiv_singular_die.txt": "die", "substantiv_singular_das.txt": "das"}[name]
            for w in read_lines(p):
                out.append(f"{article} {w}" if not w.lower().startswith(("der ", "die ", "das ")) else w)
        # dedupe
        seen = set(); dedup=[]
        for x in out:
            k=fold(x)
            if k in seen: continue
            seen.add(k); dedup.append(x)
        return dedup
    raise SystemExit(f"unknown type: {kind}")


PROVIDER_KEY_NAMES = {
    "gemini": ["GEMINI_API_KEY", "GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3"],
    "groq": ["GROQ_API_KEY", "GROQ_API_KEY_1", "GROQ_API_KEY_2", "GROQ_API_KEY_3"],
    "openrouter": ["OPENROUTER_API_KEY", "OPENROUTER_API_KEY_1", "OPENROUTER_API_KEY_2", "OPENROUTER_API_KEY_3"],
}

PROVIDER_DEFAULT_MODELS = {
    "gemini": "gemini-2.5-flash",
    "groq": "llama-3.3-70b-versatile",
    "openrouter": "openai/gpt-4o-mini",
}


def load_keys(args: argparse.Namespace) -> list[str]:
    keys: list[str] = []
    if args.keys_file:
        p = Path(args.keys_file)
        if not p.is_absolute():
            p = ROOT / p
        if p.exists():
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" not in line:
                    keys.append(line)
    provider = args.provider
    for name in PROVIDER_KEY_NAMES[provider]:
        v = os.environ.get(name)
        if v and v.strip():
            keys.append(v.strip())
    env = os.environ.get(f"{provider.upper()}_API_KEYS", "")
    if env:
        keys.extend([k.strip() for k in re.split(r"[\s,]+", env) if k.strip()])
    seen = set()
    out = []
    for k in keys:
        if k in seen:
            continue
        seen.add(k)
        out.append(k)
    return out


def schema_hint(kind: str) -> str:
    base = {
        "id": f"de-{kind}-beispiel",
        "lang": "de",
        "type": kind,
        "lemma": "..." ,
        "pos": POS[kind],
        "level": "A2",
        "frequency": "mittel",
        "translations": ["..."],
        "synonyms": ["..."],
        "synonyms_en": ["..."],
        "antonyms": [],
        "meanings": [
            {
                "definition": "...",
                "definition_en": "...",
                "examples": ["..."],
                "examples_en": ["..."],
                "notes": ""
            }
        ],
        "tags": [],
        "origin": "",
        "etymology": "",
        "related": [],
        "notes": "",
        "source": "allsafe-openrouter"
    }
    if kind == "verb":
        base["forms"] = {"Präsens": "er/sie ...", "Präteritum": "er/sie ...", "Perfekt": "hat/ist ..."}
        base["lemma"] = "gehen"
    elif kind == "adjective":
        base["forms"] = {"Komparativ": "...", "Superlativ": "am ..."}
        base["lemma"] = "schnell"
    elif kind == "noun":
        base["lemma"] = "die Zeit"
        base["forms"] = {"Plural": "die ..."}
    return json.dumps(base, ensure_ascii=False, indent=2)


def build_prompt(kind: str, lemmas: list[str]) -> str:
    return f"""You generate German vocabulary data for a learning app.
Return ONLY a JSON array (no markdown, no commentary). One object per input lemma, same order.
Schema per object (match exactly; use empty string/list when unknown):
{schema_hint(kind)}

Rules:
- lang must be "de". type must be "{kind}". pos must be "{POS[kind]}".
- lemma: use the input lemma (for nouns keep/include article der/die/das when known).
- translations: 1-4 English translations.
- meanings: at least 1 item with definition (de), definition_en, 1-2 examples (de), 1-2 examples_en.
- synonyms/synonyms_en/antonyms: short lists (may be empty).
- frequency: one of sehr häufig|häufig|mittel|selten or similar short label.
- level: A1-C2 best guess.
- source: "allsafe-openrouter".
- For verbs include forms.Präsens (3rd sg), forms.Präteritum (3rd sg), forms.Perfekt (hat/ist + Partizip II).
- For adjectives include forms.Komparativ and forms.Superlativ when natural.
- For nouns include forms.Plural when natural.
- Do not invent unsafe content; keep it plain and factual. If unsure, leave field empty rather than guessing wildly.

Input lemmas (JSON): {json.dumps(lemmas, ensure_ascii=False)}"""


def api_request(provider: str, key: str, model: str, prompt: str, timeout: int) -> str:
    """One HTTP call. Returns assistant text. stdlib only."""
    if provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        body = json.dumps({
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8192},
        }).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"]

    if provider == "groq":
        body = json.dumps({
            "model": model,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=body,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]

    if provider == "openrouter":
        body = json.dumps({
            "model": model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": "You output strict JSON only."},
                {"role": "user", "content": prompt},
            ],
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://github.com/Shroudmoa/deutsch",
                "X-Title": "deutsch-allsafe-filler",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]

    raise SystemExit(f"unknown provider: {provider}")


def call_api(provider: str, keys: list[str], model: str, prompt: str, key_index: int, timeout: int = 90) -> tuple[str, int]:
    last_err = None
    for attempt in range(len(keys)):
        idx = (key_index + attempt) % len(keys)
        key = keys[idx]
        try:
            content = api_request(provider, key, model, prompt, timeout)
            return content, (idx + 1) % len(keys)
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")[:300]
            last_err = f"HTTP {e.code}: {err_body}"
            if e.code in (401, 403, 429, 500, 502, 503, 504):
                time.sleep(2 + attempt)
                continue
            raise
        except Exception as e:
            last_err = str(e)
            time.sleep(2 + attempt)
            continue
    raise RuntimeError(f"all keys failed ({provider}): {last_err}")


def extract_json_array(text: str) -> list:
    text = text.strip()
    # strip code fences
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    # direct parse
    try:
        obj = json.loads(text)
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict) and isinstance(obj.get("entries"), list):
            return obj["entries"]
    except Exception:
        pass
    # find first [...]
    m = re.search(r"\[.*\]", text, re.S)
    if m:
        obj = json.loads(m.group(0))
        if isinstance(obj, list):
            return obj
    raise ValueError("model did not return a JSON array")


def normalize_entry(kind: str, raw: dict, lemma_fallback: str) -> dict:
    lemma = str(raw.get("lemma") or lemma_fallback).strip() or lemma_fallback
    entry = {
        "id": str(raw.get("id") or f"de-{kind}-{slug(lemma)}"),
        "lang": "de",
        "type": kind,
        "lemma": lemma,
        "pos": str(raw.get("pos") or POS[kind]),
        "level": str(raw.get("level") or ""),
        "frequency": str(raw.get("frequency") or ""),
        "translations": [str(x).strip() for x in (raw.get("translations") or []) if str(x).strip()],
        "synonyms": [str(x).strip() for x in (raw.get("synonyms") or []) if str(x).strip()],
        "synonyms_en": [str(x).strip() for x in (raw.get("synonyms_en") or []) if str(x).strip()],
        "antonyms": [str(x).strip() for x in (raw.get("antonyms") or []) if str(x).strip()],
        "meanings": [],
        "tags": [str(x).strip() for x in (raw.get("tags") or []) if str(x).strip()],
        "origin": str(raw.get("origin") or ""),
        "etymology": str(raw.get("etymology") or ""),
        "forms": raw.get("forms") if isinstance(raw.get("forms"), (dict, list)) else {},
        "related": [str(x).strip() for x in (raw.get("related") or []) if str(x).strip()],
        "notes": str(raw.get("notes") or ""),
        "source": str(raw.get("source") or "allsafe-openrouter"),
    }
    meanings = raw.get("meanings") or []
    if isinstance(meanings, list):
        for m in meanings:
            if not isinstance(m, dict):
                continue
            entry["meanings"].append({
                "definition": str(m.get("definition") or ""),
                "definition_en": str(m.get("definition_en") or ""),
                "examples": [str(x).strip() for x in (m.get("examples") or []) if str(x).strip()],
                "examples_en": [str(x).strip() for x in (m.get("examples_en") or []) if str(x).strip()],
                "notes": str(m.get("notes") or ""),
            })
    if not entry["meanings"]:
        entry["meanings"] = [{"definition": "", "definition_en": "", "examples": [], "examples_en": [], "notes": ""}]
    return entry


def load_progress(done_path: Path) -> set[str]:
    done = set()
    if not done_path.exists():
        return done
    for line in done_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            lemma = obj.get("lemma") if isinstance(obj, dict) else None
            if lemma:
                done.add(fold(str(lemma)))
        except Exception:
            continue
    return done


def append_progress(done_path: Path, lemma: str, status: str, extra: dict | None = None) -> None:
    done_path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"lemma": lemma, "status": status, "ts": int(time.time())}
    if extra:
        rec.update(extra)
    with done_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def cmd_generate(args: argparse.Namespace) -> int:
    kind = args.type
    if args.source:
        source_path = (ROOT / args.source).resolve() if not os.path.isabs(args.source) else Path(args.source)
        lemmas = read_lines(source_path)
    else:
        lemmas = builtin_source(kind)

    existing = existing_lemmas(kind)
    done_path = PROGRESS / f"{kind}.jsonl"
    done = load_progress(done_path)
    todo = []
    for lemma in lemmas:
        k = fold(lemma)
        if not k or k in existing or k in done:
            continue
        todo.append(lemma)
    if args.limit and args.limit > 0:
        todo = todo[:args.limit]

    out_path = Path(args.out) if args.out else OUT / f"{kind}_filled.json"
    payload = load_json(out_path) if out_path.exists() else {"entries": []}
    out_entries = payload.get("entries", [])
    out_index = {fold(str(e.get("lemma", ""))) for e in out_entries if isinstance(e, dict)}

    print(f"type={kind} provider={args.provider} model={args.model} source_lemmas={len(lemmas)} existing={len(existing)} done={len(done)} todo={len(todo)} batch={args.batch_size}")
    if not todo:
        print("nothing to do")
        return 0
    if args.dry_run:
        for lemma in todo[:20]:
            print(" -", lemma)
        if len(todo) > 20:
            print(f" ... ({len(todo)-20} more)")
        return 0

    keys = load_keys(args)
    if not keys:
        print(f"ERROR: no API keys for provider '{args.provider}'. Check allsafe/.env or pass --keys-file.", file=sys.stderr)
        return 2

    key_index = 0
    total_new = 0
    for i in range(0, len(todo), args.batch_size):
        batch = todo[i:i+args.batch_size]
        prompt = build_prompt(kind, batch)
        try:
            content, key_index = call_api(args.provider, keys, args.model, prompt, key_index, timeout=args.timeout)
            items = extract_json_array(content)
        except Exception as e:
            for lemma in batch:
                append_progress(done_path, lemma, "error", {"error": str(e)[:200]})
            print(f"batch {i//args.batch_size+1}: ERROR {e}", file=sys.stderr)
            time.sleep(args.sleep)
            continue

        # map results by position; fallback to lemma match
        by_lemma = {}
        for it in items:
            if isinstance(it, dict):
                by_lemma[fold(str(it.get("lemma", "")))] = it
        added_this = 0
        for j, lemma in enumerate(batch):
            raw = None
            if j < len(items) and isinstance(items[j], dict):
                raw = items[j]
            if raw is None:
                raw = by_lemma.get(fold(lemma))
            if raw is None:
                append_progress(done_path, lemma, "missing")
                continue
            entry = normalize_entry(kind, raw, lemma)
            k = fold(entry["lemma"])
            if k in existing or k in out_index:
                append_progress(done_path, lemma, "skip_exists")
                continue
            out_entries.append(entry)
            out_index.add(k)
            append_progress(done_path, lemma, "ok")
            added_this += 1
            total_new += 1

        payload["entries"] = out_entries
        save_json(out_path, payload)
        print(f"batch {i//args.batch_size+1}: +{added_this} (total_new={total_new}, out={out_path.relative_to(ROOT)})")
        time.sleep(args.sleep)

    print(f"done. new={total_new} out={out_path}")
    return 0


def merge_entries(kind: str, src_path: Path, dry_run: bool = False) -> tuple[int, int]:
    target = TYPE_TO_FILE[kind]
    target_payload = load_json(target)
    target_entries = target_payload.get("entries", [])
    index = {fold(str(e.get("lemma", ""))): e for e in target_entries if isinstance(e, dict)}
    used_ids = {str(e.get("id") or "") for e in target_entries if isinstance(e, dict)}

    src_payload = load_json(src_path)
    src_entries = src_payload.get("entries", [])
    added = 0
    skipped = 0
    for raw in src_entries:
        if not isinstance(raw, dict):
            continue
        entry = normalize_entry(kind, raw, str(raw.get("lemma") or ""))
        key = fold(entry["lemma"])
        if not key or key in index:
            skipped += 1
            continue
        # ensure unique id
        base_id = str(entry.get("id") or f"de-{kind}-{slug(entry['lemma'])}")
        eid = base_id
        n = 2
        while eid in used_ids:
            eid = f"{base_id}-{n}"
            n += 1
        entry["id"] = eid
        used_ids.add(eid)
        target_entries.append(entry)
        index[key] = entry
        added += 1

    if not dry_run and added:
        target_payload["entries"] = target_entries
        save_json(target, target_payload)
    return added, skipped


def cmd_merge(args: argparse.Namespace) -> int:
    src = Path(args.input)
    if not src.is_absolute():
        src = (ROOT / src).resolve()
    if not src.exists():
        print(f"ERROR: not found: {src}", file=sys.stderr)
        return 2
    added, skipped = merge_entries(args.type, src, dry_run=args.dry_run)
    print(f"merge type={args.type} src={src.relative_to(ROOT) if src.is_relative_to(ROOT) else src} added={added} skipped={skipped} dry_run={args.dry_run}")
    return 0


def cmd_skeleton(args: argparse.Namespace) -> int:
    """Offline: create minimal schema-valid skeleton entries from source lemmas."""
    kind = args.type
    if args.source:
        source_path = (ROOT / args.source).resolve() if not os.path.isabs(args.source) else Path(args.source)
        lemmas = read_lines(source_path)
    else:
        lemmas = builtin_source(kind)
    existing = existing_lemmas(kind)
    done = load_progress(PROGRESS / f"{kind}.jsonl")
    out_path = (ROOT / args.out).resolve() if args.out and not os.path.isabs(args.out) else (Path(args.out) if args.out else OUT / f"{kind}_skeleton.json")
    payload = load_json(out_path) if out_path.exists() else {"entries": []}
    out_entries = payload.get("entries", [])
    out_index = {fold(str(e.get("lemma", ""))) for e in out_entries if isinstance(e, dict)}

    added = 0
    for lemma in lemmas:
        if added >= args.limit > 0:
            break
        key = fold(lemma)
        if not key or key in existing or key in done or key in out_index:
            continue
        raw = {
            "lemma": lemma,
            "meanings": [{"definition": "", "definition_en": "", "examples": [], "examples_en": [], "notes": ""}],
            "source": "allsafe-skeleton",
        }
        entry = normalize_entry(kind, raw, lemma)
        if kind == "noun" and not lemma.lower().startswith(("der ", "die ", "das ")):
            entry["lemma"] = f"die {lemma}"
        out_entries.append(entry)
        out_index.add(fold(entry["lemma"]))
        added += 1

    payload["entries"] = out_entries
    save_json(out_path, payload)
    print(f"skeleton type={kind} added={added} out={out_path.relative_to(ROOT)}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    for kind, path in TYPE_TO_FILE.items():
        payload = load_json(path)
        n = len([e for e in payload.get("entries", []) if isinstance(e, dict)])
        done_path = PROGRESS / f"{kind}.jsonl"
        done = len(load_progress(done_path))
        out_path = OUT / f"{kind}_filled.json"
        out_n = 0
        if out_path.exists():
            out_n = len(load_json(out_path).get("entries", []))
        print(f"{kind:10s} data={n:5d}  draft_out={out_n:5d}  progress_done={done:5d}  ({path.relative_to(ROOT)})")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="generate draft entries via LLM (gemini/groq/openrouter)")
    g.add_argument("--type", choices=sorted(TYPE_TO_FILE), required=True)
    g.add_argument("--source", help="source lemma file (default: builtin archive list)")
    g.add_argument("--out", help="output draft JSON (default: allsafe/out/<type>_filled.json)")
    g.add_argument("--limit", type=int, default=50, help="max new lemmas to process (default: 50)")
    g.add_argument("--batch-size", type=int, default=10, help="lemmas per API call (default: 10)")
    g.add_argument("--provider", choices=sorted(PROVIDER_KEY_NAMES), default=DEFAULT_PROVIDER,
                   help=f"API provider (default: {DEFAULT_PROVIDER})")
    g.add_argument("--model", default=None,
                   help="model name (default depends on provider, e.g. gemini-2.5-flash)")
    g.add_argument("--keys-file", help="file with one API key per line (gitignored)")
    g.add_argument("--sleep", type=float, default=1.0, help="seconds between batches")
    g.add_argument("--timeout", type=int, default=90, help="HTTP timeout seconds")
    g.add_argument("--dry-run", action="store_true", help="show what would be generated")
    g.set_defaults(func=cmd_generate)

    m = sub.add_parser("merge", help="merge draft entries into data/de/<type>.json (adds only, no overwrite)")
    m.add_argument("--type", choices=sorted(TYPE_TO_FILE), required=True)
    m.add_argument("--in", dest="input", required=True, help="draft JSON file")
    m.add_argument("--dry-run", action="store_true")
    m.set_defaults(func=cmd_merge)

    sk = sub.add_parser("skeleton", help="offline: create minimal schema-valid entries (no API)")
    sk.add_argument("--type", choices=sorted(TYPE_TO_FILE), required=True)
    sk.add_argument("--source", help="source lemma file (default: builtin archive list)")
    sk.add_argument("--out", help="output JSON (default: allsafe/out/<type>_skeleton.json)")
    sk.add_argument("--limit", type=int, default=100, help="max entries (default: 100)")
    sk.set_defaults(func=cmd_skeleton)

    s = sub.add_parser("status", help="show counts")
    s.set_defaults(func=cmd_status)

    args = p.parse_args()
    if getattr(args, "model", None) is None and hasattr(args, "provider"):
        args.model = PROVIDER_DEFAULT_MODELS[args.provider]
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
