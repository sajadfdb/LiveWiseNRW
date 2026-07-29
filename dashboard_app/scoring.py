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


SITE_RATE_THRESHOLDS = {
    "anzahl_schulen": 8,
    "anzahl_kitas": 8,
    "anzahl_hochschulen": 1,
    "anzahl_forschungseinrichtungen": 2,
    "anzahl_krankenhaeuser": 1,
    "anzahl_arztpraxen": 5,
    "fachrichtungen_anzahl": 4,
    "supermaerkte_anzahl": 8,
    "haltestellen_anzahl": 20,
    "haltestellen_gtfs_anzahl": 20,
    "haltestellen_osm_anzahl": 20,
    "bahnhoefe_anzahl": 1,
}


def _rate_factor(unit: str | None) -> float | None:
    text = str(unit or "")
    if "100.000 Einwohner" in text:
        return 100000.0
    if "10.000 Einwohner" in text:
        return 10000.0
    if "1.000 Einwohner" in text:
        return 1000.0
    return None


def _population_column(frame: pd.DataFrame) -> str | None:
    for column in ["einwohnerzahl", "einwohnerzahl_2024"]:
        if column in frame.columns:
            return column
    return None


def _apply_absolute_availability_adjustment(scored: pd.DataFrame) -> pd.DataFrame:
    """Daempft reine Pro-Kopf-Vorteile bei Standortindikatoren.

    Kleine Kommunen koennen bei Pro-Kopf-Raten mit wenigen Standorten sehr hohe
    Werte erreichen. Fuer Standortindikatoren mischen wir deshalb eine einfache
    absolute Verfuegbarkeit ein. Vier Supermaerkte bleiben gut, zaehlen aber
    nicht wie ein breites urbanes Angebot.
    """

    population_col = _population_column(scored)
    if not population_col:
        return scored

    adjusted = scored.copy()
    population = pd.to_numeric(adjusted[population_col], errors="coerce")
    raw = pd.to_numeric(adjusted["rohwert_numeric"], errors="coerce")

    for indicator_code, threshold in SITE_RATE_THRESHOLDS.items():
        indicator_mask = adjusted["indikator_code"].eq(indicator_code)
        if not indicator_mask.any():
            continue
        factor = adjusted.loc[indicator_mask, "einheit"].map(_rate_factor)
        valid = indicator_mask & factor.notna() & population.notna() & raw.notna()
        if not valid.any():
            continue
        absolute_estimate = raw.loc[valid] * population.loc[valid] / factor.loc[valid]
        availability = (absolute_estimate / threshold).clip(lower=0, upper=1)
        adjustment = 0.4 + 0.6 * availability
        adjusted.loc[valid, "score_indikator_roh"] = (
            1 + (pd.to_numeric(adjusted.loc[valid, "score_indikator_roh"], errors="coerce") - 1) * adjustment
        )
    return adjusted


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

    # Wenn ein einzelner Wert die Verteilung dominiert (typisch: viele Kommunen
    # teilen denselben Ersatz- oder Kontextwert), liegen die 5%/95%-Quantile
    # praktisch auf diesem Wert. Echte, nur leicht schlechtere Messwerte
    # wuerden dann auf den unteren Rand gedrueckt, waehrend der Platzhalter die
    # Hoechstpunktzahl bekommt. In diesem Fall ist Min/Max die fairere Skala.
    dominant_share = values.value_counts(normalize=True).max()
    if dominant_share >= 0.5:
        lower = values.min()
        upper = values.max()
    else:
        lower = values.quantile(0.05)
        upper = values.quantile(0.95)
    if pd.isna(lower) or pd.isna(upper):
        return pd.Series(pd.NA, index=group.index, dtype="Float64")

    if lower == upper:
        minimum = values.min()
        maximum = values.max()
        if pd.isna(minimum) or pd.isna(maximum) or minimum == maximum:
            normalized = pd.Series(50.0, index=group.index, dtype="Float64")
        else:
            # Viele Ersatzwerte koennen die Quantile auf denselben Median ziehen.
            # Dann nutzen wir fuer die wenigen echten Unterschiede Min/Max statt
            # den Indikator komplett leer laufen zu lassen.
            normalized = ((values - minimum) / (maximum - minimum) * 100).clip(lower=0, upper=100)
    else:
        normalized = ((values - lower) / (upper - lower) * 100).clip(lower=0, upper=100)

    # Bei manchen Indikatoren ist ein hoher Wert schlecht, z.B.
    # Arbeitslosenquote. Dann drehen wir die Skala um.
    higher_is_better = str(group["higher_is_better"].iloc[0]).lower() == "true"
    if not higher_is_better:
        normalized = 100 - normalized
    # Ein Wert von exakt 0 wirkt in der UI schnell wie "keine Sicherheit" oder
    # "kein Angebot". Fachlich bedeutet er hier aber nur: schlechtester Rand im
    # Vergleich der vorhandenen Daten. Deshalb verwenden wir fuer darstellbare
    # Scores eine 1-100-Skala. Sehr schlechte Werte bleiben sehr schlecht, aber
    # nicht irrefuehrend absolut null.
    return normalized * 0.99 + 1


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
    scored = _apply_absolute_availability_adjustment(scored)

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
        score_summe=("score_indikator_qualitaet", "sum"),
        qualitaet_summe=("qualitaetsfaktor", "sum"),
        anzahl_indikatoren=("indikator_code", "nunique"),
        durchschnitt_qualitaet=("qualitaetsfaktor", "mean"),
    )
    grouped["dimensionsscore"] = grouped["score_summe"] / grouped["qualitaet_summe"]
    grouped = grouped.drop(columns=["score_summe", "qualitaet_summe"])
    grouped["dimensionsscore"] = grouped["dimensionsscore"].round(2)
    grouped["durchschnitt_qualitaet"] = grouped["durchschnitt_qualitaet"].round(2)
    return grouped


