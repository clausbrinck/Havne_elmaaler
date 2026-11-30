"""Brugerliste som Excel (.xlsx): eksport fra Brugere-siden og indlæsning ved import.

Arket kan rettes i Excel og importeres igen (Brugere → Importér). Kolonnerne id og tildeling fortæller
importen, hvilken bruger og hvilken måler-tildeling linjen hører til – de må ikke rettes.
"""
import io
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

ARK = "Brugere"
# (kolonnenavn, bredde, type) – type: tal, tekst, dato, info (kun til orientering, læses ikke ved import)
KOLONNER = [
    ("id", 7, "fast"), ("tildeling", 9, "fast"), ("maaler", 8, "tal"), ("placering", 10, "tekst"),
    ("email", 32, "tekst"), ("navn", 26, "tekst"), ("baad", 18, "tekst"), ("telefon", 13, "tekst"),
    ("start_dato", 12, "dato"), ("slut_dato", 12, "dato"), ("rolle", 10, "tekst"), ("aktiv", 7, "tekst"),
    ("status", 20, "info"), ("sidste_login", 17, "info"),
]
VEJLEDNING = [
    "Sådan bruges arket",
    "",
    "Ret direkte i arket »Brugere«, gem filen (som .xlsx) og indlæs den under Brugere → Importér fra CSV/Excel.",
    "Importen viser først en liste over, hvad der vil blive ændret – intet gemmes, før du trykker »Gennemfør import«.",
    "",
    "Hver linje er én måler hos en bruger. En bruger med flere målere/både står på flere linjer.",
    "Brugere uden måler står på én linje med tom maaler.",
    "",
    "Grå kolonner:",
    "  id og tildeling – må ikke rettes. De fortæller importen, hvilken bruger og hvilken måler linjen hører til.",
    "  status og sidste_login – kun til orientering, de læses ikke ved import.",
    "",
    "Det kan du rette:",
    "  navn, email, telefon – rettes på brugeren (står brugeren på flere linjer, er det nok at rette én af dem).",
    "  baad – båden på netop den måler.",
    "  maaler – flytter brugeren til en anden måler pr. i dag (eller pr. start_dato, hvis du også retter den).",
    "  slut_dato – skriv en dato for at fjerne måleren fra brugeren pr. den dato (historik bevares).",
    "  rolle – bruger, kontor eller admin (kun systemadministratoren kan give/ændre admin).",
    "  aktiv – ja eller nej.",
    "  placering – stander/udtag (kun når en systemadministrator importerer).",
    "",
    "Ny bruger eller ny måler: tilføj en linje med tom id og tildeling, og udfyld email (og evt. maaler, navn, baad,",
    "start_dato). Har brugeren allerede en måler, så skriv brugerens email på den nye linje.",
    "",
    "Sletter du en linje i arket, sker der ingenting – brugere og målere fjernes kun med slut_dato eller på websiden.",
]

_HOVED = PatternFill("solid", fgColor="0B3A5B")
_GRAA = PatternFill("solid", fgColor="E6E6E6")


def skriv(rows, udskrevet=""):
    """rows: dicts med nøglerne i KOLONNER (datoer som ÅÅÅÅ-MM-DD-tekst). Returnerer .xlsx som bytes."""
    wb = Workbook()
    ws = wb.active
    ws.title = ARK
    ws.append([k for k, _, _ in KOLONNER])
    for i, (navn, bredde, typ) in enumerate(KOLONNER, start=1):
        celle = ws.cell(row=1, column=i)
        celle.font = Font(bold=True, color="FFFFFF")
        celle.fill = _HOVED
        ws.column_dimensions[celle.column_letter].width = bredde
    for r in rows:
        linje = []
        for navn, _, typ in KOLONNER:
            v = r.get(navn)
            if typ == "dato" and v:
                v = date.fromisoformat(v)
            linje.append(v if v not in (None, "") else None)
        ws.append(linje)
    for i, (navn, _, typ) in enumerate(KOLONNER, start=1):
        for (celle,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
            if typ == "dato":
                celle.number_format = "DD-MM-YYYY"
            elif typ in ("tekst", "info"):
                celle.number_format = "@"   # tekst, så fx telefonnumre ikke laves om til tal
            if typ in ("fast", "info"):
                celle.fill = _GRAA
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    sidste = max(ws.max_row, 2) + 300   # plads til nye linjer
    kol = {navn: ws.cell(row=1, column=i).column_letter for i, (navn, _, _) in enumerate(KOLONNER, start=1)}
    for navn, valg in (("rolle", '"bruger,kontor,admin"'), ("aktiv", '"ja,nej"')):
        dv = DataValidation(type="list", formula1=valg, allow_blank=True)
        dv.add(f"{kol[navn]}2:{kol[navn]}{sidste}")
        ws.add_data_validation(dv)

    vj = wb.create_sheet("Vejledning")
    vj.column_dimensions["A"].width = 120
    for linje in VEJLEDNING + ([""] + [f"Udtrukket {udskrevet}"] if udskrevet else []):
        vj.append([linje])
    vj["A1"].font = Font(bold=True, size=14)
    for (celle,) in vj.iter_rows():
        celle.alignment = Alignment(wrap_text=False)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _tekst(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def laes(data):
    """Læs et .xlsx-ark (arket »Brugere«, ellers det første). Returnerer [(linjenr, {kolonne: tekst})]."""
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"Filen kunne ikke læses som Excel-fil ({e}).") from e
    ws = wb[ARK] if ARK in wb.sheetnames else wb.worksheets[0]
    raekker = ws.iter_rows(values_only=True)
    hoved = [(_tekst(h)).lower() for h in next(raekker, ())]
    ud = []
    for nr, raekke in enumerate(raekker, start=2):
        r = {h: _tekst(v) for h, v in zip(hoved, raekke) if h}
        if any(r.values()):
            ud.append((nr, r))
    wb.close()
    return ud
