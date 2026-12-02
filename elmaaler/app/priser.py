"""Elpriser: spotpriser fra Energi Data Service + faste tillæg, og forbrug i kroner.

Forberedt til en evt. afregning efter spotpris i stedet for forbrugsgrupper. Priserne hentes og gemmes
løbende, så historikken findes, hvis klubben vælger at skifte.

Pris for et 15-min-interval (kr/kWh ekskl. moms) = spotpris + summen af tillæg gældende den dag.
Alle beløb her er EKSKL. moms – brug med_moms() til visning inkl. moms.

Tidsregning: spotpriser gemmes med intervallets START. En aflæsning med ts=T dækker forbruget i
(T - STORE_MINUTES, T], så den prissættes med gennemsnittet af priserne i [T - STORE_MINUTES, T).
Har en måler været offline, lægges hele det opsamlede forbrug på det sidste interval (tilnærmelse).
"""
import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone

import requests

from . import config, db
from .tid import dato_ts, i_dag, lokal, nu

log = logging.getLogger("priser")

MOMS = 0.25
INTERVAL = 900                      # spotpriser i 15-min-intervaller (siden 1. okt. 2025)
TIDLIGSTE = date(2025, 10, 1)       # før da var day-ahead-priser pr. time – hentes ikke
MAKS_DAGE_TILBAGE = 400
UDGIVES_KL = 13                     # næste døgns priser offentliggøres ca. kl. 13
STATUS = {"sidst_forsoegt": None, "sidst_ok": None, "fejl": None, "hentet_antal": 0}
_laas = threading.Lock()


def med_moms(kr):
    return None if kr is None else kr * (1 + MOMS)


# ---------------------------------------------------------------- hentning

def _slots_paa_dag(d):
    return (dato_ts(d + timedelta(days=1)) - dato_ts(d)) // INTERVAL     # 92/96/100 ved sommer-/vintertid


def manglende_dage(c, fra, til):
    """Dage i [fra, til] (inkl.) hvor der mangler spotpriser."""
    rows = c.execute("SELECT ts FROM spotpriser WHERE omraade=? AND ts>=? AND ts<?",
                     (config.SPOTPRIS_OMRAADE, dato_ts(fra), dato_ts(til + timedelta(days=1)))).fetchall()
    pr_dag = {}
    for (ts,) in rows:
        d = lokal(ts).date()
        pr_dag[d] = pr_dag.get(d, 0) + 1
    ud, d = [], fra
    while d <= til:
        if pr_dag.get(d, 0) < _slots_paa_dag(d):
            ud.append(d)
        d += timedelta(days=1)
    return ud


def hent(fra, til):
    """Hent spotpriser for dagene fra..til (inkl., dansk tid) og gem dem. Returnerer antal gemte intervaller."""
    # en dag ekstra i hver ende, så det ikke betyder noget om API'et tolker datoerne som dansk tid eller UTC
    params = {"start": (fra - timedelta(days=1)).isoformat(), "end": (til + timedelta(days=2)).isoformat(),
              "filter": '{"PriceArea":["%s"]}' % config.SPOTPRIS_OMRAADE,
              "sort": "TimeUTC asc", "limit": 100000}
    for forsoeg in range(4):
        r = requests.get(config.SPOTPRIS_URL, params=params, timeout=30)
        if r.status_code != 429 or forsoeg == 3:
            break
        # API'et begrænser antal kald – vent det antal sekunder, det beder om (højst 60)
        try:
            vent = int(r.headers.get("Retry-After", "15"))
        except ValueError:
            vent = 15
        time.sleep(min(max(vent, 1), 60) + 1)
    r.raise_for_status()
    poster = r.json().get("records") or []
    t_nu = nu()
    gemt = 0
    with db.db() as c:
        for p in poster:
            if p.get("DayAheadPriceDKK") is None or not p.get("TimeUTC"):
                continue
            ts = int(datetime.fromisoformat(p["TimeUTC"]).replace(tzinfo=timezone.utc).timestamp())
            c.execute("INSERT OR REPLACE INTO spotpriser VALUES (?,?,?,?,?)",
                      (config.SPOTPRIS_OMRAADE, ts, round(p["DayAheadPriceDKK"] / 1000, 6),
                       p.get("DayAheadPriceEUR"), t_nu))
            gemt += 1
    return gemt


def startdato(c):
    """Fra hvilken dato der skal være priser: første aflæsning (dog højst MAKS_DAGE_TILBAGE og ikke før TIDLIGSTE)."""
    r = c.execute("SELECT MIN(ts) FROM aflaesninger").fetchone()[0]
    d = lokal(r).date() if r else i_dag()
    return max(d, TIDLIGSTE, i_dag() - timedelta(days=MAKS_DAGE_TILBAGE))


