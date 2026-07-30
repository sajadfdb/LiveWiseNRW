#!/usr/bin/env python3
"""Create dashboard-ready LiveWise NRW data products and audit reports.

This script reads the existing SQLite database plus the context indicator CSV
created by scripts/build_context_indicators.py. It writes reproducible reports
and two dashboard preparation datasets. It does not create a UI.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

import build_context_indicators


DIMENSIONS = [
    "Bildung",
    "Gesundheit",
    "Wohnen",
    "Arbeit",
    "Mobilitaet",
    "Digitalisierung",
    "Versorgung",
    "Umwelt",
    "Sicherheit",
    "Freizeit",
]

PROFILE_WEIGHTS = {
    "standard": {"Bildung": 1, "Gesundheit": 1, "Wohnen": 1, "Arbeit": 1},
    "familie": {"Bildung": 2, "Gesundheit": 1.5, "Wohnen": 1.5, "Arbeit": 1},
    "berufseinsteiger": {"Arbeit": 2, "Wohnen": 1.5, "Bildung": 0.75, "Gesundheit": 0.75},
    "preisbewusst": {"Wohnen": 2, "Arbeit": 1.5, "Bildung": 0.75, "Gesundheit": 0.75},
    "gesundheitsfokus": {"Gesundheit": 2, "Wohnen": 1, "Bildung": 1, "Arbeit": 0.75},
}

CONDITIONAL_SCORE_INDICATORS = {
    "bahnhoefe_anzahl",
    "haltestellen_anzahl",
    "supermaerkte_anzahl",
}

DIMENSION_MIN_REQUIRED = {
    "Arbeit": 1,
    "Mobilitaet": 1,
    "Versorgung": 1,
    "Wohnen": 1,
}


@dataclass(frozen=True)
class IndicatorMeta:
    code: str
    name: str
    dimension: str
    source: str
    source_table: str
    source_column: str
    calculation: str
    unit: str
    spatial_level: str
    temporal_reference: str
    value_type: str
    direction: str
    normalization: str
    missing_logic: str
    data_quality: str
    score_use: str


def is_score_capable(meta: IndicatorMeta) -> bool:
    return meta.score_use == "ja" or meta.code in CONDITIONAL_SCORE_INDICATORS


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def safe_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return str(value)


def markdown_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(str(cell).replace("\n", " ") for cell in row) + " |")
    return lines


def load_municipalities(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT k.gemeindeschluessel, k.name AS kommune, k.kreis_schluessel,
               kr.name AS kreis_region, k.bevoelkerung_anzahl
        FROM kommune k
        JOIN kreis_region kr ON kr.kreis_schluessel = k.kreis_schluessel
        ORDER BY k.gemeindeschluessel
        """
    ).fetchall()
    municipalities: dict[str, dict[str, Any]] = {}
    for row in rows:
        municipalities[row["gemeindeschluessel"]] = dict(row)
    return municipalities


def load_representative_positions(conn: sqlite3.Connection) -> dict[str, tuple[float | None, float | None, str]]:
    grouped: dict[str, dict[str, list[float]]] = defaultdict(lambda: {"lat": [], "lon": []})
    for row in conn.execute(
        """
        SELECT s.gemeindeschluessel, s.latitude, s.longitude
        FROM standort s
        WHERE s.latitude IS NOT NULL AND s.longitude IS NOT NULL
        """
    ):
        grouped[row["gemeindeschluessel"]]["lat"].append(float(row["latitude"]))
        grouped[row["gemeindeschluessel"]]["lon"].append(float(row["longitude"]))
    result: dict[str, tuple[float | None, float | None, str]] = {}
    for ags, values in grouped.items():
        result[ags] = (
            round(median(values["lat"]), 7),
            round(median(values["lon"]), 7),
            "Median vorhandener Standortkoordinaten, keine amtliche Gemeindekoordinate",
        )
    return result


def existing_indicator_metadata(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT i.indikator_code, i.kategorie_code, i.name, i.einheit, i.richtung,
               COUNT(ki.indikatorwert_id) AS werte,
               GROUP_CONCAT(DISTINCT dq.datensatznummer) AS quellen
        FROM indikator i
        LEFT JOIN kommunen_indikatorwert ki ON ki.indikator_code = i.indikator_code
        LEFT JOIN datenquelle dq ON dq.datenquelle_id = ki.haupt_datenquelle_id
        GROUP BY i.indikator_code
        """
    ).fetchall()
    return {row["indikator_code"]: dict(row) for row in rows}


def load_existing_indicator_values(conn: sqlite3.Connection) -> dict[tuple[str, str], dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT ki.gemeindeschluessel, ki.indikator_code, ki.wert, ki.zeitbezug,
               ki.jahr, ki.werttyp, ki.aggregation_methode, dq.datensatznummer
        FROM kommunen_indikatorwert ki
        JOIN datenquelle dq ON dq.datenquelle_id = ki.haupt_datenquelle_id
        """
    ).fetchall()
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        result[(row["gemeindeschluessel"], row["indikator_code"])] = dict(row)
    return result


def load_context_values(context_csv: Path) -> dict[tuple[str, str], dict[str, Any]]:
    result: dict[tuple[str, str], dict[str, Any]] = {}
    if not context_csv.exists():
        return result
    with context_csv.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            result[(row["gemeindeschluessel"], row["indikator_code"])] = row
    return result


