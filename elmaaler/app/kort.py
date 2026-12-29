"""Kort over målernes placering (System → Kort).

Et punkt på kortet er en stander (nøgle "S12", når målernes placering er skrevet som S12-U3) eller en enkelt måler
uden standerplacering (nøgle "M012"). Punkter, administratoren har sat, gemmes i kort_punkter. For resten foreslås en
placering ud fra Zigbee-naboernes signalstyrke (zha.py) – kun langs broerne og sydkajen, hvor standerne antages at stå.

Koordinater er meter fra kortets øverste venstre hjørne (x mod øst, y mod syd), målt på luftfoto med målestok.
"""
import heapq
import math
import random
import re

from . import config
from .zha import KOORDINATOR

BREDDE, HOEJDE = 236, 300
ANTENNE = "ANT"
ANTENNE_STD = (94.0, 253.0)          # Kræs & Krusninger
MIN_SAT = 3                          # så mange punkter skal være sat, før der gives forslag

# Skitse af havnen (meter): bro 1-5 fra nord mod syd og sydkajen
BROER = [((30.5, 30.0), (119.5, 23.0)), ((23.0, 74.5), (195.0, 57.0)), ((28.5, 113.0), (133.5, 102.5)),
         ((26.0, 154.5), (174.5, 139.5)), ((23.0, 197.5), (157.0, 184.5))]
BROHOVEDER = [((110.0, 8.0), (110.0, 23.5)), ((194.0, 45.0), (195.0, 57.0)), ((132.0, 91.5), (134.5, 115.0))]
SYDKAJ = ((30.5, 229.7), (151.0, 230.0))

STANDER_RE = re.compile(r"^(S\d+)\s*-\s*U\d+$", re.I)


def noegle(nr, placering):
    m = STANDER_RE.match((placering or "").strip())
    return f"S{int(m[1][1:]):02d}" if m else f"M{nr:03d}"


def _langs(linje, skridt):
    (x1, y1), (x2, y2) = linje
    n = max(1, round(math.hypot(x2 - x1, y2 - y1) / skridt))
    return [(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n) for i in range(n + 1)]


KANDIDATER = [p for linje in [*BROER, SYDKAJ] for p in _langs(linje, 4)]


# ---------------------------------------------------------------- forslag

def _forbindelser(naboer, punkt_af):
    """Stærkeste signal mellem hvert par af punkter: {a: {b: lqi}}."""
    f = {}
    for r in naboer:
        a, b = punkt_af.get(r["fra"]), punkt_af.get(r["til"])
        if a and b and a != b:
            q = max(r["lqi"], f.get(a, {}).get(b, 0))
            f.setdefault(a, {})[b] = q
            f.setdefault(b, {})[a] = q
    return f


def _afstandsmodel(forb, kendt):
    """ln(afstand) = a - b·lqi. Tilpasses de punkter, der er sat, når der er nok par; ellers et groft standardgæt."""
    std = (math.log(150), 1 / 70)
    par = [(q, math.log(max(math.dist(kendt[a], kendt[b]), 3)))
           for a in kendt for b, q in forb.get(a, {}).items() if b in kendt and a < b]
    if len(par) < 8:
        return std
    mq, md = sum(q for q, _ in par) / len(par), sum(d for _, d in par) / len(par)
    sqq = sum((q - mq) ** 2 for q, _ in par)
    if not sqq:
        return std
    b = -sum((q - mq) * (d - md) for q, d in par) / sqq
    return (md + b * mq, b) if 0.002 < b < 0.05 else std


def _korteste_veje(maal, start):
    """Dijkstra: afstand i meter gennem nettet fra start til alle punkter, der kan nås."""
    afst, koe = {}, [(0.0, start)]
    while koe:
        d, p = heapq.heappop(koe)
        if p in afst:
            continue
        afst[p] = d
        for n, ln_d in maal[p].items():
            if n not in afst:
                heapq.heappush(koe, (d + math.exp(ln_d), n))
    return afst


