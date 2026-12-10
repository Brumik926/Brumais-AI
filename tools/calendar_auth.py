"""Lokálny OAuth2 sprievodca pre Google Kalendár (len na Termuxe).

Použitie (z koreňa repozitára)::

    python3 tools/calendar_auth.py

Skript:
1. Načíta ``config/google_oauth.json`` — JSON stiahnutý z Google
   Cloud Console (OAuth client ID, typ Desktop app). Podporuje
   formát ``{"installed": {...}}`` aj plochý ``{"client_id": ...}``.
2. Vypíše URL, ktorú používateľ otvorí v prehliadači, prihlási
   sa Google účtom a povolí prístup ku kalendáru.
3. Používateľ skopíruje kód z prehliadača sem do terminálu.
4. Skript vymení kód za access + refresh token a uloží ich do
   ``config/calendar_token.json`` (aj s client_id/secret, aby sa
   token vedel obnovovať).

Ani ``config/google_oauth.json``, ani ``config/calendar_token.json``
nikdy nepatria na GitHub — obe cesty sú v ``.gitignore``.
Tokeny sa nikde nevypisujú do logu ani na obrazovku.
"""

import json
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OAUTH_PATH = ROOT / "config" / "google_oauth.json"
TOKEN_PATH = ROOT / "config" / "calendar_token.json"

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/calendar"
REDIRECT_URI = "urn:ietf:wg:oauth:2.0:oob"


def load_oauth_client():
    """Client ID/secret z config/google_oauth.json."""
    try:
        data = json.loads(OAUTH_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(
            "CHYBA: nenašiel som config/google_oauth.json.\n"
            "Vytvor ho v Google Cloud Console (pozri README, sekcia Kalendár)."
        )
        raise SystemExit(1)
    installed = data.get("installed", data)
    client_id = (installed.get("client_id") or "").strip()
    client_secret = (installed.get("client_secret") or "").strip()
    if not client_id or not client_secret:
        print("CHYBA: v config/google_oauth.json chýba client_id alebo client_secret.")
        raise SystemExit(1)
    return client_id, client_secret


def main():
    client_id, client_secret = load_oauth_client()
    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
    }
    url = AUTH_URL + "?" + urllib.parse.urlencode(params)
    print("=== BRUMAIS AI — PRIPOJENIE GOOGLE KALENDÁRA ===\n")
    print("1. Otvor v prehliadači túto adresu:")
    print(url)
    print("\n2. Prihlás sa Google účtom a povoľ prístup ku kalendáru.")
    print("3. Skopíruj kód, ktorý ti Google ukáže, sem do terminálu.\n")
    code = input("Kód od Googlu: ").strip()
    if not code:
        print("CHYBA: kód je prázdny.")
        raise SystemExit(1)
    try:
        response = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": REDIRECT_URI,
            },
            timeout=20,
        )
    except requests.RequestException:
        print("CHYBA: nepodarilo sa spojiť s Googlom. Skús znova.")
        raise SystemExit(1)
    if response.status_code != 200:
        print(
            "CHYBA: Google kód neprijal (HTTP "
            f"{response.status_code}). Skontroluj, či si skopíroval celý kód."
        )
        raise SystemExit(1)
    payload = response.json()
    token_data = {
        "access_token": payload.get("access_token", ""),
        "refresh_token": payload.get("refresh_token", ""),
        "client_id": client_id,
        "client_secret": client_secret,
        "expires_at": (
            datetime.now(timezone.utc)
            + timedelta(seconds=int(payload.get("expires_in", 3600)))
        ).isoformat(),
    }
    if not token_data["access_token"]:
        print("CHYBA: Google nevrátil access token.")
        raise SystemExit(1)
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    try:
        TOKEN_PATH.chmod(0o600)
    except OSError:
        pass
    print("\nOK: kalendár je pripojený. Token je uložený len lokálne")
    print(f"v {TOKEN_PATH.relative_to(ROOT)} a nikdy nepatrí na GitHub.")
    if not token_data["refresh_token"]:
        print(
            "POZOR: Google nevrátil refresh token — po vypršaní "
            "access tokenu bude treba prihlásenie zopakovať."
        )


if __name__ == "__main__":
    sys.exit(main())
