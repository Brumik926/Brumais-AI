"""Lokálny OAuth2 sprievodca pre Google Kalendár a Úlohy (len na Termuxe).

Použitie (z koreňa repozitára)::

    python3 tools/calendar_auth.py

Skript:
1. Načíta ``config/google_oauth.json`` — JSON stiahnutý z Google
   Cloud Console (OAuth client ID, typ Desktop app). Podporuje
   formát ``{"installed": {...}}`` aj plochý ``{"client_id": ...}``.
2. Spustí lokálny loopback server na ``http://127.0.0.1:<port>/``
   a vypíše URL, ktorú používateľ otvorí v prehliadači, prihlási
   sa Google účtom (brumik926@gmail.com, musí byť test user)
   a povolí prístup ku kalendáru aj úlohám. Úlohy patria
   tomuto účtu — Google Tasks sa medzi účtami nedajú zdieľať
   ako kalendár. V projekte musí byť povolené Google
   Calendar API aj Google Tasks API.
3. Google presmeruje prehliadač späť na loopback server
   s ``?code=...`` — skript si kód chytí sám, nič sa nekopíruje.
4. Skript vymení kód za access + refresh token a uloží ich do
   ``config/calendar_token.json`` (aj s client_id/secret, aby sa
   token vedel obnovovať).

Prečo loopback a nie out-of-band flow: Google out-of-band flow
zrušil v roku 2022 — pre nových Desktop OAuth klientov je
zablokovaný a Google vracia 403 access_denied, aj keď je
používateľ správne pridaný ako test user. Loopback redirect
na 127.0.0.1 je pre Desktop appky schválený spôsob.

Fallback: ak sa loopback server nedá spustiť (port obsadený),
alebo prehliadač na telefóne redirect nedoručí, skript vypíše
URL a používateľ vloží CELÚ adresu, na ktorú ho prehliadač
presmeroval (``http://127.0.0.1:<port>/?code=...``) — skript
z nej kód vyparsuje. Vložiť sa dá aj samotný kód.

Ani ``config/google_oauth.json``, ani ``config/calendar_token.json``
nikdy nepatria na GitHub — obe cesty sú v ``.gitignore``.
Tokeny sa nikde nevypisujú do logu ani na obrazovku.
"""

import json
import socket
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OAUTH_PATH = ROOT / "config" / "google_oauth.json"
TOKEN_PATH = ROOT / "config" / "calendar_token.json"

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = (
    "https://www.googleapis.com/auth/calendar "
    "https://www.googleapis.com/auth/tasks"
)
# Loopback porty pre Desktop app (Google povolí akýkoľvek 127.0.0.1 port).
LOOPBACK_PORTS = (8765, 8080, 8888, 8899, 8001, 9000)
LOOPBACK_TIMEOUT_SECONDS = 300  # 5 minút na prihlásenie v prehliadači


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