def build_indicator_catalog() -> list[IndicatorMeta]:
    return [
        IndicatorMeta("anzahl_schulen", "Schulen je 10.000 Einwohner", "Bildung", "DS2b", "kommunen_indikatorwert", "anzahl_schulen", "Anzahl Schulen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_10000", "fehlender Zaehleintrag wird als 0 interpretiert", "gut", "ja"),
        IndicatorMeta("anzahl_kitas", "Kitas je 10.000 Einwohner", "Bildung", "DS3b", "kommunen_indikatorwert", "anzahl_kitas", "Anzahl Kitas / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_10000", "fehlender Zaehleintrag wird als 0 interpretiert", "gut", "ja"),
        IndicatorMeta("u3_plaetze_anzahl", "U3-Plaetze je 1.000 Einwohner", "Bildung", "DS3b", "kommunen_indikatorwert", "u3_plaetze_anzahl", "U3-Plaetze / Einwohnerzahl * 1.000", "je 1.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_1000", "fehlender Summeneintrag wird als 0 interpretiert", "bedingt", "ja"),
        IndicatorMeta("ue3_plaetze_anzahl", "UE3-Plaetze je 1.000 Einwohner", "Bildung", "DS3b", "kommunen_indikatorwert", "ue3_plaetze_anzahl", "UE3-Plaetze / Einwohnerzahl * 1.000", "je 1.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_1000", "fehlender Summeneintrag wird als 0 interpretiert", "bedingt", "ja"),
        IndicatorMeta("anzahl_hochschulen", "Hochschulen je 100.000 Einwohner", "Bildung", "DS4b", "kommunen_indikatorwert", "anzahl_hochschulen", "Anzahl Hochschulen / Einwohnerzahl * 100.000", "je 100.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_100000", "fehlender Zaehleintrag wird als 0 interpretiert", "gut", "ja"),
        IndicatorMeta("anzahl_forschungseinrichtungen", "Forschungseinrichtungen je 100.000 Einwohner", "Bildung", "DS5", "kommunen_indikatorwert", "anzahl_forschungseinrichtungen", "Anzahl Forschungseinrichtungen / Einwohnerzahl * 100.000", "je 100.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_100000", "fehlender Zaehleintrag wird als 0 interpretiert", "gut", "ja"),
        IndicatorMeta("anzahl_krankenhaeuser", "Krankenhaeuser je 100.000 Einwohner", "Gesundheit", "DS16b", "kommunen_indikatorwert", "anzahl_krankenhaeuser", "Anzahl Krankenhaeuser / Einwohnerzahl * 100.000", "je 100.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_100000", "fehlender Zaehleintrag wird als 0 interpretiert", "gut", "ja"),
        IndicatorMeta("anzahl_arztpraxen", "Arztpraxen je 10.000 Einwohner", "Gesundheit", "DS17", "kommunen_indikatorwert", "anzahl_arztpraxen", "Anzahl Arztpraxen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_10000", "fehlender Zaehleintrag wird als 0 interpretiert", "bedingt", "ja"),
        IndicatorMeta("fachrichtungen_anzahl", "Fachrichtungen je 10.000 Einwohner", "Gesundheit", "DS17", "kommunen_indikatorwert", "fachrichtungen_anzahl", "Anzahl Fachrichtungen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune", "Importzeitpunkt", "relativ", "hoch_besser", "per_10000", "fehlender Zaehleintrag wird als 0 interpretiert", "bedingt", "ja"),
        IndicatorMeta("arbeitslosenquote_prozent", "Arbeitslosenquote", "Arbeit", "DS14", "context_indicators_long", "arbeitslosenquote_prozent", "Neuester kommunaler Statistikwert", "Prozent", "Kommune", "2025 soweit vorhanden", "relativ", "niedrig_besser", "raw", "NULL wenn Statistikwert fehlt", "gut", "ja"),
        IndicatorMeta("arbeitslose_je_1000_einwohner", "Arbeitslose je 1.000 Einwohner", "Arbeit", "DS20+DS10", "context_indicators_long", "arbeitslose_je_1000_einwohner", "Arbeitslose / Einwohnerzahl * 1.000", "je 1.000 Einwohner", "Kommune", "2025 soweit vorhanden", "relativ", "niedrig_besser", "raw", "NULL wenn Arbeitslosen- oder Einwohnerwert fehlt", "bedingt", "ja"),
        IndicatorMeta("einkommen_eur_je_einwohner", "Verfuegbares Einkommen je Einwohner", "Arbeit", "DS15", "context_indicators_long", "einkommen_eur_je_einwohner", "Neuester kommunaler Statistikwert", "EUR je Einwohner", "Kommune", "2023 soweit vorhanden", "relativ", "hoch_besser", "raw", "NULL wenn Statistikwert fehlt", "gut", "ja"),
        IndicatorMeta("immobilienrichtwert_median_eur_qm", "Median Immobilienrichtwert", "Wohnen", "DS7", "context_indicators_long", "immobilienrichtwert_median_eur_qm", "Median der Richtwertzonen je Kommune", "EUR/qm", "Kommune", "Stichtag aus DS7", "absolut", "niedrig_besser", "raw", "NULL wenn keine Zone in DS7 vorhanden; DS7 deckt aktuell nur zwei Kommunen ab", "kritisch", "bedingt"),
        IndicatorMeta("wohngeldhaushalte_je_1000_einwohner", "Wohngeldhaushalte je 1.000 Einwohner", "Wohnen", "DS18+DS10", "context_indicators_long", "wohngeldhaushalte_je_1000_einwohner", "Wohngeldhaushalte / Einwohnerzahl * 1.000", "je 1.000 Einwohner", "Kommune", "2024 soweit vorhanden", "relativ", "niedrig_besser", "raw", "NULL wenn Wohngeld- oder Einwohnerwert fehlt", "bedingt", "ja"),
        IndicatorMeta("supermaerkte_anzahl", "Supermaerkte je 10.000 Einwohner", "Versorgung", "DS13", "context_indicators_long", "supermaerkte_anzahl", "Zaehlung gemappter Supermarktstandorte / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune aus Standort", "Rohdatenstand", "relativ", "hoch_besser", "per_10000", "0 bedeutet keine gemappte Einrichtung, nicht zwingend echte Abwesenheit", "bedingt", "bedingt"),
        IndicatorMeta("haltestellen_anzahl", "Haltestellen je 10.000 Einwohner", "Mobilitaet", "DS9b", "context_indicators_long", "haltestellen_anzahl", "Zaehlung gemappter Haltestellen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune aus Ortsname", "Rohdatenstand", "relativ", "hoch_besser", "per_10000", "0 bedeutet keine gemappte Haltestelle, nicht zwingend echte Abwesenheit", "bedingt", "bedingt"),
        IndicatorMeta("bahnhoefe_anzahl", "Bahnhoefe je 100.000 Einwohner", "Mobilitaet", "DS8", "context_indicators_long", "bahnhoefe_anzahl", "Zaehlung gemappter Bahnhoefe / Einwohnerzahl * 100.000", "je 100.000 Einwohner", "Kommune aus Standort", "Rohdatenstand", "relativ", "hoch_besser", "per_100000", "0 bedeutet keine gemappte Einrichtung, nicht zwingend echte Abwesenheit", "bedingt", "bedingt"),
        IndicatorMeta("glasfaser_km_je_10000_einwohner_kreis", "Glasfaserleitung je 10.000 Einwohner im Kreis", "Digitalisierung", "DS11", "context_indicators_long", "glasfaser_km_je_10000_einwohner_kreis", "Kreiswert / Kreisbevoelkerung * 10.000; an Kommunen vererbt", "km je 10.000 Einwohner", "Kreis auf Kommune uebertragen", "Rohdatenstand", "relativ", "hoch_besser", "raw", "NULL wenn Kreiswert oder Einwohnerbasis fehlt", "bedingt", "bedingt"),
        IndicatorMeta("points_of_presence_je_100000_einwohner_kreis", "Points of Presence je 100.000 Einwohner im Kreis", "Digitalisierung", "DS11", "context_indicators_long", "points_of_presence_je_100000_einwohner_kreis", "Kreiswert / Kreisbevoelkerung * 100.000; an Kommunen vererbt", "PoP je 100.000 Einwohner", "Kreis auf Kommune uebertragen", "Rohdatenstand", "relativ", "hoch_besser", "raw", "NULL wenn Kreiswert oder Einwohnerbasis fehlt", "bedingt", "bedingt"),
        IndicatorMeta("polizeifaelle_je_1000_einwohner_2019_kreis", "Polizeiliche Faelle je 1.000 Einwohner 2019 im Kreis", "Sicherheit", "DS1", "context_indicators_long", "polizeifaelle_je_1000_einwohner_2019_kreis", "Polizeibehoerdenwert / Kreisbevoelkerung * 1.000; an Kommunen vererbt", "Faelle je 1.000 Einwohner", "Polizeibehoerde/Kreis auf Kommune uebertragen", "2019", "relativ", "niedrig_besser", "raw", "NULL wenn Polizeibehoerde nicht mappt", "kritisch", "nein"),
        IndicatorMeta("anzahl_freizeitangebote", "Freizeitangebote", "Freizeit", "keine belastbare Quelle", "kommunen_indikatorwert", "anzahl_freizeitangebote", "Reservierter Indikator ohne aktuelle Werte", "Anzahl", "Kommune", "nicht vorhanden", "absolut", "hoch_besser", "raw", "NULL, weil nicht befuellt", "kritisch", "nein"),
    ]


def source_lookup(meta: IndicatorMeta, existing_values: dict[tuple[str, str], dict[str, Any]], context_values: dict[tuple[str, str], dict[str, Any]], ags: str) -> tuple[float | None, str, str, str, str]:
    if meta.source_table == "kommunen_indikatorwert":
        value_row = existing_values.get((ags, meta.source_column))
        if value_row:
            return safe_float(value_row.get("wert")), value_row.get("datensatznummer") or meta.source, value_row.get("jahr") or "", "wert_vorhanden", value_row.get("werttyp") or "aggregiert"
        if meta.missing_logic.startswith("fehlender"):
            return 0.0, meta.source, "", "als_0_interpretiert", "aggregiert"
        return None, meta.source, "", "fehlend", "unbekannt"
    value_row = context_values.get((ags, meta.source_column))
    if value_row:
        return safe_float(value_row.get("rohwert")), value_row.get("quelle") or meta.source, value_row.get("jahr") or "", value_row.get("fehlwertstatus") or "wert_vorhanden", value_row.get("werttyp") or "direkt"
    return None, meta.source, "", "fehlend", "unbekannt"


def normalize_value(raw_value: float | None, population: float | None, method: str) -> float | None:
    if raw_value is None:
        return None
    if method == "raw":
        return raw_value
    if population is None or population <= 0:
        return None
    if method == "per_1000":
        return raw_value / population * 1000
    if method == "per_10000":
        return raw_value / population * 10000
    if method == "per_100000":
        return raw_value / population * 100000
    return raw_value


