"""Pozvánky a autentifikácia pre webové telo Brumais AI.

Webová appka nie je verejná — je len pre Tomáša a 1–2 pozvaných
známych. Každý používateľ má vlastný pozývací token, ktorý mu
Tomáš pošle osobne. Token sa nikdy neukladá do repozitára ani
do databázy v čistom texte.

Ako to funguje:

- Zoznam pozvánok je v premennej ``BRUMAIS_INVITE_TOKENS`` v
  ``config/.env``, vo formáte ``meno:token,meno:token``.
  Prvý token v zozname je majiteľ (Tomáš). Staršia premenná
  ``BRUMAIS_WEB_TOKEN`` sa berie ako jediný token majiteľa.
- Identita používateľa v databáze je ``"web:" + sha256(token)[:16]``.
  História a fakty v :mod:`core.memory` a :mod:`core.facts` už
  majú ``user_id``, takže každý pozvaný vidí len svoje vlastné
  správy a fakty — cudzie sa mu nikdy nevrátia.
- Zrušenie pozvánky: majiteľ ju zruší cez ``DELETE /api/invites/{meno}``
  (hash tokenu sa uloží do tabuľky ``web_revoked``) alebo odstránením
  tokenu z env a reštartom backendu. Zrušený token prestane fungovať
  aj po reštarte, lebo hash zostane v databáze.
- Rate limit: najviac 100 správ za hodinu na používateľa, aby jeden
  známy nevyčerpal Gemini kredit. Limit je v pamäti procesu
  (po reštarte backendu sa vynuluje) a je zdokumentovaný v README.
"""

import hashlib
import hmac
import os
import sqlite3
import time
from collections import deque
from pathlib import Path

from core.memory import DB as MEMORY_DB

RATE_LIMIT_PER_HOUR = 100


def hash_token(token):
    """SHA-256 odtlačok tokenu. Samotný token sa nikde neukladá."""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def user_id_for(token):
    """Identita používateľa v databáze — hash, nie token v čistom texte."""
    return "web:" + hash_token(token)[:16]


def parse_invite_tokens(raw):
    """Rozoberie ``meno:token,meno:token`` na zoznam ``(meno, token)``.

    Položka bez dvojbodky dostane meno ``host1``, ``host2``...
    Prázdne položky sa ignorujú.
    """
    invites = []
    for index, item in enumerate((raw or "").split(",")):
        item = item.strip()
        if not item:
            continue
        if ":" in item:
            name, token = item.split(":", 1)
            name = name.strip() or f"host{index + 1}"
            token = token.strip()
        else:
            name, token = f"host{index + 1}", item
        if token:
            invites.append((name, token))
    return invites


