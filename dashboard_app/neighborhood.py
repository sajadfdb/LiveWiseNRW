"""Nachbarschaftslogik fuer LiveWise NRW.

Die Idee: Manche Faktoren enden nicht exakt an der Stadtgrenze. Wer in einer
Kommune wohnt, kann zum Beispiel Arbeitsmarkt, Gesundheitsangebote oder
Mobilitaet in Nachbarkommunen mitnutzen.

Die Logik ist bewusst einfach:
1. Nachbarn bis 30 km werden aus der Distanzdatei gelesen.
2. Jeder Nachbar bringt seinen Dimensionsscore ein.
3. Nahe Nachbarn zaehlen staerker als weiter entfernte.
4. Datenqualitaet zaehlt mit, damit Ersatz- und Kontextwerte weniger treiben.
5. Der eigene Score und der Nachbarschaftsscore werden gemischt.

Wichtig: Das ist Luftlinie, keine Fahrzeit- oder Routinglogik.
"""

from __future__ import annotations

import pandas as pd


def compute_neighbor_dimension_scores(dimension_scores: pd.DataFrame, distances: pd.DataFrame) -> pd.DataFrame:
    """Berechnet je Kommune und Dimension einen qualitaetsgewichteten Nachbarschaftsscore."""

    score_columns = ["gemeindeschluessel", "dimension", "dimensionsscore"]
    if "durchschnitt_qualitaet" in dimension_scores.columns:
        score_columns.append("durchschnitt_qualitaet")

    neighbor_scores = distances.merge(
        dimension_scores[score_columns],
        left_on="gemeindeschluessel_nachbar",
        right_on="gemeindeschluessel",
        how="left",
        suffixes=("", "_nachbar"),
    )
    neighbor_scores = neighbor_scores.dropna(subset=["dimensionsscore"]).copy()
    neighbor_scores["distanzgewicht"] = pd.to_numeric(neighbor_scores["distanzgewicht"], errors="coerce").fillna(0)
    neighbor_scores["durchschnitt_qualitaet"] = pd.to_numeric(
        neighbor_scores.get("durchschnitt_qualitaet", 1.0),
        errors="coerce",
    ).fillna(1.0).clip(lower=0, upper=1)
    neighbor_scores["effektives_gewicht"] = neighbor_scores["distanzgewicht"] * neighbor_scores["durchschnitt_qualitaet"]
    neighbor_scores = neighbor_scores[neighbor_scores["effektives_gewicht"] > 0].copy()
    neighbor_scores["gewichteter_score"] = neighbor_scores["dimensionsscore"] * neighbor_scores["effektives_gewicht"]
    neighbor_scores["gewichtete_qualitaet"] = neighbor_scores["durchschnitt_qualitaet"] * neighbor_scores["distanzgewicht"]

    grouped = neighbor_scores.groupby(["gemeindeschluessel_basis", "dimension"], as_index=False).agg(
        nachbarschaft_score=("gewichteter_score", "sum"),
        gewicht_summe=("effektives_gewicht", "sum"),
        distanzgewicht_summe=("distanzgewicht", "sum"),
        anzahl_nachbarn=("gemeindeschluessel_nachbar", "nunique"),
        durchschnittliche_distanz_km=("distanz_km", "mean"),
        nachbarschaft_qualitaet=("gewichtete_qualitaet", "sum"),
    )
    grouped["nachbarschaft_score"] = grouped["nachbarschaft_score"] / grouped["gewicht_summe"]
    grouped["nachbarschaft_qualitaet"] = grouped["nachbarschaft_qualitaet"] / grouped["distanzgewicht_summe"]
    grouped = grouped.rename(columns={"gemeindeschluessel_basis": "gemeindeschluessel"})
    grouped["nachbarschaft_score"] = grouped["nachbarschaft_score"].round(2)
    grouped["nachbarschaft_qualitaet"] = grouped["nachbarschaft_qualitaet"].round(2)
    grouped["durchschnittliche_distanz_km"] = grouped["durchschnittliche_distanz_km"].round(1)
    return grouped


