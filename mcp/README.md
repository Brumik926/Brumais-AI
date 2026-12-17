# Brumik MCP

Vývojársky MCP server pre Brumaisa a AndCode. Čistý Python,
len štandardná knižnica — v Termuxe netreba nič inštalovať.

## Nástroje (fáza 1)

- `fs_list`, `fs_read`, `fs_write`, `fs_edit`, `fs_search` — súbory a kód
- `shell_run` — terminál, skripty, testy, buildy (nebezpečné príkazy
  vyžadujú `confirm=true`)
- `git` — status, diff, log, branch (len čítanie)
- `system_info`

Bezpečnosť: všetko je obmedzené na `MCP_WORKSPACE`, súbory
s tajomstvami (`.env`, kľúče) sa cez nástroje nečítajú ani nezapisujú.

## Spustenie

Stdio režim (Brumais, lokálni klienti):

```sh
cd ~/Brumais-AI/mcp
MCP_WORKSPACE=$HOME python3 server.py
```

HTTP režim (AndCode — agenti sa pripoja na lokálnu adresu):

```sh
cd ~/Brumais-AI/mcp
MCP_TOKEN=<tvoj-tajny-kluc> MCP_WORKSPACE=$HOME python3 server.py --http
```

Server počúva len na `127.0.0.1:8766`, zvonku telefónu sa naň
nedostane nikto. Token patrí len do lokálneho `config/.env`,
nikdy do repozitára ani do chatu.

V AndCode sa server registruje ako remote MCP server
`http://127.0.0.1:8766/mcp` s hlavičkou
`Authorization: Bearer <tvoj-tajny-kluc>`.

## Testy

```sh
python3 -m unittest discover -s tests
```

## Plán ďalších fáz

2. MCP klient v Brumaisovi (aby nástroje vedel volať cez Telegram)
3. GitHub komplet (repozitáre, PR, issues, Actions logy)
4. Obrázky (screenshot/obrázok pre model, ktorý vie vidieť)

## GitHub a obrázky (v0.2.0)

- `github_read`: repos, files, read, commits, issues, prs, actions
- `github_write`: create_issue, comment_issue, create_pr — len s confirm=true
- `image_read`: obrázok do 5 MB pre model, ktorý vidí (AndCode)
- GitHub token patrí len lokálne do `config/.env` ako `GITHUB_TOKEN`,
  nikdy do repozitára ani do chatu. Brumais ho odovzdá MCP serveru
  cez prostredie procesu.

## AndCode

1. V Termuxe nastav lokálne token: `export MCP_TOKEN=...` (vymysli si vlastný,
   nikam ho neposielaj) a spusti `python3 ~/Brumais-AI/mcp/server.py --http`
2. V AndCode pridaj MCP server ako remote/HTTP:
   URL `http://127.0.0.1:8766/mcp`, hlavička `Authorization: Bearer <tvoj token>`
3. Agent v AndCode potom vidí tie isté nástroje ako Brumais.