def foreslaa(forb, kendt):
    """Foreslå placering af alle punkter med forbindelse til de kendte. kendt = {nøgle: (x, y)}.
    → {nøgle: (x, y, antal kendte naboer)}"""
    a, b = _afstandsmodel(forb, kendt)
    maal = {p: {n: a - b * q for n, q in ns.items()} for p, ns in forb.items()}
    pos = dict(kendt)

    def bedste(p):
        naboer = [(pos[n], d, 1.0 if n in kendt else 0.4) for n, d in maal[p].items() if n in pos]
        # to standere står ikke samme sted; målere uden standerplacering kan godt dele stander
        andre = [q for n, q in pos.items() if n != p and n[0] == "S"] if p[0] == "S" else []

        def pris(k):
            s = sum(v * (math.log(max(math.dist(k, q), 3)) - d) ** 2 for q, d, v in naboer)
            return s + sum(1.0 for q in andre if math.dist(k, q) < 5)
        return min(KANDIDATER, key=pris)

    # udgangspunkt: afstanden gennem nettet til hvert kendt punkt (så hele broer ikke ender spejlvendt)
    veje = {k: _korteste_veje(maal, k) for k in kendt if k in forb}
    raekke = []
    for p in sorted(set(forb) - set(kendt)):
        til = [(kendt[k], math.log(max(v[p], 3)), 1 / v[p]) for k, v in veje.items() if p in v]
        if til:                          # ellers ingen forbindelse til resten af nettet
            pos[p] = min(KANDIDATER, key=lambda q: sum(
                w * (math.log(max(math.dist(q, k), 3)) - d) ** 2 for k, d, w in til))
            raekke.append(p)
    for _ in range(8):                   # ret til, nu hvor alle naboer har en plads
        flyttet = False
        for p in raekke:
            ny = bedste(p)
            flyttet |= ny != pos[p]
            pos[p] = ny
        if not flyttet:
            break
    return {p: (*pos[p], sum(1 for n in forb[p] if n in kendt)) for p in raekke}


# ---------------------------------------------------------------- data til siden

def data(c):
    """Alt til kortet: punkter (sat/forslag/mangler), deres målere og naboer."""
    sat = {r["noegle"]: (r["x"], r["y"]) for r in c.execute("SELECT * FROM kort_punkter")}
    grupper, punkt_af = {}, {KOORDINATOR: ANTENNE}
    for m in c.execute("SELECT m.id, m.placering, s.tilgaengelig, s.sidst_set, s.linkquality FROM maalere m "
                       "JOIN status s ON s.maaler_id=m.id WHERE m.aktiv=1 ORDER BY m.id"):
        n = noegle(m["id"], m["placering"])
        if m["sidst_set"] or n in sat:
            grupper.setdefault(n, []).append({"nr": m["id"], "placering": m["placering"],
                                              "online": bool(m["tilgaengelig"]), "lqi": m["linkquality"]})
            punkt_af[m["id"]] = n
    naboer = c.execute("SELECT * FROM zigbee_naboer").fetchall()
    forb = _forbindelser(naboer, punkt_af)
    kendt = {n: p for n, p in sat.items() if n in grupper}
    antal_sat = len(kendt)
    kendt[ANTENNE] = sat.get(ANTENNE, ANTENNE_STD)
    forslag = foreslaa(forb, kendt) if antal_sat >= MIN_SAT else {}

    punkter = []
    for n in [ANTENNE, *sorted(grupper)]:
        p = {"noegle": n, "maalere": grupper.get(n, []), "x": None, "y": None, "type": "mangler", "usikker": False,
             "naboer": sorted(([b, q] for b, q in forb.get(n, {}).items()), key=lambda v: -v[1])}
        if n in kendt:
            p.update(type="sat", x=kendt[n][0], y=kendt[n][1])
        elif n in forslag:
            x, y, k = forslag[n]
            p.update(type="forslag", x=round(x, 1), y=round(y, 1), usikker=k < 2)
        punkter.append(p)
    return {"punkter": punkter, "sat": antal_sat, "min_sat": MIN_SAT,
            "naboer_ts": max((r["ts"] for r in naboer), default=None)}


def gem(c, n, x, y):
    if not (n == ANTENNE or re.fullmatch(r"[SM]\d{2,}", n)):
        raise ValueError("Ukendt punkt.")
    if not (0 <= x <= BREDDE and 0 <= y <= HOEJDE):      # afviser også nan
        raise ValueError("Punktet ligger uden for kortet.")
    c.execute("INSERT OR REPLACE INTO kort_punkter(noegle, x, y) VALUES (?,?,?)", (n, round(x, 1), round(y, 1)))


# ---------------------------------------------------------------- simulator

def simuleret_position(nr):
    """Hvor måler nr »står« i simulatoren: 6 målere pr. stander, standerne jævnt fordelt langs broerne."""
    antal = (config.METER_COUNT - 1) // 6 + 1
    return KANDIDATER[int(((nr - 1) // 6 + 0.5) * len(KANDIDATER) / antal)]


def simulerede_naboer():
    """Falske Zigbee-naboer: signal falder med afstanden + tilfældig dæmpning; hver måler husker højst 20 naboer."""
    rnd = random.Random(7)
    pos = {nr: simuleret_position(nr) for nr in range(1, config.METER_COUNT + 1)}
    pos[KOORDINATOR] = ANTENNE_STD
    ud = []
    for a, pa in pos.items():
        hoert = []
        for b, pb in pos.items():
            if a != b:
                dbm = -40 - 25 * math.log10(max(math.dist(pa, pb), 1)) + rnd.gauss(0, 5)
                lqi = min(255, round((dbm + 100) * 4))
                if lqi > 0:
                    hoert.append((lqi, b))
        ud += [(a, b, q) for q, b in sorted(hoert, reverse=True)[:20]]
    return ud