def blend_own_and_neighbor_scores(
    dimension_scores: pd.DataFrame,
    neighbor_dimension_scores: pd.DataFrame,
    influence_percent: int,
) -> pd.DataFrame:
    """Mischt eigene Dimensionsscores mit Nachbarschaftsscores.

    `influence_percent` ist der maximale Anteil des Nachbarschaftswerts am
    kombinierten Dimensionsscore. Die tatsaechliche Wirkung wird mit der
    Nachbarschafts-Datenqualitaet multipliziert.

    Wenn kein eigener Score vorhanden ist, kann ein Nachbarschaftsscore als
    gekennzeichneter Kontextwert einspringen. Dadurch entstehen weniger leere
    Ranking-Dimensionen, ohne so zu tun, als sei der Wert kommunal gemessen.
    """

    influence = influence_percent / 100
    base = dimension_scores[["gemeindeschluessel", "kommune", "kreis_region"]].drop_duplicates()
    dimensions = pd.DataFrame(
        {
            "dimension": sorted(
                set(dimension_scores["dimension"].dropna()) | set(neighbor_dimension_scores["dimension"].dropna())
            )
        }
    )
    grid = base.assign(_key=1).merge(dimensions.assign(_key=1), on="_key").drop(columns="_key")

    own_columns = [
        "gemeindeschluessel",
        "dimension",
        "dimensionsscore",
        "anzahl_indikatoren",
        "durchschnitt_qualitaet",
    ]
    existing_own_columns = [column for column in own_columns if column in dimension_scores.columns]
    merged = grid.merge(
        dimension_scores[existing_own_columns],
        on=["gemeindeschluessel", "dimension"],
        how="left",
    )
    merged = merged.merge(
        neighbor_dimension_scores,
        on=["gemeindeschluessel", "dimension"],
        how="left",
    )

    merged["eigener_dimensionsscore"] = merged["dimensionsscore"]
    merged["durchschnitt_qualitaet"] = pd.to_numeric(
        merged.get("durchschnitt_qualitaet", 1.0),
        errors="coerce",
    )
    merged["nachbarschaft_qualitaet"] = pd.to_numeric(
        merged.get("nachbarschaft_qualitaet", 0.0),
        errors="coerce",
    ).fillna(0.0).clip(lower=0, upper=1)

    has_own = merged["eigener_dimensionsscore"].notna()
    has_neighbor = merged["nachbarschaft_score"].notna()
    blended = has_own & has_neighbor
    neighbor_only = ~has_own & has_neighbor

    effective_influence = (influence * merged["nachbarschaft_qualitaet"]).clip(lower=0, upper=influence)
    merged.loc[blended, "dimensionsscore"] = (
        merged.loc[blended, "eigener_dimensionsscore"] * (1 - effective_influence.loc[blended])
        + merged.loc[blended, "nachbarschaft_score"] * effective_influence.loc[blended]
    )
    merged.loc[blended, "durchschnitt_qualitaet"] = (
        merged.loc[blended, "durchschnitt_qualitaet"].fillna(1.0) * (1 - effective_influence.loc[blended])
        + merged.loc[blended, "nachbarschaft_qualitaet"] * effective_influence.loc[blended]
    )

    merged.loc[neighbor_only, "dimensionsscore"] = merged.loc[neighbor_only, "nachbarschaft_score"]
    merged.loc[neighbor_only, "durchschnitt_qualitaet"] = merged.loc[neighbor_only, "nachbarschaft_qualitaet"] * 0.8
    merged.loc[neighbor_only, "anzahl_indikatoren"] = 0

    merged["scorequelle"] = "eigener Kommunal-/Kontextwert"
    merged.loc[blended, "scorequelle"] = "eigener Wert plus Nachbarschaft"
    merged.loc[neighbor_only, "scorequelle"] = "nur Nachbarschaftskontext"

    merged["dimensionsscore"] = pd.to_numeric(merged["dimensionsscore"], errors="coerce").round(2)
    merged["durchschnitt_qualitaet"] = pd.to_numeric(merged["durchschnitt_qualitaet"], errors="coerce").round(2)
    return merged
