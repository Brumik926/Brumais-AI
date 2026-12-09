#!/usr/bin/env python3

import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
sys.path.insert(0, str(ROOT))

VERSION = "1.1"


def header():
    print("\\n" + "=" * 48)
    print("       BRUMAIS AI CONTROL CENTER")
    print("       Development Guardian v" + VERSION)
    print("=" * 48)


def run_tool(name, *args):
    script = TOOLS / name

    if not script.is_file():
        print(f"[CHYBA] Chýba modul: {name}")
        return False

    result = subprocess.run(
        [sys.executable, str(script), *args],
        cwd=ROOT
    )

    return result.returncode == 0


def check():
    header()
    print("\\nSpúšťam diagnostiku bez zásahov do osobnej pamäte...")
    return run_tool("devmanager.py")


def maintain():
    header()
    print("\\nSpúšťam údržbu: diagnostika, záloha a Guardian verzia...")
    return run_tool("devmanager.py", "--maintenance")


def full():
    header()
    print("\\nSpúšťam bezpečnú Git kontrolu...")
    print("Bez automatického stage, commitu a pushu.\\n")

    success = run_tool("sync.py")

    if success:
        print("\\n[OK] Bezpečná kontrola dokončená.")
    else:
        print("\\n[STOP] Kontrola neprebehla úspešne.")

    return success


def version():
    header()
    from core.guardian import create_version

    result = create_version()
    print("\\n[OK] Nová verzia:", result.name)
    return True


def status():
    header()

    print("\\n===== PROJEKT =====")
    for name in (
        "bot.py", "core/memory.py", "core/facts.py",
        "core/guardian.py", "tools/devmanager.py", "tools/sync.py"
    ):
        path = ROOT / name
        print("[OK]" if path.exists() else "[CHÝBA]", name)

    print("\\n===== ZÁLOHY =====")
    backup = ROOT / "backup"
    backups = sorted(backup.glob("brumais_*")) if backup.exists() else []
    print("Počet záloh:", len(backups))
    if backups:
        print("Posledná:", backups[-1].name)

    print("\\n===== VERZIE =====")
    versions = ROOT / "versions"
    saved = sorted(versions.glob("version_*")) if versions.exists() else []
    print("Počet verzií:", len(saved))
    if saved:
        print("Posledná:", saved[-1].name)

    print("\\n===== GITHUB =====")
    remote = subprocess.run(
        ["git", "remote", "-v"],
        cwd=ROOT,
        capture_output=True,
        text=True
    )

    if remote.returncode == 0:
        print(remote.stdout.strip() or "GitHub remote nie je nastavený.")
    else:
        print("Git nie je dostupný.")

    git_status = subprocess.run(
        ["git", "status", "--short", "--branch"],
        cwd=ROOT,
        capture_output=True,
        text=True
    )

    if git_status.returncode == 0:
        print("\\nStav Gitu:")
        print(git_status.stdout.strip())

    return True


def help_menu():
    header()
    print("""
POUZITIE:

  python tools/brumais.py status
      Prehľad projektu, záloh a GitHubu

  python tools/brumais.py check
      Iba diagnostika, bez údržby

  python tools/brumais.py maintain
      Diagnostika, záloha a Guardian verzia

  python tools/brumais.py version
      Vytvorenie novej Guardian verzie

  python tools/brumais.py full
      Bezpečná Git kontrola bez commitu a pushu

  python tools/brumais.py help
      Zobrazenie tejto pomoci
""")


def main():
    commands = {
        "status": status,
        "check": check,
        "maintain": maintain,
        "version": version,
        "full": full,
        "help": help_menu,
    }

    command = sys.argv[1].lower() if len(sys.argv) > 1 else "help"

    if command not in commands:
        print("[CHYBA] Neznámy príkaz:", command)
        help_menu()
        sys.exit(2)

    try:
        success = commands[command]()
        if success is False:
            sys.exit(1)
    except Exception as error:
        print("\\n[CHYBA]", repr(error))
        sys.exit(1)


if __name__ == "__main__":
    main()