def complete_dimension_scores_for_ranking(
    dimension_scores: pd.DataFrame,
    communes: pd.DataFrame,
    dimensions: list[str],
) -> pd.DataFrame:
    """Ergaenzt fehlende Dimensionswerte neutral fuer das Ranking.

    Problem:
    Nicht jede Kommune hat fuer jede Dimension einen belastbaren Wert. Wenn wir
    fehlende Dimensionen einfach ignorieren, kann eine Kommune mit wenigen
    vorhandenen, aber guten Werten zu stark profitieren.

    Loesung fuer den Prototyp:
    Fuer das Ranking wird ein fehlender Dimensionsscore durch den
    NRW-Durchschnitt dieser Dimension ersetzt. Das ist neutraler als 0 Punkte
    und neutraler als komplettes Ignorieren.

    Wichtig:
    Diese Ergaenzung gilt nur fuer das Ranking. In der Detailansicht zeigen wir
    weiterhin nur die tatsaechlich vorhandenen Basiswerte und Dimensionsscores.
    """

    dimension_average = dimension_scores.groupby("dimension")["dimensionsscore"].mean().to_dict()
    commune_base = communes[["gemeindeschluessel", "kommune", "kreis_region"]].drop_duplicates()
    dimension_base = pd.DataFrame({"dimension": dimensions})

    # Kreuzprodukt: jede Kommune bekommt jede Dimension als moegliche Zeile.
    grid = commune_base.assign(_key=1).merge(dimension_base.assign(_key=1), on="_key").drop(columns="_key")
    completed = grid.merge(
        dimension_scores,
        on=["gemeindeschluessel", "kommune", "kreis_region", "dimension"],
        how="left",
    )
    completed["wert_ist_nrw_durchschnitt"] = completed["dimensionsscore"].isna()
    completed["dimensionsscore"] = completed.apply(
        lambda row: dimension_average.get(row["dimension"]) if pd.isna(row["dimensionsscore"]) else row["dimensionsscore"],
        axis=1,
    )
    completed["dimensionsscore"] = pd.to_numeric(completed["dimensionsscore"], errors="coerce").round(2)
    completed["anzahl_indikatoren"] = completed["anzahl_indikatoren"].fillna(0)
    completed["durchschnitt_qualitaet"] = completed["durchschnitt_qualitaet"].fillna(0)
    return completed


def compute_overall_scores(dimension_scores: pd.DataFrame, preferences: dict[str, int]) -> pd.DataFrame:
    """Berechnet den Gesamtscore einer Kommune aus Dimensionsscores.

    Die Praeferenzen sind Werte von 1 bis 10:
    - 1 = Faktor ist wenig wichtig
    - 10 = Faktor ist sehr wichtig

    Mathematisch ist es ein gewichteter Durchschnitt. Die Nutzerpraeferenz wird
    zusaetzlich mit der Datenqualitaet der Dimension multipliziert. Direkte
    Kommunalwerte koennen dadurch voll wirken, Kreis-/NRW-Ersatzwerte und andere
    Kontextwerte dagegen nur abgeschwaecht.
    """

    rows = []
    for ags, group in dimension_scores.groupby("gemeindeschluessel"):
        weighted_sum = 0.0
        weight_sum = 0.0
        used_dimensions = []

        for _, row in group.iterrows():
            dimension = row["dimension"]
            base_weight = int(preferences.get(dimension, 1))
            score = row["dimensionsscore"]
            quality = pd.to_numeric(row.get("durchschnitt_qualitaet", 1.0), errors="coerce")
            if pd.isna(quality):
                quality = 1.0
            if bool(row.get("wert_ist_nrw_durchschnitt", False)) and quality <= 0:
                quality = 0.2
            quality = min(max(float(quality), 0.0), 1.0)
            weight = base_weight * quality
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
                "effektive_gewichtssumme": round(weight_sum, 2),
            }
        )

    result = pd.DataFrame(rows)
    result["ranking"] = result["gesamtscore"].rank(method="min", ascending=False, na_option="bottom").astype("Int64")
    result["scoreklasse"] = result["gesamtscore"].apply(score_class)
    result["scorefarbe"] = result["scoreklasse"].map(config.SCORE_CLASS_COLORS)
    return result.sort_values(["gesamtscore", "kommune"], ascending=[False, True])
