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

# Webové telo (PWA) — pozvánky a CORS. Tokeny tu nikdy nie sú natvrdo,
# len sa čítajú z config/.env. BRUMAIS_INVITE_TOKENS je vo formáte
# "meno:token,meno:token", prvý token je majiteľ (Tomáš).
BRUMAIS_INVITE_TOKENS = os.getenv("BRUMAIS_INVITE_TOKENS", "")
BRUMAIS_WEB_TOKEN = os.getenv("BRUMAIS_WEB_TOKEN", "")
BRUMAIS_CORS_ORIGINS = os.getenv("BRUMAIS_CORS_ORIGINS", "")
try:
    BRUMAIS_RATE_LIMIT_PER_HOUR = int(
        os.getenv("BRUMAIS_RATE_LIMIT_PER_HOUR", "100") or 100
    )
except ValueError:
    BRUMAIS_RATE_LIMIT_PER_HOUR = 100


def validate():
    missing = []
    if not TELEGRAM_BOT_TOKEN:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not GEMINI_API_KEY:
        missing.append("GEMINI_API_KEY")
    if not OWNER_ID:
        missing.append("OWNER_ID")
    return missing