def opdater(tving=False):
    """Hent manglende dage (inkl. i morgen efter kl. 13). Kaldes fra baggrundsjobbet og fra System → Elpriser.
    Returnerer antal gemte intervaller. Fejl logges og gemmes i STATUS – kaster ikke videre."""
    if not config.SPOTPRIS_HENT and not tving:
        return 0
    if not _laas.acquire(blocking=False):
        return None         # en hentning kører allerede
    try:
        return _opdater(tving)
    finally:
        _laas.release()


def _opdater(tving):
    STATUS["sidst_forsoegt"] = nu()
    slut = i_dag() + timedelta(days=1 if lokal(nu()).hour >= UDGIVES_KL else 0)
    with db.db() as c:
        mangler = manglende_dage(c, startdato(c), slut)
    if not mangler:
        STATUS["fejl"] = None
        return 0
    i_alt = 0
    try:
        # samlede perioder, højst 31 dage pr. kald
        i = 0
        while i < len(mangler):
            fra = til = mangler[i]
            while i + 1 < len(mangler) and mangler[i + 1] == til + timedelta(days=1) and (til - fra).days < 30:
                i += 1
                til = mangler[i]
            if i_alt:
                time.sleep(2)       # skån API'et mellem flere kald
            i_alt += hent(fra, til)
            i += 1
    except (requests.RequestException, ValueError) as e:
        STATUS["fejl"] = f"{type(e).__name__}: {e}"
        log.warning("Spotpriser kunne ikke hentes: %s", e)
        return i_alt
    STATUS.update(fejl=None, sidst_ok=nu(), hentet_antal=STATUS["hentet_antal"] + i_alt)
    if i_alt and (len(mangler) > 2 or tving):
        db.log("pris", f"Spotpriser hentet for {len(mangler)} dag(e) ({mangler[0]} – {mangler[-1]}), {i_alt} intervaller")
    return i_alt


# ---------------------------------------------------------------- tillæg

def tillaeg(c, d):
    """Tillæg gældende på datoen d: liste af rækker (navn, kr_kwh, fra_dato, note) – én pr. navn."""
    return c.execute(
        "SELECT p.* FROM pristillaeg p WHERE p.fra_dato<=? AND p.fra_dato=("
        "  SELECT MAX(q.fra_dato) FROM pristillaeg q WHERE q.navn=p.navn AND q.fra_dato<=?) "
        "ORDER BY p.navn", (d.isoformat(), d.isoformat())).fetchall()


def tillaeg_sum(c, d):
    return sum(r["kr_kwh"] for r in tillaeg(c, d))


class _Tillaeg:
    """Cache af tillægssum pr. dato under én beregning."""
    def __init__(self, c):
        self.c, self.cache = c, {}

    def __call__(self, ts):
        d = lokal(ts).date()
        if d not in self.cache:
            self.cache[d] = tillaeg_sum(self.c, d)
        return self.cache[d]


# ---------------------------------------------------------------- opslag

def spot(c, fra, til):
    """Spotpriser {ts: kr/kWh} for intervaller der starter i [fra, til)."""
    return {r[0]: r[1] for r in c.execute(
        "SELECT ts, kr_kwh FROM spotpriser WHERE omraade=? AND ts>=? AND ts<? ORDER BY ts",
        (config.SPOTPRIS_OMRAADE, fra, til))}


def priser(c, fra, til):
    """Liste af {ts, spot, tillaeg, pris} (ekskl. moms) for 15-min-intervaller i [fra, til). Manglende spot = None."""
    sp, tl = spot(c, fra, til), _Tillaeg(c)
    ud = []
    for ts in range(fra - fra % INTERVAL, til, INTERVAL):
        if ts < fra:
            continue
        s = sp.get(ts)
        t = tl(ts)
        ud.append({"ts": ts, "spot": s, "tillaeg": t, "pris": None if s is None else s + t})
    return ud


def pris_nu(c=None):
    """Aktuel pris (ekskl. moms) eller None."""
    t = nu() - nu() % INTERVAL
    if c is None:
        with db.db() as c2:
            return pris_nu(c2)
    p = priser(c, t, t + INTERVAL)
    return p[0] if p else None