def build_auth_url(client_id, redirect_uri):
    """Prihlasovacia URL Googlu s daným loopback redirectom."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
    }
    return AUTH_URL + "?" + urllib.parse.urlencode(params)


def parse_code_from_redirect(text):
    """Kód z celej redirect adresy, alebo samotný kód.

    Vráti kód, alebo None, ak text žiadny kód neobsahuje
    (napr. je tam ``error=access_denied``).
    """
    if not text:
        return None
    text = text.strip()
    if not text:
        return None
    parsed = urllib.parse.urlparse(text)
    query = urllib.parse.parse_qs(parsed.query)
    codes = query.get("code")
    if codes:
        return codes[0].strip() or None
    if "code=" in text:
        # Adresa bez schémy alebo s fragmentom.
        fragment = urllib.parse.parse_qs(parsed.fragment)
        codes = fragment.get("code")
        if codes:
            return codes[0].strip() or None
        return None
    # Samotný kód: bez medzier, otáznika a rovná sa.
    # (Google kódy vyzerajú ako "4/0A..." — lomku obsahujú.)
    if " " not in text and "?" not in text and "=" not in text:
        return text
    return None


def find_free_port():
    """Prvý voľný loopback port zo zoznamu, alebo None."""
    for port in LOOPBACK_PORTS:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            sock.close()
    return None


def _make_handler():
    """HTTP handler, ktorý zachytí ?code=... z Google redirectu."""

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            if "code" in query:
                self.server.code_received = query["code"][0]
            elif "error" in query:
                self.server.error_received = query["error"][0]
            body = (
                "<html><head><meta charset='utf-8'>"
                "<title>Brumais AI</title></head><body>"
                "<h1>Hotovo — kalendár a úlohy sú pripojené.</h1>"
                "<p>Môžeš zavrieť toto okno a vrátiť sa do Termuxu.</p>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # ticho, bez logu do terminálu
            pass

    return CallbackHandler


def wait_for_code(port, timeout=LOOPBACK_TIMEOUT_SECONDS):
    """Čaká na Google redirect na loopback serveri.

    Vráti ``(code, error)`` — jedno z nich je None, pri timeoute
    sú None obe.
    """
    server = HTTPServer(("127.0.0.1", port), _make_handler())
    server.timeout = 1
    server.code_received = None
    server.error_received = None
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            server.handle_request()
            if server.code_received or server.error_received:
                break
    finally:
        server.server_close()
    return server.code_received, server.error_received


def exchange_code_for_token(code, client_id, client_secret, redirect_uri):
    """Vymení autorizačný kód za access + refresh token.

    ``redirect_uri`` musí byť presne ten istý ako v auth URL.
    :raises RuntimeError: pri chybe spojenia alebo odmietnutí kódu
    """
    try:
        response = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
            },
            timeout=20,
        )
    except requests.RequestException as error:
        raise RuntimeError(
            "Nepodarilo sa spojiť s Googlom. Skús znova."
        ) from error
    if response.status_code != 200:
        raise RuntimeError(
            f"Google kód neprijal (HTTP {response.status_code}). "
            "Skús prihlásenie zopakovať od začiatku."
        )
    return response.json()


def save_token(payload, client_id, client_secret):
    """Uloží access + refresh token do config/calendar_token.json."""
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
        raise RuntimeError("Google nevrátil access token.")
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    try:
        TOKEN_PATH.chmod(0o600)
    except OSError:
        pass
    return token_data


def main():
    client_id, client_secret = load_oauth_client()
    port = find_free_port()
    if port is None:
        print(
            "POZOR: žiadny loopback port nie je voľný, použijem "
            "manuálny režim."
        )
        redirect_uri = f"http://127.0.0.1:{LOOPBACK_PORTS[0]}/"
        code = None
    else:
        redirect_uri = f"http://127.0.0.1:{port}/"
        url = build_auth_url(client_id, redirect_uri)
        print("=== BRUMAIS AI — PRIPOJENIE KALENDÁRA A ÚLOH ===\n")
        print("1. Otvor v prehliadači túto adresu:")
        print(url)
        print("\n2. Prihlás sa účtom brumik926@gmail.com")
        print("   a povoľ prístup ku kalendáru aj úlohám.")
        print("3. Prehliadač sa vráti na stránku „Hotovo“ —")
        print("   kód si skript chytí sám, nič nekopíruješ.\n")
        print("Čakám na prihlásenie (max. 5 minút)…")
        try:
            code, error = wait_for_code(port)
        except KeyboardInterrupt:
            print("\nZrušené.")
            raise SystemExit(1)
        if error:
            print(f"CHYBA: Google prihlásenie odmietol ({error}).")
            raise SystemExit(1)
        if code:
            print("OK: kód z prehliadača prijatý.")
    if not code:
        # Fallback: prehliadač redirect nedoručil (iná appka na telefóne)
        # alebo žiaden port nebol voľný — používateľ vloží celú adresu.
        print(
            "\nLoopback sa nepodaril — použijem manuálny režim.\n"
            "1. Otvor v prehliadači túto adresu:"
        )
        print(build_auth_url(client_id, redirect_uri))
        print(
            "\n2. Prihlás sa účtom brumik926@gmail.com a povoľ prístup."
            "\n3. Prehliadač ťa presmeruje na adresu začínajúcu"
            f"\n   {redirect_uri}?code=..."
            "\n   Skopíruj CELÚ túto adresu z adresného riadka"
            "\n   a vlož ju sem (stačí aj samotný kód za code=)."
        )
        pasted = input("\nAdresa z prehliadača (alebo kód): ").strip()
        code = parse_code_from_redirect(pasted)
        if not code:
            print("CHYBA: z vloženej adresy sa nedal vyčítať kód.")
            raise SystemExit(1)
    try:
        payload = exchange_code_for_token(
            code, client_id, client_secret, redirect_uri
        )
        token_data = save_token(payload, client_id, client_secret)
    except RuntimeError as error:
        print(f"CHYBA: {error}")
        raise SystemExit(1)
    print("\nOK: kalendár a úlohy sú pripojené. Token je uložený len lokálne")
    print(f"v {TOKEN_PATH.relative_to(ROOT)} a nikdy nepatrí na GitHub.")
    if not token_data["refresh_token"]:
        print(
            "POZOR: Google nevrátil refresh token — po vypršaní "
            "access tokenu bude treba prihlásenie zopakovať."
        )


if __name__ == "__main__":
    sys.exit(main())
