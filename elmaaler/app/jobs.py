"""Baggrundsjob: opsamling, aflæsninger hvert 15. min, varsler, opgørelser og backup."""
import logging
import threading
import time
from datetime import timedelta

from . import backup, bestyrelse, collector, config, db, forbrug, maanedsbackup, mailer, priser, rapport, simulering
from .tid import nu, lokal, i_dag, dato_ts, maaned_str, forrige_maaned, maaned_navn, fmt_tid

log = logging.getLogger("jobs")

MAKS_KW = 3.84 * 1.25   # 16 A × 240 V + margen


# ---------------------------------------------------------------- hjælpere

def _engang(noegle):
    """True første gang en nøgle ses – bruges så job/varsler kun kører én gang."""
    with db.db() as c:
        if c.execute("SELECT 1 FROM varsler_sendt WHERE noegle=?", (noegle,)).fetchone():
            return False
        c.execute("INSERT INTO varsler_sendt VALUES (?,?)", (noegle, nu()))
        c.execute("DELETE FROM varsler_sendt WHERE ts < ?", (nu() - 400 * 86400,))
    return True


def _kontor_modtagere(felt):
    """Emails for havnekontor-brugere med valget slået til + ekstra modtagere."""
    with db.db() as c:
        ud = [r["email"] for r in c.execute(
            f"SELECT email FROM brugere WHERE rolle IN ('kontor','admin') AND aktiv=1 AND {felt}=1").fetchall()]
    if db.hent("ekstra_" + felt):
        ud += [e.strip() for e in (db.hent("ekstra_kontor_emails") or "").replace(";", ",").split(",") if e.strip()]
    return sorted(set(ud))


def _brugere_med(c, felt):
    """Aktive brugere med valget slået til, og som har mindst én aktiv tildeling."""
    return c.execute(f"SELECT DISTINCT b.* FROM brugere b JOIN tildelinger t ON t.bruger_id=b.id "
                     f"WHERE b.aktiv=1 AND b.{felt}=1 AND t.start_ts<=? AND (t.slut_ts IS NULL OR t.slut_ts>?)",
                     (nu(), nu())).fetchall()


def _klokken_passeret(hhmm):
    h, m = (int(x) for x in hhmm.split(":"))
    t = lokal(nu())
    return (t.hour, t.minute) >= (h, m)


# ---------------------------------------------------------------- aflæsninger

def gem_aflaesninger(slot):
    gemt = 0
    with db.db() as c:
        for s in c.execute("SELECT * FROM status WHERE tilgaengelig=1 AND energi_kwh IS NOT NULL").fetchall():
            nr, e = s["maaler_id"], s["energi_kwh"]
            forr = c.execute("SELECT ts, energi_kwh FROM aflaesninger WHERE maaler_id=? ORDER BY ts DESC LIMIT 1",
                             (nr,)).fetchone()
            if forr and forr["ts"] >= slot:
                continue
            if not forr:
                d = 0.0
            else:
                timer = (slot - forr["ts"]) / 3600
                maks = MAKS_KW * timer + 0.05
                d = e - forr["energi_kwh"]
                if d < -0.01:
                    # tæller er nulstillet eller måler udskiftet
                    d = e if e <= maks else 0.0
                    c.execute("INSERT INTO haendelser(ts,type,tekst) VALUES (?,?,?)",
                              (nu(), "måler", f"Måler {nr:03d}: tæller faldt fra {forr['energi_kwh']:.2f} "
                                              f"til {e:.2f} kWh (nulstillet/udskiftet)"))
                elif d < 0:
                    d = 0.0
                elif d > maks:
                    c.execute("INSERT INTO haendelser(ts,type,tekst) VALUES (?,?,?)",
                              (nu(), "måler", f"Måler {nr:03d}: usandsynligt spring på {d:.2f} kWh på "
                                              f"{timer:.1f} t ignoreret (ny startværdi)"))
                    d = 0.0
            c.execute("INSERT OR IGNORE INTO aflaesninger VALUES (?,?,?,?)", (nr, slot, e, round(d, 4)))
            gemt += 1
    return gemt


