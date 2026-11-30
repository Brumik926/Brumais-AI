import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def run(command, check=True):
    print("\n$", " ".join(command))
    return subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        check=check
    )

def main():
    print("\n=== BRUMAIS GITHUB SYNC ===")

    # Overenie vzdialeného repozitára
    remote = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=ROOT, capture_output=True, text=True
    )

    if remote.returncode != 0:
        raise RuntimeError("GitHub origin nie je nastavený.")

    if "Brumik926/Brumais-AI" not in remote.stdout:
        raise RuntimeError("Neočakávaná GitHub adresa.")

    # Diagnostika a záloha
    run([sys.executable, "tools/devmanager.py"])

    # Kontrola zmien
    run(["git", "diff", "--check"])

    # Ochrana konfigurácie
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "config/.env"],
        cwd=ROOT
    )
    if ignored.returncode != 0:
        raise RuntimeError("config/.env nie je chránený!")

    # Pridávame iba zdrojové súbory
    run(["git", "add", "--",
         ".gitignore", "bot.py", "core", "tools"])

    staged = subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        cwd=ROOT, capture_output=True, text=True, check=True
    )

    files = [x for x in staged.stdout.splitlines() if x.strip()]

    forbidden = [
        ".env", ".db", ".sqlite", ".sqlite3", ".pyc"
    ]

    for name in files:
        if any(name.endswith(ext) for ext in forbidden):
            raise RuntimeError(
                f"Zablokovaný súbor v commite: {name}"
            )

    if files:
        print("\nPripravené súbory:")
        for name in files:
            print(" +", name)

        run(["git", "commit", "-m", "Brumais AI automatic update"])
    else:
        print("\nŽiadne nové zmeny na uloženie.")

    # Odoslanie na GitHub
    run(["git", "push", "origin", "main"])

    print("\n[OK] Brumais AI je synchronizovaný s GitHubom.")

if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        print("\n[CHYBA] Git alebo diagnostika zlyhali.")
        sys.exit(error.returncode)
    except Exception as error:
        print("\n[CHYBA]", error)
        sys.exit(1)
