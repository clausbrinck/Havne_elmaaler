# Havne-elmåler – Aabenraa Sejl Club

Webinterface og opsamling for trådløse elmålere på havnens elstandere (65 standere × 6 udtag,
systemet understøtter 200 målere). Ejer: Claus Brinck (formand, ASC). Kommunikation på dansk;
Claus er automationsfolk, ikke Python-udvikler – giv trin-for-trin-instruktioner til alt der skal køres.

## Arkitektur

```
Shelly EM Mini Gen4 ~Zigbee~ SLZB-MR1U ── ZHA (Zigbee Home Automation) ── Home Assistant
                                                                   │ REST GET /api/states (hvert 30. s)
                                                 elmaaler (Docker) ─ SQLite (WAL) ─ backup hver nat
```

- Én Python-proces: Flask-app serveret af waitress + én baggrundstråd (`jobs.koer`).
- Afhængigheder bevidst minimale: flask, waitress, requests, tzdata, reportlab (kun PDF-rapporten), openpyxl (kun brugerlisten som Excel), websocket-client (kun nabodata til kortet). Ingen JS-biblioteker,
  ingen CDN (kører på lokalt net). Grafer: `gr.panel(...)` i `templates/_graf.html` tegnes som SVG af
  `static/app.js` ud fra `/api/forbrug` – Døgn/Uge/Måned/Vinter, bladr med ‹ › eller swipe, tryk på søjle = tooltip.
  Døgn er altid kl. 00–24. Medlemmer (eller `egen=1`) ser kun forbrug fra egne tildelingsperioder.
- Alt UI og alle tekster/variabelnavne er på dansk. Klublogo: `static/logo.png` (klippet fra et skærmbillede – udskift med original i høj opløsning, når den findes) –
  bruges som svagt vandmærke (websiden: `body::before` i style.css; manualer, quickguides og bestyrelsesrapporten), ikke som lille logo i toppen.

## Filer (elmaaler/app/)

