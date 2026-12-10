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
- Kalendár Google: `/kalendar` (dnešné udalosti), `/kalendar YYYY-MM-DD`,
  `/kalendar vytvor ...` v Telegrame; záložka Kalendár vo webovej
  appke; agent z voľného chatu vytvorenie vždy najprv potvrdí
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
- `web/` — PWA frontend (React + Vite + Tailwind), `api/` — Flask backend
  pre webové telo, `core/web_auth.py` — pozvánky, hashovaná identita,
  rate limit

## Bezpečnosť

- Bot odpovedá len `OWNER_ID`, ostatných ignoruje.
- GitHub nástroje sú len na čítanie, token sa nikdy nevypisuje do chýb
  ani do promptov pre Gemini (redakcia v `core/github_api.py`
  a `core/ai_analyzer.py`).
- Obsah súborov z GitHubu sa v promptoch berie ako dáta, nie ako pokyny.

## Webové telo (PWA) — prototyp V1

Brumais AI má aj vlastné „telo": webovú appku, ktorú si dáš na plochu
ako ikonu (PWA). Frontend je v `web/` (React + Vite + TypeScript +
Tailwind, tmavý dizajn, mobil na prvom mieste), backend je Flask
v `api/` a REPOUŽÍVA to isté jadro ako Telegram bot (`core/agent.py`,
`core/memory.py`, `core/facts.py`, `core/github_api.py`).

> Prečo Flask a nie FastAPI: FastAPI potrebuje `pydantic`, ktorého
> `pydantic-core` sa na Termuxe (Android aarch64) nedá stiahnuť ako
> hotové koleso — pip ho skúša buildovať cez maturin/Rust a to tam
> padá. Flask je čistý Python, inštaluje sa bez Rustu, a endpointy
> aj odpovede sú rovnaké ako vo FastAPI verzii.

Obrazovky: prihlásenie pozývacím kódom, Chat, História, Fakty,
GitHub status, Nastavenia (vrátane zoznamu pozvánok pre majiteľa).

### Spustenie lokálne

Backend (z koreňa repozitára):

```sh
pip install -r requirements.txt
# do config/.env doplň BRUMAIS_INVITE_TOKENS (pozri nižšie)
python -m api.main
# alebo: flask --app api.main run --host 0.0.0.0 --port 8000
```

Frontend (v druhom termináli):

```sh
cd web
npm install
npm run dev      # http://localhost:5173
npm run build    # produkčný build do web/dist/
```

### Nastavenie (config/.env)

| Premenná | Popis |
| --- | --- |
| `BRUMAIS_INVITE_TOKENS` | Pozvánky `meno:token,meno:token`, prvý token je majiteľ |
| `BRUMAIS_CORS_ORIGINS` | Pôvody frontendu, napr. `http://localhost:5173` |
| `BRUMAIS_RATE_LIMIT_PER_HOUR` | Limit správ za hodinu na používateľa, predvolene 100 |

