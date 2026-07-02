"""Datenzugriff fuer das Dashboard.

Dieses Modul liest nur Dateien ein und fuehrt kleine technische Bereinigungen
durch, zum Beispiel Zahlenspalten in echte Zahlen umwandeln. Die fachliche
Score-Logik steht bewusst nicht hier, sondern in `scoring.py`.
"""

from __future__ import annotations

from functools import lru_cache

import pandas as pd

from dashboard_app import config


def _read_csv(path) -> pd.DataFrame:
    """CSV-Datei mit einheitlicher Behandlung von Gemeindeschluesseln laden."""

    return pd.read_csv(path, dtype={"gemeindeschluessel": str})


@lru_cache(maxsize=1)
def load_indicator_values() -> pd.DataFrame:
    """Laedt alle kommunalen Indikatorwerte im Long-Format.

    Jede Zeile beschreibt einen Indikator fuer eine Kommune, zum Beispiel
    "Arbeitslosenquote in Dortmund" oder "Kitas je 10.000 Einwohner in Essen".
    Die Spalte `rohwert` ist die zentrale Basis fuer die dynamische
    Score-Berechnung.
    """

    values = _read_csv(config.INDICATOR_VALUES_FILE)
    if config.COMMUNE_BASE_FILE.exists():
        base = _read_csv(config.COMMUNE_BASE_FILE)
        if "einwohnerzahl_2024" in base.columns:
            base = base[["gemeindeschluessel", "einwohnerzahl_2024"]].copy()
            base["einwohnerzahl_2024"] = pd.to_numeric(base["einwohnerzahl_2024"], errors="coerce")
            values = values.merge(base, on="gemeindeschluessel", how="left")
            values["einwohnerzahl"] = values["einwohnerzahl_2024"]
    values["rohwert_numeric"] = pd.to_numeric(values["rohwert"], errors="coerce")
    values["qualitaetsfaktor"] = pd.to_numeric(values.get("qualitaetsfaktor"), errors="coerce").fillna(1.0)
    return values


@lru_cache(maxsize=1)
def load_indicator_catalog() -> pd.DataFrame:
    """Laedt den fachlichen Indikatorenkatalog.

    Der Katalog erklaert unter anderem, ob ein hoher Rohwert gut oder schlecht
    ist. Beispiel: Viele Schulen sind gut, eine hohe Arbeitslosenquote ist
    schlecht.
    """

    return pd.read_csv(config.INDICATOR_CATALOG_FILE)


@lru_cache(maxsize=1)
def load_communes() -> pd.DataFrame:
    """Laedt die Kommunen-Grunddaten und fuegt Koordinaten hinzu."""

    communes = _read_csv(config.COMMUNE_FILE)
    coordinates = _read_csv(config.COMMUNE_COORDINATE_FILE)
    coordinate_columns = [
        "gemeindeschluessel",
        "repr_latitude",
        "repr_longitude",
        "einwohnerzahl",
    ]
    coordinates = coordinates[[column for column in coordinate_columns if column in coordinates.columns]]
    communes = communes.merge(coordinates, on="gemeindeschluessel", how="left")

    # Die aktuelle Einwohnerzahl kommt bevorzugt aus der offiziellen
    # Destatis-GV-ISys-Ergaenzungsdatei. Dadurch bleibt die Anzeige vollstaendig,
    # auch wenn im urspruenglichen Dashboard-Export einzelne Werte fehlten.
    if config.COMMUNE_BASE_FILE.exists():
        base = _read_csv(config.COMMUNE_BASE_FILE)
        base = base[["gemeindeschluessel", "einwohnerzahl_2024"]]
        base["einwohnerzahl_2024"] = pd.to_numeric(base["einwohnerzahl_2024"], errors="coerce")
        communes = communes.merge(base, on="gemeindeschluessel", how="left")
        communes["einwohnerzahl"] = communes["einwohnerzahl_2024"].combine_first(communes.get("einwohnerzahl"))
        communes = communes.drop(columns=["einwohnerzahl_2024"])

    for column in ["repr_latitude", "repr_longitude", "einwohnerzahl"]:
        if column in communes.columns:
            communes[column] = pd.to_numeric(communes[column], errors="coerce")
    return communes


@lru_cache(maxsize=1)
def load_neighbor_distances() -> pd.DataFrame:
    """Laedt Nachbarschaftsbeziehungen zwischen Kommunen.

    Die Datei enthaelt keine fertigen Nachbarschaftsscores, sondern nur
    Distanzbeziehungen und Distanzgewichte. Die Scores werden daraus in
    `neighborhood.py` neu berechnet.
    """

    distances = pd.read_csv(
        config.NEIGHBOR_DISTANCE_FILE,
        dtype={"gemeindeschluessel_basis": str, "gemeindeschluessel_nachbar": str},
    )
    distances["distanzgewicht"] = pd.to_numeric(distances["distanzgewicht"], errors="coerce").fillna(0)
    distances["distanz_km"] = pd.to_numeric(distances["distanz_km"], errors="coerce")
    return distances



@lru_cache(maxsize=1)
def load_subscription_plans() -> pd.DataFrame:
    """Laedt die Produkt-/Abo-Plaene fuer den Zugangsdialog."""

    if not config.SUBSCRIPTION_PLANS_FILE.exists():
        return pd.DataFrame(
            [
                {
                    "plan_id": "private_demo",
                    "plan_name": "Private Demo",
                    "target_user_type": "private",
                    "monthly_price_eur": 0,
                    "included_seats": 1,
                    "requires_subscription": 0,
                    "description": "Kostenfreie Projektdemo.",
                }
            ]
        )
    return pd.read_csv(config.SUBSCRIPTION_PLANS_FILE)