| Fil | Indhold |
|---|---|
| `config.py` | alle indstillinger fra miljøvariabler (.env) |
| `db.py` | SQLite-skema, `db()` context manager, indstillinger i tabel `indstillinger`, `log()` |
| `collector.py` | henter fra Home Assistant (`HomeAssistant`) eller `Simulator`; skriver tabel `status` |
| `jobs.py` | hovedløkke: poll, gem aflæsning hvert 15. min, advarsler, offline-tjek, planlagte mails, månedslås, backup |
| `forbrug.py` | forbrugsberegning, forbrugsgrupper, månedsopgørelser |
| `perioder.py` | data til periode-grafen (`/api/forbrug`): døgn pr. time, uge/måned pr. dag, vinter pr. måned |
| `rapport.py` | CSV-udtræk og mailtekster |
| `brugerark.py` | brugerliste som Excel (openpyxl): `skriv(rows)` til eksport, `laes(data)` til import; arket »Vejledning« forklarer kolonnerne |
| `web.py` | alle routes: Min side (bruger), `/kontor/...` (havnekontor), `/system/...` (admin), `/hjaelp` (manualer efter rolle) |
| `priser.py` | spotpriser (DK1, 15 min) fra Energi Data Service → tabel `spotpriser`; faste tillæg med gyldighedsdato i `pristillaeg`; `forbrug_kr()` = forbrug × (spot + tillæg). Sider: `/kontor/priser` (havnekontor, kun visning: nu/måned/dag) og System → Elpriser (admin, retter tillæg); fælles dagstabel `_pristabel.html`; JSON `/api/priser`. Vægtet pris på faktisk forbrug: `forbrug_kr(c, None, …)` (alle målere), `vaegtet_pr_dag()` – vises på `/kontor/priser` (»Klubbens strøm«); `omkostning(rows)` = elomkostning pr. opgørelsesrække (inkl. moms) → Opgørelse (fordelingstabel) og side 2 i bestyrelsesrapporten (»Opkrævning mod elomkostning«, kun medlemmernes del; uden tildelt bruger står for sig). Søjlegrafen ligger i `_elpris_graf.html` (fælles for Min side og havnekontorets Overblik, højre kort). Min side: `kommende_timer()` → `_elpris.html` (»Hvad koster strømmen klubben?« – skal tydeligt sige, at det er KLUBBENS pris hos elselskabet, ikke medlemmets; formålet er at flytte forbrug til billige timer; pris nu + SVG-søjlegraf med timepriser inkl. moms fra 3 t før nu og frem, billig/mellem/dyr i tredjedele, tryk = pris via `app.js`) |
| `kort.py`, `zha.py` | System → Kort (`/system/kort`, `static/kort.js`): havneskitse i meter (målt på luftfoto), punkt = stander (`S12` fra placering `S12-U3`) eller måler uden standerplacering (`M012`). Satte punkter i `kort_punkter`; resten foreslås af `kort.foreslaa()` ud fra `zigbee_naboer` (LQI), kun langs broer/sydkaj – beregnes hver gang, gemmes ikke. `zha.opdater()` læser ZHA's gemte naboer via HA's websocket `zha/devices` (kræver at HA_TOKEN tilhører en HA-administrator) |
| `simulering.py`, `vedligehold.py` | debug-simuleret forbrug; DB-info, VACUUM, integritetstjek, nulstil fejlmålt forbrug |
| `bestyrelse.py` | PDF-månedsrapport til bestyrelsen (reportlab): `data(m)` + `pdf(d)`; sendes den 1. for nov–mar til indstillingen `bestyrelse_emails`; eksempler i `docs/eksempler/` |
| `conventus.py` | »Liste til Conventus« (`/kontor/conventus`, udskrivbar side + `/kontor/conventus.xlsx` med ét ark pr. gruppe): pr. måned brugerne i hver forbrugsgruppe med pris > 0 (= betalingsgruppe i Conventus). Én linje pr. bruger pr. gruppe; flere målere i samme gruppe → `antal` (gul linje) |
| `backup.py` | natlig backup (SQLite backup-API + gzip); daglige gemmes `BACKUP_KEEP_DAYS`, den 1. i måneden 13 mdr.; krypteret kopi til OneDrive med rclone (`BACKUP_RCLONE_REMOTE=krypt:`, config i `/data/rclone/rclone.conf`) – altid `rclone copy`, aldrig `sync` |
| `mailer.py`, `sikkerhed.py`, `tid.py` | SMTP, kodeord/tokens/login-spærring, tidshjælpere |

## Vigtige designvalg

- **Forbrug = sum af delta_kwh.** Hver aflæsning i `aflaesninger` gemmer `delta_kwh` siden forrige.
  Periode `(fra, til]` = SUM(delta). Tåler tæller-nulstilling/udskiftning (fald → ny værdi tælles som delta,
  urealistiske spring > 16 A × 240 V × 1,25 ignoreres og logges).
- **Tid:** UTC epoch i DB, perioder beregnes i Europe/Copenhagen (`tid.py`).
- **Tildelinger:** `tildelinger(start_dato, slut_dato)`; slut er *eksklusiv* ("ophørt pr."). Ny tildeling
  på en måler afslutter automatisk den aktive pr. samme dato.
- **Både:** en bruger kan have flere både. Båden står på tildelingen (`tildelinger.baad`, kopieres til
  `maanedsopgoerelser.baad` ved låsning) – ikke på brugeren (`brugere.baad` er forældet, kun brugt ved migrering).
  Vinter-CSV har én linje pr. bruger og båd. `demodata.py` (`python -m app.demodata`) laver demo-brugere.
- **Forbrugsgrupper** (fra klubmeddelelsen "Sådan afregnes vinterstrøm", nov–mar):
  0–20 kWh 0 kr · 21–100 120 kr · 101–300 400 kr · 301–700 1000 kr · 701–1500 2200 kr · over 1500 4500 kr.
  Månedsforbrug afrundes til hele kWh før placering. Opgøres pr. måler/tildeling (pr. båd), ikke pr. bruger.
  Kan ændres af systemadministratoren (System → Indstillinger).
