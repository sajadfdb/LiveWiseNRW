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
    communes = _read_csv(config.COMMUNE_FILE)[["gemeindeschluessel", "einwohnerzahl"]].copy()
    communes["einwohnerzahl"] = pd.to_numeric(communes["einwohnerzahl"], errors="coerce")
    values = values.merge(communes, on="gemeindeschluessel", how="left")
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
    """Laedt Namen, Regionen, Koordinaten und Einwohnerzahlen der Kommunen."""

    communes = _read_csv(config.COMMUNE_FILE)
    for column in ["repr_latitude", "repr_longitude", "einwohnerzahl"]:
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

    return pd.read_csv(config.SUBSCRIPTION_PLANS_FILE)