def _prissat(c, maaler_id, fra, til):
    """Forbrug i (fra, til] pr. aflæsningstidspunkt med pris: liste af (ts, kwh, spot, tillaeg) – spot None hvis
    prisen mangler. maaler_id=None = alle målere lagt sammen. Ekskl. moms."""
    step = config.STORE_MINUTES * 60
    hvor, args = ("maaler_id=? AND ", (maaler_id,)) if maaler_id is not None else ("", ())
    rows = c.execute(f"SELECT ts, SUM(delta_kwh) d FROM alle_delta WHERE {hvor}ts>? AND ts<=? "
                     "GROUP BY ts ORDER BY ts", (*args, fra, til)).fetchall()
    if not rows:
        return []
    sp, tl = spot(c, rows[0]["ts"] - step, rows[-1]["ts"]), _Tillaeg(c)
    ud = []
    for r in rows:
        d = r["d"] or 0.0
        if not d:
            continue
        slots = [sp[t] for t in range(r["ts"] - step, r["ts"], INTERVAL) if t in sp]
        ud.append((r["ts"], d, sum(slots) / len(slots) if slots else None, tl(r["ts"] - step)))
    return ud


def _summer(linjer):
    ud = {"kwh": 0.0, "kr": 0.0, "kwh_uden_pris": 0.0, "spot_kr": 0.0, "tillaeg_kr": 0.0}
    for _, d, s, t in linjer:
        ud["kwh"] += d
        if s is None:
            ud["kwh_uden_pris"] += d
            continue
        ud["spot_kr"] += d * s
        ud["tillaeg_kr"] += d * t
        ud["kr"] += d * (s + t)
    prissat = ud["kwh"] - ud["kwh_uden_pris"]
    ud["snit"] = ud["kr"] / prissat if prissat > 0.001 else None      # vægtet gns. kr/kWh ekskl. moms
    return ud


def forbrug_kr(c, maaler_id, fra, til):
    """Forbrug og beløb for en måler (None = alle målere) i perioden (fra, til] – samme periodedefinition som
    forbrug.sum_delta. Returnerer {kwh, kr, kwh_uden_pris, spot_kr, tillaeg_kr, snit}, alt ekskl. moms.
    kwh_uden_pris > 0 betyder at der mangler spotpriser for en del af forbruget (de kWh er ikke med i kr).
    snit = vægtet gennemsnitspris (kr/kWh) på det forbrug, der har en pris."""
    return _summer(_prissat(c, maaler_id, fra, til))


def vaegtet_pr_dag(c, fra, til):
    """Alle målere: {dato: forbrug_kr-dict} pr. dag (dansk tid) i (fra, til]."""
    pr = {}
    for x in _prissat(c, None, fra, til):
        pr.setdefault(lokal(x[0] - 1).date(), []).append(x)    # aflæsning kl. 00:00 hører til dagen før
    return {d: _summer(xs) for d, xs in pr.items()}


def omkostning(rows):
    """Elomkostning (forbrug × kvarterpris) for hver række i en månedsopgørelse – sættes som r['omk'] (forbrug_kr-dict,
    ekskl. moms). Returnerer summer: {'grupper': {nr: {...}}, 'afregnet': {...}, 'ikke_tildelt': {...}} med
    kwh, opkraevet (kr), omk (kr inkl. moms), omk_ekskl, kwh_uden_pris."""
    def ny():
        return {"antal": 0, "kwh": 0.0, "opkraevet": 0.0, "omk": 0.0, "omk_ekskl": 0.0, "kwh_uden_pris": 0.0}
    ud = {"grupper": {}, "afregnet": ny(), "ikke_tildelt": ny()}
    with db.db() as c:
        for r in rows:
            fra = dato_ts(date.fromisoformat(r["fra"]))
            til = dato_ts(date.fromisoformat(r["til"]) + timedelta(days=1))
            r["omk"] = forbrug_kr(c, r["maaler_id"], fra, til)
            maal = [ud["ikke_tildelt"]] if r["bruger_id"] is None else [
                ud["afregnet"], ud["grupper"].setdefault(r["gruppe"], ny())]
            for m in maal:
                m["antal"] += 1
                m["kwh"] += r["kwh"]
                m["opkraevet"] += (r["pris"] or 0) if r["bruger_id"] is not None else 0
                m["omk_ekskl"] += r["omk"]["kr"]
                m["omk"] += med_moms(r["omk"]["kr"])
                m["kwh_uden_pris"] += r["omk"]["kwh_uden_pris"]
    return ud


# ---------------------------------------------------------------- status til System → Elpriser

def oversigt():
    with db.db() as c:
        r = c.execute("SELECT COUNT(*) n, MIN(ts) fra, MAX(ts) til, MAX(hentet) hentet FROM spotpriser "
                      "WHERE omraade=?", (config.SPOTPRIS_OMRAADE,)).fetchone()
        start = startdato(c)
        slut = i_dag() + timedelta(days=1 if lokal(nu()).hour >= UDGIVES_KL else 0)
        mangler = manglende_dage(c, start, slut)
        alle_tillaeg = c.execute("SELECT * FROM pristillaeg ORDER BY navn, fra_dato DESC").fetchall()
        gaeldende = tillaeg(c, i_dag())
    return {"antal": r["n"], "fra": r["fra"], "til": r["til"], "hentet": r["hentet"], "start": start,
            "mangler": mangler, "alle_tillaeg": alle_tillaeg, "gaeldende": gaeldende,
            "tillaeg_sum": sum(t["kr_kwh"] for t in gaeldende), "status": STATUS}


