import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(command):
    print("\\n$", " ".join(command))
    return subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        check=True
    )


def main():
    print("\\n=== BRUMAIS SAFE GIT CHECK ===")

    remote = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=ROOT,
        capture_output=True,
        text=True
    )

    if remote.returncode != 0:
        raise RuntimeError("GitHub origin nie je nastavený.")

    if "Brumik926/Brumais-AI" not in remote.stdout:
        raise RuntimeError("Neočakávaná GitHub adresa.")

    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "config/.env"],
        cwd=ROOT
    )

    if ignored.returncode != 0:
        raise RuntimeError("config/.env nie je chránený cez .gitignore!")

    run(["git", "diff", "--check"])

    print("\\n===== PRACOVNÉ ZMENY =====")
    run(["git", "status", "--short", "--branch"])

    print("\\n===== NEULOŽENÉ ZMENY =====")
    run(["git", "diff", "--stat"])

    print("\\n===== PRIPRAVENÉ ZMENY =====")
    run(["git", "diff", "--cached", "--stat"])

    print("\\n[OK] Kontrola dokončená.")
    print("Neboli vykonané žiadne zmeny v Gite.")
    print("Nebolo vykonané stage, commit ani push.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        print("\\n[CHYBA] Kontrola zlyhala:", error)
        sys.exit(error.returncode)
    except Exception as error:
        print("\\n[CHYBA]", error)
        sys.exit(1)