# ---------------------------------------------------------------- varsler

def tjek_advarsler():
    """Advarsel når forbruget nærmer sig grænsen til næste forbrugsgruppe."""
    maaned = maaned_str(i_dag())
    if not forbrug.afregnes(maaned):
        return
    if simulering.aktiv():
        return   # ingen advarsler til medlemmer mens der er simuleret forbrug
    pct = float(db.hent("advarsel_procent") or 90)
    with db.db() as c:
        for t in forbrug.aktive_tildelinger(c):
            b = c.execute("SELECT * FROM brugere WHERE id=?", (t["bruger_id"],)).fetchone()
            if not (b["aktiv"] and b["mail_advarsel"]):
                continue
            st = forbrug.bruger_maaned_status(c, t, maaned)
            if st["graense"] is None or st["afrundet"] < st["graense"] * pct / 100:
                continue
            if not _engang(f"adv:{b['id']}:{t['maaler_id']}:{maaned}:{st['gruppe']}"):
                continue
            n = st["naeste"]
            tekst = (f"Hej {b['navn']},\n\n"
                     f"Dit forbrug på måler {t['maaler_id']:03d}"
                     + (f" ({t['placering']})" if t["placering"] else "")
                     + f" er nu {rapport.dk(st['kwh'])} kWh i {maaned_navn(maaned)}.\n\n"
                     f"Du er i forbrugsgruppe {st['label']} ({rapport.dk(st['pris'], 0)} kr), "
                     f"og nærmer dig grænsen på {st['graense']} kWh.\n"
                     f"Næste gruppe er {n['label']} til {rapport.dk(n['pris'], 0)} kr for måneden.\n\n"
                     f"Fortsætter forbruget som hidtil, forventes ca. {rapport.dk(st['prognose'], 0)} kWh "
                     f"for hele måneden ({st['prognose_kat']['label']}).\n")
            mailer.send(b["email"], f"Elforbrug: du nærmer dig næste forbrugsgruppe (måler {t['maaler_id']:03d})", tekst)
            db.log("mail", f"Advarsel om næste gruppe sendt til {b['email']} (måler {t['maaler_id']:03d})")


# ---------------------------------------------------------------- alarmer (tjekkes efter hvert poll)
#
# Medlemmets egne alarmer pr. måler/tildeling (sættes på Min side):
#   effekt_graense_w – effekten er over grænsen i N minutter (fx nogen bruger medlemmets udtag)
#   dag_graense_kwh  – døgnforbruget (fra kl. 00) er over grænsen
#   stop_alarm_min   – forbruget er stoppet (under STOP_W) i så mange minutter (fx varme/affugter
#                      stoppet eller sikringen om bord slået fra); mail igen, når strømmen er tilbage
# Havnekontoret: overbelastning – et udtag trækker mindst overlast_a i overlast_minutter.
# Tilstanden ligger i hukommelsen; efter en genstart kan der i værste fald komme én mail ekstra.

_tilstand = {}            # (art, id) -> dict
EFFEKT_MAIL_PAUSE = 3600  # højst én strømalarm pr. måler pr. time
OVERLAST_PAUSE = 6 * 3600
STOP_W = 5                # under så mange W regnes forbruget for stoppet


def _st(art, id_, **std):
    return _tilstand.setdefault((art, id_), dict(std))


def _maaler_navn(r):
    return (f"Måler {r['maaler_id']:03d}" + (f" ({r['placering']})" if r["placering"] else "")
            + (f" – {r['baad']}" if r["baad"] else ""))


def _mail_medlem(r, emne, tekst, logtekst):
    if mailer.send(r["email"], emne, f"Hej {r['navn']},\n\n{tekst}\n\nAlarmen kan ændres eller slås fra på Min side.\n"):
        db.log("mail", f"{logtekst} sendt til {r['email']} (måler {r['maaler_id']:03d})")