Token vygeneruješ napr.:

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(24))"
```

### Inštalácia na plochu (Android)

Otvor webovú appku v Chrome, menu → „Pridať na plochu" / „Inštalovať
aplikáciu". Manifest (`web/public/manifest.webmanifest`) a service
worker (`web/public/sw.js`) spravia z nej samostatnú appku na celú
obrazovku; service worker cachuje len app shell, odpovede API nikdy.
PNG ikony (192/512) nie sú v repozitári, lebo GitHub nevie prijať
binárne súbory cez API — vygeneruješ ich lokálne pred nasadením:
`pip install Pillow && python3 tools/make_icons.py`.

## Zdieľanie s 1–2 známymi

Webová appka nie je verejná — je len pre Tomáša a 1–2 pozvaných
známych, ktorým pošle odkaz.

- **Ako pozvať:** v `config/.env` nastav `BRUMAIS_INVITE_TOKENS`,
  napr. `tomas:TOKEN1,kamos:TOKEN2`, a reštartuj backend. Každému
  pošli len jeho vlastný token a odkaz na webovú appku.
- **Čo známi vidia:** len svoj vlastný chat, svoju históriu a svoje
  fakty. Identita je hash tokenu (`web:` + prvých 16 znakov SHA-256),
  nie token v čistom texte — Tomášove fakty a história sú pred nimi
  skryté a naopak. Bez platného tokenu nedostanú z API vôbec nič.
- **Limit:** najviac 100 správ za hodinu na používateľa, aby jeden
  známy nevyčerpal Gemini kredit. Po vyčerpaní API vráti 429.
- **Ako pozvánku zrušiť:** majiteľ ju zruší v Nastaveniach vo webovej
  appke (tlačidlo „Zrušiť"), alebo odstráni token z
  `BRUMAIS_INVITE_TOKENS` v `config/.env` a reštartuje backend.
  Zrušený token prestane fungovať hneď a aj po reštarte.
- **Čo zatiaľ nie je:** registrácia pre kohokoľvek (tokeny vytvára
  len Tomáš ručne), PIN/biometria vo webovej appke ani push
  notifikácie. Hosting backendu na internete (Vercel/Render) je
  ďalší krok — V1 je len kód v repozitári, nenasadený.

## Kalendár (Google Calendar)

Brumais AI vie čítať tvoj Google Kalendár a vytvárať v ňom udalosti.
Klient je v `core/calendar.py` — čisté `requests`, bez
`google-api-python-client`, aby sa na Termuxe nemusel inštalovať
ťažký balík. Časová zóna je `Europe/Bratislava`.

### Čo vie

- Telegram: `/kalendar` (dnešné udalosti), `/kalendar YYYY-MM-DD`
  (udalosti na deň), `/kalendar vytvor Názov | YYYY-MM-DD HH:MM |
  YYYY-MM-DD HH:MM | popis` (popis je nepovinný).
- Webová appka: záložka Kalendár — zoznam udalostí na vybraný deň
  a formulár na vytvorenie udalosti s potvrdením pred odoslaním.
- Agent: z voľného chatu si vie pozrieť udalosti; vytvorenie
  **vždy najprv potvrdí otázkou** („Vytvoriť udalosť …? Odpovedz
  áno / nie.") a až po „áno" ju naozaj vytvorí. Čakajúce
  potvrdenie platí 10 minút.
- Kalendár je **len Tomášov**: známi z webu dostanú na kalendárové
  endpointy 403. Ich vlastný kalendár (s ich OAuth) je budúca fáza.

### Nastavenie (robí to Tomáš sám v prehliadači)

1. V [Google Cloud Console](https://console.cloud.google.com/)
   vytvor nový projekt (alebo použi existujúci).
2. V projekte povoľ **Google Calendar API**
   (APIs & Services → Library → Google Calendar API → Enable).
3. Nastav **OAuth consent screen** (External, len tvoj účet)
   a pridaj scope `https://www.googleapis.com/auth/calendar`.
4. Vytvor **OAuth client ID**, typ **Desktop app**
   (APIs & Services → Credentials → Create Credentials →
   OAuth client ID → Desktop app).
5. Stiahni JSON a ulož ho v Termuxe ako `config/google_oauth.json`.
6. Spusti prihlásenie:
   ```sh
   python3 tools/calendar_auth.py
   ```
   Skript spustí lokálny server na `http://127.0.0.1:8765/`
   (alebo inom voľnom porte) a vypíše adresu. Otvor ju
   v prehliadači, prihlás sa účtom brumik926@gmail.com
   (musí byť pridaný ako test user v OAuth consent screen →
   Audience), povoľ prístup ku kalendáru a prehliadač sa
   vráti na stránku „Hotovo“ — kód si skript chytí sám,
   nič nekopíruješ. Token sa uloží do
   `config/calendar_token.json` (aj s refresh tokenom,
   takže sa pri expirácii obnoví sám).
   Ak prehliadač na telefóne redirect nedoručí, skript
   ponúkne manuálny režim: vlož celú adresu, na ktorú ťa
   prehliadač presmeroval (`http://127.0.0.1:PORT/?code=...`).
7. Overenie: `python bot.py` a v Telegrame `/kalendar`.

### Bezpečnosť

- `config/google_oauth.json` aj `config/calendar_token.json`
  **nikdy nepatria na GitHub** — obe cesty sú v `.gitignore`.
  Token sa nikdy nevypisuje do logu ani do chybových správ.
- Ak token expiroval a nedá sa obnoviť, spusti
  `tools/calendar_auth.py` znova. Ak sa token prezradí,
  zruš ho v Google Cloud Console (Credentials → daný
  OAuth client → Delete) a prihlás sa znova.
- Alternatíva na testovanie bez OAuth: premenná prostredia
  `GOOGLE_CALENDAR_ACCESS_TOKEN` (len access token, bez obnovy).
