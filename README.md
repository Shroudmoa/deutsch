# Deutsch – Lernnotizen

Eine kleine Sammlung deutscher Lernnotizen. Der Schwerpunkt liegt auf Wortfamilien: Jede Datei sammelt zu einer Wurzel zugehörige Verben, Nomen und teilweise Adjektive – jeweils mit Bedeutung, Synonymen und Beispielsätzen. Ergänzend gibt es eine Sammlung von Redewendungen.

Die Notizen sind als Lern- und Nachschlagematerial gedacht, nicht als Wörterbuch.

## TUI (`app.py`)

Ein terminalbasiertes Nachschlage- und Lernwerkzeug für **Deutsch, Englisch und beides zusammen**:

- Verben, Adjektive, Substantive, Redewendungen, Alltagsphrasen und ein lokales Wiktionary
- Suche über Lemma, Übersetzung, Synonyme, Definitionen und Beispiele
- Umlaut-tolerant: `uber`, `ueber` und `über` finden dasselbe
- Favoriten und ein ruhiger Study-Modus (Übersetzungen ausblenden, mit `space` aufdecken)
- **Keine Abhängigkeiten** — nur Python 3 + `curses` aus der Standardbibliothek
- Daten als JSON in `data/<sprache>/<typ>.json`, ein Schema für alles

```sh
python3 app.py                     # TUI, DE + EN
python3 app.py --lang de           # nur Deutsch
python3 app.py --type verb         # nur Verben
python3 app.py -q geben            # Klartext-Suche statt TUI
python3 app.py --json -q give      # JSON-Ausgabe
python3 app.py --stats             # Zähler pro Sprache/Typ
python3 app.py --check             # Daten validieren
python3 app.py --add               # rohes JSON von stdin nach data/ dumpen
python3 app.py --add entry.json    # …aus einer Datei
```

### Eintrag dumpen

Rohes JSON an `app.py` geben — kein Formular, keine Komma-Regeln, kein
`entries`-Wrapper nötig. Python legt das Objekt anhand von `lang` und `type`
in die passende Datei unter `data/<sprache>/<typ>.json`:

```sh
cat entry.json | python3 app.py --add
python3 app.py --add < entry.json
python3 app.py --add               # dann JSON einfügen, Ctrl-D
```

Im TUI geht dasselbe mit **`A`**: curses kurz verlassen, JSON einfügen,
`Ctrl-D` — die Einträge landen direkt in `data/`, das TUI springt auf den
ersten zurück.

Ein einzelnes Objekt, eine Liste oder `{"entries": [...]}` funktionieren —
auch 2 oder 3 Einträge auf einmal.
Eine fehlende `id` wird aus `lang-type-lemma` gebaut, Kollisionen bekommen
`-2`, `-3`, … angehängt.

Tasten im TUI: `j/k` bewegen · `/` suchen · `l` Sprache · `t` Typ ·
`s` Study-Modus · `space` aufdecken · `f` Favorit · `F` nur Favoriten ·
`c` kopieren · `r` zufällig · `p` Detail groß · `J/K` Detail scrollen ·
`e` bearbeiten · `a` hinzufügen (Formular) · `A` JSON dumpen ·
`E` rohes JSON · `d d` löschen · `?` Hilfe · `q` beenden.

Datenformat und neue Einträge: **[`data/SCHEMA.md`](data/SCHEMA.md)**.
Die alten Redewendungen wurden mit `tools/import_redewendungen.py` nach
`data/de/idioms.json` migriert. `redewendungen/main.py` bleibt als Legacy-App
liegen, der neue Einstieg ist `app.py`.

## Inhalt

### Wortfamilien (`verben/`)