def tjek_alarmer():
    t_nu = nu()
    with db.db() as c:
        status = c.execute("SELECT s.*, m.placering FROM status s JOIN maalere m ON m.id=s.maaler_id "
                           "WHERE m.aktiv=1").fetchall()
        tild = c.execute(
            "SELECT t.*, m.placering, b.email, b.navn, b.aktiv AS b_aktiv FROM tildelinger t "
            "JOIN maalere m ON m.id=t.maaler_id JOIN brugere b ON b.id=t.bruger_id "
            "WHERE t.start_ts<=? AND (t.slut_ts IS NULL OR t.slut_ts>?)", (t_nu, t_nu)).fetchall()
        # døgnforbrug kun for dem med en døgngrænse
        midnat = dato_ts(i_dag())
        dag_kwh = {t["id"]: forbrug.forbrug(c, t["maaler_id"], max(midnat, t["start_ts"]), t_nu + 1)
                   for t in tild if t["dag_graense_kwh"] is not None}
    st_maaler = {s["maaler_id"]: s for s in status}
    _tjek_overlast(status, {t["maaler_id"]: t for t in tild}, t_nu)
    if simulering.aktiv():
        return   # ingen mails til medlemmer mens der er simuleret forbrug
    _prisalarm(t_nu)
    eff_min = float(db.hent("effekt_alarm_minutter") or 2)
    brugt = set()
    for t in tild:
        s = st_maaler.get(t["maaler_id"])
        if not s or not t["b_aktiv"]:
            continue
        r = {**dict(t), "effekt_w": s["effekt_w"], "strom_a": s["strom_a"]}
        online = s["tilgaengelig"] and s["effekt_w"] is not None
        if t["effekt_graense_w"] is not None:
            brugt.add(("eff", t["id"]))
            if online:
                _effekt(r, t_nu, eff_min)
        if t["stop_alarm_min"] is not None:
            brugt.add(("stop", t["id"]))
            if online:
                _stop(r, t_nu)
        if t["dag_graense_kwh"] is not None:
            _dag(r, dag_kwh[t["id"]])
    for k in list(_tilstand):
        if k[0] in ("eff", "stop") and k not in brugt:
            del _tilstand[k]


def _effekt(r, t_nu, minutter):
    tl = _st("eff", r["id"], over_siden=None, sendt=None, advaret=False)
    g = r["effekt_graense_w"]
    if r["effekt_w"] <= g:
        tl["over_siden"] = None
        if r["effekt_w"] < g * 0.9:
            tl["advaret"] = False       # klar til en ny alarm
        return
    if tl["over_siden"] is None:
        tl["over_siden"] = t_nu
    if (tl["advaret"] or t_nu - tl["over_siden"] < minutter * 60
            or (tl["sendt"] and t_nu - tl["sendt"] < EFFEKT_MAIL_PAUSE)):
        return
    tl["advaret"], tl["sendt"] = True, t_nu
    navn = r["baad"] or f"måler {r['maaler_id']:03d}"
    _mail_medlem(
        r, f"Strømalarm: {navn} bruger {rapport.dk(r['effekt_w'], 0)} W",
        f"{_maaler_navn(r)} bruger lige nu {rapport.dk(r['effekt_w'], 0)} W"
        + (f" ({rapport.dk(r['strom_a'], 1)} A)" if r["strom_a"] is not None else "")
        + f", og har været over din alarmgrænse på {rapport.dk(g, 0)} W siden kl. {lokal(tl['over_siden']):%H:%M}.\n\n"
        "Er det ikke dig, der bruger strømmen, så tjek om der sidder et andet stik i dit udtag på standeren, "
        "og kontakt havnekontoret.\n\n"
        "Du får ikke en ny alarm, før forbruget har været under grænsen igen (og tidligst om en time).",
        f"Strømalarm ({r['effekt_w']:.0f} W > {g} W)")


