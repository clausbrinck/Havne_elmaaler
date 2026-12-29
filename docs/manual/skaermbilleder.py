"""Tag manualens skærmbilleder med nummererede markeringer.

Kræver et kørende testsystem på http://localhost:8000 med testdata (se laes-mig.md).
Kør:  python skaermbilleder.py   → billeder i billeder/
"""
import base64
import io
import json
import os
import urllib.request
from datetime import date, timedelta
import sys
import tempfile
import time

from cdp import Edge

B = "http://localhost:8000"
MAPPE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "billeder")
KODE = "testtest1"
BRUGERE = {"hans": "hans@eksempel.dk", "kontor": "kontor@aabenraa-sejlclub.dk", "admin": "admin@aabenraa-sejlclub.dk"}
MOBIL, PC = (390, 844, True), (1280, 860, False)
# testsystemets lokale mappe vises som serverens rigtige sti
STI = "document.querySelectorAll('code').forEach(function(c){ if (c.textContent.indexOf('manualdata') >= 0) c.textContent = '/data/backup'; });"
# vælg fanen Havørnen (siden husker ellers den sidst valgte båd)
HAVOERN = ("var f=__find('.baad-faner button','Havørnen'); if (f) f.click();"
           "await new Promise(r=>setTimeout(r,700)); window.scrollTo(0,0);")

MARKER_JS = r"""
window.__find = function (sel, tekst) {
  var els = Array.prototype.slice.call(document.querySelectorAll(sel)).filter(function (e) {
    return e.getClientRects().length && !e.closest('[hidden]'); });
  if (tekst) els = els.filter(function (e) { return (e.textContent || '').indexOf(tekst) >= 0 || (e.value || '').indexOf(tekst) >= 0
                                                  || (e.placeholder || '').indexOf(tekst) >= 0; });
  return els[0];
};
window.__mk = function (liste) {
  document.querySelectorAll('.__mk').forEach(function (e) { e.remove(); });
  var fejl = [];
  liste.forEach(function (m) {
    var el = __find(m[0], m[1]);
    if (!el) { fejl.push(m[0] + ' / ' + (m[1] || '')); return; }
    var r = el.getBoundingClientRect(), x = r.left + scrollX, y = r.top + scrollY;
    var b = document.createElement('div'); b.className = '__mk';
    Object.assign(b.style, {position: 'absolute', left: (x - 4) + 'px', top: (y - 4) + 'px', width: (r.width + 8) + 'px',
      height: (r.height + 8) + 'px', border: '3px solid #e4572e', borderRadius: '8px', zIndex: 9998,
      pointerEvents: 'none', boxShadow: '0 0 0 2px rgba(255,255,255,.8)'});
    var n = document.createElement('div'); n.className = '__mk'; n.textContent = m[2];
    var nx = m[3] === 'h' ? x + r.width - 10 : Math.max(x - 15, 2);
    Object.assign(n.style, {position: 'absolute', left: nx + 'px', top: Math.max(y - 15, 2) + 'px', width: '26px',
      height: '26px', borderRadius: '50%', background: '#e4572e', color: '#fff', font: '700 15px/26px Segoe UI, sans-serif',
      textAlign: 'center', zIndex: 9999, boxShadow: '0 1px 4px rgba(0,0,0,.35)'});
    document.body.appendChild(b); document.body.appendChild(n);
  });
  return fejl;
};
window.__klip = function (liste, pad) {
  var x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9, fejl = [];
  liste.forEach(function (m) {
    var el = __find(m[0], m[1]);
    if (!el) { fejl.push(m[0] + ' / ' + (m[1] || '')); return; }
    var r = el.getBoundingClientRect();
    x0 = Math.min(x0, r.left + scrollX); y0 = Math.min(y0, r.top + scrollY);
    x1 = Math.max(x1, r.right + scrollX); y1 = Math.max(y1, r.bottom + scrollY);
  });
  var w = document.documentElement.clientWidth;
  return {x: Math.max(x0 - pad, 0), y: Math.max(y0 - pad, 0), width: Math.min(x1 + pad, w) - Math.max(x0 - pad, 0),
          height: Math.min(y1 - y0 + 2 * pad, 1150), fejl: fejl};
};
"""

