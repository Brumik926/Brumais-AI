"""Flask backend pre webové telo Brumais AI (PWA prototyp V1).

Backend REPOUŽÍVA existujúce jadro: :func:`core.agent.run_agent`,
:class:`core.memory` a :class:`core.facts`, :mod:`core.github_api`.
Žiadny Gemini/GitHub/Telegram kľúč tu nie je natvrdo — všetko ide
z ``config/.env`` cez :mod:`core.config`.

Autentifikácia: pozývací token v hlavičke ``X-Brumais-Token``
(alebo ``Authorization: Bearer <token>``). Každý token je jeden
používateľ, história a fakty sú oddelené podľa hashu tokenu
(pozri :mod:`core.web_auth`). Bez platného tokenu žiadny
``/api/*`` endpoint neodpovie — okrem ``/`` a ``/api/health``.

Prečo Flask a nie FastAPI: FastAPI potrebuje ``pydantic``, ktorého
``pydantic-core`` sa na Termuxe (Android aarch64) nedá stiahnuť
ako hotové koleso — pip ho skúša buildovať cez maturin/Rust
a rustup ten target nepodporuje. Flask je čistý Python,
inštaluje sa z hotového kolesa a na Termuxe funguje bez Rustu.
Endpointy, chybové kódy aj formát odpovedí sú rovnaké ako
vo FastAPI verzii, aby frontend nemusel meniť nič.

Spustenie (z koreňa repozitára)::

    python -m api.main

alebo::

    flask --app api.main run --host 0.0.0.0 --port 8000

Pozvánky sa nastavujú v ``config/.env`` (``BRUMAIS_INVITE_TOKENS``),
CORS pôvody v ``BRUMAIS_CORS_ORIGINS``.
"""

import logging
import os
from datetime import datetime
from functools import wraps

from flask import Flask, g, jsonify, request

from core import calendar as calendar_client
from core.agent import run_agent
from core.calendar import CalendarError, CalendarNotConnectedError
from core.config import (
    BRUMAIS_RATE_LIMIT_PER_HOUR,
    GITHUB_BRANCH,
    GITHUB_REPOSITORY,
)
from core.facts import forget as forget_fact
from core.facts import get_facts, remember as remember_fact
from core.gemini import GeminiError
from core.github_api import get_repository_status
from core.memory import clear_history, load_history
from core.web_auth import (
    RATE_LIMIT_PER_HOUR,
    InviteAuth,
    RateLimiter,
    auth_from_env,
)

logger = logging.getLogger(__name__)

VERSION = "web-v1"


def _cors_origins():
    raw = os.getenv(
        "BRUMAIS_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:8000,http://127.0.0.1:8000",
    )
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def _err(status, detail):
    """Chybová odpoveď v rovnakom tvare ako FastAPI: {"detail": ...}."""
    return jsonify({"detail": detail}), status


def _require_str(data, field, min_length, max_length):
    """Overí textové pole z JSON tela. Vráti (hodnota, chybová odpoveď|None)."""
    if not isinstance(data, dict):
        return None, _err(422, "Telo požiadavky musí byť JSON objekt.")
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        return None, _err(422, f"Pole '{field}' je povinné.")
    value = value.strip()
    if len(value) < min_length or len(value) > max_length:
        return None, _err(
            422, f"Pole '{field}' musí mať {min_length} až {max_length} znakov."
        )
    return value, None


