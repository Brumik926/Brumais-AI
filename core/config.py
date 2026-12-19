import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "config" / ".env")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
OWNER_ID = os.getenv("OWNER_ID", "")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY", "Brumik926/Brumais-AI")
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main")
VSCREEN_URL = os.getenv("VSCREEN_URL", "http://127.0.0.1:18765")
VSCREEN_TOKEN = os.getenv("VSCREEN_TOKEN", "")

def validate():
    missing = []
    if not TELEGRAM_BOT_TOKEN:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not GEMINI_API_KEY:
        missing.append("GEMINI_API_KEY")
    if not OWNER_ID:
        missing.append("OWNER_ID")
    return missing
