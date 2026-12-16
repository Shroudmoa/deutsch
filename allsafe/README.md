# allsafe — bulk data filler (low-risk draft generator)

Small helper to generate **draft** vocabulary entries for `app.py` using OpenRouter,
then merge them into `data/de/*.json`.

It’s intentionally "good enough, then review in the app": LLM output can be wrong,
but it gives you data to work with fast.

## Safety / secrets
- **Never commit API keys.** `allsafe/.gitignore` ignores `keys.txt`, `.env`, and progress files.
- Keys are auto-loaded from `allsafe/.env` (copied from `github/redewendungen/allsafe.py` + `groqsafe.py`).
- Providers: `gemini` (default), `groq`, `openrouter`. Each uses up to 3 keys with rotation.
- Override via env (`GEMINI_API_KEY_1/2/3`, `GROQ_API_KEY_1/2/3`, `OPENROUTER_API_KEY_1/2/3`),
  provider env `ALLSAFE_PROVIDER`, model env `ALLSAFE_MODEL`, or `--keys-file`.

## What it does
- Reads source lemmas (builtin archive lists or `--source <file>`).
- Skips lemmas already in `data/de/<type>.json` and already processed in `allsafe/progress/<type>.jsonl` (resumable).
- Calls OpenRouter (round-robin across 3 keys, retries on 429/5xx).
- Writes draft JSON to `allsafe/out/<type>_filled.json`.
- `merge` adds new entries into `data/de/<type>.json` (adds only, does **not** overwrite existing entries).

## Usage
```sh
cd /root/main/github/deutsch

# see status
python3 allsafe/fill.py status

# dry-run (no API call) - shows what would be generated
python3 allsafe/fill.py generate --type verb --limit 20 --dry-run

# generate 50 verb drafts (default: gemini, keys from allsafe/.env)
python3 allsafe/fill.py generate --type verb --limit 50 --batch-size 10

# use groq instead
python3 allsafe/fill.py generate --type verb --limit 50 --provider groq --model llama-3.3-70b-versatile

# generate adjectives from archive list
python3 allsafe/fill.py generate --type adjective --source archive/Adjektive/Adjektive.txt --limit 100

# generate nouns (builtin = der/die/das singular lists, with article prefixed)
python3 allsafe/fill.py generate --type noun --limit 100

# merge drafts into app data (safe: adds only)
python3 allsafe/fill.py merge --type verb --in allsafe/out/verbs_filled.json

# validate
python3 app.py --check
python3 app.py --stats
```

## Offline fallback (no API)
If the keys are dead (dummy/rate-limited), generate minimal **skeleton** entries
that `app.py` can load right away; review/fill them later in the TUI:
```sh
python3 allsafe/fill.py skeleton --type verb --limit 100
python3 allsafe/fill.py skeleton --type adjective --limit 100
python3 allsafe/fill.py skeleton --type noun --limit 100
python3 allsafe/fill.py merge --type verb --in allsafe/out/verb_skeleton.json
```

## Notes
- Output schema matches `data/SCHEMA.md` (what `app.py` loads).
- Verbs ask for `forms` (Präsens/Präteritum/Perfekt); nouns/adjectives get basic forms too.
- Review/fix in the TUI (`python3 app.py`, then `e` to edit). Bad drafts are fine - first we need data.
- `--limit 0` means “no limit” (process everything missing) — use with care.