def import_eksempel(e):
    """Forbered-JS til »kontor-import-vis«: hent brugerlisten som Excel, ret lidt i den (som havnekontoret ville)
    og indlæs den – siden viser så listen over ændringer, uden at noget gemmes."""
    import openpyxl
    cookie = "; ".join(f"{c['name']}={c['value']}" for c in e.kald("Network.getCookies", urls=[B])["cookies"])
    data = urllib.request.urlopen(urllib.request.Request(B + "/kontor/brugere.xlsx", headers={"Cookie": cookie})).read()
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb["Brugere"]
    k = {c.value: i for i, c in enumerate(ws[1])}
    slut = (date.today().replace(day=1) + timedelta(days=62)).replace(day=1)
    bo = False
    for r in ws.iter_rows(min_row=2):
        email, maaler = r[k["email"]].value, r[k["maaler"]].value
        if email == "hans@eksempel.dk":
            r[k["telefon"]].value = "20 20 20 20"
            if maaler == 159:
                r[k["baad"]].value = "Marlin II"
        elif email == "grete@eksempel.dk":
            r[k["maaler"]].value = 180
        elif email and email.startswith("bo.jensen") and not bo:
            r[k["slut_dato"]].value, bo = slut, True
    n = ws.max_row + 1
    for felt, v in (("maaler", 181), ("email", "lise.holm@eksempel.dk"), ("navn", "Lise Holm"), ("baad", "Sølvpilen"),
                    ("start_dato", date.today())):
        ws.cell(row=n, column=k[felt] + 1, value=v)
    buf = io.BytesIO()
    wb.save(buf)
    return ("var b=atob(" + json.dumps(base64.b64encode(buf.getvalue()).decode()) + "), u=new Uint8Array(b.length);"
            "for (var i=0;i<b.length;i++) u[i]=b.charCodeAt(i);"
            "var fd=new FormData(); fd.append('csrf', document.querySelector('input[name=csrf]').value);"
            "fd.append('fil', new File([u], 'brugere-" + date.today().isoformat() + ".xlsx'));"
            "var t=await (await fetch('/kontor/import', {method:'POST', body:fd})).text();"
            "document.body.innerHTML=new DOMParser().parseFromString(t,'text/html').body.innerHTML;")


