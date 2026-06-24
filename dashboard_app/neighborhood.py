"""Nachbarschaftslogik fuer LiveWise NRW.

Die Idee: Manche Faktoren enden nicht exakt an der Stadtgrenze. Wer in einer
Kommune wohnt, kann zum Beispiel Arbeitsmarkt, Gesundheitsangebote oder
Mobilitaet in Nachbarkommunen mitnutzen.

Die Logik ist bewusst einfach:
1. Nachbarn bis 30 km werden aus der Distanzdatei gelesen.
2. Jeder Nachbar bringt seinen Dimensionsscore ein.
3. Nahe Nachbarn zaehlen staerker als weiter entfernte.
4. Der eigene Score und der Nachbarschaftsscore werden gemischt.

Wichtig: Das ist Luftlinie, keine Fahrzeit- oder Routinglogik.
"""

from __future__ import annotations

import pandas as pd


def compute_neighbor_dimension_scores(dimension_scores: pd.DataFrame, distances: pd.DataFrame) -> pd.DataFrame:
    """Berechnet je Kommune und Dimension einen gewichteten Nachbarschaftsscore."""

    neighbor_scores = distances.merge(
        dimension_scores[["gemeindeschluessel", "dimension", "dimensionsscore"]],
        left_on="gemeindeschluessel_nachbar",
        right_on="gemeindeschluessel",
        how="left",
        suffixes=("", "_nachbar"),
    )
    neighbor_scores = neighbor_scores.dropna(subset=["dimensionsscore"])
    neighbor_scores["gewichteter_score"] = neighbor_scores["dimensionsscore"] * neighbor_scores["distanzgewicht"]

    grouped = neighbor_scores.groupby(["gemeindeschluessel_basis", "dimension"], as_index=False).agg(
        nachbarschaft_score=("gewichteter_score", "sum"),
        gewicht_summe=("distanzgewicht", "sum"),
        anzahl_nachbarn=("gemeindeschluessel_nachbar", "nunique"),
        durchschnittliche_distanz_km=("distanz_km", "mean"),
    )
    grouped["nachbarschaft_score"] = grouped["nachbarschaft_score"] / grouped["gewicht_summe"]
    grouped = grouped.rename(columns={"gemeindeschluessel_basis": "gemeindeschluessel"})
    grouped["nachbarschaft_score"] = grouped["nachbarschaft_score"].round(2)
    grouped["durchschnittliche_distanz_km"] = grouped["durchschnittliche_distanz_km"].round(1)
    return grouped


def blend_own_and_neighbor_scores(
    dimension_scores: pd.DataFrame,
    neighbor_dimension_scores: pd.DataFrame,
    influence_percent: int,
) -> pd.DataFrame:
    """Mischt eigene Dimensionsscores mit Nachbarschaftsscores.

    `influence_percent` ist der Anteil des Nachbarschaftswerts am kombinierten
    Dimensionsscore. Beispiel: 20 bedeutet:

    kombinierter Score = 80% eigener Score + 20% Nachbarschaftsscore

    Wenn kein Nachbarschaftsscore vorhanden ist, bleibt der eigene Score
    unveraendert.
    """

    influence = influence_percent / 100
    own_weight = 1 - influence

    merged = dimension_scores.merge(
        neighbor_dimension_scores,
        on=["gemeindeschluessel", "dimension"],
        how="left",
    )
    has_neighbor = merged["nachbarschaft_score"].notna()
    merged["eigener_dimensionsscore"] = merged["dimensionsscore"]
    merged.loc[has_neighbor, "dimensionsscore"] = (
        merged.loc[has_neighbor, "eigener_dimensionsscore"] * own_weight
        + merged.loc[has_neighbor, "nachbarschaft_score"] * influence
    )
    merged["dimensionsscore"] = merged["dimensionsscore"].round(2)
    return merged
