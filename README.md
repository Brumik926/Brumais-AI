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
  `/kalendar vytvor ...` v Telegrame; agent z voľného chatu
  vytvorenie vždy najprv potvrdí
- Úlohy Google Tasks: `/ulohy` (nedokončené úlohy),
  `/ulohy vytvor Názov | poznámka | YYYY-MM-DD` v Telegrame;
  agent z voľného chatu vytvorenie vždy najprv potvrdí
- Guardian: verziovanie súborov projektu s SHA256 manifestom
  (`tools/brumais.py version`), diagnostika (`tools/brumais.py check`)
- Agent-VScreen (prvá fáza): lokálny stav, zoznam aplikácií a otvorenie
  Android Nastavení na virtuálnej obrazovke s overením výsledku.
  Bez všeobecného ovládania, písania, odosielania, mazania a nákupov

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
| `VSCREEN_URL` | Lokálna adresa Agent-VScreen, predvolene `http://127.0.0.1:18765` |
| `VSCREEN_TOKEN` | Token agenta Brumais z Agent-VScreen; iba lokálne v `config/.env` |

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

## Kalendár (Google Calendar)

Brumais AI vie čítať tvoj Google Kalendár a vytvárať v ňom udalosti.
Klient je v `core/calendar.py` — čisté `requests`, bez
`google-api-python-client`, aby sa na Termuxe nemusel inštalovať
ťažký balík. Časová zóna je `Europe/Bratislava`.

### Čo vie

- Telegram: `/kalendar` (dnešné udalosti), `/kalendar YYYY-MM-DD`
  (udalosti na deň), `/kalendar vytvor Názov | YYYY-MM-DD HH:MM |
  YYYY-MM-DD HH:MM | popis` (popis je nepovinný).
- Agent: z voľného chatu si vie pozrieť udalosti; vytvorenie
  **vždy najprv potvrdí otázkou** („Vytvoriť udalosť …? Odpovedz
  áno / nie.") a až po „áno" ju naozaj vytvorí. Čakajúce
  potvrdenie platí 10 minút.
- Kalendár je **len Tomášov** a bot odpovedá len majiteľovi
  (`OWNER_ID`).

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

### Zdieľaný kalendár

Predvolene Brumais používa `primary` — primárny kalendár
prihláseného účtu. Ak má čítať a vytvárať udalosti v kalendári
iného účtu, vlastník ho musí prihlásenému účtu zdieľať
s oprávnením vykonávať zmeny v udalostiach a do `config/.env`
treba pridať `GOOGLE_CALENDAR_ID=e-mail-vlastníka`. Po zmene
`config/.env` bota reštartuj.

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

## Úlohy (Google Tasks)

Brumais AI vie čítať tvoje Google Tasks a vytvárať nové úlohy,
len cez Telegram a len pre majiteľa (`OWNER_ID`). Klient je
v `core/tasks.py` — čisté `requests` ako kalendár, používa ten
istý OAuth token (`config/calendar_token.json`).

- Telegram: `/ulohy` (nedokončené úlohy zo všetkých zoznamov),
  `/ulohy vytvor Názov | poznámka | YYYY-MM-DD` (poznámka aj
  termín sú nepovinné).
- Agent: z voľného chatu si vie úlohy pozrieť; vytvorenie
  **vždy najprv potvrdí** presným znením („Vytvoriť úlohu …?
  Odpovedz áno / nie.") a až po „áno" ju uloží. Čakajúce
  potvrdenie platí 10 minút.

### Ktorého účtu sú úlohy

Úlohy patria účtu, ktorým sa pri autorizácii prihlásiš —
**brumik926@gmail.com** (vlastník Personal mode projektu).
Google Tasks sa **nedajú zdieľať** medzi účtami ako kalendár,
takže Brumais vidí úlohy účtu brumik926, nie úlohy účtu
lizaktomas926. Ak chceš úlohy z iného účtu, treba preň
samostatný projekt a autorizáciu.

### Nastavenie (robí to Tomáš sám)

1. V [Google Cloud Console](https://console.cloud.google.com/)
   otvor existujúci Personal mode projekt (účet
   brumik926@gmail.com) a povoľ **Google Tasks API**
   (APIs & Services → Library → Google Tasks API → Enable).
   Google Calendar API už povolené je.
2. V Termuxe v priečinku `~/Brumais-AI` spusti znova
   prihlásenie (starý token oprávnenie na úlohy nemá):
   ```sh
   python3 tools/calendar_auth.py
   ```
   Otvor vypísanú adresu v prehliadači, prihlás sa účtom
   **brumik926@gmail.com** a povoľ prístup ku **kalendáru
   aj úlohám**. Heslá ani kódy nikam neposielaj.
3. Reštartuj bota (`agent`) a v Telegrame over `/ulohy`
   a potom aj `/kalendar`, že kalendár naďalej funguje.