def _stop(r, t_nu):
    """Alarm når forbruget er stoppet. Kræver at vi har set forbrug siden opstart, så en båd
    der slet ikke bruger strøm (eller en genstart) ikke giver alarm."""
    tl = _st("stop", r["id"], lav_siden=None, set_forbrug=False, advaret=False)
    if r["effekt_w"] >= STOP_W:
        if tl["advaret"]:
            _mail_medlem(
                r, f"Strømmen er tilbage: {r['baad'] or 'måler %03d' % r['maaler_id']}",
                f"{_maaler_navn(r)} bruger igen strøm: {rapport.dk(r['effekt_w'], 0)} W "
                f"(forbruget stoppede kl. {lokal(tl['lav_siden']):%H:%M}).",
                "Besked om strøm tilbage")
        tl.update(lav_siden=None, set_forbrug=True, advaret=False)
        return
    if not tl["set_forbrug"]:
        return
    if tl["lav_siden"] is None:
        tl["lav_siden"] = t_nu
    if tl["advaret"] or t_nu - tl["lav_siden"] < r["stop_alarm_min"] * 60:
        return
    tl["advaret"] = True
    navn = r["baad"] or f"måler {r['maaler_id']:03d}"
    _mail_medlem(
        r, f"Strømalarm: forbruget er stoppet ({navn})",
        f"{_maaler_navn(r)} har ikke brugt strøm siden kl. {lokal(tl['lav_siden']):%H:%M} "
        f"(under {STOP_W} W i mere end {r['stop_alarm_min']} minutter).\n\n"
        "Måleren har forbindelse og strøm fra standeren, så det skyldes sandsynligvis noget om bord: "
        "en sikring eller HPFI-relæ der er slået fra, et løst stik, eller at varme/affugter er stoppet.\n\n"
        "Du får en ny mail, når der igen bruges strøm.",
        "Alarm om stoppet forbrug")


def _dag(r, kwh):
    g = r["dag_graense_kwh"]
    if kwh <= g or not _engang(f"dagalarm:{r['id']}:{i_dag()}"):
        return
    _mail_medlem(
        r, f"Elforbrug: {r['baad'] or 'måler %03d' % r['maaler_id']} har brugt {rapport.dk(kwh, 1)} kWh i dag",
        f"{_maaler_navn(r)} har i dag (fra kl. 00) brugt {rapport.dk(kwh, 1)} kWh, "
        f"hvilket er over din grænse på {rapport.dk(g, 1)} kWh.\n\n"
        "Er forbruget højere end forventet, så tjek hvad der er tændt om bord – og om der sidder et "
        "andet stik i dit udtag på standeren.\n\nDu får højst én mail om dagen om døgnforbruget.",
        f"Døgnalarm ({kwh:.1f} kWh > {g} kWh)")


