# Brumais AI

Osobný cloudový AI asistent cez Telegram. Beží len pre majiteľa
(`OWNER_ID`), odpovedá po slovensky cez cloudovú Gemini AI a vie si
pamätať fakty aj históriu. Od verzie s agent loopom si vie sám zavolať
nástroje na čítanie z GitHubu a až potom odpovedať.

## Čo vie

- Chat cez Gemini (model `gemini-3.5-flash-lite`, cloud, nie lokálne LLM)
- `/remember <fakt>` — zapamätá si fakt, `/facts` — vypíše ich, `/forget <fakt>` — vymaže
- `/reset` — vymaže históriu konverzácie
- `/github status | files [cesta] | log | analyze | help` — GitHub **len na čítanie**,
  nič na GitHube nemení
- Agent loop: pri otázke na repozitár si sám zavolá nástroj (status, súbory,
  commity, analýza) a odpovie až s výsledkom; max. 5 krokov, pri chybe
  spadne naspäť na priamu odpoveď bez nástroja
- Pamäť v SQLite (`memory/brumais.db`): história, fakty, vyhľadávanie
  v starších správach (`search_history`) a voliteľná sumarizácia
  (`summarize_history`)
- Guardian: verziovanie súborov projektu s SHA256 manifestom
  (`tools/brumais.py version`), diagnostika (`tools/brumais.py check`)

## Spustenie na Termuxe (Android)

```sh
pkg install python git
git clone https://github.com/Brumik926/Brumais-AI.git
cd Brumais-AI
pip install -r requirements.txt
cp config/.env.example config/.env
# do config/.env doplň skutočné tokeny (nikdy ich necommituj!)
python bot.py
```

## Konfigurácia (`config/.env`)

| Premenná | Popis |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Token Telegram bota (od @BotFather) |
| `GEMINI_API_KEY` | Kľúč pre Gemini API |
| `OWNER_ID` | Telegram user ID majiteľa — bot odpovedá len jemu |
| `GITHUB_TOKEN` | GitHub token, stačí `Contents: Read-only` |
| `GITHUB_REPOSITORY` | Repo na čítanie, napr. `Brumik926/Brumais-AI` |
| `GITHUB_BRANCH` | Vetva, predvolene `main` |

`config/.env` je v `.gitignore` a nikdy nepatrí na GitHub.
Vzor je v `config/.env.example`.

## Štruktúra

- `bot.py` — Telegram bot, príkazy, zapojenie agenta
- `core/gemini.py` — jediný klient pre Gemini API
- `core/agent.py` — agent loop (prompt → nástroj → pozorovanie → odpoveď)
- `core/tools.py` — register nástrojov, len na čítanie
- `core/memory.py` — história v SQLite + vyhľadávanie a sumarizácia
- `core/facts.py` — fakty z `/remember`
- `core/github_api.py` — GitHub API len na čítanie + redakcia tajomstiev
- `core/guardian.py` — verziovanie projektu
- `core/ai_analyzer.py` — analýza projektu cez Gemini (CLI)
- `tools/` — `brumais.py` (control center), `devmanager.py` (diagnostika),
  `sync.py` (bezpečná Git kontrola), `ai_analyzer.py`
- `tests/` — unit testy (`python -m unittest discover -s tests -v`)

## Bezpečnosť

- Bot odpovedá len `OWNER_ID`, ostatných ignoruje.
- GitHub nástroje sú len na čítanie, token sa nikdy nevypisuje do chýb
  ani do promptov pre Gemini (redakcia v `core/github_api.py`
  a `core/ai_analyzer.py`).
- Obsah súborov z GitHubu sa v promptoch berie ako dáta, nie ako pokyny.