def _web_tables(db):
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS web_revoked (
            token_hash TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            revoked_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS web_usage (
            user_hash TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            last_used DATETIME DEFAULT CURRENT_TIMESTAMP,
            messages INTEGER NOT NULL DEFAULT 0
        )
        """
    )


class RateLimiter:
    """Jednoduchý limit správ za hodinu, na používateľa.

    Drží sa v pamäti procesu — po reštarte backendu sa počítadlá
    vynulujú. To je pre V1 vedomá voľba, nie chyba: limit má
    chrániť kredit pred náhodným vyčerpaním, nie byť účtovníctvom.
    """

    def __init__(self, limit_per_hour=RATE_LIMIT_PER_HOUR):
        self.limit = max(1, int(limit_per_hour))
        self._hits = {}

    def allow(self, user_id):
        """True, ak používateľ ešte môže poslať správu v tejto hodine."""
        now = time.time()
        window = deque(
            t for t in self._hits.get(user_id, deque()) if now - t < 3600
        )
        if len(window) >= self.limit:
            self._hits[user_id] = window
            return False
        window.append(now)
        self._hits[user_id] = window
        return True

    def remaining(self, user_id):
        """Koľko správ používateľovi v tejto hodine ešte zostáva."""
        now = time.time()
        window = deque(
            t for t in self._hits.get(user_id, deque()) if now - t < 3600
        )
        self._hits[user_id] = window
        return max(0, self.limit - len(window))


class InviteAuth:
    """Autentifikácia webových používateľov podľa pozývacieho tokenu."""

    def __init__(self, invite_tokens=None, legacy_token=None, db_path=None):
        invites = list(invite_tokens or [])
        if not invites and legacy_token:
            invites = [("tomas", legacy_token)]
        self._invites = invites
        # name -> sha256(token); samotné tokeny sa po štarte neukladajú
        self._hashes = {name: hash_token(token) for name, token in invites}
        self._db_path = Path(db_path) if db_path else Path(MEMORY_DB)

    @property
    def configured(self):
        """True, ak je nastavená aspoň jedna pozvánka."""
        return bool(self._invites)

    @property
    def owner_name(self):
        """Meno majiteľa — prvý token v zozname."""
        return self._invites[0][0] if self._invites else None

    def _connect(self):
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._db_path)
        _web_tables(connection)
        return connection

    def is_revoked(self, token_hash):
        with self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM web_revoked WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
        return row is not None

    def authenticate(self, token):
        """Overí token. Vráti ``{name, user_id, is_owner}`` alebo None.

        Porovnanie je v konštantnom čase (``hmac.compare_digest``),
        aby sa z času odpovede nedal uhádnuť token.
        """
        if not token or not self._invites:
            return None
        presented = hash_token(token)
        for name, expected in self._hashes.items():
            if hmac.compare_digest(presented, expected):
                if self.is_revoked(presented):
                    return None
                return {
                    "name": name,
                    "user_id": "web:" + presented[:16],
                    "is_owner": name == self.owner_name,
                }
        return None

    def touch(self, user_id, name, count_message=False):
        """Zapíše posledné použitie (a prípadne +1 správa) používateľa."""
        user_hash = user_id.replace("web:", "", 1)
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO web_usage (user_hash, name, last_used, messages)
                VALUES (?, ?, CURRENT_TIMESTAMP, ?)
                ON CONFLICT(user_hash) DO UPDATE SET
                    name = excluded.name,
                    last_used = CURRENT_TIMESTAMP,
                    messages = messages + excluded.messages
                """,
                (user_hash, name, 1 if count_message else 0),
            )

    def list_invites(self):
        """Zoznam pozvánok pre majiteľa: len mená a použitie, NIE tokeny."""
        with self._connect() as db:
            usage = {
                row[0]: {"last_used": row[1], "messages": row[2]}
                for row in db.execute(
                    "SELECT user_hash, last_used, messages FROM web_usage"
                ).fetchall()
            }
            revoked = {
                row[0]
                for row in db.execute("SELECT token_hash FROM web_revoked").fetchall()
            }
        result = []
        for name, _token in self._invites:
            token_hash = self._hashes[name]
            info = usage.get(token_hash[:16], {})
            result.append(
                {
                    "name": name,
                    "is_owner": name == self.owner_name,
                    "revoked": token_hash in revoked,
                    "last_used": info.get("last_used"),
                    "messages": info.get("messages", 0),
                }
            )
        return result

    def revoke(self, name):
        """Zruší pozvánku podľa mena. Vráti True, ak sa niečo zrušilo.

        Majiteľa zrušiť nejde. Hash zrušeného tokenu zostane v databáze,
        takže token nefunguje ani po reštarte backendu.
        """
        if name == self.owner_name or name not in self._hashes:
            return False
        with self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO web_revoked (token_hash, name)"
                " VALUES (?, ?)",
                (self._hashes[name], name),
            )
        return True


def auth_from_env():
    """Vytvorí InviteAuth z premenných prostredia.

    ``BRUMAIS_INVITE_TOKENS`` má prednosť; ak nie je, použije sa
    starší ``BRUMAIS_WEB_TOKEN`` ako jediný token majiteľa.
    """
    from core.config import ROOT  # lokálny import, aby sa načítal .env
    from dotenv import load_dotenv

    load_dotenv(ROOT / "config" / ".env")
    raw = os.getenv("BRUMAIS_INVITE_TOKENS", "")
    legacy = os.getenv("BRUMAIS_WEB_TOKEN", "")
    return InviteAuth(parse_invite_tokens(raw), legacy_token=legacy or None)
