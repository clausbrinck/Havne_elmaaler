"""Zigbee-naboer fra Home Assistant (ZHA): hvilke målere kan høre hinanden, og hvor stærkt.

ZHA spørger selv alle målere om deres naboer (normalt hver 4. time) og gemmer svaret. Vi læser kun det gemte svar
via Home Assistants websocket (kommandoen zha/devices), så Zigbee-nettet belastes ikke. Home Assistant svarer kun,
hvis HA_TOKEN tilhører en bruger, der er administrator i Home Assistant.
"""
import json
import re
import ssl

import websocket

from . import config, db
from .tid import nu

KOORDINATOR = 0   # "målernummer" for antennen (Zigbee-koordinatoren) i tabellen zigbee_naboer


class ZhaFejl(Exception):
    """Fejl med en tekst, der kan vises til brugeren."""


def _hent_enheder():
    """Listen af ZHA-enheder (zha/devices) med naboer."""
    url = re.sub(r"^http", "ws", config.HA_URL) + "/api/websocket"
    try:
        ws = websocket.create_connection(
            url, timeout=30, sslopt=None if config.HA_VERIFY_TLS else {"cert_reqs": ssl.CERT_NONE, "check_hostname": False})
    except (OSError, websocket.WebSocketException) as e:
        raise ZhaFejl(f"Ingen forbindelse til Home Assistant: {e}") from e
    try:
        json.loads(ws.recv())                       # auth_required
        ws.send(json.dumps({"type": "auth", "access_token": config.HA_TOKEN}))
        if json.loads(ws.recv()).get("type") != "auth_ok":
            raise ZhaFejl("Home Assistant afviste HA_TOKEN.")
        ws.send(json.dumps({"id": 1, "type": "zha/devices"}))
        while True:
            svar = json.loads(ws.recv())
            if svar.get("id") == 1 and svar.get("type") == "result":
                break
    except (OSError, ValueError, websocket.WebSocketException) as e:
        raise ZhaFejl(f"Home Assistant svarede ikke som ventet: {e}") from e
    finally:
        ws.close()
    if not svar.get("success"):
        fejl = svar.get("error") or {}
        if fejl.get("code") == "unauthorized":
            raise ZhaFejl("Home Assistant giver kun nabodata til administratorer. Gør brugeren bag HA_TOKEN til "
                          "administrator i Home Assistant (Indstillinger → Personer → Brugere), og prøv igen.")
        if fejl.get("code") == "unknown_command":
            raise ZhaFejl("Home Assistant kender ikke zha/devices – er ZHA sat op og startet?")
        raise ZhaFejl(f"Home Assistant svarede med en fejl: {fejl.get('message') or fejl.get('code')}")
    return svar.get("result") or []


def _maalernr(enhed, entiteter):
    """Målernummeret for en ZHA-enhed: først via entitets-id'erne (samme mønstre som opsamlingen), ellers navnet."""
    for e in enhed.get("entities") or []:
        if e.get("entity_id") in entiteter:
            return entiteter[e["entity_id"]][0]
    m = re.fullmatch(r"elm(?:aa|å)ler\s*0*(\d+)", (enhed.get("user_given_name") or "").strip().lower())
    return int(m[1]) if m and 1 <= int(m[1]) <= config.METER_COUNT else None


def naboer_fra_enheder(enheder, entiteter):
    """→ [(fra, til, lqi)] med målernumre (0 = antennen). Andre Zigbee-enheder (fx repeatere) springes over."""
    nr = {}
    for e in enheder:
        n = KOORDINATOR if e.get("active_coordinator") else _maalernr(e, entiteter)
        if n is not None:
            nr[str(e.get("ieee")).lower()] = n
    ud = {}
    for e in enheder:
        fra = nr.get(str(e.get("ieee")).lower())
        if fra is None:
            continue
        for b in e.get("neighbors") or []:
            til = nr.get(str(b.get("ieee")).lower())
            try:
                lqi = int(b.get("lqi"))
            except (TypeError, ValueError):
                continue
            if til is not None and til != fra and 0 < lqi <= 255:
                ud[fra, til] = lqi
    return [(a, b, q) for (a, b), q in ud.items()]


def opdater():
    """Hent nabodata og gem dem i zigbee_naboer. Returnerer antal forbindelser. Kaster ZhaFejl."""
    if config.SOURCE == "sim":
        from . import kort
        rows = kort.simulerede_naboer()
    else:
        from .collector import HomeAssistant
        rows = naboer_fra_enheder(_hent_enheder(), HomeAssistant().kort)
    if not rows:   # behold de gamle data, fx lige efter en genstart af Home Assistant
        raise ZhaFejl("ZHA har ingen nabodata for målerne endnu. ZHA undersøger nettet hver 4. time, og listen er tom "
                      "efter en genstart af Home Assistant – prøv igen senere.")
    t = nu()
    with db.db() as c:
        c.execute("DELETE FROM zigbee_naboer")
        c.executemany("INSERT INTO zigbee_naboer(fra, til, lqi, ts) VALUES (?,?,?,?)", [(*r, t) for r in rows])
    return len(rows)