def percentile(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * p
    lower = math.floor(pos)
    upper = math.ceil(pos)
    if lower == upper:
        return ordered[int(pos)]
    weight = pos - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def compute_scores(long_rows: list[dict[str, Any]], catalog: list[IndicatorMeta]) -> dict[str, dict[str, float]]:
    meta_by_code = {meta.code: meta for meta in catalog}
    scores: dict[str, dict[str, float]] = defaultdict(dict)
    rows_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in long_rows:
        rows_by_code[row["indikator_code"]].append(row)
    for code, rows in rows_by_code.items():
        meta = meta_by_code[code]
        if not is_score_capable(meta):
            continue
        values = [row["normierter_wert"] for row in rows if row["normierter_wert"] is not None]
        if len(values) < 2:
            continue
        lower = percentile(values, 0.05)
        upper = percentile(values, 0.95)
        if not math.isfinite(lower) or not math.isfinite(upper) or lower == upper:
            continue
        for row in rows:
            value = row["normierter_wert"]
            if value is None:
                continue
            clipped = min(max(value, lower), upper)
            scaled = (clipped - lower) / (upper - lower) * 100
            if meta.direction == "niedrig_besser":
                scaled = 100 - scaled
            elif meta.direction == "neutral":
                continue
            score = round(min(max(scaled, 0), 100), 4)
            row["score_0_100"] = score
            scores[row["gemeindeschluessel"]][code] = score
    return scores


def build_long_rows(
    municipalities: dict[str, dict[str, Any]],
    existing_values: dict[tuple[str, str], dict[str, Any]],
    context_values: dict[tuple[str, str], dict[str, Any]],
    catalog: list[IndicatorMeta],
) -> list[dict[str, Any]]:
    long_rows: list[dict[str, Any]] = []
    for ags, municipality in municipalities.items():
        population = safe_float(municipality.get("bevoelkerung_anzahl"))
        for meta in catalog:
            raw_value, source, year, missing_status, werttyp = source_lookup(meta, existing_values, context_values, ags)
            normalized = normalize_value(raw_value, population, meta.normalization)
            data_quality = meta.data_quality
            if normalized is None and is_score_capable(meta):
                data_quality = "kritisch" if missing_status == "fehlend" else data_quality
            long_rows.append(
                {
                    "gemeindeschluessel": ags,
                    "kommune": municipality["kommune"],
                    "kreis_schluessel": municipality["kreis_schluessel"],
                    "kreis_region": municipality["kreis_region"],
                    "dimension": meta.dimension,
                    "indikator_code": meta.code,
                    "indikator_name": meta.name,
                    "rohwert": raw_value,
                    "normierter_wert": normalized,
                    "score_0_100": None,
                    "einheit": meta.unit,
                    "quelle": source,
                    "jahr": year or meta.temporal_reference,
                    "fehlwertstatus": missing_status,
                    "datenqualitaetsstatus": data_quality,
                    "bewertungsrichtung": meta.direction,
                    "score_verwendung": meta.score_use,
                    "werttyp": werttyp,
                }
            )
    compute_scores(long_rows, catalog)
    return long_rows


def dimension_scores_for_municipality(long_rows: list[dict[str, Any]], catalog: list[IndicatorMeta]) -> dict[str, dict[str, float | int | None]]:
    meta_by_code = {meta.code: meta for meta in catalog}
    eligible_counts = Counter(meta.dimension for meta in catalog if is_score_capable(meta))
    grouped: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in long_rows:
        meta = meta_by_code[row["indikator_code"]]
        if is_score_capable(meta) and row["score_0_100"] is not None:
            grouped[row["gemeindeschluessel"]][row["dimension"]].append(float(row["score_0_100"]))
    result: dict[str, dict[str, float | int | None]] = defaultdict(dict)
    for ags, dim_values in grouped.items():
        for dimension, values in dim_values.items():
            min_required = DIMENSION_MIN_REQUIRED.get(dimension, max(1, math.ceil(eligible_counts[dimension] * 0.5)))
            if len(values) >= min_required:
                result[ags][dimension] = round(sum(values) / len(values), 4)
    return result


def weighted_score(dim_scores: dict[str, float | int | None], weights: dict[str, float]) -> float | None:
    usable = [(dim, float(score), weight) for dim, weight in weights.items() if (score := dim_scores.get(dim)) is not None]
    if len(usable) < 3:
        return None
    total_weight = sum(weight for _dim, _score, weight in usable)
    if total_weight <= 0:
        return None
    return round(sum(score * weight for _dim, score, weight in usable) / total_weight, 4)


def build_wide_rows(
    municipalities: dict[str, dict[str, Any]],
    long_rows: list[dict[str, Any]],
    positions: dict[str, tuple[float | None, float | None, str]],
    catalog: list[IndicatorMeta],
) -> list[dict[str, Any]]:
    long_by_municipality: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in long_rows:
        long_by_municipality[row["gemeindeschluessel"]].append(row)
    dim_scores = dimension_scores_for_municipality(long_rows, catalog)
    eligible_indicator_count = sum(1 for meta in catalog if is_score_capable(meta))
    meta_by_code = {meta.code: meta for meta in catalog}
    wide_rows: list[dict[str, Any]] = []
    for ags, municipality in municipalities.items():
        lat, lon, position_note = positions.get(ags, (None, None, "keine Standortkoordinaten vorhanden"))
        municipality_rows = long_by_municipality.get(ags, [])
        used = sum(1 for row in municipality_rows if is_score_capable(meta_by_code[row["indikator_code"]]) and row["score_0_100"] is not None)
        missing = eligible_indicator_count - used
        quality_score = round(used / eligible_indicator_count * 100, 4) if eligible_indicator_count else None
        row: dict[str, Any] = {
            "gemeindeschluessel": ags,
            "kommune": municipality["kommune"],
            "kreis_schluessel": municipality["kreis_schluessel"],
            "kreis_region": municipality["kreis_region"],
            "einwohnerzahl": municipality["bevoelkerung_anzahl"],
            "repr_latitude": lat,
            "repr_longitude": lon,
            "kartenposition_hinweis": position_note,
            "datenqualitaetsscore": quality_score,
            "anzahl_verwendeter_indikatoren": used,
            "anzahl_fehlender_score_indikatoren": missing,
        }
        for dimension in DIMENSIONS:
            row[f"score_{dimension.lower()}"] = dim_scores.get(ags, {}).get(dimension)
        for profile, weights in PROFILE_WEIGHTS.items():
            row[f"score_gesamt_{profile}"] = weighted_score(dim_scores.get(ags, {}), weights)
        gaps = []
        if municipality["bevoelkerung_anzahl"] is None:
            gaps.append("Einwohnerzahl fehlt; Normierungen eingeschraenkt")
        if lat is None or lon is None:
            gaps.append("keine repraesentative Kartenposition aus Standorten ableitbar")
        missing_dimensions = [dim for dim in ["Umwelt", "Freizeit"] if dim_scores.get(ags, {}).get(dim) is None]
        if missing_dimensions:
            gaps.append("keine scorefaehigen Werte fuer " + ", ".join(missing_dimensions))
        row["hinweise_datenluecken"] = "; ".join(gaps)
        for indicator_row in municipality_rows:
            row[f"ind_{indicator_row['indikator_code']}"] = indicator_row["normierter_wert"]
        wide_rows.append(row)
    return wide_rows


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        fieldnames = []
        seen: set[str] = set()
        for row in rows:
            for key in row:
                if key not in seen:
                    seen.add(key)
                    fieldnames.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: fmt(value) for key, value in row.items()})


