import random
import sys
import os
import json
import pyperclip
from datetime import datetime
from typing import List, Dict, Optional
from pathlib import Path
from rapidfuzz import process, fuzz
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from rich.prompt import Prompt

# ============================================================================
# KONFIGURATION
# ============================================================================

def get_data_dir() -> Path:
    """Get OS-appropriate user data directory"""
    if os.name == "nt":  # Windows
        base = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:  # Linux, macOS
        base = Path.home() / ".local" / "share"
    
    app_dir = base / "RedewendungenApp"
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir

CONFIG = {
    "file": "Redewendungen_filled.json",  # Will be in same directory as exe
    "search_limit": 5,
    "fuzzy_scorer": fuzz.WRatio,
    "min_search_length": 2,
    "history_file": get_data_dir() / "history.json",
    "favorites_file": get_data_dir() / "favorites.json",
}

console = Console()


# ============================================================================
# UTILITY FUNKTIONEN
# ============================================================================

def clear():
    """Bildschirm löschen (cross-platform)"""
    os.system("cls" if os.name == "nt" else "clear")


def get_bundled_file(filename: str) -> str:
    """Get path to bundled JSON file (works in exe or dev)"""
    # Try current directory first (development)
    if os.path.exists(filename):
        return filename
    
    # Try next to executable (PyInstaller)
    exe_dir = Path(sys.executable).parent
    if (exe_dir / filename).exists():
        return str(exe_dir / filename)
    
    # Try _internal folder (PyInstaller newer versions)
    internal_dir = exe_dir / "_internal"
    if (internal_dir / filename).exists():
        return str(internal_dir / filename)
    
    raise FileNotFoundError(f"Cannot find {filename}")


def load_json(filepath: str | Path) -> Dict | List:
    """JSON-Datei mit Error Handling laden"""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        console.print(f"[red]Datei nicht gefunden: {filepath}[/red]")
        exit(1)
    except json.JSONDecodeError:
        console.print(f"[red]JSON-Fehler in {filepath}[/red]")
        exit(1)


def save_json(filepath: str | Path, data: Dict | List) -> None:
    """JSON-Datei speichern"""
    try:
        Path(filepath).parent.mkdir(parents=True, exist_ok=True)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        console.print(f"[red]Fehler beim Speichern: {e}[/red]")


def copy_to_clipboard(text: str) -> bool:
    """Text in Clipboard kopieren"""
    try:
        pyperclip.copy(text)
        return True
    except Exception:
        return False


# ============================================================================
# DATEN-MANAGEMENT
# ============================================================================