def create_app(auth=None, limiter=None):
    """Vytvorí Flask appku. ``auth``/``limiter`` slúžia testom."""
    app = Flask(__name__)
    app.auth = auth if auth is not None else auth_from_env()
    app.limiter = (
        limiter
        if limiter is not None
        else RateLimiter(BRUMAIS_RATE_LIMIT_PER_HOUR)
    )

    @app.after_request
    def add_cors_headers(response):
        origin = request.headers.get("Origin", "")
        if origin and origin in _cors_origins():
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = (
            "X-Brumais-Token, Authorization, Content-Type"
        )
        return response

    @app.before_request
    def handle_preflight():
        if request.method == "OPTIONS":
            return "", 204

    def current_user(func):
        """Dekorátor: overí pozývací token z hlavičky."""

        @wraps(func)
        def wrapper(*args, **kwargs):
            presented = request.headers.get("X-Brumais-Token", "")
            if not presented:
                authorization = request.headers.get("Authorization", "")
                if authorization.lower().startswith("bearer "):
                    presented = authorization[7:].strip()
            auth_obj = app.auth
            if not auth_obj.configured:
                return _err(
                    503,
                    "Webové pozvánky nie sú nastavené. Nastav "
                    "BRUMAIS_INVITE_TOKENS v config/.env a reštartuj backend.",
                )
            user = auth_obj.authenticate(presented)
            if user is None:
                return _err(401, "Neplatný alebo zrušený pozývací kód.")
            g.user = user
            return func(*args, **kwargs)

        return wrapper

    def owner_only(func):
        """Dekorátor: len majiteľ (Tomáš).

        Kalendár je v tejto verzii len Tomášov — známi dostanú 403.
        Ich vlastný kalendár (s ich OAuth) je budúca fáza.
        """

        @wraps(func)
        def wrapper(*args, **kwargs):
            if not g.user.get("is_owner"):
                return _err(
                    403,
                    "Kalendár je len pre majiteľa. Známi ho zatiaľ nepoužívajú.",
                )
            return func(*args, **kwargs)

        return wrapper

    @app.get("/")
    def root():
        return jsonify({"ok": True, "service": "brumais-web", "version": VERSION})

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True, "service": "brumais-web", "version": VERSION})

    @app.get("/api/status")
    @current_user
    def status():
        user = g.user
        app.auth.touch(user["user_id"], user["name"])
        return jsonify(
            {
                "ok": True,
                "repository": GITHUB_REPOSITORY,
                "branch": GITHUB_BRANCH,
                "user": user["name"],
                "is_owner": user["is_owner"],
                "version": VERSION,
                "rate_limit_per_hour": app.limiter.limit,
                "rate_remaining": app.limiter.remaining(user["user_id"]),
            }
        )

    @app.post("/api/chat")
    @current_user
    def chat():
        user = g.user
        message, error = _require_str(request.get_json(silent=True), "message", 1, 4000)
        if error is not None:
            return error
        limiter = app.limiter
        if not limiter.allow(user["user_id"]):
            return _err(
                429,
                f"Limit {limiter.limit} správ za hodinu vyčerpaný. "
                "Skús znova o hodinu.",
            )
        app.auth.touch(user["user_id"], user["name"], count_message=True)
        try:
            answer = run_agent(user["user_id"], message)
        except GeminiError as error:
            logger.warning("Chat zlyhal pre %s: %s", user["name"], error)
            return _err(502, str(error))
        return jsonify({"answer": answer})

    @app.get("/api/history")
    @current_user
    def history():
        raw_limit = request.args.get("limit", "10")
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            return _err(422, "Parameter 'limit' musí byť celé číslo.")
        limit = max(1, min(limit, 50))
        rows = load_history(g.user["user_id"], limit)
        return jsonify(
            {"messages": [{"role": role, "content": content} for role, content in rows]}
        )

    @app.get("/api/facts")
    @current_user
    def facts():
        rows = get_facts(g.user["user_id"])
        return jsonify({"facts": [{"id": fact_id, "fact": fact} for fact_id, fact in rows]})

    @app.post("/api/remember")
    @current_user
    def remember():
        fact, error = _require_str(request.get_json(silent=True), "fact", 1, 500)
        if error is not None:
            return error
        saved = remember_fact(g.user["user_id"], fact)
        return jsonify({"saved": bool(saved)})

    @app.post("/api/forget")
    @current_user
    def forget():
        fact, error = _require_str(request.get_json(silent=True), "fact", 1, 500)
        if error is not None:
            return error
        removed = forget_fact(g.user["user_id"], fact)
        return jsonify({"removed": bool(removed)})

    @app.post("/api/reset")
    @current_user
    def reset():
        clear_history(g.user["user_id"])
        return jsonify({"ok": True})

    @app.get("/api/github/status")
    @current_user
    def github_status():
        try:
            data = get_repository_status()
        except Exception as error:
            return _err(502, str(error))
        return jsonify(data)

    @app.get("/api/calendar/events")
    @current_user
    @owner_only
    def calendar_events():
        raw_date = request.args.get("date", "")
        try:
            day = (
                calendar_client.parse_day(raw_date)
                if raw_date
                else datetime.now(calendar_client.TZ).date()
            )
        except ValueError as error:
            return _err(422, str(error))
        try:
            events = calendar_client.list_events_for_day(day)
        except CalendarNotConnectedError as error:
            return _err(503, str(error))
        except CalendarError as error:
            return _err(502, str(error))
        return jsonify({"date": day.isoformat(), "events": events})

    @app.post("/api/calendar/events")
    @current_user
    @owner_only
    def calendar_create():
        data = request.get_json(silent=True)
        title, error = _require_str(data, "title", 1, 200)
        if error is not None:
            return error
        start, error = _require_str(data, "start", 1, 100)
        if error is not None:
            return error
        end, error = _require_str(data, "end", 1, 100)
        if error is not None:
            return error
        description = data.get("description", "")
        if not isinstance(description, str):
            return _err(422, "Pole 'description' musí byť text.")
        try:
            event = calendar_client.create_event(
                title, start, end, description
            )
        except ValueError as error:
            return _err(422, str(error))
        except CalendarNotConnectedError as error:
            return _err(503, str(error))
        except CalendarError as error:
            return _err(502, str(error))
        return jsonify({"event": event}), 201

    @app.get("/api/invites")
    @current_user
    def invites():
        if not g.user["is_owner"]:
            return _err(403, "Len majiteľ vidí pozvánky.")
        return jsonify({"invites": app.auth.list_invites()})

    @app.delete("/api/invites/<name>")
    @current_user
    def revoke_invite(name):
        if not g.user["is_owner"]:
            return _err(403, "Len majiteľ ruší pozvánky.")
        if not app.auth.revoke(name):
            return _err(
                400, "Pozvánku sa nepodarilo zrušiť (majiteľa alebo neexistujúce meno)."
            )
        return jsonify({"ok": True, "revoked": name})

    return app


app = create_app()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app.run(host="0.0.0.0", port=8000)