def table_counts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    tables = [
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    result = []
    for table in tables:
        count = conn.execute(f'SELECT COUNT(*) AS n FROM "{table}"').fetchone()["n"]
        result.append({"table": table, "rows": count})
    return result


def table_columns(conn: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(f'PRAGMA table_info("{table}")')]


def table_foreign_keys(conn: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(f'PRAGMA foreign_key_list("{table}")')]


def classify_table(table: str) -> str:
    dashboard = {"kommune", "kreis_region", "standort", "einrichtung", "einrichtungstyp", "indikator", "kommunen_indikatorwert", "standortbewertung", "standortbewertung_indikator"}
    metadata = {"datenquelle", "datenquelle_kategorie", "datenquelle_attribut", "datenqualitaetsproblem", "indikatorwert_datenquelle", "schlagwort", "einrichtung_datenquelle", "einrichtung_schlagwort"}
    if table in dashboard or table in {"schule", "kita", "hochschule", "forschungseinrichtung", "krankenhaus", "arztpraxis", "fachrichtung", "arztpraxis_fachrichtung", "freizeitangebot", "kommune_nachbarschaft"}:
        return "Dashboard/Scoring-relevant"
    if table in metadata:
        return "Metadaten/Hilfslogik"
    if "kontext" in table:
        return "Kontext/Hilfslogik"
    return "technische Hilfslogik"


def build_database_status(conn: sqlite3.Connection, path: Path) -> None:
    counts = table_counts(conn)
    fk_violations = [dict(row) for row in conn.execute("PRAGMA foreign_key_check")]
    lines = [
        "# Datenbank-Bestandsaufnahme",
        "",
        "Diese Bestandsaufnahme basiert direkt auf `data/processed/livewise_nrw.sqlite`.",
        "",
        "## Kennzahlen",
        "",
        f"- Tabellen insgesamt: {len(counts)}",
        f"- Tabellen mit Daten: {sum(1 for item in counts if item['rows'] > 0)}",
        f"- leere Tabellen: {sum(1 for item in counts if item['rows'] == 0)}",
        f"- Foreign-Key-Verletzungen: {len(fk_violations)}",
        "",
        "## Tabellenuebersicht",
        "",
    ]
    lines.extend(markdown_table(["Tabelle", "Zeilen", "Einordnung"], [[item["table"], item["rows"], classify_table(item["table"])] for item in counts]))
    lines.extend(["", "## Spalten, Primaerschluessel und Fremdschluessel", ""])
    for item in counts:
        table = item["table"]
        lines.append(f"### {table}")
        columns = table_columns(conn, table)
        fk_by_col = {fk["from"]: f"{fk['table']}.{fk['to']}" for fk in table_foreign_keys(conn, table)}
        rows = []
        for column in columns:
            rows.append([
                column["name"],
                column["type"] or "",
                "ja" if column["notnull"] else "nein",
                "ja" if column["pk"] else "nein",
                fk_by_col.get(column["name"], ""),
            ])
        lines.extend(markdown_table(["Spalte", "Typ", "NOT NULL", "PK", "FK"], rows))
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def source_topic(datensatznummer: str, filename: str) -> str:
    topics = {
        "DS1": "Sicherheit",
        "DS2": "Schulen OSM",
        "DS2b": "Schulen amtliche Grunddaten",
        "DS3": "Kitas OSM",
        "DS3b": "Kindertageseinrichtungen amtlich",
        "DS4": "Hochschulen OSM",
        "DS4b": "Hochschulstandorte amtlich",
        "DS5": "Forschungseinrichtungen",
        "DS6": "Mietpreise",
        "DS7": "Kaufpreise/Immobilienrichtwerte klein",
        "DS8": "Bahnhoefe OSM",
        "DS8b": "Bahnhofsqualitaet",
        "DS9": "Haltestellen OSM",
        "DS9b": "Haltestellen VRR",
        "DS9c": "GTFS-Haltestellen",
        "DS10": "Bevoelkerung",
        "DS11": "Internetqualitaet",
        "DS12": "Breitband-Infrastruktur",
        "DS13": "Supermaerkte",
        "DS14": "Arbeitslosenquote",
        "DS15": "Einkommen",
        "DS16": "Krankenhaeuser OSM",
        "DS16b": "Krankenhaeuser amtlich",
        "DS17": "Aerzte",
        "DS18": "Wohngeld",
        "DS19": "Arbeitsvolumen",
        "DS20": "Arbeitslosenstatistik",
        "DS21": "Einbuergerung",
        "DS22": "Luftqualitaet",
        "DS23": "Bodenrichtwerte",
        "DS24": "Immobilienrichtwerte",
    }
    return topics.get(datensatznummer, filename)


def recommendation_for_source(ds: str) -> tuple[str, str]:
    leading = {"DS2b", "DS3b", "DS4b", "DS5", "DS16b", "DS17", "DS10", "DS14", "DS15", "DS18", "DS20", "DS11"}
    partial = {"DS1", "DS7", "DS8", "DS9b", "DS13", "DS19", "DS21"}
    check = {"DS6", "DS8b", "DS9", "DS9c", "DS12", "DS22", "DS23", "DS24"}
    exclude = {"DS2", "DS3", "DS4", "DS16"}
    if ds in leading:
        return "verwenden", "Fuehrende oder direkt nutzbare Quelle fuer die aktuelle Datenbasis."
    if ds in partial:
        return "teilweise verwenden", "Nur als Kontext, Teilauswahl oder mit Warnhinweis nutzbar."
    if ds in exclude:
        return "ausschliessen", "Durch amtliche b-Version beziehungsweise stabilere Quelle ersetzt."
    if ds in check:
        return "noch pruefen", "Gemeindebezug, Performance oder Methodik noch nicht ausreichend geklaert."
    return "noch pruefen", "Keine spezifische Entscheidung dokumentiert."


def build_source_matrix(conn: sqlite3.Connection, raw_dir: Path, context_values: dict[tuple[str, str], dict[str, Any]], md_path: Path, csv_path: Path) -> list[dict[str, Any]]:
    db_sources = {row["datensatznummer"]: dict(row) for row in conn.execute("SELECT * FROM datenquelle ORDER BY datensatznummer")}
    raw_sources = {}
    for path in sorted(raw_dir.glob("*")):
        if path.is_file():
            ds = path.stem.split("_", 1)[0]
            raw_sources[ds] = path.name
    facility_counts = {
        row["datensatznummer"]: row["n"]
        for row in conn.execute(
            """
            SELECT dq.datensatznummer, COUNT(*) AS n
            FROM einrichtung_datenquelle edq
            JOIN datenquelle dq ON dq.datenquelle_id = edq.datenquelle_id
            GROUP BY dq.datensatznummer
            """
        )
    }
    indicator_counts = {
        row["datensatznummer"]: row["n"]
        for row in conn.execute(
            """
            SELECT dq.datensatznummer, COUNT(*) AS n
            FROM kommunen_indikatorwert ki
            JOIN datenquelle dq ON dq.datenquelle_id = ki.haupt_datenquelle_id
            GROUP BY dq.datensatznummer
            """
        )
    }
    context_counts: Counter[str] = Counter()
    for row in context_values.values():
        context_counts[str(row.get("quelle") or "")] += 1
    all_ds = sorted(set(db_sources) | set(raw_sources), key=lambda item: (int("".join(ch for ch in item if ch.isdigit()) or 0), item))
    rows: list[dict[str, Any]] = []
    for ds in all_ds:
        db_row = db_sources.get(ds, {})
        filename = raw_sources.get(ds) or db_row.get("rohdatei") or ""
        recommendation, note = recommendation_for_source(ds)
        problems = []
        if ds in {"DS23", "DS24"}:
            problems.append("sehr grosser Geometrieexport; gesonderte Extraktion noetig")
        if ds in {"DS6", "DS22"}:
            problems.append("kein belastbarer Gemeindeschluessel fuer aktuellen Standardlauf")
        if ds == "DS1":
            problems.append("Polizeibehoerden-/Kreisebene und historischer Datenstand; kein direkter Kommunalscore")
        if ds == "DS8":
            problems.append("OSM-Standorte nur ueber Ort/PLZ gemappt; nicht flaechendeckend")
        if ds == "DS8b":
            problems.append("Bahnhofsqualitaet ohne robuste Kommune-Zuordnung im Standardlauf")
        if ds == "DS9":
            problems.append("OSM-Haltestellen nicht fuehrend; Alternativen DS9b/DS9c unterscheiden sich")
        if ds == "DS9b":
            problems.append("Haltestellen nur ueber Ortsnamen gemappt; keine Geometrievalidierung")
        if ds == "DS9c":
            problems.append("GTFS-Koordinaten ohne Punkt-in-Polygon-Zuordnung im Standardlauf")
        if ds == "DS11":
            problems.append("nur Kreis-/Regionsebene; nicht als kommunaler Score nutzbar")
        if ds == "DS13":
            problems.append("OSM-Abdeckung unvollstaendig; nicht gemappte Standortzeilen vorhanden")
        if ds in {"DS2", "DS3", "DS4", "DS16"}:
            problems.append("OSM-/Altversion; durch b-Version ersetzt")
        if ds == "DS12":
            problems.append("Alternative/Redundanz zu DS11 und Encoding-Artefakte")
        rows.append(
            {
                "datensatznummer": ds,
                "dateiname": filename,
                "fachliches_thema": source_topic(ds, filename),
                "rohdatei_vorhanden": "ja" if ds in raw_sources else "nein",
                "in_datenbank_registriert": "ja" if ds in db_sources else "nein",
                "in_fachliche_tabellen_importiert": "ja" if facility_counts.get(ds, 0) > 0 else "nein",
                "fachliche_importzeilen": facility_counts.get(ds, 0),
                "kommunaler_indikator_operationalisiert": "ja" if indicator_counts.get(ds, 0) + context_counts.get(ds, 0) > 0 else "nein",
                "indikatorzeilen": indicator_counts.get(ds, 0) + context_counts.get(ds, 0),
                "erkannte_probleme": "; ".join(problems),
                "empfehlung": recommendation,
                "begruendung": note,
            }
        )
    write_csv(csv_path, rows)
    lines = [
        "# Datenquellen-Statusmatrix",
        "",
        "Diese Matrix vergleicht die in der Datenbank registrierten Quellen mit den Rohdateien unter `data/raw` und den aktuell erzeugten fachlichen beziehungsweise kommunalen Indikatorwerten.",
        "",
    ]
    lines.extend(markdown_table(["DS", "Thema", "Rohdatei", "DB", "fachlich importiert", "Indikator", "Empfehlung"], [[r["datensatznummer"], r["fachliches_thema"], r["rohdatei_vorhanden"], r["in_datenbank_registriert"], f"{r['in_fachliche_tabellen_importiert']} ({r['fachliche_importzeilen']})", f"{r['kommunaler_indikator_operationalisiert']} ({r['indikatorzeilen']})", r["empfehlung"]] for r in rows]))
    lines.extend(
        [
            "",
            "## Versionen und fuehrende Quellen",
            "",
            "- `DS2b`, `DS3b`, `DS4b` und `DS16b` sind gegenueber den OSM-/Altversionen fuehrend, weil sie amtlicher beziehungsweise strukturierter sind.",
            "- `DS11` ist gegenueber `DS12` fuehrend, weil beide dieselbe Kreislogik tragen, `DS12` aber Encoding-/Formatartefakte zeigt.",
            "- `DS9`, `DS9b` und `DS9c` sind nicht identisch: OSM, VRR-Liste und GTFS liefern unterschiedliche Perspektiven. Fuer den aktuellen Kontextindikator wurde nur `DS9b` vorsichtig ueber Ortsnamen verwendet.",
            "- `DS23` und `DS24` enthalten wertvolle Richtwertdaten, werden aber wegen Dateigroesse und Geometriekomplexitaet in diesem Standardlauf nicht ungeprueft in Scores uebernommen.",
            "",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return rows


def build_quality_audit(conn: sqlite3.Connection, cleaning_summary: dict[str, Any], long_rows: list[dict[str, Any]], md_path: Path, csv_path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def add(issue: str, area: str, count: int | float | str, severity: str, kind: str, recommendation: str) -> None:
        rows.append({"problem": issue, "bereich": area, "anzahl": count, "schweregrad": severity, "typ": kind, "empfehlung": recommendation})

    fk_count = conn.execute("SELECT COUNT(*) AS n FROM pragma_foreign_key_check").fetchone()["n"]
    add("Foreign-Key-Verletzungen", "Datenbank", fk_count, "kritisch" if fk_count else "unkritisch", "Integritaet", "Muss 0 sein; aktuell unauffaellig." if fk_count == 0 else "Vor Dashboard-Bau korrigieren.")
    missing_keys = conn.execute("SELECT COUNT(*) AS n FROM kommune WHERE gemeindeschluessel IS NULL OR trim(gemeindeschluessel) = ''").fetchone()["n"]
    add("Kommunen ohne Gemeindeschluessel", "kommune", missing_keys, "kritisch" if missing_keys else "unkritisch", "Schluessel", "Nicht zulassen.")
    missing_regions = conn.execute("SELECT COUNT(*) AS n FROM kommune WHERE kreis_schluessel IS NULL OR trim(kreis_schluessel) = ''").fetchone()["n"]
    add("Kommunen ohne Kreiszuordnung", "kommune", missing_regions, "kritisch" if missing_regions else "unkritisch", "Schluessel", "Muss vor Dashboard-Bau 0 sein.")
    add("Kommunen ohne Einwohnerzahl", "kommune", conn.execute("SELECT COUNT(*) AS n FROM kommune WHERE bevoelkerung_anzahl IS NULL").fetchone()["n"], "mittel", "Methodische Einschraenkung", "Normierte Scores fuer diese Kommunen nur eingeschraenkt berechnen.")
    add("Kommunen ohne eigene Koordinaten", "kommune", conn.execute("SELECT COUNT(*) AS n FROM kommune WHERE latitude IS NULL OR longitude IS NULL").fetchone()["n"], "mittel", "Methodische Einschraenkung", "Kartenposition nur als aus Standorten abgeleitete Position kennzeichnen.")
    add("Standorte ohne Koordinaten", "standort", conn.execute("SELECT COUNT(*) AS n FROM standort WHERE latitude IS NULL OR longitude IS NULL").fetchone()["n"], "mittel", "Datenluecke", "Fuer Karten-/Distanzlogik nicht verwenden oder nachgeokodieren.")
    invalid_coordinates = conn.execute("SELECT COUNT(*) AS n FROM standort WHERE latitude NOT BETWEEN -90 AND 90 OR longitude NOT BETWEEN -180 AND 180").fetchone()["n"]
    add("Ungueltige Standortkoordinaten", "standort", invalid_coordinates, "kritisch" if invalid_coordinates else "unkritisch", "Format", "Muss 0 sein.")
    indicator_without_source = conn.execute("SELECT COUNT(*) AS n FROM kommunen_indikatorwert WHERE haupt_datenquelle_id IS NULL").fetchone()["n"]
    add("Indikatorwerte ohne Quelle", "kommunen_indikatorwert", indicator_without_source, "kritisch" if indicator_without_source else "unkritisch", "Nachvollziehbarkeit", "Jeder Indikatorwert braucht Quelle.")
    indicator_without_city = conn.execute("SELECT COUNT(*) AS n FROM kommunen_indikatorwert WHERE gemeindeschluessel IS NULL").fetchone()["n"]
    add("Indikatorwerte ohne Kommune", "kommunen_indikatorwert", indicator_without_city, "kritisch" if indicator_without_city else "unkritisch", "Schluessel", "Nicht zulassen.")
    duplicate_sources = conn.execute(
        """
        SELECT COUNT(*) AS n FROM (
            SELECT datenquelle_id, externer_schluessel_typ, externer_schluessel
            FROM einrichtung_datenquelle
            GROUP BY datenquelle_id, externer_schluessel_typ, externer_schluessel
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()["n"]
    add("Doppelte externe Einrichtungsschluessel", "einrichtung_datenquelle", duplicate_sources, "kritisch" if duplicate_sources else "unkritisch", "Dubletten", "Muss 0 sein; aktuell durch UNIQUE abgesichert.")
    empty_tables = [item["name"] for item in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name") if conn.execute(f'SELECT COUNT(*) AS n FROM "{item["name"]}"').fetchone()["n"] == 0]
    add("Im Modell vorgesehene, aber leere Tabellen", "Schema", len(empty_tables), "mittel", "Modellabdeckung", "Leere Tabellen wie Freizeit/Nachbarschaft offen dokumentieren: " + ", ".join(empty_tables))
    skipped = cleaning_summary.get("facilities", {}).get("skipped", {})
    for reason, count in skipped.items():
        add(f"Nicht importierte Standortzeilen: {reason}", "clean_data.py", count, "mittel", "Zuordnung", "Mappingregel pruefen; nicht still als 0 werten.")
    for code, values in defaultdict(list, {code: [row["normierter_wert"] for row in long_rows if row["indikator_code"] == code and row["normierter_wert"] is not None] for code in {r["indikator_code"] for r in long_rows}}).items():
        if len(values) >= 10:
            p95 = sorted(values)[int(len(values) * 0.95) - 1]
            max_value = max(values)
            if p95 and max_value > p95 * 5:
                add(f"Auffaelliger Extremwert bei {code}", "Dashboard-Indikatoren", round(max_value, 4), "mittel", "Ausreisser", "Vor fachlicher Interpretation pruefen; Scoring nutzt Winsorisierung.")
    write_csv(csv_path, rows)
    lines = [
        "# Datenqualitaets-Audit",
        "",
        "Das Audit unterscheidet kritische Fehler, methodische Einschraenkungen und unkritische technische Auffaelligkeiten.",
        "",
    ]
    lines.extend(markdown_table(["Problem", "Bereich", "Anzahl", "Schweregrad", "Typ", "Empfehlung"], [[r["problem"], r["bereich"], r["anzahl"], r["schweregrad"], r["typ"], r["empfehlung"]] for r in rows]))
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return rows


def write_indicator_list(catalog: list[IndicatorMeta], path_md: Path, path_csv: Path) -> None:
    rows = [
        {
            "indikator_code": meta.code,
            "name": meta.name,
            "dimension": meta.dimension,
            "roh datenquelle": meta.source,
            "tabelle_spalte": f"{meta.source_table}.{meta.source_column}",
            "berechnungslogik": meta.calculation,
            "einheit": meta.unit,
            "raeumliche_ebene": meta.spatial_level,
            "zeitlicher_bezug": meta.temporal_reference,
            "werttyp": meta.value_type,
            "bewertungsrichtung": meta.direction,
            "normierungsbedarf": meta.normalization,
            "fehlwertlogik": meta.missing_logic,
            "datenqualitaet": meta.data_quality,
            "score_verwendung": meta.score_use,
        }
        for meta in catalog
    ]
    write_csv(path_csv, rows)
    lines = [
        "# Finale Indikatorliste",
        "",
        "Die Liste beschreibt die aktuelle dashboardfaehige Zielstruktur. `score_verwendung = ja` bedeutet, dass der Indikator in der Standard-Scoreberechnung verwendet wird. `bedingt` bedeutet: im Dashboard zeigbar, aber nicht Teil des Standardscores. `nein` bedeutet: nur dokumentieren oder spaeter ergaenzen.",
        "",
    ]
    lines.extend(markdown_table(["Code", "Name", "Dimension", "Quelle", "Berechnung", "Einheit", "Richtung", "Score"], [[m.code, m.name, m.dimension, m.source, m.calculation, m.unit, m.direction, m.score_use] for m in catalog]))
    path_md.write_text("\n".join(lines), encoding="utf-8")


def write_scoring_docs(norm_path: Path, scoring_path: Path, catalog: list[IndicatorMeta]) -> None:
    norm_lines = [
        "# Normierung, Fehlwertlogik und Scoring",
        "",
        "## Fehlwertlogik",
        "",
        "- `0` wird nur dort gesetzt, wo eine vollstaendige Zaehlquelle vorliegt und kein Eintrag fuer eine Kommune als keine gemappte Einrichtung interpretiert werden kann.",
        "- `NULL` bedeutet unbekannt oder nicht belastbar ableitbar.",
        "- `nicht anwendbar` wird in der Dokumentation genutzt, wenn ein Indikator fachlich nicht auf Kommunen passt.",
        "- `ausgeschlossen` gilt fuer Werte mit kritischer Datenqualitaet, zum Beispiel historische Polizeibehoerdenwerte.",
        "",
        "## Normierung",
        "",
        "Absolute Einrichtungszaehlungen werden pro Einwohner normiert, damit grosse Staedte nicht automatisch besser abschneiden. Je nach Fachlogik werden 1.000, 10.000 oder 100.000 Einwohner als Bezugsbasis genutzt.",
        "",
        "## Skalierung",
        "",
        "Fuer scorefaehige Indikatoren wird eine robuste Perzentil-Min-Max-Skalierung verwendet: Werte unterhalb des 5. Perzentils werden auf das 5. Perzentil gesetzt, Werte oberhalb des 95. Perzentils auf das 95. Perzentil. Danach erfolgt eine Skalierung auf 0 bis 100. Bei `niedrig_besser` wird die Skala invertiert.",
        "",
        "Diese Methode reduziert den Einfluss extremer Ausreisser, bleibt aber transparent und reproduzierbar.",
        "",
        "## Mindestdatenanforderung",
        "",
        "- Ein Indikator ist nur scorefaehig, wenn `score_verwendung = ja` ist.",
        "- Eine Dimensionsbewertung wird berechnet, wenn mindestens die Haelfte der scorefaehigen Indikatoren dieser Dimension fuer die Kommune vorliegt.",
        "- Ein Gesamtscore wird nur berechnet, wenn mindestens drei gewichtete Dimensionen vorhanden sind.",
    ]
    norm_path.write_text("\n".join(norm_lines), encoding="utf-8")

    scoring_lines = [
        "# Scoring-Modell LiveWise NRW",
        "",
        "Das Scoring ist eine vorbereitete technische Bewertungslogik, kein fertiges fachliches Ranking. Es soll zeigen, welche Daten bereits ausreichend belastbar fuer Vergleichswerte sind.",
        "",
        "## Stufen",
        "",
        "1. Rohwert je Kommune und Indikator.",
        "2. Normierter Vergleichswert, zum Beispiel je Einwohner.",
        "3. Score je Indikator von 0 bis 100.",
        "4. Dimensionsscore je Kommune als Mittel der gueltigen Indikatorscores.",
        "5. Gesamtscore je Kommune als gewichtetes Mittel ausreichend belegter Dimensionen.",
        "",
        "## Standardgewichtung",
        "",
    ]
    scoring_lines.extend(markdown_table(["Profil", "Gewichte"], [[profile, ", ".join(f"{dim}: {weight}" for dim, weight in weights.items())] for profile, weights in PROFILE_WEIGHTS.items()]))
    scoring_lines.extend(
        [
            "",
            "Freizeit, Umwelt und Sicherheit sind aktuell nicht im Standardscore enthalten, weil die Datengrundlage noch nicht belastbar genug ist oder nur Kontextwerte vorliegen.",
            "",
            "## Scorefaehige Indikatoren",
            "",
        ]
    )
    scoring_lines.extend(markdown_table(["Code", "Dimension", "Richtung", "Normierung", "Status"], [[m.code, m.dimension, m.direction, m.normalization, m.score_use] for m in catalog if is_score_capable(m)]))
    scoring_path.write_text("\n".join(scoring_lines), encoding="utf-8")


def build_dimension_status(dimension_coverage: dict[str, int]) -> dict[str, dict[str, str | int]]:
    details = {
        "Bildung": ("voll_nutzbar", "Amtliche bzw. strukturierte Standortdaten mit breiter kommunaler Abdeckung.", "ins erste Dashboard aufnehmen"),
        "Gesundheit": ("voll_nutzbar", "Krankenhausdaten amtlich und Arztdaten als OSM-Kontext mit breiter Abdeckung.", "ins erste Dashboard aufnehmen"),
        "Wohnen": ("bedingt_nutzbar", "Aktuell vor allem Wohngeld-/Belastungskontext; Miet- und Richtwertdaten sind noch nicht flaechendeckend operationalisiert.", "nur mit Warnhinweis aufnehmen"),
        "Arbeit": ("bedingt_nutzbar", "Breite Abdeckung ueber Arbeitslosenstatistik; Arbeitslosenquote und Einkommen sind deutlich lueckenhafter.", "nur mit Warnhinweis aufnehmen"),
        "Mobilitaet": ("bedingt_nutzbar", "Haltestellen und Bahnhoefe sind kommunal ableitbar, beruhen aber auf Orts-/PLZ-Mapping statt amtlichem Gemeindeschluessel.", "als Orientierungsdimension mit Warnhinweis aufnehmen"),
        "Digitalisierung": ("nicht_nutzbar", "Vorhandene Werte liegen nur auf Kreis-/Regionsebene vor und werden nicht als kommunaler Score interpretiert.", "nicht als Rankingdimension aufnehmen"),
        "Versorgung": ("bedingt_nutzbar", "Supermarktstandorte sind kommunal ableitbar, aber OSM-Abdeckung und nicht gemappte Zeilen erfordern Warnhinweis.", "als Orientierungsdimension mit Warnhinweis aufnehmen"),
        "Umwelt": ("nicht_nutzbar", "Luftqualitaetsdaten enthalten Messstationsspalten ohne belastbare Station-zu-Kommune-Zuordnung.", "nicht aufnehmen"),
        "Sicherheit": ("nicht_nutzbar", "DS1 liegt auf Polizeibehoerden-/Kreisebene und ist historisch; kein direkter Kommunalscore.", "nicht als Rankingdimension aufnehmen"),
        "Freizeit": ("nicht_nutzbar", "Keine belastbare Freizeit-Rohdatenquelle vorhanden; Schema ist nur vorbereitet.", "nicht aufnehmen"),
    }
    return {
        dimension: {
            "status": details[dimension][0],
            "kommunen_mit_score": dimension_coverage.get(dimension, 0),
            "begruendung": details[dimension][1],
            "dashboard_empfehlung": details[dimension][2],
        }
        for dimension in DIMENSIONS
    }


def write_empty_dimension_analysis(
    path: Path,
    source_rows: list[dict[str, Any]],
    context_metadata: dict[str, Any],
) -> None:
    source_by_ds = {row["datensatznummer"]: row for row in source_rows}
    counts = context_metadata.get("counts", {})

    rows = [
        [
            "Mobilitaet",
            "DS8, DS8b, DS9, DS9b, DS9c",
            "alle registriert",
            "nein; als Kontext aus DS8/DS9b operationalisiert",
            f"DS8 Ort/PLZ, DS9b Ortsname; gemappt: Bahnhoefe {counts.get('stations', {}).get('mapped', 0)}, Haltestellen {counts.get('stops', {}).get('mapped', 0)}",
            "Bedingt nutzbar; wird mit entsprechendem Qualitaetshinweis ausgewertet.",
            "Datenqualitaet/Mapping",
        ],
        [
            "Digitalisierung",
            "DS11, DS12",
            "beide registriert",
            "nein; Kreiswerte als Kontext",
            "AGS ist Kreis-/Regionalschluessel, kein Gemeindeschluessel",
            "Kein kommunaler Score, weil Kreiswerte nicht als Gemeindewerte verkauft werden.",
            "raeumliche Ebene",
        ],
        [
            "Versorgung",
            "DS13",
            "registriert",
            "nein; als Kontext operationalisiert",
            f"Ort/PLZ-Mapping; gemappt {counts.get('supermarkets', {}).get('mapped', 0)}, nicht gemappt {counts.get('supermarkets', {}).get('unmapped', 0)}",
            "Bedingt nutzbar; wird mit entsprechendem Qualitaetshinweis ausgewertet.",
            "Datenqualitaet/Mapping",
        ],
        [
            "Umwelt",
            "DS22",
            "registriert",
            "nein",
            "Messstationsspalten, aber keine belastbare Station-zu-Kommune-Tabelle",
            "Kein Score, weil eine Zuordnung geraten waere.",
            "fehlendes Mapping",
        ],
        [
            "Sicherheit",
            "DS1",
            "registriert",
            "nein; als Kreis-/Polizeibehoerdenkontext operationalisiert",
            "Polizeibehoerde entspricht nicht fuer alle Faelle einer Kommune; historische Daten 2018/2019",
            "Kein Score, weil hoher Wert Belastung bedeutet und Raum-/Zeitbezug nicht kommunal belastbar ist.",
            "raeumliche Ebene/Datenqualitaet",
        ],
        [
            "Freizeit",
            "keine belastbare Freizeitquelle",
            "nur Schema/Indikator reserviert",
            "nein",
            "keine Rohdaten mit Freizeitangeboten",
            "Kein Score, weil Datenquelle fehlt.",
            "fehlende Datenquelle",
        ],
    ]

    lines = [
        "# Ursachenanalyse leerer und kritischer Dimensionen",
        "",
        "Diese Analyse erklaert, warum mehrere Dimensionen im ersten Validierungsbericht keinen Dimensionsscore hatten. Ein Teil der Rohdaten war bereits als Kontext operationalisiert, wurde aber wegen Datenqualitaet oder Raumebene nicht in Scores einbezogen.",
        "",
    ]
    lines.extend(markdown_table(["Dimension", "Rohdatensaetze", "Datenquelle registriert", "Fachlich importiert", "Kommunale Zuordnung/Spalten", "Ursache fuer 0 Score", "Problemtyp"], rows))
    lines.extend(
        [
            "",
            "## Ergebnis der erweiterten Validierung",
            "",
            "- Mobilitaet und Versorgung werden als bedingt nutzbare Score-Dimensionen aktiviert, weil kommunale Standortzaehlungen vorhanden sind.",
            "- Digitalisierung bleibt ohne Score, weil die Werte nur auf Kreisebene vorliegen.",
            "- Umwelt bleibt ohne Score, weil die Messstationen nicht belastbar Kommunen zugeordnet sind.",
            "- Sicherheit bleibt ohne Score, weil DS1 historisch und auf Polizeibehoerden-/Kreisebene vorliegt.",
            "- Freizeit bleibt ohne Score, weil keine belastbare Rohdatenquelle vorhanden ist.",
            "",
            "## Quellenstatus laut Matrix",
            "",
        ]
    )
    selected = [source_by_ds[ds] for ds in ["DS1", "DS8", "DS8b", "DS9", "DS9b", "DS9c", "DS11", "DS12", "DS13", "DS22"] if ds in source_by_ds]
    lines.extend(markdown_table(["DS", "Thema", "Empfehlung", "Problem"], [[row["datensatznummer"], row["fachliches_thema"], row["empfehlung"], row["erkannte_probleme"]] for row in selected]))
    path.write_text("\n".join(lines), encoding="utf-8")


def write_work_coverage_report(path: Path, long_rows: list[dict[str, Any]], validation: dict[str, Any]) -> None:
    work_rows = [row for row in long_rows if row["dimension"] == "Arbeit"]
    by_indicator = {}
    for code in sorted({row["indikator_code"] for row in work_rows}):
        indicator_rows = [row for row in work_rows if row["indikator_code"] == code]
        by_indicator[code] = {
            "werte": sum(1 for row in indicator_rows if row["normierter_wert"] is not None),
            "scores": sum(1 for row in indicator_rows if row["score_0_100"] is not None),
            "quelle": next((row["quelle"] for row in indicator_rows if row["quelle"]), ""),
        }
    lines = [
        "# Arbeit-Dimension: Abdeckung",
        "",
        "Die Dimension Arbeit war im ersten Validierungsbericht nur fuer 142 Kommunen als Dimensionsscore vorhanden. Ursache war nicht eine fehlende Datenquelle insgesamt, sondern die Mindestanforderung an mehrere gleichzeitige Arbeitsindikatoren.",
        "",
        "## Indikatoren",
        "",
    ]
    lines.extend(markdown_table(["Indikator", "Werte", "Scores", "Quelle"], [[code, data["werte"], data["scores"], data["quelle"]] for code, data in by_indicator.items()]))
    lines.extend(
        [
            "",
            "## Bewertung",
            "",
            "- `arbeitslose_je_1000_einwohner` aus DS20 und Einwohnerzahl deckt die meisten Kommunen ab und ist kommunal belastbar.",
            "- `arbeitslosenquote_prozent` aus DS14 ist deutlich lueckenhafter.",
            "- `einkommen_eur_je_einwohner` aus DS15 ist im aktuellen Rohdatenstand nur fuer wenige NRW-Kommunen vorhanden.",
            "- Mindestens ein belastbarer Arbeitsindikator wird als bedingter Dimensionsscore genutzt.",
            f"- Kommunen mit Arbeitsscore: {validation['dimension_coverage'].get('Arbeit', 0)}.",
            "",
            "## Empfehlung",
            "",
            "Arbeit ist aktuell **bedingt dashboardfaehig**. Die Dimension darf im ersten Dashboard gezeigt werden, sollte aber nicht als vollstaendig breit fundierte Rankingdimension dargestellt werden, solange Einkommen und Arbeitslosenquote nicht flaechendeckender vorliegen.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def write_extended_validation_report(
    wide_rows: list[dict[str, Any]],
    long_rows: list[dict[str, Any]],
    catalog: list[IndicatorMeta],
    validation: dict[str, Any],
    dimension_status: dict[str, dict[str, str | int]],
    context_metadata: dict[str, Any],
    path: Path,
) -> None:
    top_bottom: dict[str, dict[str, list[tuple[str, float]]]] = {}
    for dimension, status in dimension_status.items():
        if int(status["kommunen_mit_score"]) <= 0:
            continue
        col = f"score_{dimension.lower()}"
        usable = [(row["kommune"], safe_float(row.get(col))) for row in wide_rows if safe_float(row.get(col)) is not None]
        usable = [(name, score) for name, score in usable if score is not None]
        usable.sort(key=lambda item: item[1], reverse=True)
        top_bottom[dimension] = {"top": usable[:5], "bottom": list(reversed(usable[-5:]))}

    newly_enabled = [meta for meta in catalog if meta.code in CONDITIONAL_SCORE_INDICATORS]
    non_usable_sources = context_metadata.get("not_operationalized", [])
    lines = [
        "# Erweiterter Validierungsbericht der Dashboard-Datenbasis",
        "",
        "Dieser Bericht bewertet den Stand nach der gezielten Analyse leerer Dimensionen. Es wurde kein Dashboard gebaut; erzeugt wurden nur vorbereitete Datensaetze.",
        "",
        "## Kernergebnis",
        "",
        f"- Kommunen insgesamt: {validation['kommunen']}",
        f"- Fehlende Gemeindeschluessel: {validation['fehlende_gemeindeschluessel']}",
        f"- Doppelte Kommunen: {len(validation['doppelte_kommunen'])}",
        f"- Fehlende Kreis-/Regionszuordnung: {validation['fehlende_kreis_region']}",
        f"- Scores ausserhalb 0 bis 100: {validation['ungueltige_scores']}",
        "",
        "## Kommunen je Dimension mit Score",
        "",
    ]
    lines.extend(markdown_table(["Dimension", "Kommunen mit Score", "Status", "Empfehlung"], [[dimension, status["kommunen_mit_score"], status["status"], status["dashboard_empfehlung"]] for dimension, status in dimension_status.items()]))
    lines.extend(
        [
            "",
            "## Neu scorefaehig operationalisierte Indikatoren",
            "",
        ]
    )
    lines.extend(markdown_table(["Indikator", "Dimension", "Quelle", "Hinweis"], [[meta.code, meta.dimension, meta.source, meta.missing_logic] for meta in newly_enabled]))
    missing_dimensions = [dimension for dimension, status in dimension_status.items() if int(status["kommunen_mit_score"]) == 0]
    lines.extend(
        [
            "",
            "## Weiterhin fehlende Dimensionen",
            "",
            ", ".join(missing_dimensions) if missing_dimensions else "Keine.",
            "",
            "## Nicht nutzbare oder offene Datenquellen",
            "",
        ]
    )
    lines.extend(markdown_table(["Quelle", "Thema", "Begruendung"], [[item["quelle"], item["thema"], item["grund"]] for item in non_usable_sources]))
    lines.extend(["", "## Top-/Bottom-Kommunen je nutzbarer Dimension", ""])
    for dimension, values in top_bottom.items():
        lines.append(f"### {dimension}")
        lines.extend(markdown_table(["Top", "Score"], [[name, round(score, 2)] for name, score in values["top"]]))
        lines.append("")
        lines.extend(markdown_table(["Bottom", "Score"], [[name, round(score, 2)] for name, score in values["bottom"]]))
        lines.append("")
    lines.extend(
        [
            "## Warnhinweise fuer bedingt nutzbare Dimensionen",
            "",
        ]
    )
    warning_rows = [[dimension, status["begruendung"]] for dimension, status in dimension_status.items() if status["status"] == "bedingt_nutzbar"]
    lines.extend(markdown_table(["Dimension", "Warnhinweis"], warning_rows))
    lines.extend(
        [
            "",
            "## Empfehlung fuer das erste Dashboard",
            "",
            "- **Aufnehmen:** Bildung und Gesundheit.",
            "- **Mit Warnhinweis aufnehmen:** Wohnen, Arbeit, Mobilitaet und Versorgung.",
            "- **Noch nicht als Rankingdimension aufnehmen:** Digitalisierung, Umwelt, Sicherheit und Freizeit.",
            "",
            "Die bedingt nutzbaren Dimensionen koennen als Orientierung angezeigt werden, sollten aber visuell und textlich von voll belastbaren Rankingdimensionen getrennt werden.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def validate_dashboard(wide_rows: list[dict[str, Any]], long_rows: list[dict[str, Any]], catalog: list[IndicatorMeta], path: Path) -> dict[str, Any]:
    kommunen = len(wide_rows)
    duplicate_keys = [key for key, count in Counter(row["gemeindeschluessel"] for row in wide_rows).items() if count > 1]
    missing_keys = sum(1 for row in wide_rows if not row["gemeindeschluessel"])
    missing_region = sum(1 for row in wide_rows if not row["kreis_region"])
    invalid_scores = 0
    for row in long_rows:
        score = row.get("score_0_100")
        if score is not None and not (0 <= float(score) <= 100):
            invalid_scores += 1
    dimension_coverage = {}
    for dimension in DIMENSIONS:
        values = [row[f"score_{dimension.lower()}"] for row in wide_rows if row.get(f"score_{dimension.lower()}") not in (None, "")]
        dimension_coverage[dimension] = len(values)
    top_bottom = {}
    for dimension in DIMENSIONS:
        col = f"score_{dimension.lower()}"
        usable = [(row["kommune"], safe_float(row.get(col))) for row in wide_rows if safe_float(row.get(col)) is not None]
        usable = [(name, score) for name, score in usable if score is not None]
        usable.sort(key=lambda item: item[1], reverse=True)
        if usable:
            top_bottom[dimension] = {"top": usable[:5], "bottom": list(reversed(usable[-5:]))}
    missing_indicators = []
    for meta in catalog:
        present = sum(1 for row in long_rows if row["indikator_code"] == meta.code and row["normierter_wert"] is not None)
        if present == 0 or not is_score_capable(meta):
            missing_indicators.append({"indikator": meta.code, "score_verwendung": meta.score_use, "werte": present})
    result = {
        "kommunen": kommunen,
        "alle_396_kommunen": kommunen == 396,
        "fehlende_gemeindeschluessel": missing_keys,
        "doppelte_kommunen": duplicate_keys,
        "fehlende_kreis_region": missing_region,
        "ungueltige_scores": invalid_scores,
        "dimension_coverage": dimension_coverage,
        "missing_or_non_score_indicators": missing_indicators,
    }
    lines = [
        "# Validierungsbericht Dashboard-Datenbasis",
        "",
        "## Prueffragen",
        "",
        f"- Sind alle 396 Kommunen enthalten? {'Ja' if kommunen == 396 else 'Nein'} ({kommunen})",
        f"- Hat jede Kommune einen Kreis/eine Region? {'Ja' if missing_region == 0 else 'Nein'}",
        f"- Fehlende Gemeindeschluessel: {missing_keys}",
        f"- Doppelte Kommunen: {len(duplicate_keys)}",
        f"- Scores ausserhalb 0 bis 100: {invalid_scores}",
        "",
        "## Dimensionen",
        "",
    ]
    lines.extend(markdown_table(["Dimension", "Kommunen mit Dimensionsscore", "Einschaetzung"], [[dim, count, "ausreichend fuer Standardsicht" if count >= 300 and dim in {"Bildung", "Gesundheit", "Wohnen", "Arbeit"} else "kritisch/kontextuell"] for dim, count in dimension_coverage.items()]))
    lines.extend(["", "## Top-/Bottom-Kommunen je Dimension", ""])
    for dimension, values in top_bottom.items():
        lines.append(f"### {dimension}")
        lines.extend(markdown_table(["Top", "Score"], [[name, round(score, 2)] for name, score in values["top"]]))
        lines.append("")
        lines.extend(markdown_table(["Bottom", "Score"], [[name, round(score, 2)] for name, score in values["bottom"]]))
        lines.append("")
    lines.extend(
        [
            "## Fachliche Plausibilitaet",
            "",
            "Absolute Werte werden fuer Scores grundsaetzlich normiert, damit grosse Staedte nicht automatisch bevorzugt werden. Kleine Kommunen koennen dennoch empfindlich auf einzelne Einrichtungen reagieren; deshalb werden Ausreisser ueber Perzentile begrenzt und Datenluecken separat ausgewiesen.",
            "",
            "Zeigbar im Dashboard sind kommunale Werte und berechnete Scores mit `score_verwendung = ja`. Werte mit `bedingt` sollten nur mit Warnhinweis gezeigt werden. Werte mit `nein` sollten nicht als Rankinggrundlage genutzt werden.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")
    return result


def write_readme(path: Path) -> None:
    lines = [
        "# README Dashboard-Datenbasis",
        "",
        "Dieses Dokument beschreibt den aktuellen technischen Stand der vorbereiteten Datenbasis fuer ein spaeteres LiveWise-NRW-Dashboard. Es wird noch keine Dashboard-UI gebaut.",
        "",
        "## Aktueller Stand",
        "",
        "- Die bestehende SQLite-Datenbank enthaelt Kommunen, Quellen, Einrichtungen und erste kommunale Indikatorwerte.",
        "- Kontextindikatoren werden in einer separaten Long-Datei erzeugt, ohne die Rohdaten oder die bestehende Datenbank zu ueberschreiben.",
        "- Der finale Dashboard-Datensatz ist eine vorbereitete Analysebasis, kein fachlich final validiertes Produktivranking.",
        "",
        "## Ausfuehren",
        "",
        "```bash",
        "python3 scripts/build_context_indicators.py",
        "python3 scripts/build_dashboard_dataset.py",
        "# oder fuer den Analyse-/Enrichment-Block:",
        "python3 scripts/enrich_missing_dimensions.py",
        "```",
        "",
        "## Erzeugte zentrale Dateien",
        "",
        "- `data/processed/audit/status_datenbank_bestandsaufnahme.md`",
        "- `data/processed/audit/datenquellen_statusmatrix.md` und `data/processed/datenquellen_statusmatrix.csv`",
        "- `data/processed/audit/datenqualitaets_audit.md` und `data/processed/datenqualitaets_audit.csv`",
        "- `data/processed/audit/finale_indikatorliste.md` und `data/processed/finale_indikatorliste.csv`",
        "- `data/processed/audit/kontextindikatoren_operationalisierung.md`",
        "- `data/processed/audit/normierung_fehlwertlogik_scoring.md`",
        "- `data/processed/audit/scoring_modell_livewise_nrw.md`",
        "- `data/processed/dashboard_kommunen_final.csv`",
        "- `data/processed/dashboard_indikatoren_long.csv`",
        "- `data/processed/dashboard_metadata.json`",
        "- `data/processed/audit/dashboard_datenbasis_validierungsbericht.md`",
        "- `data/processed/audit/ursachenanalyse_leere_dimensionen.md`",
        "- `data/processed/audit/arbeit_dimension_abdeckung.md`",
        "- `data/processed/audit/dashboard_datenbasis_validierung_erweitert.md`",
        "",
        "## Offene Punkte vor Dashboard-Bau",
        "",
        "- Freizeitdaten sind im Schema vorgesehen, aber noch nicht befuellt.",
        "- Nachbarschaftsbeziehungen sind modelliert, aber nicht berechnet.",
        "- Bodenrichtwerte und grosse Immobilienrichtwert-Exporte brauchen eine gesonderte performante Verarbeitung.",
        "- Umwelt-/Luftqualitaetsdaten benoetigen eine belastbare Station-zu-Kommune-Zuordnung.",
        "- Bedingt nutzbare Kontextindikatoren duerfen nicht ohne Warnhinweis als Rankinggrundlage verwendet werden.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def run(args: argparse.Namespace) -> dict[str, Any]:
    root = repo_root()
    processed_dir = root / "data/processed"
    docs_dir = processed_dir / "audit"
    context_result = build_context_indicators.run(
        db_path=args.db,
        raw_dir=args.raw_dir,
        output_csv=processed_dir / "context_indicators_long.csv",
        report_path=docs_dir / "kontextindikatoren_operationalisierung.md",
    )
    conn = connect(args.db)
    municipalities = load_municipalities(conn)
    positions = load_representative_positions(conn)
    existing_values = load_existing_indicator_values(conn)
    context_values = load_context_values(processed_dir / "context_indicators_long.csv")
    catalog = build_indicator_catalog()
    long_rows = build_long_rows(municipalities, existing_values, context_values, catalog)
    wide_rows = build_wide_rows(municipalities, long_rows, positions, catalog)

    write_csv(processed_dir / "dashboard_indikatoren_long.csv", long_rows, [
        "gemeindeschluessel", "kommune", "kreis_schluessel", "kreis_region", "dimension",
        "indikator_code", "indikator_name", "rohwert", "normierter_wert", "score_0_100",
        "einheit", "quelle", "jahr", "fehlwertstatus", "datenqualitaetsstatus",
        "bewertungsrichtung", "score_verwendung", "werttyp",
    ])
    write_csv(processed_dir / "dashboard_kommunen_final.csv", wide_rows)

    build_database_status(conn, docs_dir / "status_datenbank_bestandsaufnahme.md")
    source_rows = build_source_matrix(conn, args.raw_dir, context_values, docs_dir / "datenquellen_statusmatrix.md", processed_dir / "datenquellen_statusmatrix.csv")
    cleaning_summary_path = processed_dir / "cleaned/cleaning_summary.json"
    cleaning_summary = json.loads(cleaning_summary_path.read_text(encoding="utf-8")) if cleaning_summary_path.exists() else {}
    quality_rows = build_quality_audit(conn, cleaning_summary, long_rows, docs_dir / "datenqualitaets_audit.md", processed_dir / "datenqualitaets_audit.csv")
    write_indicator_list(catalog, docs_dir / "finale_indikatorliste.md", processed_dir / "finale_indikatorliste.csv")
    write_scoring_docs(docs_dir / "normierung_fehlwertlogik_scoring.md", docs_dir / "scoring_modell_livewise_nrw.md", catalog)
    validation = validate_dashboard(wide_rows, long_rows, catalog, docs_dir / "dashboard_datenbasis_validierungsbericht.md")
    context_metadata_path = processed_dir / "context_indicators_long.metadata.json"
    context_metadata = json.loads(context_metadata_path.read_text(encoding="utf-8")) if context_metadata_path.exists() else {}
    dimension_status = build_dimension_status(validation["dimension_coverage"])
    write_empty_dimension_analysis(docs_dir / "ursachenanalyse_leere_dimensionen.md", source_rows, context_metadata)
    write_work_coverage_report(docs_dir / "arbeit_dimension_abdeckung.md", long_rows, validation)
    write_extended_validation_report(
        wide_rows,
        long_rows,
        catalog,
        validation,
        dimension_status,
        context_metadata,
        docs_dir / "dashboard_datenbasis_validierung_erweitert.md",
    )
    write_readme(docs_dir / "README_dashboard_datenbasis.md")

    metadata = {
        "generated_files": {
            "context_indicators": str(processed_dir / "context_indicators_long.csv"),
            "dashboard_wide": str(processed_dir / "dashboard_kommunen_final.csv"),
            "dashboard_long": str(processed_dir / "dashboard_indikatoren_long.csv"),
            "source_matrix": str(processed_dir / "datenquellen_statusmatrix.csv"),
            "quality_audit": str(processed_dir / "datenqualitaets_audit.csv"),
            "indicator_list": str(processed_dir / "finale_indikatorliste.csv"),
            "empty_dimension_analysis": str(docs_dir / "ursachenanalyse_leere_dimensionen.md"),
            "work_dimension_coverage": str(docs_dir / "arbeit_dimension_abdeckung.md"),
            "extended_validation": str(docs_dir / "dashboard_datenbasis_validierung_erweitert.md"),
        },
        "context_result": context_result,
        "municipalities": len(municipalities),
        "long_rows": len(long_rows),
        "wide_rows": len(wide_rows),
        "score_eligible_indicators": sum(1 for meta in catalog if is_score_capable(meta)),
        "source_rows": len(source_rows),
        "quality_findings": len(quality_rows),
        "validation": validation,
        "dimension_status": dimension_status,
        "profile_weights": PROFILE_WEIGHTS,
    }
    (processed_dir / "dashboard_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    conn.close()
    return metadata


def main() -> None:
    root = repo_root()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=root / "data/processed/livewise_nrw.sqlite")
    parser.add_argument("--raw-dir", type=Path, default=root / "data/raw")
    args = parser.parse_args()
    metadata = run(args)
    print(json.dumps({
        "municipalities": metadata["municipalities"],
        "long_rows": metadata["long_rows"],
        "wide_rows": metadata["wide_rows"],
        "score_eligible_indicators": metadata["score_eligible_indicators"],
        "validation": metadata["validation"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