def _prisalarm(t_nu):
    """Medlemmets prisalarm: én mail når elprisen (inkl. moms) kommer over grænsen. Perioden over grænsen
    findes ud fra de kendte kvarterpriser; nøglen er periodens start, så der først kommer en ny mail,
    når prisen har været under grænsen igen (overlever genstart via varsler_sendt)."""
    with db.db() as c:
        brugere = c.execute(
            "SELECT DISTINCT b.id, b.email, b.navn, b.pris_alarm_kr FROM brugere b "
            "JOIN tildelinger t ON t.bruger_id=b.id AND t.start_ts<=? AND (t.slut_ts IS NULL OR t.slut_ts>?) "
            "WHERE b.aktiv=1 AND b.pris_alarm_kr IS NOT NULL", (t_nu, t_nu)).fetchall()
        if not brugere:
            return
        kv = t_nu - t_nu % priser.INTERVAL
        p = priser.priser(c, kv - 86400, kv + 2 * 86400)
    pr = {x["ts"]: priser.med_moms(x["pris"]) for x in p if x["pris"] is not None}
    if kv not in pr:
        return
    for b in brugere:
        g = b["pris_alarm_kr"]
        if pr[kv] <= g:
            continue
        start = kv
        while pr.get(start - priser.INTERVAL, 0) > g:
            start -= priser.INTERVAL
        slut = kv
        while pr.get(slut + priser.INTERVAL, 0) > g:
            slut += priser.INTERVAL
        if not _engang(f"prisalarm:{b['id']}:{start}"):
            continue
        slut += priser.INTERVAL                     # kvarterets slut
        kendt_til = max(pr) + priser.INTERVAL
        maks = max(v for t, v in pr.items() if kv <= t < slut)
        if slut >= kendt_til:
            varighed = f"Prisen er over grænsen mindst til kl. {lokal(slut):%H:%M} (længere frem kendes priserne ikke endnu)."
        else:
            varighed = (f"Prisen ventes at være over grænsen til kl. {lokal(slut):%H:%M}"
                        + (" i morgen" if lokal(slut).date() > i_dag() else "") + ".")
        tekst = (f"Strømmen er dyr lige nu: klubben betaler {rapport.dk(pr[kv], 2)} kr/kWh (inkl. moms) til elselskabet – "
                 f"over den grænse på {rapport.dk(g, 2)} kr/kWh, du har valgt.\n\n{varighed}\n"
                 + (f"Højeste pris i perioden: {rapport.dk(maks, 2)} kr/kWh.\n" if maks > pr[kv] + 0.005 else "")
                 + "\nHjælp klubben ved at vente med fx opladning, vandvarmer og varmeblæser, til prisen er faldet. "
                 "Kurven med klubbens timepriser står på Min side.\n\n"
                 "Det er klubbens pris – ikke din. Du betaler som altid efter forbrugsgrupperne, så din regning afhænger "
                 "kun af, hvor meget du bruger i måneden, ikke af hvornår.\n\n"
                 "Du får ikke en ny mail, før prisen har været under grænsen igen.")
        if mailer.send(b["email"], f"Strømmen er dyr nu – hjælp klubben med at spare ({rapport.dk(pr[kv], 2)} kr/kWh)",
                       f"Hej {b['navn']},\n\n{tekst}\n\nAlarmen kan ændres eller slås fra på Min side.\n"):
            db.log("mail", f"Prisalarm ({pr[kv]:.2f} > {g} kr/kWh) sendt til {b['email']}")


def _tjek_overlast(status, tild_pr_maaler, t_nu):
    """Havnekontoret: et udtag har trukket mindst overlast_a i overlast_minutter."""
    graense = float(db.hent("overlast_a") or 15)
    minutter = float(db.hent("overlast_minutter") or 10)
    nye = []
    for s in status:
        tl = _st("over", s["maaler_id"], over_siden=None, sendt=None, advaret=False)
        if not s["tilgaengelig"]:
            continue
        a = s["strom_a"] if s["strom_a"] is not None else (s["effekt_w"] or 0) / 230
        if a < graense:
            tl["over_siden"] = None
            if a < graense - 1:
                tl["advaret"] = False
            continue
        if tl["over_siden"] is None:
            tl["over_siden"] = t_nu
        if (tl["advaret"] or t_nu - tl["over_siden"] < minutter * 60
                or (tl["sendt"] and t_nu - tl["sendt"] < OVERLAST_PAUSE)):
            continue
        tl["advaret"], tl["sendt"] = True, t_nu
        t = tild_pr_maaler.get(s["maaler_id"])
        nye.append((s, a, tl["over_siden"], f"{t['navn']}" + (f", {t['baad']}" if t["baad"] else "") if t
                    else "ikke tildelt"))
    if not nye:
        return
    numre = [f"{s['maaler_id']:03d}" for s, *_ in nye]
    db.log("måler", f"Overbelastning (≥ {graense:g} A i {minutter:g} min): {', '.join(numre)}")
    tekst = (f"Følgende udtag har trukket mindst {rapport.dk(graense, 0)} A i mere end {minutter:g} minutter "
             f"(et udtag er sikret med 16 A):\n\n"
             + "\n".join(f"   Måler {s['maaler_id']:03d} {s['placering'] or '':8} {rapport.dk(a, 1)} A "
                         f"({rapport.dk(s['effekt_w'] or 0, 0)} W) siden {lokal(siden):%H:%M} – {hvem}"
                         for s, a, siden, hvem in nye)
             + "\n\nVedvarende belastning tæt på 16 A kan give varme stik og kabler eller udløse sikringen. "
               "Tjek stik og kabel, og tal evt. med bådejeren.")
    mailer.send(_kontor_modtagere("mail_offline"),
                "Overbelastning på udtag " + ", ".join(numre[:10]),
                tekst)