class RedewendungenManager:
    """Verwaltet die Redewendungen-Daten"""
    
    def __init__(self, file: str):
        self.file = get_bundled_file(file)
        self.items = self._load_data()
        self.history = self._load_history()
        self.favorites = self._load_favorites()
    
    def _load_data(self) -> List[Dict]:
        """Daten laden und normalisieren"""
        data = load_json(self.file)
        
        if isinstance(data, dict):
            items = data.get("redewendungen", [])
        elif isinstance(data, list):
            items = data
        else:
            console.print("[red]Unerwartetes JSON-Format[/red]")
            return []
        
        if not items:
            console.print("[yellow]Keine Einträge gefunden[/yellow]")
        
        return items
    
    def _load_history(self) -> List[Dict]:
        """Verlauf laden"""
        if CONFIG["history_file"].exists():
            return load_json(CONFIG["history_file"])
        return []
    
    def _load_favorites(self) -> List[str]:
        """Favoriten laden"""
        if CONFIG["favorites_file"].exists():
            return load_json(CONFIG["favorites_file"])
        return []
    
    def add_to_history(self, item: Dict) -> None:
        """Angesehene Redewendung zum Verlauf hinzufügen"""
        entry = {
            "redewendung": item.get("Redewendung"),
            "timestamp": datetime.now().isoformat(),
        }
        self.history.append(entry)
        save_json(CONFIG["history_file"], self.history)
    
    def add_to_favorites(self, phrase: str) -> bool:
        """Redewendung zu Favoriten hinzufügen"""
        if phrase not in self.favorites:
            self.favorites.append(phrase)
            save_json(CONFIG["favorites_file"], self.favorites)
            return True
        return False
    
    def remove_from_favorites(self, phrase: str) -> bool:
        """Redewendung aus Favoriten entfernen"""
        if phrase in self.favorites:
            self.favorites.remove(phrase)
            save_json(CONFIG["favorites_file"], self.favorites)
            return True
        return False
    
    def is_favorite(self, phrase: str) -> bool:
        """Prüfe ob Redewendung Favorit ist"""
        return phrase in self.favorites
    
    def clear_history(self) -> None:
        """Verlauf löschen"""
        self.history = []
        save_json(CONFIG["history_file"], self.history)
    
    def clear_favorites(self) -> None:
        """Alle Favoriten löschen"""
        self.favorites = []
        save_json(CONFIG["favorites_file"], self.favorites)
    
    def delete_from_history(self, index: int) -> bool:
        """Einzelnen Verlaufseintrag löschen"""
        try:
            self.history.pop(index)
            save_json(CONFIG["history_file"], self.history)
            return True
        except IndexError:
            return False
    
    def get_random(self, exclude: Optional[str] = None) -> Dict:
        """Zufällige Redewendung (optional ausschließen)"""
        if len(self.items) <= 1:
            return self.items[0] if self.items else {}
        
        filtered = [i for i in self.items if i.get("Redewendung") != exclude]
        return random.choice(filtered) if filtered else random.choice(self.items)
    
    def search(self, query: str) -> List[tuple]:
        """Fuzzy Search durchführen"""
        if len(query) < CONFIG["min_search_length"]:
            return []
        
        choices = {item.get("Redewendung", ""): item for item in self.items}
        results = process.extract(
            query,
            choices.keys(),
            scorer=CONFIG["fuzzy_scorer"],
            limit=CONFIG["search_limit"]
        )
        
        return [(score, choices[text]) for text, score, _ in results]
    
    def get_favorites_list(self) -> List[Dict]:
        """Gib alle favorisierten Redewendungen zurück"""
        return [item for item in self.items if item.get("Redewendung") in self.favorites]


# ============================================================================
# RENDER & ANZEIGE
# ============================================================================

def render_phrase(item: Dict, manager: RedewendungenManager) -> None:
    """Redewendung mit allen Details anzeigen"""
    phrase = item.get("Redewendung", "N/A")
    meaning = item.get("Bedeutung", "N/A")
    usage = item.get("Wie oft wird diese verwendet", "N/A")
    origin = item.get("Herkunft", "N/A")
    
    syn_verbs = item.get("Synonyme Verben", [])
    syn_phrases = item.get("Synonyme Redewendungen", [])
    examples = item.get("Beispiel Sätze", [])
    
    is_fav = manager.is_favorite(phrase)
    fav_marker = "[★]" if is_fav else "[ ]"
    
    clear()
    
    # Hauptphrase mit Favorit-Marker
    console.print(Panel(f"{fav_marker} {phrase}", title="REDEWENDUNG", border_style="cyan", padding=(1, 2)))
    
    # Details-Tabelle
    table = Table(box=box.SIMPLE)
    table.add_column("Feld", style="bold cyan")
    table.add_column("Inhalt")
    
    table.add_row("Bedeutung", meaning)
    table.add_row("Herkunft", origin)
    table.add_row("Häufigkeit", usage)
    
    console.print(table)
    console.print()
    
    # Synonyme Verben
    if syn_verbs:
        verbs_text = ", ".join(syn_verbs)
        console.print(Panel(verbs_text, title="Synonyme Verben", border_style="green"))
    
    # Synonyme Redewendungen
    if syn_phrases:
        phrases_text = ", ".join(syn_phrases)
        console.print(Panel(phrases_text, title="Synonyme Redewendungen", border_style="green"))
    
    # Beispiele
    if examples:
        ex_text = "\n".join([f"  {i+1}. {e}" for i, e in enumerate(examples)])
        console.print(Panel(ex_text, title="Beispiele", border_style="yellow"))
    
    # Clipboard-Info
    if copy_to_clipboard(phrase):
        console.print("[dim]In Clipboard kopiert[/dim]", justify="right")
    
    console.print()
    console.print("[dim]f = Favorit toggle | Enter = Zurück[/dim]")
    
    # Zum Verlauf hinzufügen
    manager.add_to_history(item)
    
    while True:
        choice = input().strip().lower()
        if choice == "f":
            if manager.is_favorite(phrase):
                manager.remove_from_favorites(phrase)
                console.print("[yellow]Aus Favoriten entfernt[/yellow]")
            else:
                manager.add_to_favorites(phrase)
                console.print("[green]Zu Favoriten hinzugefügt[/green]")
        else:
            break