# hvert billede: navn, bruger, url, (bredde, højde, mobil), forbered-JS, klip-liste (None = skærmen), markeringer
# markering: [css-selektor, tekst som elementet skal indeholde (eller ""), nummer, ("h" = nummer til højre)]
BILLEDER = [
    # ------------------------------------------------------------ fælles
    ("login", None, "/login", MOBIL, "", [["header.top", ""], [".login-boks", ""]],
     [["#email", "", 1], ["#kode", "", 2], ["button", "Log ind", 3], ["a", "Glemt adgangskode", 4]]),
    ("login-eksempel", None, "/login", MOBIL, "", [[".login-mere", ""]],
     [["a.demo-link", "", 1], [".elpris .elpris-top > div", "", 2]]),
    ("glemt", None, "/glemt", MOBIL, "", [["header.top", ""], [".kort", ""]], [["input[name=email]", "", 1], ["button", "Send link", 2]]),
    # ------------------------------------------------------------ medlem
    ("minside-enkel", "hans", "/min-side", MOBIL, "", None,
     [[".enkel-kort .badge", "", 1, "h"], [".enkel-kort .besked", "", 2], [".enkel-kort .enkel-tal", "", 3],
      [".enkel-kort .bar", "", 4], [".visning-skift button", "", 5, "h"]]),
    ("minside-enkel-moerk", "hans", "/min-side", MOBIL, "", None, []),
    ("minside-top", "hans", "/min-side", MOBIL, HAVOERN, None,
     [[".samlet", "", 1], [".baad-faner", "", 2], [".maalerkort .maaler-hoved .badge", "", 3, "h"],
      [".maalerkort .tal.effekt", "", 4]]),
    ("minside-gruppe", "hans", "/min-side", MOBIL, HAVOERN,
     [[".maalerkort .gitter", ""], [".maalerkort .gruppe-boks", ""]],
     [[".maalerkort .tal.effekt .amp", "", 1], [".maalerkort .tal.effekt .forklaring", "", 2],
      [".maalerkort .gruppe-boks .pris", "", 3, "h"], [".maalerkort .gruppe-boks .bar", "", 4],
      [".maalerkort .gruppe-boks div.muted", "", 5]]),
    ("minside-graf", "hans", "/min-side", MOBIL, HAVOERN,
     [[".maalerkort .periode-graf", ""]],
     [[".maalerkort .segment", "", 1], [".maalerkort [data-gaa=forrige]", "", 2], [".maalerkort .pg-titel", "", 3],
      [".maalerkort [data-gaa=naeste]", "", 4, "h"], [".maalerkort svg rect.s.nu", "", 5, "h"]]),
    ("minside-graf-doegn", "hans", "/min-side", MOBIL, HAVOERN +
     "__find('.maalerkort .segment button','Døgn').click(); await new Promise(r=>setTimeout(r,900));"
     "__find('.maalerkort [data-gaa=forrige]').click(); await new Promise(r=>setTimeout(r,900));"
     "var h=__find('.maalerkort rect.hit[data-i=\"19\"]'); h.dispatchEvent(new MouseEvent('click',{bubbles:true}));",
     [[".maalerkort .periode-graf", ""]],
     [[".maalerkort .segment button", "Døgn", 1], [".maalerkort .tip", "", 2, "h"],
      [".maalerkort .pg-fod button", "Gå til nu", 3]]),
    ("minside-offline", "hans", "/min-side", MOBIL,
     "__find('.baad-faner button','Marlin').click(); await new Promise(r=>setTimeout(r,600));",
     [[".baad-faner", ""], [".maalerkort .besked", ""]],
     [[".baad-faner button", "Marlin", 1], [".maalerkort .maaler-hoved .badge", "", 2, "h"],
      [".maalerkort .besked.alarm", "", 3]]),
    ("minside-alarmer", "hans", "/min-side", MOBIL, HAVOERN +
     "var f=__find('.maalerkort .alarmer input[name=effekt]'); f.value='1500';"
     "__find('.maalerkort .alarmer select[name=stop]').value='60';",
     [[".maalerkort .alarmer", ""]],
     [[".maalerkort .alarm-linje", "Højt strømforbrug", 1], [".maalerkort .alarm-linje", "Højt døgnforbrug", 2],
      [".maalerkort .alarm-linje", "Forbruget stopper", 3], [".maalerkort .alarmer button", "Gem alarmer", 4]]),
    ("minside-email", "hans", "/min-side", MOBIL,
     "__find('.baad-faner button','Havørnen').click(); var c=__find('input[name=mail_dag]'); c.click();"
     "await new Promise(r=>setTimeout(r,800));",
     [["#e-mail", ""]],
     [["#e-mail .mailadresse", "", 1], ["#e-mail label.valg", "Daglig", 2], ["#e-mail .gemt", "", 3, "h"],
      ["#e-mail select[name=periode]", "", 4], ["#e-mail button", "Send rapport", 5]]),
    ("minside-elpris", "hans", "/min-side", MOBIL, "", [[".elpris", ""]],
     [[".elpris .elpris-intro", "", 1], [".elpris .elpris-top > div", "klubbens pris", 2], [".elpris .elpris-info", "", 3],
      [".elpris svg.elpris-graf", "", 4], [".elpris .prisalarm", "", 5]]),
    ("minside-grupper", "hans", "/min-side", MOBIL, "", [[".kort", "Forbrugsgrupper (november"]],
     [["tr.min-gruppe", "Havørnen", 1], ["tr.min-gruppe", "Marlin", 2]]),
    ("minside-historik", "hans", "/min-side", MOBIL, "", [[".kort", "Tidligere måneder"]], []),
    ("konto", "hans", "/min-side/konto", MOBIL, "", None,
     [["nav a", "Konto Administration", 1], [".mailadresse", "", 2], [".kort", "Skift e-mail", 3]]),
    ("konto-kode", "hans", "/min-side/konto", MOBIL, "", [[".kort", "Skift adgangskode"]], []),
    ("hjaelp", "hans", "/hjaelp", MOBIL, "", [["header.top", ""], [".hjaelp-liste", ""]],
     [["nav a", "Hjælp", 1], ["a.hjaelp", "Quickguide", 2]]),
    # ------------------------------------------------------------ havnekontor
    ("kontor-overblik", "kontor", "/kontor", PC, "await new Promise(r=>setTimeout(r,800));", None,
     [["header nav", "", 1], [".gitter", "Samlet effekt", 2], [".periode-graf", "", 3], [".elpris-graf", "", 4]]),
    ("kontor-maalere", "kontor", "/kontor", PC, "", [[".kort .maaler-hoved", "Målere"], ["#maalertabel tbody tr:nth-child(12)", ""]],
     [["input[data-filter]", "", 1], ["table a", "", 2]]),
    ("kontor-maaler", "kontor", "/kontor/maaler/12", PC, "", [[".kort", "Tildeling"]],
     [["select[name=bruger_id]", "", 1], ["input[name=email]", "", 2], ["input[name=start_dato]", "", 3],
      ["button", "Tildel måler", 4], ["button", "Fjern fra bruger", 5], ["input[name=baad]", "", 6]]),
    ("kontor-brugere", "kontor", "/kontor/brugere", PC, "", None,
     [["a.knap", "Importér fra Excel/CSV", 1], ["a.knap", "Målere der ikke er i brug", 2], ["summary", "Opret ny bruger", 3],
      ["input[data-filter]", "", 4], ["a.knap", "Udskriv liste", 5], ["a.knap", "Hent Excel", 6]]),
    ("kontor-brugere-valg", "kontor", "/kontor/brugere", PC,
     "var s=__find('input[data-filter]'); s.value='Jensen'; s.dispatchEvent(new Event('input'));"
     "__find('button[data-vaelg=synlige]').click(); __find('[data-aabn]').click();"
     "__find('input[name=emne]').value='Strømmen slukkes fredag';"
     "__find('textarea[name=tekst]').value='Fredag kl. 8-10 er strømmen på bro 3 slukket pga. arbejde på standerne.\\n\\nMvh havnekontoret';",
     [["form[data-valg]", ""]],
     [["select[data-vis-filter]", "", 1], ["input[data-filter]", "", 2], ["th input[data-vaelg]", "", 3],
      ["button[data-aabn]", "", 4], ["button[data-bekraeft]:not([formaction])", "", 5], ["button[formaction]", "", 6]]),
    ("kontor-bruger", "kontor", "__hans__", PC, "", None,
     [[".kort", "Oplysninger", 1], [".kort", "Adgang", 2], ["button", "Fjern", 3], ["button", "Tildel", 4]]),
    ("kontor-ubrugte", "kontor", "/kontor/ubrugte?dage=14&kwh=40", PC, "", None,
     [["input[name=dage]", "", 1], ["input[name=kwh]", "", 2], ["label.check", "Vælg alle", 3],
      ["button", "Fjern valgte", 4]]),
    ("kontor-import", "kontor", "/kontor/import", PC, "", None,
     [[".kort ol", "", 1], ["input[type=file]", "", 2], ["label.check", "invitation", 3], ["button", "Vis ændringer", 4]]),
    ("kontor-import-vis", "kontor", "/kontor/import", PC, import_eksempel, [[".kort", "Det vil importen"]],
     [[".kort p", "ændringer", 1], [".import-aendringer", "", 2], ["button", "Gennemfør import", 3]]),
    ("kontor-opgoerelse", "admin", "/kontor/opgoerelse?maaned=2026-10", PC, "", None,
     [["select", "", 1], ["a.knap", "Hent CSV", 2], ["a.knap", "Hele vinterperioden", 3], ["button", "Genberegn", 4],
      ["a.knap", "Hent månedsbackup", 5], ["input[data-filter]", "", 6]]),
    ("kontor-opgoerelse-nov", "admin", "/kontor/opgoerelse?maaned=2026-11", PC, "",
     [[".kort", "Hele vinterperioden"], [".kort", "Fordeling på forbrugsgrupper"]],
     [["a.knap", "Liste til Conventus", 1], ["a.knap", "Månedsrapport (PDF)", 2], [".kort", "Fordeling på forbrugsgrupper", 3],
      ["th", "Elomkostning", 4], ["th", "Forskel", 5, "h"]]),
    ("kontor-conventus", "kontor", "/kontor/conventus?maaned=2026-11", PC, "", None,
     [[".knapper button", "Udskriv", 1], [".knapper a", "Hent Excel", 2], ["table", "Betalingsgruppe", 3],
      ["h2", "120 kr", 4], ["td input[type=checkbox]", "", 5]]),
    ("kontor-priser", "kontor", "/kontor/priser?m=2026-11", PC, "", [[".kort", "Klubbens strøm"]],
     [[".kort .tal", "Gns. pris på det brugte", 1], [".kort .tal", "Elomkostning", 2], [".kort .tal", "gennemsnitspris", 3]]),
    ("kontor-konto", "kontor", "/min-side/konto", PC, "", [[".kort", "Mine havnekontor-e-mails"]], []),
    # ------------------------------------------------------------ systemadministrator
    ("system-status", "admin", "/system", PC, "", None,
     [["header nav a", "System", 1], ["nav.faner", "", 2], [".kort", "Zigbee-målere", 3]]),
    ("system-log", "admin", "/system/log", PC, "", None, [["select[name=type]", "", 1], ["input[name=q]", "", 2]]),
    ("system-maalere", "admin", "/system/maalere", PC, "", None,
     [["input[data-filter]", "", 1], ["button", "Gem ændringer", 2, "h"]]),
    # kræver at der er sat mindst tre standere på kortet, og at nabodata er hentet
    ("system-kort", "admin", "/system/kort", PC, "document.getElementById('havnekort').style.width = '46%';", None,
     [["button", "Hent nabodata", 1], [".punkt.sat:not(.antenne)", "", 2], [".punkt.forslag", "", 3], [".punkt.antenne", "", 4]]),
    ("system-database", "admin", "/system/database", PC, STI, [[".kort h2", "Backup"], [".kort p.muted", "Gendannelse"]],
     [[".kort .besked", "", 1], ["button", "Lav backup nu", 2], ["table a", "", 3]]),
    # kræver testsystemet startet med BACKUP_RCLONE_REMOTE=krypt: og en "Backup kopieret til"-linje i loggen
    ("system-database-sky", "admin", "/system/database", PC, STI, [[".kort h2", "Backup"], [".kort .besked", ""], ["button", "Kopiér til skyen nu"]],
     [[".kort .besked", "", 1], ["button", "Kopiér til skyen nu", 2, "h"]]),
    ("system-database-roed", "admin", "/system/database", PC, STI, [[".kort h2", "Backup"], [".kort .besked", ""]],
     [[".kort .besked", "", 1]]),
    ("system-database-nulstil", "admin", "/system/database", PC, "", [[".kort", "Nulstil fejlmålt forbrug"]], []),
    ("system-indstillinger", "admin", "/system/indstillinger", PC, "", [[".kort", "Mails – fælles opsætning"]],
     [["input[name=ekstra_kontor_emails]", "", 1], ["input[name=bestyrelse_emails]", "", 2],
      ["input[name=mail_time]", "", 3]]),
    ("system-grupper", "admin", "/system/indstillinger", PC, "", [[".kort", "Forbrugsgrupper og afregningsmåneder"]],
     [["button", "Gem forbrugsgrupper", 1]]),
    ("system-debug", "admin", "/system/debug", PC, "", None, [[".kort", "Tilføj simuleret forbrug", 1]]),
]


