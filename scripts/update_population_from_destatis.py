#!/usr/bin/env python3
"""Ergaenzt aktuelle Einwohnerzahlen aus dem Destatis-Gemeindeverzeichnis.

Quelle:
Statistisches Bundesamt (Destatis), Regionales
Gemeindeverzeichnis-Informationssystem GV-ISys,
"Alle politisch selbständigen Gemeinden mit ausgewählten Merkmalen am
31.12.2024".

Warum dieses Skript existiert:
Im urspruenglichen Dashboard-Export fehlen bei einigen Kommunen Einwohnerzahlen.
Fuer eine verstaendliche Detailansicht und spaetere relative Kennzahlen sollen
alle 396 NRW-Kommunen eine aktuelle amtliche Einwohnerzahl haben.

Das Skript arbeitet bewusst transparent:
- Es liest die heruntergeladene Excel-Datei.
- Es filtert auf NRW-Gemeindezeilen.
- Es bildet den amtlichen Gemeindeschluessel.
- Es schreibt eine saubere CSV fuer die App.
- Es aktualisiert die Einwohnerzahl im bestehenden Dashboard-Export, ohne
  andere Spalten zu veraendern.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_XLSX = PROJECT_ROOT / "data" / "external" / "destatis_gvisys" / "31122024_Auszug_GV.xlsx"
DASHBOARD_DIR = PROJECT_ROOT / "data" / "processed" / "dashboard_release"
COMMUNE_EXPORT = DASHBOARD_DIR / "dashboard_kommunen_final_mit_nachbarschaft.csv"
OUTPUT_BASIS = DASHBOARD_DIR / "kommunen_basisdaten_2024.csv"
OUTPUT_METADATA = DASHBOARD_DIR / "kommunen_basisdaten_2024.metadata.json"


def _as_code(value: object, width: int) -> str:
    """Formatiert Excel-Zahlen wie 5 oder 11 als feste AGS-Codebestandteile."""

    if pd.isna(value):
        return "".zfill(width)
    return str(int(value)).zfill(width)


def load_destatis_population() -> pd.DataFrame:
    """Liest die Destatis-Datei und gibt NRW-Gemeinden zurueck."""

    raw = pd.read_excel(
        SOURCE_XLSX,
        sheet_name="Onlineprodukt_Gemeinden31122024",
        header=None,
        skiprows=6,
    )

    # Spaltenpositionen aus der Destatis-Datei:
    # 0 Satzart, 2 Land, 3 Regierungsbezirk, 4 Kreis, 6 Gemeinde,
    # 7 Gemeindename, 8 Flaeche, 9 Einwohner insgesamt.
    rows = raw[raw[0].astype(str).str.strip() == "60"].copy()
    rows = rows[rows[2].apply(lambda value: _as_code(value, 2)) == "05"].copy()

    result = pd.DataFrame()
    result["gemeindeschluessel"] = (
        rows[2].apply(lambda value: _as_code(value, 2))
        + rows[3].apply(lambda value: _as_code(value, 1))
        + rows[4].apply(lambda value: _as_code(value, 2))
        + rows[6].apply(lambda value: _as_code(value, 3))
    )
    result["kommune_destatis"] = rows[7].astype(str)
    result["einwohnerzahl_2024"] = pd.to_numeric(rows[9], errors="coerce").astype("Int64")
    result["flaeche_km2_2024"] = pd.to_numeric(rows[8], errors="coerce")
    result["quelle"] = "Destatis GV-ISys"
    result["stichtag"] = "31.12.2024"
    return result.sort_values("gemeindeschluessel")


def main() -> None:
    population = load_destatis_population()
    dashboard = pd.read_csv(COMMUNE_EXPORT, dtype={"gemeindeschluessel": str})

    merged = dashboard[["gemeindeschluessel", "kommune", "kreis_region", "repr_latitude", "repr_longitude"]].merge(
        population,
        on="gemeindeschluessel",
        how="left",
    )

    missing = merged[merged["einwohnerzahl_2024"].isna()]
    if not missing.empty:
        raise SystemExit(
            "Keine Destatis-Einwohnerzahl fuer folgende Kommunen gefunden:\n"
            + missing[["gemeindeschluessel", "kommune"]].to_string(index=False)
        )

    merged.to_csv(OUTPUT_BASIS, index=False)

    # Bestehenden Dashboard-Export ergaenzen, damit auch direkte Inspektion der
    # CSV keine fehlenden Einwohnerzahlen mehr zeigt.
    updated = dashboard.drop(columns=["einwohnerzahl"], errors="ignore").merge(
        merged[["gemeindeschluessel", "einwohnerzahl_2024"]],
        on="gemeindeschluessel",
        how="left",
    )
    insert_at = 4 if "kreis_region" in updated.columns else 1
    population_values = updated.pop("einwohnerzahl_2024")
    updated.insert(insert_at, "einwohnerzahl", population_values)
    updated.to_csv(COMMUNE_EXPORT, index=False)

    OUTPUT_METADATA.write_text(
        "{\n"
        '  "quelle": "Statistisches Bundesamt (Destatis), GV-ISys",\n'
        '  "titel": "Alle politisch selbständigen Gemeinden mit ausgewählten Merkmalen am 31.12.2024",\n'
        '  "stichtag": "31.12.2024",\n'
        '  "download_url": "https://www.destatis.de/DE/Themen/Laender-Regionen/Regionales/Gemeindeverzeichnis/Administrativ/Archiv/GVAuszugJ/31122024_Auszug_GV.html",\n'
        f'  "nrw_kommunen": {len(merged)},\n'
        f'  "fehlende_einwohnerzahlen": {int(merged["einwohnerzahl_2024"].isna().sum())}\n'
        "}\n",
        encoding="utf-8",
    )

    print(f"Geschrieben: {OUTPUT_BASIS}")
    print(f"Aktualisiert: {COMMUNE_EXPORT}")
    print(f"NRW-Kommunen: {len(merged)}")
    print("Fehlende Einwohnerzahlen: 0")


if __name__ == "__main__":
    main()
