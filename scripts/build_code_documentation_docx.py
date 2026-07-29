#!/usr/bin/env python3
"""Erzeugt die Word-Dokumentation fuer LiveWise NRW.

Die Dokumentation wird aus diesem Skript reproduzierbar gebaut, damit sie bei
spaeteren Codeaenderungen einfach aktualisiert werden kann.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUT = PROJECT_ROOT / "docs" / "LiveWiseNRW_Code_Dokumentation.docx"


BLUE = RGBColor(46, 116, 181)
DARK_BLUE = RGBColor(31, 77, 120)
LIGHT_BLUE = "E8EEF5"
LIGHT_GRAY = "F2F4F7"


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_cell_width(cell, width_dxa: int) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_w = tc_pr.first_child_found_in("w:tcW")
    if tc_w is None:
        tc_w = OxmlElement("w:tcW")
        tc_pr.append(tc_w)
    tc_w.set(qn("w:w"), str(width_dxa))
    tc_w.set(qn("w:type"), "dxa")


def set_table_width(table, width_dxa: int = 9360) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.first_child_found_in("w:tblW")
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(width_dxa))
    tbl_w.set(qn("w:type"), "dxa")


def style_document(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.top_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)
    section.header_distance = Inches(0.492)
    section.footer_distance = Inches(0.492)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.25

    for name, size, color, before, after in [
        ("Heading 1", 16, BLUE, 18, 10),
        ("Heading 2", 13, BLUE, 14, 7),
        ("Heading 3", 12, DARK_BLUE, 10, 5),
    ]:
        style = doc.styles[name]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.color.rgb = color
        style.font.bold = True
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)


def add_title(doc: Document) -> None:
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = title.add_run("LiveWise NRW")
    run.bold = True
    run.font.size = Pt(26)
    run.font.color.rgb = DARK_BLUE

    subtitle = doc.add_paragraph()
    subtitle_run = subtitle.add_run("Code-, Daten- und Logikdokumentation")
    subtitle_run.font.size = Pt(15)
    subtitle_run.font.color.rgb = RGBColor(80, 80, 80)

    meta = doc.add_paragraph()
    meta.add_run("Stand: ").bold = True
    meta.add_run("29.07.2026 | Lokaler Streamlit-Prototyp | Datenbasis: Dashboard Release + Destatis GV-ISys 31.12.2024")

    note = doc.add_table(rows=1, cols=1)
    set_table_width(note)
    cell = note.cell(0, 0)
    set_cell_shading(cell, LIGHT_BLUE)
    p = cell.paragraphs[0]
    p.add_run("Kurzfassung: ").bold = True
    p.add_run(
        "Die App berechnet aus Basiskennzahlen feste kommunale Scores und daraus mit Nutzerpraeferenzen "
        "ein personalisiertes Top-10-Ranking. Die Detailansicht zeigt bewusst die festen Daten, nicht die "
        "Praeferenzgewichtung."
    )


def add_bullet(doc: Document, text: str) -> None:
    doc.add_paragraph(text, style="List Bullet")


def add_number(doc: Document, text: str) -> None:
    doc.add_paragraph(text, style="List Number")


def keep_table_row_together(row) -> None:
    """Verhindert, dass eine Tabellenzeile auf zwei Seiten geteilt wird."""

    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:cantSplit"))


def repeat_table_header(row) -> None:
    """Wiederholt die Kopfzeile, wenn eine Tabelle auf die Folgeseite laeuft."""

    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def add_table(doc: Document, headers: list[str], rows: list[list[str]], widths: list[int] | None = None) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    set_table_width(table)
    repeat_table_header(table.rows[0])
    keep_table_row_together(table.rows[0])
    for idx, header in enumerate(headers):
        cell = table.rows[0].cells[idx]
        set_cell_shading(cell, LIGHT_BLUE)
        cell.paragraphs[0].add_run(header).bold = True
        if widths:
            set_cell_width(cell, widths[idx])
    for row in rows:
        cells = table.add_row().cells
        for idx, value in enumerate(row):
            cells[idx].text = value
            if widths:
                set_cell_width(cells[idx], widths[idx])
        keep_table_row_together(table.rows[-1])


def build() -> None:
    doc = Document()
    doc.core_properties.title = "LiveWise NRW: Code-, Daten- und Logikdokumentation"
    doc.core_properties.subject = "Technische Dokumentation des Dashboard-Prototyps"
    doc.core_properties.creator = ""
    doc.core_properties.last_modified_by = ""
    doc.core_properties.comments = ""
    doc.core_properties.keywords = ""
    style_document(doc)
    add_title(doc)

    doc.add_heading("1. Ziel und Grundprinzip", level=1)
    doc.add_paragraph(
        "LiveWise NRW ist ein Dashboard-Prototyp, der Kommunen in Nordrhein-Westfalen anhand von "
        "Standortfaktoren vergleichbar macht. Die Nutzerinnen und Nutzer vergeben links im Dashboard "
        "Praeferenzen von 1 bis 10. Diese Praeferenzen sind keine Stadtbewertungen, sondern Gewichtungen."
    )
    doc.add_paragraph(
        "Die Detailansicht ist bewusst davon getrennt: Dort werden feste kommunale Basisdaten und feste "
        "Scores gezeigt, damit nachvollziehbar bleibt, warum eine Kommune in der Top-10-Liste erscheint."
    )

    doc.add_heading("2. Projektstruktur", level=1)
    add_table(
        doc,
        ["Pfad", "Bedeutung"],
        [
            ["app.py", "Minimaler Einstiegspunkt. Startet die Streamlit-App aus dashboard_app/app.py."],
            ["dashboard_app/app.py", "Oberflaeche: Sidebar, Karte, Top 10, Detailansicht und Tabellen."],
            ["dashboard_app/scoring.py", "Berechnet Indikator-, Dimensions- und Gesamtscores aus Rohwerten."],
            ["dashboard_app/neighborhood.py", "Berechnet den Nachbarschaftseinfluss aus Distanzbeziehungen."],
            ["dashboard_app/config.py", "Zentrale Texte, Standardpraeferenzen, Pfade und Kategorie-Erklaerungen."],
            ["dashboard_app/data_loader.py", "Laedt CSV-Daten und bevorzugt die ergaenzten Einwohnerzahlen."],
            ["scripts/update_population_from_destatis.py", "Liest Destatis GV-ISys und ergaenzt Einwohnerzahlen 2024."],
            ["tests/", "Automatisierte Tests fuer Daten-, Score- und Nachbarschaftslogik."],
            ["docs/CODEDOKUMENTATION.md", "Markdown-Dokumentation fuer schnelle Einsicht im Repository."],
            ["docs/LiveWiseNRW_Code_Dokumentation.docx", "Diese Word-Dokumentation."],
        ],
        [2600, 6760],
    )

    doc.add_heading("3. Wie ihr Formulierungen selbst aendert", level=1)
    doc.add_paragraph("Die wichtigsten Texte sind bewusst an wenigen Stellen gebuendelt.")
    add_table(
        doc,
        ["Was soll geaendert werden?", "Datei", "Stelle"],
        [
            ["Info-Text an einem Praeferenz-Slider", "dashboard_app/config.py", "DIMENSION_DESCRIPTIONS"],
            ["Standardwert eines Sliders", "dashboard_app/config.py", "DEFAULT_PREFERENCES"],
            ["Ueberschrift oder Hinweistext im Dashboard", "dashboard_app/app.py", "st.title, st.caption, st.subheader"],
            ["Farben der Scoreklassen", "dashboard_app/config.py", "SCORE_CLASS_COLORS"],
            ["Start- und Installationshinweise", "README.md", "Abschnitt Lokaler Start"],
            ["Fachliche Erklaerungen", "docs/CODEDOKUMENTATION.md", "jeweiliger Abschnitt"],
        ],
        [2700, 2500, 4160],
    )
    doc.add_paragraph(
        "Empfehlung: Erst config.py pruefen. Dort liegen die meisten Formulierungen, die ohne Programmierlogik "
        "geaendert werden koennen. Danach die App neu starten."
    )

    doc.add_heading("4. Datenbasis", level=1)
    add_table(
        doc,
        ["Datei", "Inhalt"],
        [
            ["dashboard_indikatoren_long_v2.csv", "Rohwerte je Kommune und Kennzahl. Das ist die wichtigste Berechnungsgrundlage."],
            ["finale_indikatorliste_v2.csv", "Beschreibung je Indikator, inklusive Richtung: hoher Wert gut oder schlecht."],
            ["kommune_nachbarschaft_distanzen.csv", "Nachbarschaften bis 30 km mit Distanzgewichten."],
            ["kommunen_basisdaten_2024.csv", "Einwohnerzahlen und Flaeche aus Destatis GV-ISys, Stichtag 31.12.2024."],
            ["dashboard_kommunen_final_mit_nachbarschaft.csv", "Kommunenuebersicht mit Koordinaten und aktualisierten Einwohnerzahlen."],
        ],
        [3300, 6060],
    )
    doc.add_paragraph(
        "Die Einwohnerzahlen wurden ergaenzt, weil sie fuer relative Kennzahlen wie Schulen je 10.000 Einwohner "
        "oder Arbeitslose je 1.000 Einwohner zentral sind. Quelle ist das Statistische Bundesamt (Destatis), "
        "Gemeindeverzeichnis GV-ISys, Stichtag 31.12.2024."
    )

    doc.add_heading("5. Datenfluss im Tool", level=1)
    for step in [
        "CSV-Dateien werden geladen.",
        "Rohwerte werden je Indikator auf eine Skala von 1 bis 100 normiert.",
        "Bei Indikatoren, bei denen niedrige Werte besser sind, wird die Skala umgedreht.",
        "Der Datenqualitaetsfaktor wird angewendet.",
        "Mehrere Indikatoren werden zu einem Dimensionsscore zusammengefasst.",
        "Fehlende Dimensionen werden fuer das Ranking neutral mit dem NRW-Durchschnitt ergaenzt.",
        "Optional wird ein Nachbarschaftsscore beigemischt.",
        "Die Nutzerpraeferenzen von 1 bis 10 erzeugen den personalisierten Gesamtscore.",
        "Optional wird das Ranking nach Kommunengroesse gefiltert und innerhalb der Gruppe neu nummeriert.",
        "Die Top-10-Karte und die Rankingliste zeigen den personalisierten Score.",
        "Die Detailansicht zeigt feste Basisdaten und feste Scores.",
    ]:
        add_number(doc, step)

    doc.add_heading("6. Score-Algorithmen", level=1)
    doc.add_heading("6.1 Normierung je Indikator", level=2)
    doc.add_paragraph(
        "Jeder Indikator wird separat verglichen. Eine Arbeitslosenquote wird also nur mit anderen "
        "Arbeitslosenquoten verglichen, nicht mit Schulen oder Aerzten."
    )
    add_table(
        doc,
        ["Element", "Logik"],
        [
            ["Untere Grenze", "5%-Quantil des jeweiligen Indikators."],
            ["Obere Grenze", "95%-Quantil des jeweiligen Indikators."],
            ["Dominanter Wert", "Wenn mindestens 50% der Kommunen denselben Wert besitzen, nutzt die App Minimum und Maximum."],
            ["Formel", "(Rohwert - untere Grenze) / (obere Grenze - untere Grenze) * 100."],
            ["Ausreisser", "Werte unter/ueber den Grenzen werden begrenzt."],
            ["Darstellung", "Die App verwendet 1 bis 100 statt 0 bis 100, damit ein schlechtester Randwert nicht wie 'nicht vorhanden' wirkt."],
        ],
        [2200, 7160],
    )

    doc.add_heading("6.2 Richtung eines Indikators", level=2)
    doc.add_paragraph(
        "In finale_indikatorliste_v2.csv steht in higher_is_better, ob ein hoher Wert gut ist. "
        "Bei Arbeitslosigkeit oder Polizeifaellen ist ein niedriger Wert besser. Dann rechnet die App: 100 - Score."
    )

    doc.add_heading("6.3 Datenqualitaet", level=2)
    doc.add_paragraph(
        "Nicht jeder Wert ist gleich belastbar. Direkte kommunale Werte zaehlen staerker als vererbte Kreis- "
        "oder Kontextwerte. Deshalb wird der Indikator-Score mit einem Qualitaetsfaktor multipliziert."
    )
    add_table(
        doc,
        ["Beispiel", "Interpretation"],
        [
            ["Faktor 1.0", "Direkter kommunaler Wert, zaehlt voll."],
            ["Faktor 0.8", "Abgeleiteter kommunaler Wert, zaehlt leicht reduziert."],
            ["Faktor 0.6", "Kreis- oder Regionswert, auf Kommunen vererbt."],
            ["Faktor 0.5", "Polizei-/Stations-/historischer Kontextwert."],
        ],
        [2200, 7160],
    )

    doc.add_heading("6.4 Dimensionsscore", level=2)
    doc.add_paragraph(
        "Eine Dimension besteht aus mehreren Kennzahlen. Bildung kann zum Beispiel Schulen, Kitas, Kita-Plaetze, "
        "Hochschulen und Forschungseinrichtungen enthalten. Der Dimensionsscore ist der Durchschnitt der "
        "qualitaetsgewichteten Indikator-Scores."
    )

    doc.add_heading("6.5 Fehlende Werte und Kontext", level=2)
    doc.add_paragraph(
        "In der Detailansicht werden fehlende kommunale Werte nicht erfunden. Fuer das Ranking braucht die App "
        "aber eine vergleichbare Struktur. Deshalb werden fehlende Dimensionswerte dort neutral mit dem "
        "NRW-Durchschnitt der Dimension ergaenzt. Diese Ergaenzung wird als Kontext behandelt, nicht als harter Stadtwert."
    )

    doc.add_heading("6.6 Nachbarschaftslogik", level=2)
    add_table(
        doc,
        ["Distanzklasse", "Entfernung", "Gewicht"],
        [["nah", "0-10 km", "1.0"], ["mittel", "10-20 km", "0.5"], ["erweitert", "20-30 km", "0.25"]],
        [2600, 3300, 3460],
    )
    doc.add_paragraph(
        "Der Nachbarschaftsscore ist ein gewichteter Durchschnitt der Scores von Nachbarkommunen. "
        "Bei 20% Nachbarschaftseinfluss gilt: kombinierter Score = 80% eigener Score + 20% Nachbarschaftsscore. "
        "Diese Logik nutzt Luftlinie, keine Fahrzeit."
    )

    doc.add_heading("6.7 Gesamtscore", level=2)
    doc.add_paragraph(
        "Der Gesamtscore ist ein gewichteter Durchschnitt der Dimensionsscores. Die Gewichte sind die Slider-Werte "
        "von 1 bis 10. Formel: Summe(Dimensionsscore * Praeferenz) / Summe(Praeferenzen)."
    )

    doc.add_heading("7. UI-Entscheidungen", level=1)
    add_bullet(doc, "Die Karte zeigt nur die Top 10, damit nicht alle 396 Kommunen gleichzeitig unuebersichtlich erscheinen.")
    add_bullet(doc, "Der Kommunengroessenfilter grenzt nur die Vergleichsgruppe ein; die Scores selbst bleiben unveraendert.")
    add_bullet(doc, "Ein Klick auf einen Kartenpunkt oder Top-10-Eintrag setzt die Detailansicht.")
    add_bullet(doc, "Die Detailansicht zeigt feste Basisdaten, damit Nutzerinnen und Nutzer das Ranking nachvollziehen koennen.")
    add_bullet(doc, "Die zusaetzliche Dimensionsuebersicht im Basisdatenbereich wurde entfernt, weil die Kennzahlentabelle relevanter ist.")
    add_bullet(doc, "Bei Detaildiagrammen bleiben nur Fullscreen und PNG-Download sinnvoll sichtbar; Zoom/Pan/Select-Buttons wurden reduziert.")
    add_bullet(doc, "Info-Hinweise an den Slidern erklaeren, welche Kennzahlen hinter der Kategorie stehen.")

    doc.add_heading("8. Bekannte Grenzen", level=1)
    add_bullet(doc, "Einige Dimensionen beruhen auf Kontextwerten, nicht auf direkt kommunalscharfen Daten.")
    add_bullet(doc, "Sicherheit ist aktuell ein historischer Polizei-/Kreiskontext, keine aktuelle subjektive Sicherheitsmessung.")
    add_bullet(doc, "Umwelt ist nur dort stark, wo passende Stationen oder Kontextwerte vorliegen.")
    add_bullet(doc, "Nachbarschaft ist Luftlinie und ersetzt keine Fahrzeit- oder Routinganalyse.")
    add_bullet(doc, "Der Prototyp liest CSV-Dateien lokal; ein Produktivsystem sollte Datenpipelines und Validierung automatisieren.")

    doc.add_heading("9. Lokaler Start und Pflege", level=1)
    add_table(
        doc,
        ["Aufgabe", "Befehl"],
        [
            ["App starten", "streamlit run app.py"],
            ["macOS-Startskript", "./start_mac.sh"],
            ["Einwohnerzahlen aktualisieren", "python scripts/update_population_from_destatis.py"],
            ["Tests ausfuehren", "python -m unittest discover -s tests -v"],
            ["Abhaengigkeiten installieren", "pip install -r requirements.txt"],
        ],
        [2800, 6560],
    )

    doc.add_heading("10. Entscheidungslogik in einem Satz", level=1)
    doc.add_paragraph(
        "Das Tool trennt personalisierte Auswahl und sachliche Erklaerung: Oben wird nach Praeferenzen gerankt, "
        "unten wird mit festen Kennzahlen erklaert, warum eine Kommune im Ranking steht."
    )

    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = "LiveWise NRW - Code- und Logikdokumentation"
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT)
    print(OUT)


if __name__ == "__main__":
    build()