def main(kun=None):
    os.makedirs(MAPPE, exist_ok=True)
    e = Edge(os.path.join(tempfile.gettempdir(), "elmaaler-manual-edge"))
    logget_ind = "?"          # ukendt: ryd altid cookies før første billede
    try:
        for navn, bruger, url, (w, h, mobil), forbered, klip, mk in BILLEDER:
            if kun and navn not in kun:
                continue
            e.størrelse(w, h, mobil)
            # billeder der slutter på "-moerk" tages med telefonens mørke tilstand
            e.kald("Emulation.setEmulatedMedia",
                   features=[{"name": "prefers-color-scheme", "value": "dark" if navn.endswith("-moerk") else "light"}])
            if bruger != logget_ind:
                e.kald("Network.clearBrowserCookies")
                if bruger:
                    e.gaa(B + "/login")
                    e.js(f"document.getElementById('email').value={json.dumps(BRUGERE[bruger])};"
                         f"document.getElementById('kode').value={json.dumps(KODE)};"
                         "document.querySelector('form').submit();")
                    time.sleep(1.5)
                logget_ind = bruger
            if url == "__hans__":
                e.gaa(B + "/kontor/brugere")
                url = e.js("Array.from(document.querySelectorAll('a')).find(a=>a.textContent.includes('Hans Hansen'))"
                           ".getAttribute('href')")
            e.gaa(B + url, vent=1.8)
            if url == "/min-side":
                # Min side: "minside-enkel..." i enkel visning, øvrige "minside-..." i avanceret visning
                oensket = "enkel" if navn.startswith("minside-enkel") else "avanceret"
                knap = e.js("(document.querySelector('.visning-skift button')||{}).value")
                nu_vist = "enkel" if knap == "avanceret" else "avanceret"
                if nu_vist != oensket:
                    e.js("document.querySelector('.visning-skift button').click()")
                    time.sleep(1.8)
            e.js(MARKER_JS)
            if callable(forbered):
                forbered = forbered(e)
            if forbered:
                e.js(f"(async () => {{ {forbered} }})()")
                time.sleep(0.4)
            fejl = e.js(f"__mk({json.dumps(mk)})")
            fil = os.path.join(MAPPE, navn + ".png")
            if klip:
                k = e.js(f"__klip({json.dumps(klip)}, 18)")
                if k["fejl"] or k["width"] <= 0:
                    print("SPRUNGET OVER – fandt ikke udsnittet:", k["fejl"], navn)
                    continue
                k.pop("fejl")
                r = e.kald("Page.captureScreenshot", format="png", captureBeyondViewport=True, clip={**k, "scale": 1})
                import base64
                with open(fil, "wb") as f:
                    f.write(base64.b64decode(r["data"]))
            else:
                e.js("window.scrollTo(0,0)")
                e.billede(fil, hel_side=False)
            print(("FEJL " + str(fejl) + " ") if fejl else "ok   ", navn)
    finally:
        e.luk()


if __name__ == "__main__":
    main(sys.argv[1:] or None)
