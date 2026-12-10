"""FastAPI backend pre webové telo Brumais AI (PWA prototyp V1).

Backend REPOUŽÍVA existujúce jadro: :func:`core.agent.run_agent`,
:class:`core.memory` a :class:`core.facts`, :mod:`core.github_api`.
Žiadny Gemini/GitHub/Telegram kľúč tu nie je natvrdo — všetko ide
z ``config/.env`` cez :mod:`core.config`.

Autentifikácia: pozývací token v hlavičke ``X-Brumais-Token``
(alebo ``Authorization: Bearer <token>``). Každý token je jeden
používateľ, história a fakty sú oddelené podľa hashu tokenu
(pozri :mod:`core.web_auth`). Bez platného tokenu žiadny
``/api/*`` endpoint neodpovie — okrem ``/`` a ``/api/health``.

Spustenie (z koreňa repozitára)::

    uvicorn api.main:app --host 0.0.0.0 --port 8000

Pozvánky sa nastavujú v ``config/.env`` (``BRUMAIS_INVITE_TOKENS``),
CORS pôvody v ``BRUMAIS_CORS_ORIGINS``.
"""

import asyncio
import logging
import os

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from core.agent import run_agent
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


class ChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)


class RememberIn(BaseModel):
    fact: str = Field(..., min_length=1, max_length=500)


def _cors_origins():
    raw = os.getenv(
        "BRUMAIS_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:8000,http://127.0.0.1:8000",
    )
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def create_app(auth=None, limiter=None):
    """Vytvorí FastAPI appku. ``auth``/``limiter`` slúžia testom."""
    app = FastAPI(title="Brumais AI — webové telo", version=VERSION)
    app.state.auth = auth if auth is not None else auth_from_env()
    app.state.limiter = (
        limiter
        if limiter is not None
        else RateLimiter(BRUMAIS_RATE_LIMIT_PER_HOUR)
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["X-Brumais-Token", "Authorization", "Content-Type"],
    )

    def current_user(request: Request, token: str | None = Header(default=None, alias="X-Brumais-Token")):
        """Závislosť: overí pozývací token z hlavičky."""
        presented = token
        if not presented:
            authorization = request.headers.get("Authorization", "")
            if authorization.lower().startswith("bearer "):
                presented = authorization[7:].strip()
        auth_obj = app.state.auth
        if not auth_obj.configured:
            raise HTTPException(
                status_code=503,
                detail="Webové pozvánky nie sú nastavené. Nastav BRUMAIS_INVITE_TOKENS v config/.env a reštartuj backend.",
            )
        user = auth_obj.authenticate(presented)
        if user is None:
            raise HTTPException(status_code=401, detail="Neplatný alebo zrušený pozývací kód.")
        return user

    @app.get("/")
    def root():
        return {"ok": True, "service": "brumais-web", "version": VERSION}

    @app.get("/api/health")
    def health():
        return {"ok": True, "service": "brumais-web", "version": VERSION}

    @app.get("/api/status")
    def status(user: dict = Depends(current_user)):
        app.state.auth.touch(user["user_id"], user["name"])
        return {
            "ok": True,
            "repository": GITHUB_REPOSITORY,
            "branch": GITHUB_BRANCH,
            "user": user["name"],
            "is_owner": user["is_owner"],
            "version": VERSION,
            "rate_limit_per_hour": app.state.limiter.limit,
            "rate_remaining": app.state.limiter.remaining(user["user_id"]),
        }

    @app.post("/api/chat")
    async def chat(payload: ChatIn, user: dict = Depends(current_user)):
        limiter = app.state.limiter
        if not limiter.allow(user["user_id"]):
            raise HTTPException(
                status_code=429,
                detail=f"Limit {limiter.limit} správ za hodinu vyčerpaný. Skús znova o hodinu.",
            )
        app.state.auth.touch(user["user_id"], user["name"], count_message=True)
        try:
            answer = await asyncio.to_thread(
                run_agent, user["user_id"], payload.message
            )
        except GeminiError as error:
            logger.warning("Chat zlyhal pre %s: %s", user["name"], error)
            raise HTTPException(status_code=502, detail=str(error)) from error
        return {"answer": answer}

    @app.get("/api/history")
    def history(limit: int = 10, user: dict = Depends(current_user)):
        limit = max(1, min(int(limit), 50))
        rows = load_history(user["user_id"], limit)
        return {
            "messages": [
                {"role": role, "content": content} for role, content in rows
            ]
        }

    @app.get("/api/facts")
    def facts(user: dict = Depends(current_user)):
        rows = get_facts(user["user_id"])
        return {"facts": [{"id": fact_id, "fact": fact} for fact_id, fact in rows]}

    @app.post("/api/remember")
    def remember(payload: RememberIn, user: dict = Depends(current_user)):
        saved = remember_fact(user["user_id"], payload.fact)
        return {"saved": bool(saved)}

    @app.post("/api/forget")
    def forget(payload: RememberIn, user: dict = Depends(current_user)):
        removed = forget_fact(user["user_id"], payload.fact)
        return {"removed": bool(removed)}

    @app.post("/api/reset")
    def reset(user: dict = Depends(current_user)):
        clear_history(user["user_id"])
        return {"ok": True}

    @app.get("/api/github/status")
    def github_status(user: dict = Depends(current_user)):
        try:
            data = get_repository_status()
        except Exception as error:
            raise HTTPException(status_code=502, detail=str(error)) from error
        return data

    @app.get("/api/invites")
    def invites(user: dict = Depends(current_user)):
        if not user["is_owner"]:
            raise HTTPException(status_code=403, detail="Len majiteľ vidí pozvánky.")
        return {"invites": app.state.auth.list_invites()}

    @app.delete("/api/invites/{name}")
    def revoke_invite(name: str, user: dict = Depends(current_user)):
        if not user["is_owner"]:
            raise HTTPException(status_code=403, detail="Len majiteľ ruší pozvánky.")
        if not app.state.auth.revoke(name):
            raise HTTPException(
                status_code=400,
                detail="Pozvánku sa nepodarilo zrušiť (majiteľa alebo neexistujúce meno).",
            )
        return {"ok": True, "revoked": name}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run("api.main:app", host="0.0.0.0", port=8000)
