import json
import re
import hashlib
import shutil
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
VERSIONS = ROOT / "versions"

TRACKED = [
    "bot.py",
    "core/memory.py",
    "core/facts.py",
    "core/guardian.py",
    "core/gemini.py",
    "core/github_api.py",
    "core/config.py",
    "core/tools.py",
    "core/agent.py",
    "tools/devmanager.py",
    "tools/brumais.py",
    "tools/sync.py",
    "core/ai_analyzer.py",
    "tools/ai_analyzer.py",
    "core/web_auth.py",
    "core/calendar.py",
    "tools/calendar_auth.py",
    "tests/test_calendar.py",
    "api/__init__.py",
    "api/main.py",
    "tools/make_icons.py",
    "web/package.json",
    "web/public/icon.svg",
    "web/vite.config.ts",
    "web/src/App.tsx",
    "web/public/manifest.webmanifest",
    "requirements.txt",
    "README.md",
]


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project_status():
    status = {}

    for name in TRACKED:
        path = ROOT / name
        status[name] = file_hash(path) if path.is_file() else None

    return status


def create_version():
    VERSIONS.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = VERSIONS / f"version_{stamp}"
    destination.mkdir()

    for name in TRACKED:
        source = ROOT / name

        if source.is_file():
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    manifest = {
        "created": stamp,
        "files": project_status()
    }

    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8"
    )

    return destination


def list_versions():
    if not VERSIONS.is_dir():
        return []

    return sorted(
        [path for path in VERSIONS.iterdir() if path.is_dir()],
        reverse=True
    )


def verify_version(source):
    manifest_path = source / "manifest.json"

    try:
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Manifest chýba alebo obsahuje neplatný JSON.") from exc

    if not isinstance(manifest, dict):
        raise RuntimeError("Manifest nemá platný formát.")

    saved_files = manifest.get("files")

    if not isinstance(saved_files, dict):
        raise RuntimeError("Manifest nemá platný zoznam súborov.")

    for name in TRACKED:
        if name not in saved_files:
            raise RuntimeError(f"V manifeste chýba položka: {name}")

        expected = saved_files[name]
        saved = source / name

        if expected is None:
            if saved.exists():
                raise RuntimeError(f"Manifest nesúhlasí so súborom: {name}")
            continue

        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise RuntimeError(f"Neplatný SHA256 v manifeste: {name}")

        if not saved.is_file():
            raise RuntimeError(f"Vo verzii chýba súbor: {name}")

        if file_hash(saved) != expected:
            raise RuntimeError(f"Kontrolný súčet nesúhlasí: {name}")

    return True

def restore_version(name):
    if Path(name).name != name or not name.startswith("version_"):
        raise ValueError("Neplatný názov verzie.")

    source = VERSIONS / name

    if not source.is_dir():
        raise FileNotFoundError("Verzia neexistuje.")

    # Najprv overíme všetky súbory. Zatiaľ sa nič neprepisuje.
    verify_version(source)

    # Až po úspešnom overení vytvoríme zálohu aktuálneho stavu.
    create_version()

    for relative in TRACKED:
        saved = source / relative

        if saved.is_file():
            target = ROOT / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saved, target)

    return True


if __name__ == "__main__":
    print("=== BRUMAIS GUARDIAN ===")
    print("Vytváram verziu projektu...")
    version = create_version()
    print("Verzia:", version.name)

    print("\nSúbory:")
    for name, digest in project_status().items():
        print("[OK]" if digest else "[CHÝBA]", name)

    print("\nGuardian je pripravený.")