def render_search_results(results: List[tuple]) -> Optional[Dict]:
    """Suchergebnisse anzeigen und Auswahl treffen"""
    clear()
    console.print("[bold]SUCHERGEBNISSE[/bold]\n")
    
    table = Table(box=box.SIMPLE)
    table.add_column("#", style="bold")
    table.add_column("Redewendung")
    table.add_column("Match %")
    
    for i, (score, item) in enumerate(results, 1):
        table.add_row(str(i), item.get("Redewendung", "N/A"), f"{score:.0f}%")
    
    console.print(table)
    
    choice = Prompt.ask("\n[bold]>>> Nummer wählen[/bold] (Enter zum Abbrechen)")
    
    if choice.isdigit():
        idx = int(choice) - 1
        if 0 <= idx < len(results):
            return results[idx][1]
    
    return None


def render_history(manager: RedewendungenManager) -> None:
    """Verlauf anzeigen mit Lösch-Option"""
    clear()
    console.print("[bold]VERLAUF[/bold]\n")
    
    history = manager.history
    
    if not history:
        console.print("[yellow]Noch keine Einträge[/yellow]")
        return
    
    table = Table(box=box.SIMPLE)
    table.add_column("#")
    table.add_column("Redewendung")
    table.add_column("Zeit")
    
    recent = list(reversed(history[-20:]))
    for i, entry in enumerate(recent, 1):
        timestamp = entry.get("timestamp", "")[:19]
        table.add_row(str(i), entry.get("redewendung", "N/A"), timestamp)
    
    console.print(table)
    console.print("\n[dim]d <num> = Eintrag löschen | c = Alles löschen | Enter = Zurück[/dim]")
    
    while True:
        choice = input(">>> ").strip().lower()
        
        if choice.startswith("d "):
            try:
                idx = int(choice.split()[1]) - 1
                if 0 <= idx < len(recent):
                    actual_idx = len(history) - len(recent) + idx
                    if manager.delete_from_history(actual_idx):
                        console.print("[green]Gelöscht[/green]")
                        return render_history(manager)
            except (ValueError, IndexError):
                console.print("[yellow]Ungültige Nummer[/yellow]")
        
        elif choice == "c":
            confirm = input("Wirklich alle löschen? (j/n): ").strip().lower()
            if confirm == "j":
                manager.clear_history()
                console.print("[green]Verlauf gelöscht[/green]")
                return
        
        else:
            break


def render_favorites(manager: RedewendungenManager) -> None:
    """Favoriten anzeigen mit Lösch-Option"""
    clear()
    console.print("[bold]FAVORITEN[/bold]\n")
    
    favs = manager.get_favorites_list()
    
    if not favs:
        console.print("[yellow]Keine Favoriten gespeichert[/yellow]")
        return
    
    table = Table(box=box.SIMPLE)
    table.add_column("#")
    table.add_column("Redewendung")
    
    for i, item in enumerate(favs, 1):
        table.add_row(str(i), item.get("Redewendung", "N/A"))
    
    console.print(table)
    console.print("\n[dim]d <num> = Löschen | c = Alles löschen | Enter = Zurück[/dim]")
    
    while True:
        choice = input(">>> ").strip().lower()
        
        if choice.startswith("d "):
            try:
                idx = int(choice.split()[1]) - 1
                if 0 <= idx < len(favs):
                    phrase = favs[idx].get("Redewendung")
                    manager.remove_from_favorites(phrase)
                    console.print("[green]Gelöscht[/green]")
                    return render_favorites(manager)
            except (ValueError, IndexError):
                console.print("[yellow]Ungültige Nummer[/yellow]")
        
        elif choice == "c":
            confirm = input("Wirklich alle löschen? (j/n): ").strip().lower()
            if confirm == "j":
                manager.clear_favorites()
                console.print("[green]Favoriten gelöscht[/green]")
                return
        
        else:
            break