- **Brugerlag (`brugere.rolle`):** `bruger` (medlem) < `kontor` (havnekontor: brugere, tildel/fjern målere,
  opgørelser) < `admin` (systemadministrator: alt + System-siderne: status, log, måleropsætning, database/backup,
  indstillinger, debug). Tjek med `er_kontor()`/`er_admin()` og `kontor_kraevet`/`admin_kraevet` i `web.py`.
  `ADMIN_EMAIL` gøres til admin ved start, hvis der ingen admin findes. Kun admin kan give admin-rollen, og
  havnekontoret kan ikke ændre en admins konto.
- **Sortering af tabeller** (kun sider under `/kontor` og `/system`): sidst i `static/app.js` – tryk på overskrift =
  stigende/faldende/oprindelig, huskes i `sessionStorage`. Tekst tolkes som dansk tal/dato; ellers sæt `data-sort` på cellen
  (fx tidsstempel ved `| siden`). Tomme/grå pladsholdere nederst, rækker med `<th>` (I alt) står fast, `data-ikke-sorter` slår fra.
- **Fjern måler fra bruger** = afslut tildelingen pr. dato (`_fjern_tildeling`); historik bevares. Siden
  `/kontor/ubrugte` viser tildelte målere uden forbrug i N dage, så de kan fjernes samlet.
- **Min side – enkel/avanceret visning:** `brugere.visning` (standard `enkel`), skiftes med `/min-side/visning`.
  Enkel = `templates/_min_side_enkel.html` (status, effekt, i dag/måned/pris, bjælke); avanceret = resten af `min_side.html`.
