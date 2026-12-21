# Daten-Schema

Ein Format für Deutsch und Englisch, getrennt nach Sprache und Typ.
`app.py` lädt **alle** `data/**/*.json`, egal wie viele Dateien du später ergänzt.

```
data/
  de/
    verbs.json
    adjectives.json
    nouns.json
    idioms.json          # aus redewendungen/ importiert
    phrases.json
    wiktionary.json
  en/
    verbs.json
    adjectives.json
    nouns.json
    idioms.json
    phrases.json
    wiktionary.json
```

Eine Datei enthält entweder eine Liste oder ein Objekt mit `entries`:

```json
{ "entries": [ { ... }, { ... } ] }
```

## Eintrag

```json
{
  "id": "de-verb-geben",
  "lang": "de",
  "type": "verb",
  "lemma": "geben",
  "pos": "Verb",
  "level": "A1",
  "frequency": "sehr häufig",
  "translations": ["to give"],
  "synonyms": ["reichen", "überreichen"],
  "synonyms_en": ["to hand", "to pass"],
  "antonyms": ["nehmen"],
  "meanings": [
    {
      "definition": "jemandem etwas reichen oder übergeben",
      "definition_en": "to hand or give something to someone",
      "examples": ["Bitte gib mir den Schlüssel."],
      "examples_en": ["Please give me the key."],
      "notes": ""
    }
  ],
  "tags": ["grundwortschatz"],
  "origin": "",
  "etymology": "",
  "forms": { "Präsens": "gibt", "Präteritum": "gab", "Perfekt": "hat gegeben" },
  "related": ["die Gabe", "die Aufgabe"],
  "notes": "",
  "source": "seed"
}
```

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `id` | nein | Stabil und eindeutig. Fehlt sie, wird sie aus `lang-type-lemma` gebaut. |
| `lang` | ja | `de` oder `en`. |
| `type` | ja | `verb`, `adjective`, `noun`, `idiom`, `phrase`, `wiki`. |
| `lemma` | ja | Das Wort bzw. die Wendung. Bei Nomen mit Artikel: `die Zeit`. |
| `pos` | nein | Freitext, z. B. `Verb`, `Adjektiv`, `Redewendung`. |
| `level` | nein | `A1` … `C2`. |
| `frequency` | nein | `sehr häufig`, `common`, … |
| `translations` | nein | Brücke in die andere Sprache. Das ist der DE↔EN-Modus. |
| `synonyms` | nein | Synonyme in derselben Sprache. |
| `synonyms_en` | nein | Englische Synonyme zu einem deutschen Eintrag. |
| `antonyms` | nein | Gegenteil. |
| `meanings` | nein | Liste von Bedeutungen, siehe unten. |
| `tags` | nein | Freie Schlagwörter. |
| `origin` / `etymology` | nein | Herkunft / Etymologie. |
| `forms` | nein | Objekt oder Liste, z. B. Plural, Fälle, Zeitformen. |
| `related` | nein | Verwandte Wörter oder IDs. |
| `notes` | nein | Freitext. |
| `source` | nein | `seed`, `wiktionary`, `redewendungen`, … |

### Bedeutung (`meanings[]`)

| Feld | Bedeutung |
| --- | --- |
| `definition` | Definition in der Sprache des Eintrags. |
| `definition_en` | Definition in der jeweils anderen Sprache (optional). |
| `examples` | Beispielsätze in der Sprache des Eintrags. |
| `examples_en` | Beispielsätze in der anderen Sprache. |
| `notes` | Hinweis zu dieser Bedeutung. |

## Regeln

- **UTF-8**, `ensure_ascii=False` (Umlaute bleiben Umlaute).
- Eine Datei = eine Sprache + ein Typ. Neue Typen einfach als neue Datei.
- `id` nie ändern, wenn Favoriten erhalten bleiben sollen.
- Deutsch und Englisch bleiben getrennt. „Zusammen“ entsteht über `translations`.
- Die Suche ignoriert Groß-/Kleinschreibung und Akzente: `uber`, `ueber` und `über` finden dasselbe.
- Keine Build-Schritte, keine Datenbank. JSON bearbeiten, `--check` laufen lassen, fertig.

## Neuen Eintrag anlegen

1. Im TUI `a` drücken und das Formular ausfüllen (`Ctrl-S` speichert), **oder**
   rohes JSON direkt dumpen: `python3 app.py --add < eintrag.json`
   (oder `cat eintrag.json | python3 app.py --add`, oder `--add` und JSON
   per Hand einfügen + `Ctrl-D`). Im TUI: `A` drücken, einfügen, `Ctrl-D`.
   Ohne Formular, ohne Komma-Regeln, ohne `entries`-Wrapper — `lang` und
   `type` bestimmen die Zieldatei. Auch mehrere Einträge auf einmal.
2. Wer von Hand schreibt: passende Datei wählen, z. B. `data/de/verbs.json`,
   Objekt in `entries` einfügen (oder eine neue Datei anlegen).
3. `python3 app.py --check` — prüft IDs, Sprache und Typ.
4. `python3 app.py --stats` — zeigt die neuen Zähler.
5. `python3 app.py -q "dein wort"` — kurz testen.

## Importe

```sh
python3 tools/import_redewendungen.py
```

Liest `redewendungen/Redewendungen_filled.json` und schreibt
`data/de/idioms.json`. Idempotent, dedupliziert nach Lemma, überspringt
Fehlerzeilen. 2597 gültige Redewendungen sind bereits importiert.