def tjek_offline():
    minutter = int(db.hent("offline_minutter") or 60)
    graense = nu() - minutter * 60
    kontor_liste, bruger_mails = [], []
    with db.db() as c:
        rows = c.execute("SELECT s.*, m.placering FROM status s JOIN maalere m ON m.id=s.maaler_id "
                         "WHERE m.aktiv=1 AND s.tilgaengelig=0 AND s.offline_siden IS NOT NULL "
                         "AND s.offline_siden<=? AND s.offline_varslet=0", (graense,)).fetchall()
        for s in rows:
            c.execute("UPDATE status SET offline_varslet=1 WHERE maaler_id=?", (s["maaler_id"],))
            tl = forbrug.aktive_tildelinger(c, maaler_id=s["maaler_id"])
            kontor_liste.append((s, tl[0]["navn"] if tl else "ikke tildelt"))
            for t in tl:
                b = c.execute("SELECT * FROM brugere WHERE id=?", (t["bruger_id"],)).fetchone()
                if b["aktiv"] and b["mail_offline"]:
                    bruger_mails.append((b, s))
    # mails sendes først når databasen er skrevet (så en mailfejl kan logges)
    for b, s in bruger_mails:
        mailer.send(b["email"], f"Elmåler {s['maaler_id']:03d} har mistet forbindelsen",
                    f"Hej {b['navn']},\n\nVi har ikke haft forbindelse til måler {s['maaler_id']:03d}"
                    + (f" ({s['placering']})" if s["placering"] else "")
                    + f" siden {fmt_tid(s['offline_siden'])}.\n\n"
                    "Det kan skyldes, at stikket er taget ud, eller at strømmen til standeren er "
                    "afbrudt. Forbruget tælles stadig i måleren og kommer med, når forbindelsen er "
                    "tilbage, så længe måleren har strøm.\n")
    if kontor_liste:
        db.log("måler", "Offline > %d min: %s" % (minutter, ", ".join(f"{s['maaler_id']:03d}" for s, _ in kontor_liste)))
        tekst = f"Følgende målere har været uden forbindelse i mere end {minutter} minutter:\n\n" + "\n".join(
            f"   Måler {s['maaler_id']:03d} {s['placering'] or '':8} offline siden {fmt_tid(s['offline_siden'])} – {hvem}"
            for s, hvem in kontor_liste)
        numre = [f"{s['maaler_id']:03d}" for s, _ in kontor_liste]
        emne = ("Elmåler " if len(numre) == 1 else "Elmålere ") + ", ".join(numre[:10]) \
            + (f" m.fl. ({len(numre)} i alt)" if len(numre) > 10 else "") + " uden forbindelse"
        mailer.send(_kontor_modtagere("mail_offline"), emne, tekst)

    # Ingen forbindelse til Home Assistant overhovedet
    fejl = collector.STATUS.get("ha_fejl_siden")
    if fejl and fejl <= graense and _engang(f"ha:{fejl}"):
        mailer.send(_kontor_modtagere("mail_offline"), "Elmålere: ingen forbindelse til Home Assistant",
                    f"Elmåler-serveren har ikke kunnet hente data fra Home Assistant siden {fmt_tid(fejl)}.\n\n"
                    f"Fejl: {collector.STATUS.get('fejl')}\n\nMålerne tæller stadig selv; forbruget kommer med, "
                    "når forbindelsen er genoprettet.")


# ---------------------------------------------------------------- planlagte opgørelser

