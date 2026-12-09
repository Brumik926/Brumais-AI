import argparse
import ast
import importlib
import sqlite3
import sys
import shutil
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REPORTS = ROOT / "reports"
BACKUPS = ROOT / "backup"


def check(label, callback, results):
    try:
        callback()
        results.append(("OK", label))
    except Exception as error:
        results.append(("CHYBA", f"{label}: {error}"))


def check_python():
    excluded = {
        ".git", ".venv", "venv", "__pycache__",
        "backup", "versions"
    }

    files = [
        path for path in ROOT.rglob("*.py")
        if not any(part in excluded for part in path.parts)
    ]

    if not files:
        raise RuntimeError("Nenašli sa Python súbory.")

    for path in files:
        ast.parse(
            path.read_text(encoding="utf-8"),
            filename=str(path)
        )


def check_modules():
    for module in ("telegram", "dotenv", "requests"):
        importlib.import_module(module)


def check_database():
    db = ROOT / "memory" / "brumais.db"

    if not db.is_file():
        raise RuntimeError("Databáza neexistuje.")

    # Databáza sa otvára výhradne v režime iba na čítanie.
    uri = db.resolve().as_uri() + "?mode=ro"

    with sqlite3.connect(uri, uri=True) as connection:
        result = connection.execute("PRAGMA quick_check").fetchone()

    if not result or result[0] != "ok":
        raise RuntimeError(f"SQLite quick_check: {result}")


def backup_project():
    BACKUPS.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = BACKUPS / f"brumais_{stamp}"
    destination.mkdir()

    for name in ("bot.py", "core", "config"):
        source = ROOT / name

        if not source.exists():
            continue

        target = destination / name

        if source.is_dir():
            shutil.copytree(
                source,
                target,
                ignore=shutil.ignore_patterns(
                    "__pycache__", "*.pyc", ".env"
                )
            )
        else:
            shutil.copy2(source, target)

    return destination


def main():
    parser = argparse.ArgumentParser(
        description="Brumais AI Development Manager"
    )
    parser.add_argument(
        "--maintenance",
        action="store_true",
        help="Po úspešnej diagnostike vytvorí zálohu a Guardian verziu."
    )
    args = parser.parse_args()

    print("\\n=== BRUMAIS DEVELOPMENT MANAGER ===")
    print("Režim:", "ÚDRŽBA" if args.maintenance else "IBA DIAGNOSTIKA")

    results = []

    check("Python syntax", check_python, results)
    check("Python dependencies", check_modules, results)
    check("SQLite database (read-only)", check_database, results)

    for status, label in results:
        print(f"[{status}] {label}")

    REPORTS.mkdir(parents=True, exist_ok=True)

    report = REPORTS / (
        "diagnostika_" +
        datetime.now().strftime("%Y%m%d_%H%M%S") +
        ".txt"
    )

    report.write_text(
        "\\n".join(f"[{status}] {label}" for status, label in results),
        encoding="utf-8"
    )

    passed = sum(status == "OK" for status, _ in results)
    print(f"\\nReport: {report.relative_to(ROOT)}")
    print(f"Výsledok: {passed}/{len(results)} kontrol OK")

    if not all(status == "OK" for status, _ in results):
        print("Údržba nebola vykonaná, najprv oprav chyby.")
        raise SystemExit(1)

    if not args.maintenance:
        print("\\n[OK] Diagnostika dokončená.")
        print("Záloha ani Guardian verzia neboli vytvorené.")
        return

    destination = backup_project()
    print("Záloha vytvorená:", destination.relative_to(ROOT))

    from core.guardian import create_version
    version = create_version()
    print("Guardian verzia:", version.name)


if __name__ == "__main__":
    main()
