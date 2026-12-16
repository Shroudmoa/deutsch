# allsafe

TUI zum Füllen von `data/de/*.json` – direkt, ohne Umwege.

```sh
cd /root/main/github/deutsch
python3 allsafe/fill.py
```

**Tasten:** `1/2/3` Typ (Verb/Adjektiv/Nomen) · `←/→` Modus · `↑/↓` Limit · `s` Start · `q` Ende

**Modi:**
- `offline` – minimale, gültige Einträge (sofort in der App reviewbar)
- `gemini` / `groq` / `openrouter` – LLM füllt Bedeutungen, Beispiele, Formen

**Keys:**stehen in `allsafe/.env` (gitignored). Format:
```
GEMINI_API_KEY_1=...
GEMINI_API_KEY_2=...
GROQ_API_KEY_1=...
OPENROUTER_API_KEY_1=...
```

Geschrieben wird **direkt** in `data/de/<typ>.json` (nur neue Lemmas, bestehende Einträge bleiben unangetastet). Danach `python3 app.py --check`.