SPOTPRIS_INTERVAL = 1800   # prøv at hente manglende spotpriser hvert 30. min (kun et DB-opslag hvis intet mangler)
_spot_sidst = 0


def planlagte():
    global _spot_sidst
    if nu() - _spot_sidst >= SPOTPRIS_INTERVAL:
        _spot_sidst = nu()
        # i egen tråd, så et langsomt/utilgængeligt API ikke forsinker aflæsningerne
        threading.Thread(target=priser.opdater, daemon=True, name="spotpriser").start()

    dato = i_dag()
    if _klokken_passeret("00:20") and dato.day == 1:
        m = forrige_maaned(maaned_str(dato))
        if _engang(f"job:laas:{m}"):
            forbrug.laas_maaned(m)

    if _klokken_passeret(config.BACKUP_TIME) and _engang(f"job:backup:{dato}"):
        try:
            backup.lav_backup()
        except Exception as e:  # noqa: BLE001
            db.log("fejl", f"Backup fejlede: {e}")
            mailer.send(_kontor_modtagere("mail_offline"), "Elmålere: backup fejlede", str(e))

    if not _klokken_passeret(db.hent("mail_tidspunkt") or "06:00"):
        return

    # mails til medlemmer sættes på pause, så længe der findes simuleret forbrug (debug-siden)
    medlemmer = not simulering.aktiv()
    i_gaar = dato - timedelta(days=1)
    if _engang(f"job:dag:{dato}"):
        with db.db() as c:
            for b in (_brugere_med(c, "mail_dag") if medlemmer else []):
                tl = forbrug.aktive_tildelinger(c, bruger_id=b["id"])
                mailer.send(b["email"], f"Dagligt elforbrug {i_gaar:%d-%m-%Y}", rapport.bruger_dag(c, b, tl, i_gaar))
            modt = _kontor_modtagere("mail_dag")
            if modt:
                mailer.send(modt, f"Elmålere – døgnopgørelse {i_gaar:%d-%m-%Y}",
                            rapport.kontor_periode(c, i_gaar, dato, f"Døgnopgørelse {i_gaar:%d-%m-%Y}"),
                            signatur=False)

    if dato.weekday() == 0 and _engang(f"job:uge:{dato}"):
        mandag = dato - timedelta(days=7)
        with db.db() as c:
            for b in (_brugere_med(c, "mail_uge") if medlemmer else []):
                tl = forbrug.aktive_tildelinger(c, bruger_id=b["id"])
                mailer.send(b["email"], f"Ugentligt elforbrug uge {mandag.isocalendar()[1]}",
                            rapport.bruger_uge(c, b, tl, mandag))
            modt = _kontor_modtagere("mail_uge")
            if modt:
                mailer.send(modt, f"Elmålere – ugeopgørelse uge {mandag.isocalendar()[1]}",
                            rapport.kontor_periode(c, mandag, dato, f"Ugeopgørelse uge {mandag.isocalendar()[1]}"),
                            signatur=False)

    if dato.day == 1:
        m = forrige_maaned(maaned_str(dato))
        if _engang(f"job:maaned:{m}"):
            rows, _ = forbrug.maanedsopgoerelse(m)
            pr_bruger = {}
            for r in rows:
                if r["bruger_id"]:
                    pr_bruger.setdefault(r["bruger_id"], []).append(r)
            with db.db() as c:
                for bid, br in pr_bruger.items():
                    b = c.execute("SELECT * FROM brugere WHERE id=?", (bid,)).fetchone()
                    if medlemmer and b["aktiv"] and b["mail_maaned"]:
                        mailer.send(b["email"], f"Elforbrug {maaned_navn(m)}", rapport.bruger_maaned(b, br, m))
            modt = _kontor_modtagere("mail_maaned")
            if modt:
                mailer.send(modt, f"Elmålere – månedsopgørelse {maaned_navn(m)}", rapport.kontor_maaned(rows, m),
                            vedhaeft=[(f"elforbrug-{m}.csv", rapport.opgoerelse_csv(m), "text/csv")],
                            signatur=False)

        # månedsbackup (CSV) til alle administratorer og havnekontoret – hver måned
        if _engang(f"job:maanedsbackup:{m}"):
            send_maanedsbackup(m)

        # PDF-rapport til bestyrelsen – kun for afregningsmåneder (nov–mar)
        if forbrug.afregnes(m) and bestyrelse.modtagere() and _engang(f"job:bestyrelse:{m}"):
            if simulering.aktiv():
                db.log("mail", f"Bestyrelsesrapport for {m} ikke sendt – der er simuleret forbrug i systemet")
            else:
                send_bestyrelsesrapport(m)


