import json
import hashlib
import shutil
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
VERSIONS = ROOT / "versions"
VERSIONS.mkdir(exist_ok=True)

TRACKED = [
    "bot.py",
    "core/memory.py",
    "core/facts.py",
    "core/guardian.py",
    "tools/devmanager.py",
    "tools/brumais.py",
    "tools/sync.py",
    "core/ai_analyzer.py",
    "tools/ai_analyzer.py",
]

def project_status():
    status = {}
    for name in TRACKED:
        path = ROOT / name
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            status[name] = digest
        else:
            status[name] = None
    return status

def create_version():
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
    return sorted(
        [p for p in VERSIONS.iterdir() if p.is_dir()],
        reverse=True
    )

def restore_version(name):
    if Path(name).name != name or not name.startswith("version_"):
        raise ValueError("Neplatný názov verzie.")

    source = VERSIONS / name
    if not source.is_dir():
        raise FileNotFoundError("Verzia neexistuje.")

    # Pred obnovou vytvoríme bezpečnostnú kópiu aktuálneho kódu.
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
