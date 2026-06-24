"""Score-Berechnung aus Basisdaten.

Wichtig fuer das Projekt:
Die Nutzerpraeferenzen links im Dashboard sind Gewichte von 1 bis 10. Sie sind
keine Bewertungen der Staedte.

Die Stadtbewertungen entstehen in drei Schritten:

1. Rohwerte je Indikator werden auf eine 0-100-Skala normiert.
2. Indikator-Scores werden je Kommune zu Dimensionsscores zusammengefasst.
3. Dimensionsscores werden mit den Nutzerpraeferenzen zu einem Gesamtscore
   kombiniert.

Damit ist die Logik nicht hart in den CSV-Dateien gespeichert. Wenn spaeter
Live-Daten kommen, koennen sie dieselbe Berechnung durchlaufen.
"""

from __future__ import annotations

import pandas as pd

from dashboard_app import config


def score_class(score: float | int | None) -> str:
    """Ordnet einen 0-100-Score einer leicht lesbaren Klasse zu."""

    if pd.isna(score):
        return "Sehr schwach"
    if score >= 80:
        return "Sehr gut"
    if score >= 65:
        return "Gut"
    if score >= 50:
        return "Mittel"
    if score >= 35:
        return "Schwach"
    return "Sehr schwach"


def _normalize_indicator(group: pd.DataFrame) -> pd.Series:
    """Normiert die Rohwerte eines Indikators auf 0 bis 100.

    Es werden immer nur Kommunen miteinander verglichen, die denselben
    Indikator haben. Eine Arbeitslosenquote wird also nicht mit Schulwerten
    verglichen.

    Um extreme Ausreisser abzufedern, nutzen wir nicht Minimum und Maximum,
    sondern das 5%- und 95%-Quantil. Werte darunter/darueber werden auf 0 bzw.
    100 begrenzt. Das macht die Skala stabiler und leichter erklaerbar.
    """

    values = group["rohwert_numeric"]
    if values.notna().sum() < 2:
        return pd.Series(pd.NA, index=group.index, dtype="Float64")

    lower = values.quantile(0.05)
    upper = values.quantile(0.95)
    if pd.isna(lower) or pd.isna(upper) or lower == upper:
        return pd.Series(pd.NA, index=group.index, dtype="Float64")

    normalized = ((values - lower) / (upper - lower) * 100).clip(lower=0, upper=100)

    # Bei manchen Indikatoren ist ein hoher Wert schlecht, z.B.
    # Arbeitslosenquote. Dann drehen wir die Skala um.
    higher_is_better = str(group["higher_is_better"].iloc[0]).lower() == "true"
    if not higher_is_better:
        normalized = 100 - normalized
    return normalized


def compute_indicator_scores(values: pd.DataFrame, catalog: pd.DataFrame) -> pd.DataFrame:
    """Berechnet dynamische Indikator-Scores aus Rohwerten.

    Rueckgabe: urspruengliche Indikatorzeilen plus neu berechnete Spalten:
    - `score_indikator_roh`: Rohwert auf 0-100-Skala
    - `score_indikator_qualitaet`: Rohscore mal Datenqualitaetsfaktor
    """

    merged = values.merge(
        catalog[["indikator_code", "higher_is_better", "score_verwendung", "berechnungslogik"]],
        on="indikator_code",
        how="left",
        suffixes=("", "_catalog"),
    )

    usable = merged["rohwert_numeric"].notna()
    usable &= merged["score_status"].isin(["scorefähig", "bedingt_nutzbar"])

    scored = merged.copy()
    scored["score_indikator_roh"] = pd.NA
    scored.loc[usable, "score_indikator_roh"] = (
        scored.loc[usable]
        .groupby("indikator_code", group_keys=False)
        .apply(_normalize_indicator, include_groups=False)
    )
    scored["score_indikator_roh"] = pd.to_numeric(scored["score_indikator_roh"], errors="coerce")

    # Qualitaetsfaktor bedeutet: direkte kommunale Werte zaehlen voll,
    # abgeleitete oder vererbte Kontextwerte zaehlen vorsichtiger.
    scored["score_indikator_qualitaet"] = scored["score_indikator_roh"] * scored["qualitaetsfaktor"]
    return scored


def compute_dimension_scores(indicator_scores: pd.DataFrame) -> pd.DataFrame:
    """Fasst Indikatoren zu Dimensionsscores pro Kommune zusammen.

    Beispiel: Die Dimension Bildung besteht aus mehreren Indikatoren wie
    Schulen, Kitas, U3-Plaetze usw. Der Dimensionsscore ist der Durchschnitt
    der qualitaetsgewichteten Indikator-Scores.
    """

    usable = indicator_scores.dropna(subset=["score_indikator_qualitaet"]).copy()
    grouped = usable.groupby(["gemeindeschluessel", "kommune", "kreis_region", "dimension"], as_index=False).agg(
        dimensionsscore=("score_indikator_qualitaet", "mean"),
        anzahl_indikatoren=("indikator_code", "nunique"),
        durchschnitt_qualitaet=("qualitaetsfaktor", "mean"),
    )
    grouped["dimensionsscore"] = grouped["dimensionsscore"].round(2)
    grouped["durchschnitt_qualitaet"] = grouped["durchschnitt_qualitaet"].round(2)
    return grouped


def compute_overall_scores(dimension_scores: pd.DataFrame, preferences: dict[str, int]) -> pd.DataFrame:
    """Berechnet den Gesamtscore einer Kommune aus Dimensionsscores.

    Die Praeferenzen sind Werte von 1 bis 10:
    - 1 = Faktor ist wenig wichtig
    - 10 = Faktor ist sehr wichtig

    Mathematisch ist es ein gewichteter Durchschnitt:
    Summe(Dimensionsscore * Praeferenz) / Summe(Praeferenzen)
    Fehlende Dimensionswerte werden ignoriert, damit fehlende Daten nicht als
    Nullpunkte missverstanden werden.
    """

    rows = []
    for ags, group in dimension_scores.groupby("gemeindeschluessel"):
        weighted_sum = 0.0
        weight_sum = 0.0
        used_dimensions = []

        for _, row in group.iterrows():
            dimension = row["dimension"]
            weight = int(preferences.get(dimension, 1))
            score = row["dimensionsscore"]
            if pd.isna(score) or weight <= 0:
                continue
            weighted_sum += float(score) * weight
            weight_sum += weight
            used_dimensions.append(dimension)

        final_score = weighted_sum / weight_sum if weight_sum else pd.NA
        first = group.iloc[0]
        rows.append(
            {
                "gemeindeschluessel": ags,
                "kommune": first["kommune"],
                "kreis_region": first["kreis_region"],
                "gesamtscore": round(final_score, 2) if pd.notna(final_score) else pd.NA,
                "genutzte_dimensionen": ", ".join(sorted(used_dimensions)),
                "anzahl_genutzte_dimensionen": len(used_dimensions),
            }
        )

    result = pd.DataFrame(rows)
    result["ranking"] = result["gesamtscore"].rank(method="min", ascending=False, na_option="bottom").astype("Int64")
    result["scoreklasse"] = result["gesamtscore"].apply(score_class)
    result["scorefarbe"] = result["scoreklasse"].map(config.SCORE_CLASS_COLORS)
    return result.sort_values(["gesamtscore", "kommune"], ascending=[False, True])