def maaned(m):
    """Priser pr. dag i måneden m ('ÅÅÅÅ-MM'): liste af {dato, snit, min, maks, spot_snit, antal} (ekskl. moms)."""
    from .tid import maaned_grænser
    fra, til, start, slut = maaned_grænser(m)
    with db.db() as c:
        p = priser(c, fra, min(til, dato_ts(i_dag() + timedelta(days=2))))
        vg = vaegtet_pr_dag(c, fra, til)
    pr_dag = {}
    for x in p:
        if x["pris"] is not None:
            pr_dag.setdefault(lokal(x["ts"]).date(), []).append(x)
    ud, d = [], start
    while d < slut:
        xs = pr_dag.get(d, [])
        ps = [x["pris"] for x in xs]
        ud.append({"dato": d, "antal": len(xs),
                   "snit": sum(ps) / len(ps) if ps else None, "min": min(ps, default=None),
                   "maks": max(ps, default=None),
                   "spot_snit": sum(x["spot"] for x in xs) / len(xs) if xs else None, "forbrug": vg.get(d)})
        d += timedelta(days=1)
    kendte = [r["snit"] for r in ud if r["snit"] is not None]
    alle = [v for v in vg.values()]
    kwh = sum(v["kwh"] for v in alle)
    prissat = kwh - sum(v["kwh_uden_pris"] for v in alle)
    kr = sum(v["kr"] for v in alle)
    return {"maaned": m, "dage": ud, "snit": sum(kendte) / len(kendte) if kendte else None,
            "forbrug": {"kwh": kwh, "kr": kr, "kwh_uden_pris": kwh - prissat,
                        "snit": kr / prissat if prissat > 0.001 else None}}


def dag(d):
    """Priser for én dag (dansk tid) til visning: liste pr. 15 min + gennemsnit/min/maks."""
    with db.db() as c:
        p = priser(c, dato_ts(d), dato_ts(d + timedelta(days=1)))
    kendte = [x["pris"] for x in p if x["pris"] is not None]
    return {"dato": d, "raekker": p,
            "snit": sum(kendte) / len(kendte) if kendte else None,
            "min": min(kendte, default=None), "maks": max(kendte, default=None)}


def kommende_timer(timer_foer=3):
    """Til Min side: aktuel pris og timepriser fra `timer_foer` timer før indeværende time og frem, så langt der er
    spotpriser (typisk til midnat, efter kl. 13 til næste midnat). Alt INKL. moms. None hvis der ingen priser er."""
    t_nu = nu() - nu() % 3600
    t0 = t_nu - timer_foer * 3600
    with db.db() as c:
        p = priser(c, t0, dato_ts(i_dag() + timedelta(days=2)))
        aktuel = pris_nu(c)
    timer = {}
    for x in p:
        if x["pris"] is not None:
            timer.setdefault(x["ts"] - x["ts"] % 3600, []).append(x["pris"])
    ud = []
    for ts in sorted(timer):
        if ud and ts != ud[-1]["ts"] + 3600:
            if ts <= t_nu:
                ud = []                 # hul før nu: start forfra
            else:
                break                   # stop ved første hul efter nu
        ps = timer[ts]
        ud.append({"ts": ts, "kl": lokal(ts).hour, "dato": lokal(ts).date(), "pris": med_moms(sum(ps) / len(ps)),
                   "forbi": ts < t_nu, "nu": ts == t_nu})
    kommende = [x for x in ud if not x["forbi"]]
    if not kommende:
        return None
    vals = sorted(x["pris"] for x in ud)
    lav, hoej = vals[len(vals) // 3], vals[(2 * len(vals)) // 3]
    for x in ud:
        x["niveau"] = "billig" if x["pris"] <= lav else "dyr" if x["pris"] >= hoej else "mellem"
    nu_time = next((x for x in ud if x["nu"]), kommende[0])
    kv = [x["pris"] for x in kommende]
    return {"nu": med_moms(aktuel["pris"]) if aktuel and aktuel["pris"] is not None else nu_time["pris"],
            "nu_niveau": nu_time["niveau"], "timer": ud, "min": vals[0], "maks": vals[-1],
            "billigst": min(kommende, key=lambda x: x["pris"]), "dyrest": max(kv), "i_dag": i_dag()}
