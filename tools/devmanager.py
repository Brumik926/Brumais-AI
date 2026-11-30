import ast
import importlib
import sqlite3
import sys
from pathlib import Path
from datetime import datetime
import shutil
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.guardian import create_version

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
REPORTS = ROOT / "reports"
BACKUPS = ROOT / "backup"

REPORTS.mkdir(exist_ok=True)
BACKUPS.mkdir(exist_ok=True)

results = []

def check(label, callback):
    try:
        callback()
        results.append(("OK", label))
    except Exception as error:
        results.append(("CHYBA", f"{label}: {error}"))

def check_python():
    files = list(ROOT.rglob("*.py"))
    files = [
        f for f in files
        if not any(x in f.parts for x in
                   ("backup", ".venv", "__pycache__"))
    ]
    if not files:
        raise RuntimeError("Nenašli sa Python súbory")
    for file in files:
        ast.parse(file.read_text(encoding="utf-8"), filename=str(file))

def check_modules():
    for module in ("telegram", "dotenv", "requests"):
        importlib.import_module(module)

def check_memory():
    from core.memory import initialize, load_history
    from core.facts import remember, get_facts, forget

    initialize()
    uid = "DEV_MANAGER_TEST"
    fact = "Development Manager test"

    remember(uid, fact)
    if not any(x[1] == fact for x in get_facts(uid)):
        raise RuntimeError("Ukladanie faktov zlyhalo")

    if not forget(uid, fact):
        raise RuntimeError("Mazanie faktov zlyhalo")

def check_database():
    db = ROOT / "memory" / "brumais.db"
    if not db.exists():
        raise RuntimeError("Databáza neexistuje")
    with sqlite3.connect(db) as connection:
        connection.execute("PRAGMA quick_check").fetchone()

def backup_project():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = BACKUPS / f"brumais_{stamp}"
    destination.mkdir()

    for name in ("bot.py", "core", "config"):
        source = ROOT / name
        if source.exists():
            target = destination / name
            if source.is_dir():
                shutil.copytree(
                    source, target,
                    ignore=shutil.ignore_patterns(
                        "__pycache__", "*.pyc", ".env"
                    )
                )
            else:
                shutil.copy2(source, target)

    return destination

def main():
    print("\n=== BRUMAIS DEVELOPMENT MANAGER ===\n")

    check("Python syntax", check_python)
    check("Python dependencies", check_modules)
    check("SQLite database", check_database)
    check("Personal memory", check_memory)

    for status, label in results:
        print(f"[{status}] {label}")

    report = REPORTS / (
        "diagnostika_" +
        datetime.now().strftime("%Y%m%d_%H%M%S") +
        ".txt"
    )

    report.write_text(
        "\n".join(f"[{s}] {l}" for s, l in results),
        encoding="utf-8"
    )

    print(f"\nReport: {report.relative_to(ROOT)}")
    print(f"Výsledok: {sum(s == 'OK' for s, _ in results)}/{len(results)} kontrol OK")

    if all(s == "OK" for s, _ in results):
        destination = backup_project()
        print(f"Záloha vytvorená: {destination.relative_to(ROOT)}")
        version = create_version()
        print(f"Verzia projektu: {version.name}")
    else:
        print("Záloha nebola vytvorená. Najprv opravíme chyby.")

if __name__ == "__main__":
    main()