def maanedsbackup_modtagere():
    """Alle aktive administratorer og havnekontor-brugere – uanset deres mailvalg."""
    with db.db() as c:
        return sorted({r["email"] for r in c.execute(
            "SELECT email FROM brugere WHERE rolle IN ('kontor','admin') AND aktiv=1")})


def send_maanedsbackup(m, modtagere=None):
    """Lav månedsbackuppen for måned m, gem en kopi i backupmappen og send den. Returnerer True hvis sendt."""
    modtagere = modtagere or maanedsbackup_modtagere()
    try:
        data = maanedsbackup.csv_fil(m)
        tekst = maanedsbackup.mailtekst(m)
    except Exception as e:  # noqa: BLE001
        log.exception("Månedsbackup fejlede")
        db.log("fejl", f"Månedsbackup for {m} kunne ikke laves: {e}")
        return False
    backup.gem_maanedsbackup(maanedsbackup.filnavn(m), data)
    ok = mailer.send(modtagere, f"Elmålere – månedsbackup {maaned_navn(m)}", tekst,
                     vedhaeft=[(maanedsbackup.filnavn(m), data, "text/csv")], signatur=False)
    db.log("backup" if ok else "fejl", f"Månedsbackup for {m} " + (f"sendt til {', '.join(modtagere)}" if ok
                                                                   else "kunne ikke sendes"))
    return ok


def send_bestyrelsesrapport(m):
    """Lav PDF-rapporten for måned m og send den til bestyrelsens mailgruppe. Returnerer True hvis sendt."""
    try:
        d = bestyrelse.data(m)
        data = bestyrelse.pdf(d)
    except Exception as e:  # noqa: BLE001
        log.exception("Bestyrelsesrapport fejlede")
        db.log("fejl", f"Bestyrelsesrapport for {m} kunne ikke laves: {e}")
        return False
    ok = mailer.send(bestyrelse.modtagere(), f"Elmålere – månedsrapport {maaned_navn(m)}", bestyrelse.mailtekst(d),
                     vedhaeft=[(f"maanedsrapport-{m}.pdf", data, "application/pdf"),
                               (f"elforbrug-{m}.csv", rapport.opgoerelse_csv(m), "text/csv")],
                     signatur=False)
    if ok:
        db.log("mail", f"Månedsrapport for {m} sendt til bestyrelsen ({', '.join(bestyrelse.modtagere())})")
    return ok


# ---------------------------------------------------------------- hovedløkke

def koer():
    kilde = collector.lav_kilde()
    step = config.STORE_MINUTES * 60
    sidste_poll = 0.0
    sidste_slot = nu() // step * step
    sidste_minut = 0
    while True:
        t = time.time()
        try:
            if t - sidste_poll >= config.POLL_SECONDS:
                sidste_poll = t
                collector.poll_en_gang(kilde)
                tjek_alarmer()
            slot = int(t) // step * step
            if slot > sidste_slot:
                sidste_slot = slot
                n = gem_aflaesninger(slot)
                log.info("Aflæsning %s: %d målere gemt", fmt_tid(slot), n)
                tjek_advarsler()
            if int(t) // 60 != sidste_minut:
                sidste_minut = int(t) // 60
                tjek_offline()
                planlagte()
        except Exception:  # noqa: BLE001
            log.exception("Fejl i baggrundsjob")
        time.sleep(2)
