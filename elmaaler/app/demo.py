"""Eksempel på Min side (/demo) – kan ses uden login.

Alt forbrug er opdigtet og ligger i en lille SQLite-database i hukommelsen (tabel `alle_delta`, samme form som
den rigtige), så graferne kan bruge `perioder.serie` uændret. Den rigtige database læses kun for indstillinger
(forbrugsgrupper) og elpriser – intet medlemsdata vises, og intet kan gemmes.
"""
import math
import random
import sqlite3
import threading
from datetime import date, timedelta

from . import forbrug
from .tid import dato_ts, i_dag, lokal, maaned_grænser, maaned_str, nu, siden

MAALER = 999                       # opdigtet målernummer, bruges kun i eksemplet
BAAD = "Havfruen"
START = date(2026, 10, 1)          # eksempel-tildelingen starter her (eller 120 dage tilbage)
KVARTER = 900

laas = threading.RLock()        # én forbindelse deles af alle tråde – hold låsen, mens den bruges
_cache = {"dag": None, "c": None, "bygget": 0}


def _start():
    return min(START, i_dag() - timedelta(days=120))


def _effekt(ts):
    """Opdigtet effekt i W: affugter hele døgnet, elvarme mest om natten og morgenen, lidt ekstra om dagen."""
    t = lokal(ts)
    rnd = random.Random(ts // KVARTER)
    h = t.hour + t.minute / 60
    vinter = t.month in (11, 12, 1, 2, 3)
    affugter = 280 if rnd.random() < 0.75 else 30
    varme = (650 if vinter else 150) * (0.6 + 0.4 * math.cos((h - 4) / 24 * 2 * math.pi)) * (rnd.random() < 0.7)
    ekstra = 1800 if 9 <= h < 17 and t.weekday() >= 5 and rnd.random() < 0.08 else 0     # vandkoger/værktøj i weekenden
    return affugter + varme + ekstra


def _byg():
    c = sqlite3.connect(":memory:", check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE alle_delta (maaler_id INTEGER, ts INTEGER, delta_kwh REAL)")
    ts, slut = dato_ts(_start()) + KVARTER, nu()
    rows = []
    while ts <= slut:
        rows.append((MAALER, ts, _effekt(ts - KVARTER) * KVARTER / 3600 / 1000))
        ts += KVARTER
    c.executemany("INSERT INTO alle_delta VALUES (?,?,?)", rows)
    c.execute("CREATE INDEX i ON alle_delta(maaler_id, ts)")
    return c


def db():
    """Eksempel-databasen. Bygges igen hvert kvarter, så 'nu' følger med."""
    with laas:
        if _cache["c"] is None or nu() - _cache["bygget"] >= KVARTER:
            _cache["c"], _cache["bygget"] = _byg(), nu()
        return _cache["c"]


def _sum(c, fra, til):
    return c.execute("SELECT COALESCE(SUM(delta_kwh),0) FROM alle_delta WHERE ts>? AND ts<=?", (fra, til)).fetchone()[0]


def bruger(visning="enkel"):
    return {"id": 0, "navn": "Eksempel Medlem", "email": "medlem@eksempel.dk", "visning": visning,
            "pris_alarm_kr": None, "mail_advarsel": 1, "mail_dag": 0, "mail_uge": 1, "mail_maaned": 1, "mail_offline": 1}


def kort():
    with laas:
        return _kort(db())


def _kort(c):
    t_nu, start = nu(), _start()
    maaned = maaned_str(i_dag())
    fra, til, *_ = maaned_grænser(maaned)
    kwh = _sum(c, fra, t_nu)
    prognose = kwh * (til - fra) / max(t_nu - fra, 1)
    w = round(_effekt(t_nu))
    total = _sum(c, dato_ts(start), t_nu)
    t = {"maaler_id": MAALER, "baad": BAAD, "placering": "Stander 99, udtag 1 (eksempel)", "start_dato": start.isoformat(),
         "start_ts": dato_ts(start), "effekt_graense_w": 2500, "dag_graense_kwh": None, "stop_alarm_min": 120}
    st = {"maaler_id": MAALER, "sidst_set": t_nu - 20, "tilgaengelig": 1, "effekt_w": w, "strom_a": round(w / 231, 2),
          "spaending_v": 231.4, "frekvens_hz": 50.0, "energi_kwh": 1234.5 + total, "offline_siden": None}
    m = {"kwh": kwh, "prognose": prognose, "prognose_kat": forbrug.kategoriser(prognose, maaned),
         **forbrug.kategoriser(kwh, maaned)}
    return [{"t": t, "st": st, "m": m, "total_siden_start": total,
             "i_dag": _sum(c, dato_ts(i_dag()), t_nu)}]


def historik():
    """Opdigtede »låste« måneder fra eksemplets start til sidste måned."""
    with laas:
        return _historik(db())


def _historik(c):
    ud = []
    d = _start().replace(day=1)
    denne = i_dag().replace(day=1)
    while d < denne:
        m = maaned_str(d)
        fra, til, d0, d1 = maaned_grænser(m)
        kwh = round(_sum(c, fra, til), 1)
        k = forbrug.kategoriser(kwh, m)
        ud.append({"maaned": m, "maaler_id": MAALER, "baad": BAAD, "fra_dato": d0.isoformat(),
                   "til_dato": (d1 - timedelta(days=1)).isoformat(), "kwh": kwh, "gruppe": k["gruppe"],
                   "pris": k["pris"], "label": k["label"], "afregnes": k["afregnes"]})
        d = d1
    return ud[::-1]


def live():
    k = kort()[0]["st"]
    return {"maalere": {MAALER: {"effekt": k["effekt_w"], "online": True, "strom": k["strom_a"], "volt": k["spaending_v"],
                                 "hz": k["frekvens_hz"], "energi": k["energi_kwh"], "sidst": siden(k["sidst_set"])}},
            "total_kw": round(k["effekt_w"] / 1000, 2), "online": 1}
