"""Jediný centrálny klient pre cloudovú Gemini AI.

Všetky volania Gemini v projekte (bot aj analyzátor) idú cez tento modul,
aby sa logika volania a spracovania odpovede nedublovala.

Endpoint aj model sú zámerne ponechané tak, ako bot doteraz fungoval:
``https://generativelanguage.googleapis.com/v1beta/interactions`` a model
``gemini-3.5-flash-lite``. Nemeň ich na štandardné ``generateContent``
bez overenia, že nový endpoint s týmto kľúčom funguje.
"""

import logging

import requests

from core.config import GEMINI_API_KEY

logger = logging.getLogger(__name__)

MODEL = "gemini-3.5-flash-lite"
API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
TIMEOUT = 120


class GeminiError(RuntimeError):
    """Chyba volania Gemini API.

    Správa nikdy neobsahuje API kľúč ani telo odpovede servera.
    """


def extract_gemini_text(data):
    """Vytiahne text odpovede z JSON odpovede Gemini.

    Odpoveď má tvar ``{"steps": [{"type": "model_output",
    "content": [{"type": "text", "text": "..."}]}]}``.
    """
    answer = ""
    for step in (data or {}).get("steps", []) or []:
        if step.get("type") == "model_output":
            for item in step.get("content", []) or []:
                if item.get("type") == "text":
                    answer += item.get("text", "")
    if not answer:
        raise GeminiError("Gemini nevrátil textovú odpoveď.")
    return answer


def call_gemini(prompt, api_key=None, timeout=TIMEOUT):
    """Pošle hotový textový prompt Gemini a vráti text odpovede.

    :param prompt: celý text promptu (vrátane histórie, faktov a pokynov)
    :param api_key: voliteľný kľúč, inak sa použije GEMINI_API_KEY z .env
    :param timeout: timeout HTTP volania v sekundách (predvolené 120)
    :raises GeminiError: pri chýbajúcom kľúči, sieťovej chybe,
        HTTP chybe alebo neplatnej odpovedi
    """
    key = api_key or GEMINI_API_KEY
    if not key:
        raise GeminiError("Chýba GEMINI_API_KEY v config/.env.")
    if not prompt:
        raise GeminiError("Prázdny prompt pre Gemini.")

    try:
        response = requests.post(
            API_URL,
            headers={
                "x-goog-api-key": key,
                "Content-Type": "application/json",
            },
            json={"model": MODEL, "input": prompt},
            timeout=timeout,
        )
    except requests.RequestException as error:
        raise GeminiError("Nepodarilo sa spojiť s Gemini API.") from error

    if not response.ok:
        logger.warning("Gemini API vrátilo HTTP %s.", response.status_code)
        raise GeminiError(f"Gemini API vrátilo HTTP {response.status_code}.")

    try:
        data = response.json()
    except ValueError as error:
        raise GeminiError("Gemini vrátilo neplatnú JSON odpoveď.") from error

    return extract_gemini_text(data)