| Datei | Wortfamilie | Format |
| --- | --- | --- |
| [`verben/abc/bieten.md`](verben/abc/bieten.md) | bieten | Markdown *(leer)* |
| [`verben/brechen.txt`](verben/brechen.txt) | brechen | Text |
| [`verben/def/denken.md`](verben/def/denken.md) | denken | Markdown *(leer)* |
| [`verben/fahren.txt`](verben/fahren.txt) | fahren | Text |
| [`verben/gehen.txt`](verben/gehen.txt) | gehen | Text |
| [`verben/ghi/geben.md`](verben/ghi/geben.md) | geben | Markdown |
| [`verben/ghi/halten.md`](verben/ghi/halten.md) | halten | Markdown |
| [`verben/halten.txt`](verben/halten.txt) | halten | Text |
| [`verben/jkl/laufen.md`](verben/jkl/laufen.md) | laufen | Markdown |
| [`verben/laufen.txt`](verben/laufen.txt) | laufen | Text |
| [`verben/mno/nehmen.md`](verben/mno/nehmen.md) | nehmen | Markdown |
| [`verben/nehmen.txt`](verben/nehmen.txt) | nehmen | Text |
| [`verben/pqr/prüfen.md`](verben/pqr/prüfen.md) | prüfen | Markdown *(leer)* |
| [`verben/stellen.md`](verben/stellen.md) | stellen | Markdown |
| [`verben/stu/stellen.md`](verben/stu/stellen.md) | stellen | Markdown |
| [`verben/stu/suchen.md`](verben/stu/suchen.md) | suchen | Markdown |
| [`verben/stu/teilen.md`](verben/stu/teilen.md) | teilen | Markdown |
| [`verben/stu/treffen.md`](verben/stu/treffen.md) | treffen | Markdown |
| [`verben/stu/tretten.md`](verben/stu/tretten.md) | treten | Markdown *(Dateiname enthält Tippfehler)* |
| [`verben/suchen.txt`](verben/suchen.txt) | suchen | Text |
| [`verben/teilen.txt`](verben/teilen.txt) | teilen | Text |
| [`verben/treffen.txt`](verben/treffen.txt) | treffen | Text |
| [`verben/vwx/wählen.md`](verben/vwx/wählen.md) | wählen | Markdown |
| [`verben/yz/ziehen.md`](verben/yz/ziehen.md) | ziehen | Markdown |
| [`verben/ziehen.txt`](verben/ziehen.txt) | ziehen | Text |

### Redewendungen (`redewendungen/`)

| Datei | Inhalt | Format |
| --- | --- | --- |
| [`redewendungen/deutsch.json`](redewendungen/deutsch.json) | Deutsche Redewendungen | JSON |

## Format

- Eine Wortfamilie pro Datei.
- Ältere Notizen liegen als `.txt` direkt in `verben/`, neuere als `.md` in alphabetischen Unterordnern (`abc/`, `def/`, ...).
- Für einige Wortfamilien existieren sowohl eine ältere `.txt`- als auch eine neuere `.md`-Version.
- Häufigkeitsangaben wie `(Üblich)` oder `(Weniger häufig)` sind als Orientierung gedacht.
- Die Dateien sind bewusst schlicht gehalten: Text, Markdown oder JSON, keine Build-Schritte, keine Abhängigkeiten.
- Die Layouts sind historisch gewachsen und nicht vollständig vereinheitlicht.
- Die **TUI-Daten** liegen maschinenlesbar unter `data/`; das Schema steht in [`data/SCHEMA.md`](data/SCHEMA.md).

## Hinweis

Die Sammlung ist als Lernmaterial entstanden und teilweise KI-unterstützt. Bedeutungen, Synonyme und Beispielsätze sind nicht geprüft und können Fehler enthalten. Für verbindliche Angaben ein Wörterbuch verwenden.

Korrekturen und Ergänzungen sind willkommen.


## Verwalten & Details

- `e` — aktuellen Eintrag im Formular bearbeiten
- `a` — neuen Eintrag im Formular anlegen
- `A` — rohes JSON direkt dumpen (ein oder mehrere Einträge, `Ctrl-D` beendet die Eingabe)
- `E` — denselben Eintrag als rohes JSON in `$EDITOR` öffnen (`$VISUAL` hat Vorrang)
- `d` `d` — aktuellen Eintrag löschen (zweimal `d`, wie in Vim)
- `p` — Detail-Panel auf die volle Breite schalten
- `J` / `K` — Detailansicht zeilenweise scrollen
- `PgUp` / `PgDn` — Detailansicht seitenweise scrollen

Im Formular: `Tab` / `Shift-Tab` wechselt das Feld, `Enter` bearbeitet es,
`Ctrl-S` speichert, `Esc` verwirft. Listen werden mit Komma getrennt
(`to give, to hand`), Beispiele mit `|`. Sprache und Typ lassen sich mit
`←` / `→` umschalten; ein Wechsel verschiebt den Eintrag automatisch in die
richtige Datei.

Verben zeigen im Detail auch ihre Formen (Präsens, Präteritum, Perfekt …),
Redewendungen ihre Bedeutung, Beispiele, Synonyme und Herkunft. Änderungen
werden direkt in die passende Datei unter `data/<sprache>/<typ>.json`
geschrieben; neue Einträge landen je nach `lang`/`type` in der richtigen Datei.
Zusätzliche Bedeutungen und Felder wie `forms`, `etymology` oder `related`
bleiben beim Formular-Speichern erhalten.

