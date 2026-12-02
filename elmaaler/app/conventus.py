"""Liste til havnekontoret: hvem skal i hvilken betalingsgruppe i Conventus for en måned.

Havnekontoret har oprettet en betalingsgruppe i Conventus for hver forbrugsgruppe med pris (0 kr-gruppen
bruges ikke). Hver måned tilføjes de brugere, der står i hver gruppe, og der sendes til Betalingsservice.
Afregningen er pr. måler/tildeling – har en bruger flere målere i samme gruppe, står antallet på linjen.
"""
import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from . import db, forbrug
from .tid import maaned_navn


def grupper(maaned):
    """[{nr, label, pris, brugere: [{navn, email, telefon, baade, maalere, kwh, antal, beloeb}], beloeb}] – kun grupper med pris > 0."""
    rows, laast = forbrug.maanedsopgoerelse(maaned)
    with db.db() as c:
        tlf = {r["id"]: r["telefon"] or "" for r in c.execute("SELECT id, telefon FROM brugere")}
    ud = {k["nr"]: {"nr": k["nr"], "label": k["label"], "pris": k["pris"], "brugere": {}}
          for k in forbrug.kategorier() if k["pris"]}
    for r in rows:
        if r["bruger_id"] is None or not r["pris"] or r["gruppe"] not in ud:
            continue
        b = ud[r["gruppe"]]["brugere"].setdefault(r["bruger_id"], {
            "navn": r["navn"], "email": r["email"], "telefon": tlf.get(r["bruger_id"], ""),
            "baade": [], "maalere": [], "kwh": 0.0, "antal": 0, "beloeb": 0.0})
        if r["baad"] and r["baad"] not in b["baade"]:
            b["baade"].append(r["baad"])
        b["maalere"].append(f"{r['maaler_id']:03d}")
        b["kwh"] += r["kwh"]
        b["antal"] += 1
        b["beloeb"] += r["pris"]
    for g in ud.values():
        g["brugere"] = list(g["brugere"].values())      # allerede sorteret efter navn (maanedsopgoerelse)
        g["beloeb"] = sum(b["beloeb"] for b in g["brugere"])
    return list(ud.values()), laast


def xlsx(maaned):
    """Ét ark pr. betalingsgruppe (navn, email, telefon, båd, måler, kWh, antal, beløb)."""
    gr, laast = grupper(maaned)
    wb = Workbook()
    wb.remove(wb.active)
    hoved = ["Navn", "Email", "Telefon", "Båd", "Måler", "kWh", "Antal", "Beløb (kr)"]
    bredder = [28, 32, 13, 20, 10, 9, 7, 11]
    for g in gr:
        ws = wb.create_sheet(f"{g['pris']:g} kr"[:31])
        ws.append([f"{maaned_navn(maaned)} – gruppe {g['label']} – {g['pris']:g} kr"
                   + ("" if laast else " (foreløbig, måneden er ikke låst)")])
        ws["A1"].font = Font(bold=True, size=12)
        ws.append(hoved)
        for i, br in enumerate(bredder, start=1):
            celle = ws.cell(row=2, column=i)
            celle.font = Font(bold=True, color="FFFFFF")
            celle.fill = PatternFill("solid", fgColor="0B3A5B")
            ws.column_dimensions[celle.column_letter].width = br
        for b in g["brugere"]:
            ws.append([b["navn"], b["email"], b["telefon"], ", ".join(b["baade"]), ", ".join(b["maalere"]),
                       round(b["kwh"]), b["antal"], b["beloeb"]])
            ws.cell(row=ws.max_row, column=3).number_format = "@"
        ws.append([f"I alt: {len(g['brugere'])} brugere", None, None, None, None, None,
                   sum(b["antal"] for b in g["brugere"]), g["beloeb"]])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        ws.freeze_panes = "A3"
    if not gr:
        wb.create_sheet("Ingen grupper").append(["Ingen forbrugsgrupper med pris."])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