def show_help() -> None:
    """Hilfemenü anzeigen"""
    clear()
    help_text = """
[bold]REDEWENDUNGEN CLI - BEFEHLE[/bold]

[bold]Navigation:[/bold]
  r oder Enter        Zufällige Redewendung
  s <text>            Nach Redewendung suchen
  h                   Verlauf anzeigen
  f                   Favoriten anzeigen
  ?                   Diese Hilfe anzeigen
  q                   Beenden

[bold]In Phrase-Ansicht:[/bold]
  f                   Zu Favoriten hinzufügen/entfernen
  Enter               Zurück zum Menü

[bold]In Verlauf/Favoriten:[/bold]
  d <num>             Eintrag löschen
  c                   Alles löschen
  Enter               Zurück zum Menü
    """
    console.print(help_text)
    input("\nEnter zum Zurück...")


# ============================================================================
# HAUPTPROGRAMM
# ============================================================================

class RedewendungenApp:
    """Hauptanwendung"""
    
    def __init__(self):
        self.manager = RedewendungenManager(CONFIG["file"])
        self.last_phrase = None
    
    def run(self) -> None:
        """Hauptschleife"""
        clear()
        console.print("[bold cyan]REDEWENDUNGEN CLI v2[/bold cyan]")
        console.print(f"[dim]Daten gespeichert in: {CONFIG['history_file'].parent}[/dim]")
        console.print("[dim]Tippe ? für Hilfe[/dim]\n")
        
        while True:
            try:
                cmd = input(">>> ").strip().lower()
                
                # Random
                if cmd in ["r", ""]:
                    self._handle_random()
                
                # Search
                elif cmd.startswith("s "):
                    self._handle_search(cmd)
                
                # History
                elif cmd == "h":
                    render_history(self.manager)
                
                # Favorites
                elif cmd == "f":
                    render_favorites(self.manager)
                
                # Help
                elif cmd == "?":
                    show_help()
                
                # Quit
                elif cmd == "q":
                    clear()
                    console.print("[cyan]Auf Wiedersehen![/cyan]")
                    break
                
                else:
                    console.print("[yellow]Unbekannter Befehl - ? für Hilfe[/yellow]")
            
            except KeyboardInterrupt:
                console.print("\n[yellow]Abgebrochen[/yellow]")
                break
            except Exception as e:
                console.print(f"[red]Fehler: {e}[/red]")
    
    def _handle_random(self) -> None:
        """Zufällige Redewendung anzeigen"""
        choice = self.manager.get_random(exclude=self.last_phrase)
        if choice:
            render_phrase(choice, self.manager)
            self.last_phrase = choice.get("Redewendung")
    
    def _handle_search(self, cmd: str) -> None:
        """Suche durchführen"""
        query = cmd.replace("s", "").strip()
        
        if len(query) < CONFIG["min_search_length"]:
            console.print(f"[yellow]Mindestens {CONFIG['min_search_length']} Zeichen eingeben[/yellow]")
            return
        
        results = self.manager.search(query)
        
        if not results:
            console.print("[yellow]Keine Ergebnisse gefunden[/yellow]")
            return
        
        item = render_search_results(results)
        if item:
            render_phrase(item, self.manager)
            self.last_phrase = item.get("Redewendung")


# ============================================================================
# ENTRY POINT
# ============================================================================

if __name__ == "__main__":
    import sys
    app = RedewendungenApp()
    app.run()