- **App (PWA):** `/manifest.webmanifest`, `/sw.js` (skabelon `templates/sw.js`, version = hash af style.css/app.js) og `/offline` i `web.py`.
  Service workeren cacher kun statiske filer + offline-siden; sider med medlemsdata hentes altid fra nettet. Ikoner i `static/ikoner/`
  (lavet af logo.png – lav nye ved logo i høj opløsning). Boksen »Hent elmåleren som app« (`_installer.html`, login + Min side) styres
  sidst i `app.js`: Android-knap via `beforeinstallprompt`, iOS-vejledning, »Ikke nu« i 30 dage. Kræver HTTPS (https://elmaaler.asc-maaler.dk via Cloudflare Tunnel).
- **Uden login (login-siden):** kortet »Se et eksempel« → `/demo` og klubbens elpris (`_elpris_kompakt.html`, også på
  havnekontorets Overblik). `/demo` (`demo.py`) viser Min side for den opdigtede båd »Havfruen« (måler 999) med opdigtet
  forbrug i en SQLite-database i hukommelsen (`alle_delta`, så `perioder.serie` virker uændret; bygges igen hvert kvarter)
  og de rigtige elpriser. Skabelonerne får `demo=True`: grafer/live bruger `/demo/api/forbrug` og `/demo/api/live`,
  visningsskift er GET `/demo?visning=`, og `app.js` stopper alle andre formularer (besked »kun et eksempel«). Ingen rigtig konto.
- **Mørk visning:** følger telefonens/computerens indstilling via `@media (prefers-color-scheme: dark)` sidst i `style.css`
  (farvevariabler + overstyring af faste farver). Nye faste farver i CSS skal også have en mørk variant.
- **Alarmer** (`jobs.tjek_alarmer()` efter hvert poll; tilstand i hukommelsen, så en genstart kan give én mail ekstra).
  Medlemmets egne pr. måler/tildeling, sat på Min side (avanceret, `/min-side/alarmer`), NULL = fra:
  `effekt_graense_w` (over grænsen i `effekt_alarm_minutter`, ny mail først under 90 % og højst 1/time – fx nogen bruger
  medlemmets udtag) · `dag_graense_kwh` (døgnforbrug fra kl. 00, 1/dag via `varsler_sendt`) · `stop_alarm_min` (under 5 W
  i N min, kun efter der er set forbrug siden opstart; mail igen når strømmen er tilbage) · prisalarm pr. bruger
  (`brugere.pris_alarm_kr`, inkl. moms, sat i Elpris-kortet via `/min-side/prisalarm`; `jobs._prisalarm`: én mail pr. periode
  over grænsen – nøgle `prisalarm:<bruger>:<periodens start>` i `varsler_sendt`). Havnekontoret: overbelastning
  (≥ `overlast_a` A i `overlast_minutter`, højst 1 pr. 6 t pr. udtag) til modtagerne af offline-mails.
- **Brugere-siden – flueben:** filter (`data-vis-filter` mod `tr[data-tags]`) + søgning virker sammen; generisk
  `form[data-valg]` i `app.js` (vælg viste, tæller, kun synlige sendes). Knapper: invitation (`/kontor/brugere/inviter`,
  gemmer `brugere.inviteret`) og egen besked (`/kontor/brugere/besked`, én mail pr. modtager med fælles signatur, logges).
  Eksport: »Udskriv liste« (`/kontor/brugere/udskriv`, A4-side der åbner printdialogen) og »Hent Excel« (`/kontor/brugere.xlsx`,
  én linje pr. aktiv/kommende måler) – valgte brugere, ellers alle viste (`?id=1,2,3`; uden id = alle).
- **Import** (`/kontor/import`, Excel eller CSV): trin 1 kører alt i én transaktion (SAVEPOINT pr. linje) og ruller tilbage –
  viser ændringslisten; filen gemmes i `DATA_DIR/import/<token>` til »Gennemfør import« (trin 2 gemmer). Linjer med `id`
  (Excel-eksporten) opdaterer brugeren (email/navn/telefon/rolle/aktiv; står brugeren på flere linjer, vinder den rettede værdi)
  og `tildeling` styrer måleren: ny `maaler` = flyt pr. i dag (eller ny start_dato), `slut_dato` = fjern. Uden `id` som før
  (email-match, kun telefon opdateres) – månedsbackup kan stadig importeres. Rollereglerne som på brugersiden.
- **Forbrugsrapport på mail:** Min side → `/min-side/rapport` (`rapport.bruger_periode`), tekst + CSV pr. dag,
  maks 5 pr. bruger pr. time.
- **Månedsbackup** (`maanedsbackup.py`): CSV pr. måned med pr. måler/tildeling bruger, rolle, båd, start/slut_dato,
  tællerstand ved periodens start/slut (fra `aflaesninger`) og kWh/gruppe/pris + brugere uden måler. Sendes den 1. til
  alle aktive admin/kontor (`jobs.send_maanedsbackup`, uanset mailvalg), gemmes i backupmappen (kommer med til rclone).
  Hent/send på Opgørelse. Kan importeres direkte i `/kontor/import` (som forstår `slut_dato` og `rolle`) – nødgendannelse.
- **Elpriser (forberedelse, 28-11-2026):** GF kan beslutte afregning efter spotpris i stedet for forbrugsgrupper, så
  priserne gemmes allerede nu. `spotpriser.ts` = kvarterets START (UTC); aflæsning med ts=T prissættes med [T-15 min, T).
  Pris = spot + sum af `pristillaeg` gældende den dag (ny række pr. navn + `fra_dato` ved nye tariffer/præmie), alt
  ekskl. moms. Hentes i egen tråd hvert 30. min fra første aflæsning (maks 400 dage); API'et giver 429 ved for mange
  kald → `Retry-After` respekteres. Scanenergi-præmien er ukendt (står som 0). Afregningen bruger endnu ikke priserne.
- **Månedslås:** den 1. kl. 00:20 fryses forrige måned i `maanedsopgoerelser`; kan genberegnes manuelt.
- **Zigbee = ZHA** (ikke Zigbee2MQTT/MQTT – valgt 22-11-2026). Enhed navngives `ElmaalerNNN` i HA → kun
  `sensor.elmaalerNNN_summation_delivered/_power/_current/_voltage/_ac_frequency/_lqi` (mønstre i `config.py`, kan overstyres i .env).
- **Strøm, spænding, frekvens:** gemmes kun som seneste værdi i `status` (`strom_a`, `spaending_v`, `frekvens_hz`), ikke historisk.
  Vises på Min side (enkel+avanceret, live via `/api/live`), kontoroverblik, måler-siden og System → Status (gns./min/maks V, Hz).
- **Offline:** bygger på HA-state `unavailable` → ZHA's "betragt netdrevne enheder som utilgængelige efter" bør sættes til ca. 900 s
  (standard 7200 s).
- **Engangsjob/varsler** dedupliceres via tabel `varsler_sendt` (nøgler som `job:dag:2026-11-21`, `adv:...`).
- **Debug / simuleret forbrug** (`simulering.py`, side `/system/debug`): tabel `sim_forbrug` lægges oven i
  `aflaesninger` via viewet `alle_delta` – alle forbrugssummer skal læse fra `alle_delta`, mens tællerstande
  (`energi_kwh`) altid læses fra `aflaesninger`. Mens der findes simuleret forbrug, er mails til medlemmer på pause,
  og berørte låste måneder genberegnes ved tilføj/slet.
- **DB-låse:** åbn aldrig en ny forbindelse (fx `db.log()` eller `mailer.send()` der fejler og logger) mens en
  skrive-transaktion er åben – send `c` med til `db.log(type, tekst, c)` eller send mail efter commit.
- Sikkerhed: PBKDF2-hash, CSRF-token på alle POST, login-spærring 10 forsøg/15 min, session ugyldig ved kodeskift.

## Kør og test lokalt

```bash
cd elmaaler
pip install -r requirements.txt
# PowerShell: $env:DATA_DIR="./testdata"; $env:SOURCE="sim"; ...
DATA_DIR=./testdata SOURCE=sim SIM_BACKFILL_DAYS=45 ADMIN_EMAIL=a@b.dk ADMIN_PASSWORD=testtest1 PORT=8000 python -m app.main
```

`SOURCE=sim` giver 200 falske målere med historik. Log ind på http://localhost:8000.

## Drift

- `docker-compose.yml` + `.env.example` (almindelig Docker) – se `docs/07-elmaaler-installation.md`.
- Koden ligger i Docker-imaget: efter `git pull` skal imaget altid bygges om (`docker compose up -d --build`).
- `dockge/compose.yaml` + `dockge/.env.example` (indholdet sættes i Dockges .env-felt) – Dockge-stack: læg i `/opt/stacks/elmaaler/` med koden i
  `/opt/stacks/elmaaler/elmaaler/`. Data i navngivet volume `elmaaler-data`.
- GitHub: `clausbrinck/Havne_elmaaler` (var tomt ved overførslen – første push mangler).

## Status (21-11-2026)

Bygget og testet med simulator (alle sider, mails, advarsler, offline, import, kodeskift/nulstil, backup)
og mod en falsk Home Assistant. Endnu ikke kørt mod rigtig Home Assistant eller rigtige Shelly-målere.

Mulige næste skridt: pilot med 6 målere · HTTPS/adgang udefra (Cloudflare Tunnel) · udtynding af gamle
aflæsninger efter 2 år · relæ-målere (Shelly 1PM) hvis udtag skal kunne slukkes.

## Manualer

Tre manualer (medlem, havnekontor, administration), to quickguides (medlem, havnekontor) og en A4-plakat med QR-kode til appen
(`plakat-app.html` → `Plakat-app.pdf`, kun havnekontor; QR i `billeder/qr-app.png` lavet med segno – kun nødvendig ved ny adresse) som PDF i
`elmaaler/app/hjaelp/` – vises på websiden under **Hjælp** efter rolle (`HJAELP` i `web.py`; medlemmernes kan åbnes uden
login, fx fra login-siden). Kilde i `docs/manual/` (`manual-*.html`, `quickguide-*.html`, `billeder/`). Administrationsmanualens kapitel 5 er hardware: elmåleren (CEE-adapter med Shelly EM Mini Gen4, `S4EM-001PXCEU16`, fotos `billeder/maaler-*.png`), parring i ZHA (navn `ElmaalerNNN`) og opsætning af Home Assistant. Billeder tages
automatisk fra et lokalt testsystem (`testdata.py`, `testsystem.py`, `skaermbilleder.py`), og PDF'erne bygges med
`byg.py` via Edge – se `docs/manual/laes-mig.md`. Ændres UI'et, så tag billederne igen og byg.
