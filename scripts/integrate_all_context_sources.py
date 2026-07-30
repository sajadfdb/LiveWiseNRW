#!/usr/bin/env python3
"""Integrate direct, derived, and inherited context indicators for LiveWise NRW.

The script does not modify raw data or the existing SQLite database. It creates
context files and records the spatial-level logic used for
direct municipality values, derived municipality mappings, inherited district
values, station-derived values, and sources that remain open.
"""

from __future__ import annotations

import csv
import json
import math
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any, Iterable


MISSING = {"", ".", "-", "--", "na", "n/a", "nan", "null", "none"}

MOJIBAKE = {
    "D\x9f": "Dü",
    "M\x9f": "Mü",
    "d\x9f": "dü",
    "m\x9f": "mü",
    "\x9f": "ü",
    "\x8a": "ä",
    "\x9a": "ö",
    "\x8e": "Ä",
    "\x9e": "Ö",
    "\xa7": "ß",
}

QUALITY_FACTORS = {
    "Kommune_direkt": 1.0,
    "Kommune_abgeleitet": 0.8,
    "Kreis_vererbt": 0.6,
    "Region_vererbt": 0.6,
    "Polizeibehoerde_vererbt": 0.5,
    "Station_abgeleitet": 0.5,
    "Landeskontext": 0.4,
    "nicht_zuordenbar": 0.0,
}


@dataclass(frozen=True)
class Municipality:
    gemeindeschluessel: str
    kommune: str
    kreis_schluessel: str
    kreis_region: str
    bevoelkerung: float | None


@dataclass(frozen=True)
class IndicatorDef:
    code: str
    name: str
    dimension: str
    source: str
    calculation: str
    unit: str
    original_level: str
    dashboard_level: str
    mapping_method: str
    higher_is_better: bool
    score_use: str
    quality_status: str
    note: str


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def raise_field_limit() -> None:
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit //= 10


def clean_text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    for bad, good in MOJIBAKE.items():
        text = text.replace(bad, good)
    return text


def normalize_name(value: object) -> str:
    text = clean_text(value).casefold()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("ß", "ss")
    replacements = [
        ("kreisfreie stadt", ""),
        ("krfr. stadt", ""),
        ("krfr stadt", ""),
        ("staedteregion", "städteregion"),
        ("städteregion", ""),
        ("regierungsbezirk", ""),
        ("reg bez", ""),
        ("kreis", ""),
        ("stadt", ""),
        ("gemeinde", ""),
        ("landeshauptstadt", ""),
        ("bundesstadt", ""),
        ("(ab 21.10.2009)", ""),
    ]
    for old, new in replacements:
        text = text.replace(old, new)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def parse_float(value: object) -> float | None:
    text = clean_text(value)
    if not text or text.casefold() in MISSING:
        return None
    if text.startswith("<"):
        # Measurement below detection threshold: use the threshold as a conservative value.
        text = text[1:]
    text = text.replace("\u00a0", " ")
    text = re.sub(r"[^0-9,.\-]", "", text)
    text = text.strip(",.")
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        parts = text.split(",")
        if len(parts) == 2:
            text = parts[0] + "." + parts[1]
        else:
            text = parts[0] + "." + "".join(parts[1:])
    try:
        result = float(text)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def per_population_factor(unit: str) -> float | None:
    unit_cf = clean_text(unit).casefold()
    match = re.search(r"je\s+([0-9][0-9.\s]*)\s*einwohner", unit_cf)
    if not match:
        return None
    number = re.sub(r"\D", "", match.group(1))
    if not number:
        return None
    try:
        return float(number)
    except ValueError:
        return None


def value_from_existing_context(
    row: dict[str, str],
    indicator: IndicatorDef,
    municipality: Municipality,
) -> float | None:
    normalized = parse_float(row.get("normierter_wert"))
    if normalized is not None:
        return normalized

    raw = parse_float(row.get("rohwert"))
    if raw is None:
        return None

    # Aeltere Basiszeilen enthalten fuer aggregierte Werte teilweise keinen
    # normierten Wert.
    # facility counts. In those cases the raw value is an absolute count even
    # though the indicator is defined as "je Einwohner". Recompute the rate
    # instead of scoring absolute counts as if they were rates.
    if (row.get("werttyp") or "").casefold() == "aggregiert":
        factor = per_population_factor(indicator.unit)
        if factor is not None and municipality.bevoelkerung and municipality.bevoelkerung > 0:
            return raw / municipality.bevoelkerung * factor

    return raw


def format_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return str(value)


def read_csv_dicts(path: Path, encoding: str | None = None, delimiter: str | None = None) -> Iterable[dict[str, str]]:
    if encoding is None or delimiter is None:
        sample = path.open("rb").read(65536)
        detected_encoding = encoding
        for enc in ["utf-8-sig", "utf-8", "latin1", "cp1252"]:
            try:
                decoded = sample.decode(enc)
                detected_encoding = enc
                break
            except UnicodeDecodeError:
                continue
        encoding = detected_encoding or "utf-8"
        if delimiter is None:
            try:
                delimiter = csv.Sniffer().sniff(decoded, delimiters=",;\t|").delimiter
            except Exception:
                delimiter = ";"
    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        for row in reader:
            yield {clean_text(key): clean_text(value) for key, value in row.items() if key is not None}


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        seen: set[str] = set()
        fieldnames = []
        for row in rows:
            for key in row:
                if key not in seen:
                    seen.add(key)
                    fieldnames.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: format_value(row.get(key)) for key in fieldnames})


def markdown_table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(str(cell).replace("\n", " ") for cell in row) + " |")
    return "\n".join(lines)


def load_municipalities(db_path: Path) -> tuple[
    dict[str, Municipality],
    dict[str, list[str]],
    dict[str, list[str]],
    dict[str, str],
    dict[str, str],
]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT k.gemeindeschluessel, k.name AS kommune, k.kreis_schluessel,
               kr.name AS kreis_region, k.bevoelkerung_anzahl
        FROM kommune k
        JOIN kreis_region kr ON kr.kreis_schluessel = k.kreis_schluessel
        ORDER BY k.gemeindeschluessel
        """
    ).fetchall()
    municipalities: dict[str, Municipality] = {}
    by_name: dict[str, list[str]] = defaultdict(list)
    by_kreis: dict[str, list[str]] = defaultdict(list)
    kreis_name_map: dict[str, str] = {}
    for row in rows:
        municipality = Municipality(
            gemeindeschluessel=row["gemeindeschluessel"],
            kommune=row["kommune"],
            kreis_schluessel=row["kreis_schluessel"],
            kreis_region=row["kreis_region"],
            bevoelkerung=float(row["bevoelkerung_anzahl"]) if row["bevoelkerung_anzahl"] is not None else None,
        )
        municipalities[municipality.gemeindeschluessel] = municipality
        by_name[normalize_name(municipality.kommune)].append(municipality.gemeindeschluessel)
        by_kreis[municipality.kreis_schluessel].append(municipality.gemeindeschluessel)
        kreis_name_map[normalize_name(municipality.kreis_region)] = municipality.kreis_schluessel
    plz_map: dict[str, str] = {}
    for row in conn.execute(
        """
        SELECT plz, COUNT(DISTINCT gemeindeschluessel) AS n, MIN(gemeindeschluessel) AS ags
        FROM standort
        WHERE plz IS NOT NULL AND trim(plz) <> ''
        GROUP BY plz
        HAVING COUNT(DISTINCT gemeindeschluessel) = 1
        """
    ):
        plz_map[clean_text(row["plz"])] = row["ags"]
    conn.close()
    unique_name = {name: values[0] for name, values in by_name.items() if len(values) == 1 and name}
    return municipalities, by_name, by_kreis, kreis_name_map, plz_map | unique_name


def resolve_by_code(
    code: object,
    municipalities: dict[str, Municipality],
    by_kreis: dict[str, list[str]],
) -> tuple[list[str], str, str, str, str] | None:
    digits = re.sub(r"\D", "", clean_text(code))
    if not digits:
        return None
    if len(digits) == 8 and digits in municipalities:
        return [digits], "Kommune", "Kommune", "Kommune_direkt", "Direkter amtlicher Gemeindeschlüssel."
    if len(digits) == 7 and ("0" + digits) in municipalities:
        return ["0" + digits], "Kommune", "Kommune", "Kommune_direkt", "Direkter amtlicher Gemeindeschlüssel mit führender 0 ergänzt."
    if len(digits) == 5 and digits in by_kreis:
        return by_kreis[digits], "Kreis", "Kommune", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt"
    if len(digits) == 4 and ("0" + digits) in by_kreis:
        return by_kreis["0" + digits], "Kreis", "Kommune", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt"
    if len(digits) in {1, 2}:
        return list(municipalities), "Land/Region", "Kommune", "Region_vererbt", "Übergeordneter Regionswert_auf_Kommunen_vererbt"
    return None


def resolve_by_name(
    raw_name: object,
    municipalities: dict[str, Municipality],
    by_name: dict[str, list[str]],
    by_kreis: dict[str, list[str]],
    kreis_name_map: dict[str, str],
) -> tuple[list[str], str, str, str, str] | None:
    text = clean_text(raw_name)
    norm = normalize_name(text)
    if not norm:
        return None
    if "nordrhein" in norm or norm in {"nrw", "land"}:
        return list(municipalities), "Land", "Kommune", "Landeskontext", "Landeswert_als_Kontext_auf_alle_Kommunen_übertragen"
    is_kreis = "kreis" in text.casefold() and "krfr" not in text.casefold() and "kreisfrei" not in text.casefold()
    if is_kreis and norm in kreis_name_map:
        kreis = kreis_name_map[norm]
        return by_kreis[kreis], "Kreis", "Kommune", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt"
    if norm in by_name and len(by_name[norm]) == 1:
        return by_name[norm], "Kommune", "Kommune", "Kommune_direkt", "Eindeutige Zuordnung über Kommunenamen."
    if norm in kreis_name_map:
        kreis = kreis_name_map[norm]
        return by_kreis[kreis], "Kreis", "Kommune", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt"
    return None


def make_row(
    municipality: Municipality,
    indicator: IndicatorDef,
    value: float | None,
    *,
    year: str = "",
    original_level: str | None = None,
    dashboard_level: str | None = None,
    method: str | None = None,
    value_inherited: bool | None = None,
    note: str | None = None,
    quality_status: str | None = None,
    score_status: str | None = None,
) -> dict[str, Any]:
    method = method or indicator.mapping_method
    dashboard_code = dashboard_level or indicator.dashboard_level
    inherited = value_inherited
    if inherited is None:
        inherited = dashboard_code in {"Kreis_vererbt", "Region_vererbt", "Polizeibehoerde_vererbt", "Landeskontext"}
    return {
        "gemeindeschluessel": municipality.gemeindeschluessel,
        "kommune": municipality.kommune,
        "kreis_region": municipality.kreis_region,
        "dimension": indicator.dimension,
        "indikator_code": indicator.code,
        "indikator_name": indicator.name,
        "rohwert": value,
        "einheit": indicator.unit,
        "quelle": indicator.source,
        "jahr": year,
        "raumebene_original": original_level or indicator.original_level,
        "raumebene_dashboard": "Kommune",
        "zuordnungsmethode": method,
        "vererbter_wert_bool": "true" if inherited else "false",
        "methodischer_hinweis": note or indicator.note,
        "datenqualitaetsstatus": quality_status or indicator.quality_status,
        "score_status": score_status or indicator.score_use,
    }


def add_indicator(
    rows: list[dict[str, Any]],
    indicator: IndicatorDef,
    ags_list: Iterable[str],
    municipalities: dict[str, Municipality],
    value: float | None,
    *,
    year: str = "",
    original_level: str | None = None,
    method: str | None = None,
    dashboard_code: str | None = None,
    note: str | None = None,
    quality_status: str | None = None,
    score_status: str | None = None,
) -> None:
    if value is None:
        return
    dashboard_code = dashboard_code or indicator.dashboard_level
    for ags in ags_list:
        municipality = municipalities.get(ags)
        if municipality is None:
            continue
        rows.append(
            make_row(
                municipality,
                indicator,
                value,
                year=year,
                original_level=original_level,
                dashboard_level=dashboard_code,
                method=method,
                value_inherited=dashboard_code in {"Kreis_vererbt", "Region_vererbt", "Polizeibehoerde_vererbt", "Landeskontext"},
                note=note,
                quality_status=quality_status,
                score_status=score_status,
            )
        )


def base_indicators() -> dict[str, IndicatorDef]:
    return {
        "anzahl_schulen": IndicatorDef("anzahl_schulen", "Schulen je 10.000 Einwohner", "Bildung", "DS2b", "Anzahl Schulen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune", "Kommune_direkt", "Direkter Gemeindeschlüssel aus SQLite", True, "scorefähig", "direkt", "Direkter kommunaler Standortindikator."),
        "anzahl_kitas": IndicatorDef("anzahl_kitas", "Kitas je 10.000 Einwohner", "Bildung", "DS3b", "Anzahl Kitas / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune", "Kommune_direkt", "Direkter Gemeindeschlüssel aus SQLite", True, "scorefähig", "direkt", "Direkter kommunaler Standortindikator."),
        "u3_plaetze_anzahl": IndicatorDef("u3_plaetze_anzahl", "U3-Plätze je 1.000 Einwohner", "Bildung", "DS3b", "U3-Plätze / Einwohnerzahl * 1.000", "je 1.000 Einwohner", "Kommune", "Kommune_direkt", "Direkter Gemeindeschlüssel aus SQLite", True, "scorefähig", "direkt", "Direkter kommunaler Standortindikator."),
        "ue3_plaetze_anzahl": IndicatorDef("ue3_plaetze_anzahl", "Ü3-Plätze je 1.000 Einwohner", "Bildung", "DS3b", "Ü3-Plätze / Einwohnerzahl * 1.000", "je 1.000 Einwohner", "Kommune", "Kommune_direkt", "Direkter Gemeindeschlüssel aus SQLite", True, "scorefähig", "direkt", "Direkter kommunaler Standortindikator."),
        "anzahl_hochschulen": IndicatorDef("anzahl_hochschulen", "Hochschulen je 100.000 Einwohner", "Bildung", "DS4b", "Anzahl Hochschulen / Einwohnerzahl * 100.000", "je 100.000 Einwohner", "Kommune", "Kommune_direkt", "Direkter Gemeindeschlüssel aus SQLite", True, "scorefähig", "direkt", "Direkter kommunaler Standortindikator."),
        "anzahl_forschungseinrichtungen": IndicatorDef("anzahl_forschungseinrichtungen", "Forschungseinrichtungen je 100.000 Einwohner", "Bildung", "DS5", "Anzahl Forschungseinrichtungen / Einwohnerzahl * 100.000", "je 100.000 Einwohner", "Kommune", "Kommune_direkt", "Direkter Gemeindeschlüssel aus SQLite", True, "scorefähig", "direkt", "Direkter kommunaler Standortindikator."),
        "anzahl_krankenhaeuser": IndicatorDef("anzahl_krankenhaeuser", "Krankenhäuser je 100.000 Einwohner", "Gesundheit", "DS16b", "Anzahl Krankenhäuser / Einwohnerzahl * 100.000", "je 100.000 Einwohner", "Kommune", "Kommune_direkt", "Direkter Gemeindeschlüssel aus SQLite", True, "scorefähig", "direkt", "Direkter kommunaler Standortindikator."),
        "anzahl_arztpraxen": IndicatorDef("anzahl_arztpraxen", "Arztpraxen je 10.000 Einwohner", "Gesundheit", "DS17", "Anzahl Arztpraxen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune", "Kommune_abgeleitet", "OSM-Ort/PLZ/Adresse auf Kommune abgeleitet", True, "scorefähig", "abgeleitet", "Kommunal ableitbarer Standortindikator mit Mapping-Hinweis."),
        "fachrichtungen_anzahl": IndicatorDef("fachrichtungen_anzahl", "Fachrichtungen je 10.000 Einwohner", "Gesundheit", "DS17", "Anzahl Fachrichtungen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune", "Kommune_abgeleitet", "OSM-Ort/PLZ/Adresse auf Kommune abgeleitet", True, "scorefähig", "abgeleitet", "Kommunal ableitbarer Standortindikator mit Mapping-Hinweis."),
        "arbeitslosenquote_prozent": IndicatorDef("arbeitslosenquote_prozent", "Arbeitslosenquote", "Arbeit", "DS14", "Neuester Statistikwert", "Prozent", "Kommune/Kreis", "Kommune_direkt", "Regionalcode direkt oder Kreiswert vererbt", False, "scorefähig", "direkt", "Arbeitsmarktkontext, niedriger ist besser."),
        "arbeitslose_je_1000_einwohner": IndicatorDef("arbeitslose_je_1000_einwohner", "Arbeitslose je 1.000 Einwohner", "Arbeit", "DS20+DS10", "Arbeitslose / Einwohnerzahl * 1.000", "je 1.000 Einwohner", "Kommune", "Kommune_direkt", "Regionalcode direkt", False, "scorefähig", "direkt", "Arbeitsmarktkontext, niedriger ist besser."),
        "einkommen_eur_je_einwohner": IndicatorDef("einkommen_eur_je_einwohner", "Verfügbares Einkommen je Einwohner", "Arbeit", "DS15", "Neuester Statistikwert", "EUR je Einwohner", "Kommune/Kreis", "Kommune_direkt", "Regionalcode direkt oder Kreiswert vererbt", True, "scorefähig", "direkt", "Einkommenskontext, höher ist besser."),
        "immobilienrichtwert_median_eur_qm": IndicatorDef("immobilienrichtwert_median_eur_qm", "Median Immobilienrichtwert", "Wohnen", "DS7", "Median der Richtwertzonen je Kommune", "EUR/qm", "Kommune", "Kommune_abgeleitet", "Gemeindeschlüssel/Zone auf Kommune aggregiert", False, "bedingt_nutzbar", "abgeleitet", "Preisindikator, niedriger ist günstiger."),
        "wohngeldhaushalte_je_1000_einwohner": IndicatorDef("wohngeldhaushalte_je_1000_einwohner", "Wohngeldhaushalte je 1.000 Einwohner", "Wohnen", "DS18+DS10", "Wohngeldhaushalte / Einwohnerzahl * 1.000", "je 1.000 Einwohner", "Kommune/Kreis", "Kommune_direkt", "Regionalcode direkt oder Kreiswert vererbt", False, "scorefähig", "direkt", "Belastungskontext, niedriger ist besser."),
        "supermaerkte_anzahl": IndicatorDef("supermaerkte_anzahl", "Supermärkte je 10.000 Einwohner", "Versorgung", "DS13", "Gemappte Supermärkte / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Adresse/Ort/PLZ", "Kommune_abgeleitet", "OSM-Ort/PLZ/Adresse auf Kommune abgeleitet", True, "bedingt_nutzbar", "abgeleitet", "OSM-basierter Versorgungsindikator."),
        "haltestellen_anzahl": IndicatorDef("haltestellen_anzahl", "Haltestellen je 10.000 Einwohner", "Mobilität", "DS9b", "Gemappte Haltestellen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Ort", "Kommune_abgeleitet", "Ortsname auf Kommune abgeleitet", True, "bedingt_nutzbar", "abgeleitet", "Haltestellenkontext aus Ortsmapping."),
        "bahnhoefe_anzahl": IndicatorDef("bahnhoefe_anzahl", "Bahnhöfe je 100.000 Einwohner", "Mobilität", "DS8", "Gemappte Bahnhöfe / Einwohnerzahl * 100.000", "je 100.000 Einwohner", "Ort/Standort", "Kommune_abgeleitet", "Ortsname/Standort auf Kommune abgeleitet", True, "bedingt_nutzbar", "abgeleitet", "Bahnhofskontext aus Standortmapping."),
    }


def indicator_definitions() -> dict[str, IndicatorDef]:
    indicators = base_indicators()
    indicators.update(
        {
            "miete_brutto_kalt_eur_qm": IndicatorDef("miete_brutto_kalt_eur_qm", "Mietkennzahl brutto kalt je Quadratmeter", "Wohnen", "DS6", "Haushaltstyp Insgesamt, miete_kennzahl_1_eur_qm", "EUR/qm", "Kreis/kreisfreie Stadt", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt", False, "bedingt_nutzbar", "kontextwert", "Mietwert wurde auf Kreisebene erhoben und allen Kommunen des Kreises zugeordnet."),
            "miete_brutto_kalt_eur_monat": IndicatorDef("miete_brutto_kalt_eur_monat", "Mietkennzahl brutto kalt je Monat", "Wohnen", "DS6", "Haushaltstyp Insgesamt, miete_kennzahl_2_eur_monat", "EUR/Monat", "Kreis/kreisfreie Stadt", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt", False, "bedingt_nutzbar", "kontextwert", "Mietwert wurde auf Kreisebene erhoben und allen Kommunen des Kreises zugeordnet."),
            "bahnhofsqualitaet_2019": IndicatorDef("bahnhofsqualitaet_2019", "Bahnhofsqualität 2019", "Mobilität", "DS8b", "Qualitätswert je eindeutig zugeordneter Bahnhofsgemeinde, Median je Kommune", "Indexpunkte", "Bahnhof/Ort", "Kommune_abgeleitet", "Bahnhofsname_eindeutig_auf_Kommune_abgeleitet", True, "bedingt_nutzbar", "abgeleitet", "Bahnhofsqualität wird über den Bahnhofsnamen einer Kommune zugeordnet."),
            "haltestellen_osm_anzahl": IndicatorDef("haltestellen_osm_anzahl", "OSM-Haltestellen je 10.000 Einwohner", "Mobilität", "DS9", "OSM-Haltestellen mit eindeutigem Ort / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Ort/OSM", "Kommune_abgeleitet", "OSM-Ort_eindeutig_auf_Kommune_abgeleitet", True, "bedingt_nutzbar", "abgeleitet", "Nur Haltestellen mit eindeutigem Ortsbezug wurden übernommen."),
            "haltestellen_gtfs_anzahl": IndicatorDef("haltestellen_gtfs_anzahl", "GTFS-Haltestellen je 10.000 Einwohner", "Mobilität", "DS9c", "GTFS-Haltestellen mit parsbarem Ortsnamen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "GTFS-Stop", "Kommune_abgeleitet", "Ortsname_aus_GTFS_Stopname_abgeleitet", True, "bedingt_nutzbar", "abgeleitet", "Nur GTFS-Haltestellen mit eindeutigem Ortsbezug wurden übernommen."),
            "glasfaser_km_je_10000_einwohner_kreis": IndicatorDef("glasfaser_km_je_10000_einwohner_kreis", "Glasfaserleitung je 10.000 Einwohner im Kreis", "Digitalisierung", "DS11", "Kreiswert / Kreisbevölkerung * 10.000", "km je 10.000 Einwohner", "Kreis", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt", True, "bedingt_nutzbar", "kontextwert", "Dieser Wert beschreibt den Kreis, nicht die einzelne Kommune."),
            "points_of_presence_je_100000_einwohner_kreis": IndicatorDef("points_of_presence_je_100000_einwohner_kreis", "Points of Presence je 100.000 Einwohner im Kreis", "Digitalisierung", "DS11", "Kreiswert / Kreisbevölkerung * 100.000", "PoP je 100.000 Einwohner", "Kreis", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt", True, "bedingt_nutzbar", "kontextwert", "Dieser Wert beschreibt den Kreis, nicht die einzelne Kommune."),
            "breitband_glasfaser_km_je_10000_einwohner_kreis": IndicatorDef("breitband_glasfaser_km_je_10000_einwohner_kreis", "Breitband-Glasfaser je 10.000 Einwohner im Kreis", "Digitalisierung", "DS12", "Kreiswert / Kreisbevölkerung * 10.000", "km je 10.000 Einwohner", "Kreis", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt", True, "bedingt_nutzbar", "kontextwert", "DS12 ist eine zweite Breitbandquelle auf Kreisebene; Werte sind Kontextwerte."),
            "breitband_pop_je_100000_einwohner_kreis": IndicatorDef("breitband_pop_je_100000_einwohner_kreis", "Breitband-Points-of-Presence je 100.000 Einwohner im Kreis", "Digitalisierung", "DS12", "Kreiswert / Kreisbevölkerung * 100.000", "PoP je 100.000 Einwohner", "Kreis", "Kreis_vererbt", "Kreiswert_auf_zugehörige_Kommunen_vererbt", True, "bedingt_nutzbar", "kontextwert", "DS12 ist eine zweite Breitbandquelle auf Kreisebene; Werte sind Kontextwerte."),
            "polizeifaelle_je_1000_einwohner_2019_kreis": IndicatorDef("polizeifaelle_je_1000_einwohner_2019_kreis", "Polizeiliche Fälle je 1.000 Einwohner 2019", "Sicherheit", "DS1", "Polizeibehörden-/Kreiswert / Einwohnerzahl * 1.000", "Fälle je 1.000 Einwohner", "Polizeibehörde/Kreis", "Polizeibehoerde_vererbt", "Polizeibehördenwert_auf_zugehörige_Kommunen_vererbt", False, "bedingt_nutzbar", "kontextwert_historisch", "Historischer Polizeibehörden-/Kreiswert; beschreibt nicht die einzelne Kommune."),
            "arbeitsvolumen_erwerbstaetige_stunden_je_einwohner": IndicatorDef("arbeitsvolumen_erwerbstaetige_stunden_je_einwohner", "Arbeitsvolumen Erwerbstätige je Einwohner", "Arbeit", "DS19", "Mio. Stunden * 1.000.000 / Einwohner im Kreis oder in der Kommune", "Stunden je Einwohner", "Kreis/kreisfreie Stadt", "Kreis_vererbt", "Regionalcode_direkt_oder_Kreiswert_vererbt", True, "bedingt_nutzbar", "kontextwert", "Arbeitsvolumen auf Kreis-/Stadtebene; bei Kreisen auf Kommunen vererbt."),
            "einbuergerungen_je_10000_einwohner": IndicatorDef("einbuergerungen_je_10000_einwohner", "Einbürgerungen je 10.000 Einwohner", "Demografie/Integration", "DS21", "Einbürgerungen / Einwohnerzahl * 10.000", "je 10.000 Einwohner", "Kommune/Kreis", "Kommune_direkt", "Regionalcode_direkt_oder_Kreiswert_vererbt", True, "bedingt_nutzbar", "direkt_oder_kontext", "Integrations-/Demografiekontext; direkte Kommunalwerte bevorzugt, Kreiswerte vererbbar."),
            "luft_no2_mittelwert_station": IndicatorDef("luft_no2_mittelwert_station", "Stickstoffdioxid-Mittelwert der zugeordneten Messstation", "Umwelt", "DS22", "Mittelwert der NO2-Stationsspalten je zugeordneter Kommune", "µg/m³", "Messstation", "Station_abgeleitet", "Stationscode_manuell_auf_Kommune_abgeleitet", False, "bedingt_nutzbar", "stationswert", "Stationswert wurde einer Kommune zugeordnet; er beschreibt die Messstation, nicht die ganze Kommune."),
            "luft_pm10_mittelwert_station": IndicatorDef("luft_pm10_mittelwert_station", "PM10-Mittelwert der zugeordneten Messstation", "Umwelt", "DS22", "Mittelwert der PM10-Stationsspalten je zugeordneter Kommune", "µg/m³", "Messstation", "Station_abgeleitet", "Stationscode_manuell_auf_Kommune_abgeleitet", False, "bedingt_nutzbar", "stationswert", "Stationswert wurde einer Kommune zugeordnet; er beschreibt die Messstation, nicht die ganze Kommune."),
            "bodenrichtwert_median_eur_qm": IndicatorDef("bodenrichtwert_median_eur_qm", "Median Bodenrichtwert", "Wohnen", "DS23", "Median der Bodenrichtwerte je Kommune", "EUR/qm", "Kommune", "Kommune_direkt", "Gemeindeschlüssel_im_Geometrieexport", False, "bedingt_nutzbar", "direkt", "Bodenrichtwerte wurden je Kommune aggregiert; niedriger ist günstiger."),
            "immobilienrichtwert_direkt_median_eur_qm": IndicatorDef("immobilienrichtwert_direkt_median_eur_qm", "Median Immobilienrichtwert (Direktwerte)", "Wohnen", "DS24", "Median der Immobilienrichtwerte je Kommune", "EUR/qm", "Kommune", "Kommune_direkt", "Gemeindeschlüssel_im_Geometrieexport", False, "bedingt_nutzbar", "direkt", "Immobilienrichtwerte wurden je Kommune aggregiert; niedriger ist günstiger."),
        }
    )
    return indicators


def load_existing_context(processed_dir: Path, municipalities: dict[str, Municipality], indicators: dict[str, IndicatorDef]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    # DS11 wird unten mit eindeutigen Kontextmetadaten neu aufgebaut. Die
    # bisherigen Zeilen zusaetzlich zu behalten wuerde dieselbe Quelle doppelt
    # gewichten.
    skip_from_basis = {"glasfaser_km_je_10000_einwohner_kreis", "points_of_presence_je_100000_einwohner_kreis"}
    # Die Long-Datei kombiniert SQLite und die vorherige Kontextintegration.
    path = processed_dir / "dashboard_indikatoren_long.csv"
    for row in read_csv_dicts(path, encoding="utf-8", delimiter=","):
        code = row.get("indikator_code", "")
        if code in skip_from_basis:
            continue
        indicator = indicators.get(code)
        ags = row.get("gemeindeschluessel", "")
        if indicator is None or ags not in municipalities:
            continue
        value = value_from_existing_context(row, indicator, municipalities[ags])
        if value is None:
            continue
        old_level = clean_text(row.get("werttyp"))
        dashboard_code = indicator.dashboard_level
        if code in {"haltestellen_anzahl", "bahnhoefe_anzahl", "supermaerkte_anzahl", "anzahl_arztpraxen", "fachrichtungen_anzahl"}:
            dashboard_code = "Kommune_abgeleitet"
        if code in {"glasfaser_km_je_10000_einwohner_kreis", "points_of_presence_je_100000_einwohner_kreis"}:
            dashboard_code = "Kreis_vererbt"
        if code == "polizeifaelle_je_1000_einwohner_2019_kreis":
            dashboard_code = "Polizeibehoerde_vererbt"
        rows.append(
            make_row(
                municipalities[ags],
                indicator,
                value,
                year=row.get("jahr", ""),
                original_level=indicator.original_level,
                dashboard_level=dashboard_code,
                method=indicator.mapping_method,
                note=indicator.note,
                quality_status=indicator.quality_status,
                score_status=indicator.score_use,
            )
        )
    return rows


def add_ds6_mietpreise(rows: list[dict[str, Any]], raw_dir: Path, municipalities: dict[str, Municipality], by_name: dict[str, list[str]], by_kreis: dict[str, list[str]], kreis_name_map: dict[str, str], indicators: dict[str, IndicatorDef]) -> dict[str, int]:
    counts = Counter()
    values: dict[tuple[str, str, str, str, str], list[float]] = defaultdict(list)
    for row in read_csv_dicts(raw_dir / "DS6_Mietpreise.csv", encoding="latin1", delimiter=";"):
        if normalize_name(row.get("haushaltstyp")) != "insgesamt":
            continue
        resolved = resolve_by_name(row.get("raumname"), municipalities, by_name, by_kreis, kreis_name_map)
        if not resolved:
            counts["nicht_zuordenbar"] += 1
            continue
        ags_list, original, _dash, dashboard_code, method = resolved
        if dashboard_code == "Landeskontext":
            counts["landeskontext_uebersprungen"] += 1
            continue
        for code, col in [
            ("miete_brutto_kalt_eur_qm", "miete_kennzahl_1_eur_qm"),
            ("miete_brutto_kalt_eur_monat", "miete_kennzahl_2_eur_monat"),
        ]:
            value = parse_float(row.get(col))
            if value is None:
                continue
            for ags in ags_list:
                values[(ags, code, original, dashboard_code, method)].append(value)
    for (ags, code, original, dashboard_code, method), vals in values.items():
        add_indicator(rows, indicators[code], [ags], municipalities, median(vals), original_level=original, method=method, dashboard_code=dashboard_code)
        counts[code] += 1
    return dict(counts)


def add_ds8b_bahnhofsqualitaet(rows: list[dict[str, Any]], raw_dir: Path, municipalities: dict[str, Municipality], by_name: dict[str, list[str]], indicators: dict[str, IndicatorDef]) -> dict[str, int]:
    values: dict[str, list[float]] = defaultdict(list)
    unmatched = 0
    for row in read_csv_dicts(raw_dir / "DS8b_HBF.csv", encoding="latin1", delimiter=";"):
        name = row.get("bahnhof_name")
        norm = normalize_name(name)
        ags_values = by_name.get(norm, [])
        value = parse_float(row.get("qualitaetswert_2019"))
        if len(ags_values) == 1 and value is not None:
            values[ags_values[0]].append(value)
        else:
            unmatched += 1
    for ags, vals in values.items():
        add_indicator(rows, indicators["bahnhofsqualitaet_2019"], [ags], municipalities, median(vals), year="2019", original_level="Bahnhof", method="Bahnhofsname_eindeutig_auf_Kommune_abgeleitet", dashboard_code="Kommune_abgeleitet")
    return {"kommunen_mit_wert": len(values), "nicht_zuordenbar": unmatched}


def add_ds9_osm(rows: list[dict[str, Any]], raw_dir: Path, municipalities: dict[str, Municipality], by_name: dict[str, list[str]], indicators: dict[str, IndicatorDef]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    unmatched = 0
    for row in read_csv_dicts(raw_dir / "DS9_Haltestellen.csv", encoding="utf-8-sig", delimiter="|"):
        norm = normalize_name(row.get("ort"))
        ags_values = by_name.get(norm, [])
        if len(ags_values) == 1:
            counts[ags_values[0]] += 1
        else:
            unmatched += 1
    for ags, count in counts.items():
        pop = municipalities[ags].bevoelkerung
        value = count / pop * 10000 if pop else None
        add_indicator(rows, indicators["haltestellen_osm_anzahl"], [ags], municipalities, value, original_level="OSM-Ort", method="OSM-Ort_eindeutig_auf_Kommune_abgeleitet", dashboard_code="Kommune_abgeleitet")
    return {"kommunen_mit_wert": len(counts), "nicht_zuordenbar": unmatched}


def add_ds9c_gtfs(rows: list[dict[str, Any]], raw_dir: Path, municipalities: dict[str, Municipality], by_name: dict[str, list[str]], indicators: dict[str, IndicatorDef]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    unmatched = 0
    for row in read_csv_dicts(raw_dir / "DS9c_Haltestellen.csv", encoding="utf-8-sig", delimiter=","):
        raw_name = row.get("haltestelle_name", "")
        candidates = [part.strip() for part in raw_name.split(",") if part.strip()]
        matched = None
        for candidate in reversed(candidates):
            norm = normalize_name(candidate)
            ags_values = by_name.get(norm, [])
            if len(ags_values) == 1:
                matched = ags_values[0]
                break
        if matched:
            counts[matched] += 1
        else:
            unmatched += 1
    for ags, count in counts.items():
        pop = municipalities[ags].bevoelkerung
        value = count / pop * 10000 if pop else None
        add_indicator(rows, indicators["haltestellen_gtfs_anzahl"], [ags], municipalities, value, original_level="GTFS-Stop", method="Ortsname_aus_GTFS_Stopname_abgeleitet", dashboard_code="Kommune_abgeleitet")
    return {"kommunen_mit_wert": len(counts), "nicht_zuordenbar": unmatched}


def add_broadband_source(rows: list[dict[str, Any]], raw_dir: Path, municipalities: dict[str, Municipality], by_kreis: dict[str, list[str]], indicators: dict[str, IndicatorDef], *, source: str) -> dict[str, int]:
    if source == "DS11":
        path, encoding, delimiter = raw_dir / "DS11_Internetqualitaet.csv", "utf-8-sig", ";"
        code_glass, code_pop = "glasfaser_km_je_10000_einwohner_kreis", "points_of_presence_je_100000_einwohner_kreis"
    else:
        path, encoding, delimiter = raw_dir / "DS12_Breitband-Infrastruktur.csv", "latin1", ","
        code_glass, code_pop = "breitband_glasfaser_km_je_10000_einwohner_kreis", "breitband_pop_je_100000_einwohner_kreis"
    counts = Counter()
    for row in read_csv_dicts(path, encoding=encoding, delimiter=delimiter):
        resolved = resolve_by_code(row.get("ags"), municipalities, by_kreis)
        if not resolved:
            counts["nicht_zuordenbar"] += 1
            continue
        ags_list, original, _dash, dashboard_code, method = resolved
        population = sum((municipalities[ags].bevoelkerung or 0) for ags in ags_list)
        glasfaser = parse_float(row.get("glasfaserleitung_km"))
        pop = parse_float(row.get("point_of_presence_anzahl"))
        if population > 0:
            glasfaser_value = glasfaser / population * 10000 if glasfaser is not None else None
            pop_value = pop / population * 100000 if pop is not None else None
        else:
            glasfaser_value = pop_value = None
        add_indicator(rows, indicators[code_glass], ags_list, municipalities, glasfaser_value, original_level=original, method=method, dashboard_code=dashboard_code)
        add_indicator(rows, indicators[code_pop], ags_list, municipalities, pop_value, original_level=original, method=method, dashboard_code=dashboard_code)
        counts["vererbte_kommunen"] += len(ags_list)
    return dict(counts)


def add_ds19_arbeitsvolumen(rows: list[dict[str, Any]], raw_dir: Path, municipalities: dict[str, Municipality], by_kreis: dict[str, list[str]], indicators: dict[str, IndicatorDef]) -> dict[str, int]:
    counts = Counter()
    for row in read_csv_dicts(raw_dir / "DS19_Arbeitsvolumen.csv", encoding="latin1", delimiter=";"):
        resolved = resolve_by_code(row.get("regionalcode"), municipalities, by_kreis)
        if not resolved:
            counts["nicht_zuordenbar"] += 1
            continue
        ags_list, original, _dash, dashboard_code, method = resolved
        if dashboard_code in {"Region_vererbt", "Landeskontext"}:
            counts["region_land_uebersprungen"] += 1
            continue
        population = sum((municipalities[ags].bevoelkerung or 0) for ags in ags_list)
        raw_hours_mio = parse_float(row.get("arbeitsvolumen_erwerbstaetige_mio_stunden"))
        value = raw_hours_mio * 1_000_000 / population if raw_hours_mio is not None and population > 0 else None
        add_indicator(rows, indicators["arbeitsvolumen_erwerbstaetige_stunden_je_einwohner"], ags_list, municipalities, value, year=row.get("jahr", ""), original_level=original, method=method, dashboard_code=dashboard_code)
        counts["kommunen_mit_wert"] += len(ags_list)
    return dict(counts)


def add_ds21_einbuergerung(rows: list[dict[str, Any]], raw_dir: Path, municipalities: dict[str, Municipality], by_kreis: dict[str, list[str]], indicators: dict[str, IndicatorDef]) -> dict[str, int]:
    counts = Counter()
    seen_direct: set[str] = set()
    inherited_buffer: list[tuple[list[str], str, str, str, float]] = []
    for row in read_csv_dicts(raw_dir / "DS21_Einbuergerung.csv", encoding="latin1", delimiter=";"):
        resolved = resolve_by_code(row.get("regionalcode"), municipalities, by_kreis)
        if not resolved:
            counts["nicht_zuordenbar"] += 1
            continue
        ags_list, original, _dash, dashboard_code, method = resolved
        if dashboard_code in {"Region_vererbt", "Landeskontext"}:
            counts["region_land_uebersprungen"] += 1
            continue
        population = sum((municipalities[ags].bevoelkerung or 0) for ags in ags_list)
        raw_count = parse_float(row.get("einbuergerungen_2025_anzahl"))
        value = raw_count / population * 10000 if raw_count is not None and population > 0 else None
        if value is None:
            continue
        if len(ags_list) == 1:
            seen_direct.add(ags_list[0])
            add_indicator(rows, indicators["einbuergerungen_je_10000_einwohner"], ags_list, municipalities, value, year="2025", original_level=original, method=method, dashboard_code="Kommune_direkt")
            counts["direkt"] += 1
        else:
            inherited_buffer.append((ags_list, original, method, dashboard_code, value))
    for ags_list, original, method, dashboard_code, value in inherited_buffer:
        target = [ags for ags in ags_list if ags not in seen_direct]
        add_indicator(rows, indicators["einbuergerungen_je_10000_einwohner"], target, municipalities, value, year="2025", original_level=original, method=method, dashboard_code=dashboard_code)
        counts["vererbt"] += len(target)
    return dict(counts)


STATION_TO_KOMMUNE = {
    "aabu": "Aachen",
    "biel": "Bielefeld",
    "bonn": "Bonn",
    "bott": "Bottrop",
    "datt": "Datteln",
    "dmd2": "Dortmund",
    "dub2": "Duisburg",
    "durh": "Düren",
    "evog": "Essen",
    "gels": "Gelsenkirchen",
    "hatt": "Hattingen",
    "hue2": "Hürth",
    "kref": "Krefeld",
    "lev2": "Leverkusen",
    "mgrh": "Mönchengladbach",
    "msge": "Münster",
    "nett": "Nettetal",
    "rat2": "Ratingen",
    "shw2": "Schwerte",
    "soes": "Soest",
    "soli": "Solingen",
    "styr": "Mülheim an der Ruhr",
    "unna": "Unna",
    "vbid": "Bielefeld",
    "vdom": "Dortmund",
    "vdui": "Duisburg",
    "veae": "Essen",
    "vesn": "Essen",
    "vges": "Gelsenkirchen",
    "vham": "Hamm",
    "vkcl": "Köln",
    "vleg": "Leverkusen",
    "vmgf": "Mönchengladbach",
    "vms2": "Münster",
    "wals": "Duisburg",
    "wast": "Warstein",
    "wes2": "Wesel",
    "wit2": "Witten",
    "wula": "Wuppertal",
}


def add_ds22_luftqualitaet(rows: list[dict[str, Any]], raw_dir: Path, municipalities: dict[str, Municipality], by_name: dict[str, list[str]], indicators: dict[str, IndicatorDef]) -> dict[str, int]:
    station_values: dict[tuple[str, str], list[float]] = defaultdict(list)
    path = raw_dir / "DS22_Luftqualitaet.csv"
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        for row in reader:
            for column, raw_value in row.items():
                if not column or "_" not in column:
                    continue
                station, rest = column.split("_", 1)
                if station not in STATION_TO_KOMMUNE:
                    continue
                pollutant = None
                if "stickstoffdioxid" in rest:
                    pollutant = "luft_no2_mittelwert_station"
                elif "feinstaub_pm10" in rest:
                    pollutant = "luft_pm10_mittelwert_station"
                else:
                    continue
                value = parse_float(raw_value)
                if value is not None:
                    station_values[(station, pollutant)].append(value)
    counts = Counter()
    municipality_values: dict[tuple[str, str], list[float]] = defaultdict(list)
    municipality_stations: dict[tuple[str, str], list[str]] = defaultdict(list)
    for (station, code), vals in station_values.items():
        kommune_name = STATION_TO_KOMMUNE[station]
        ags_values = by_name.get(normalize_name(kommune_name), [])
        if len(ags_values) != 1:
            counts["nicht_zuordenbar"] += 1
            continue
        ags = ags_values[0]
        municipality_values[(ags, code)].append(sum(vals) / len(vals))
        municipality_stations[(ags, code)].append(station)
    for (ags, code), vals in municipality_values.items():
        station_label = "_".join(sorted(municipality_stations[(ags, code)]))
        add_indicator(
            rows,
            indicators[code],
            [ags],
            municipalities,
            sum(vals) / len(vals),
            year="2026",
            original_level="Messstation",
            method=f"Stationscodes_{station_label}_auf_Kommune_abgeleitet",
            dashboard_code="Station_abgeleitet",
        )
        counts[code] += 1
    counts["gemappte_stationen"] = len({station for station, _code in station_values})
    counts["nicht_gemappte_stationen"] = max(0, 63 - counts["gemappte_stationen"])
    return dict(counts)


def aggregate_large_value_file(
    path: Path,
    value_column: str,
    indicator: IndicatorDef,
    rows: list[dict[str, Any]],
    municipalities: dict[str, Municipality],
    *,
    year_column: str | None = None,
) -> dict[str, int]:
    values: dict[str, list[float]] = defaultdict(list)
    years: dict[str, str] = {}
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        idx_ags = header.index("gemeindeschluessel")
        idx_value = header.index(value_column)
        idx_year = header.index(year_column) if year_column and year_column in header else None
        for row in reader:
            if len(row) <= max(idx_ags, idx_value):
                continue
            ags = re.sub(r"\D", "", row[idx_ags])
            if len(ags) == 7:
                ags = "0" + ags
            value = parse_float(row[idx_value])
            if ags in municipalities and value is not None:
                values[ags].append(value)
                if idx_year is not None and len(row) > idx_year:
                    years[ags] = clean_text(row[idx_year])
    for ags, vals in values.items():
        add_indicator(rows, indicator, [ags], municipalities, median(vals), year=years.get(ags, ""), original_level="Kommune", method="Gemeindeschlüssel_im_Geometrieexport", dashboard_code="Kommune_direkt")
    return {"kommunen_mit_wert": len(values), "werte_aggregiert": sum(len(v) for v in values.values())}


def build_source_reintegration(summary: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    registry = [
        ("DS1", "Sicherheit/Kriminalität", "Polizeibehörde/Kreis", "Polizeibehoerde_vererbt", "als historischer Kontext nutzbar", "Polizeibehörden-/Kreiswert wird transparent vererbt."),
        ("DS2", "Schulen OSM", "Adresse/OSM", "fachlich_nicht_sinnvoll", "nicht erneut genutzt", "Durch stabilere DS2b-Quelle ersetzt; bewusste Dublettenvermeidung."),
        ("DS2b", "Schulen amtlich", "Kommune", "Kommune_direkt", "direkt kommunal nutzbar", "Bestandteil der Basisintegration."),
        ("DS3", "Kitas OSM", "Adresse/OSM", "fachlich_nicht_sinnvoll", "nicht erneut genutzt", "Durch stabilere DS3b-Quelle ersetzt; bewusste Dublettenvermeidung."),
        ("DS3b", "Kitas amtlich", "Kommune", "Kommune_direkt", "direkt kommunal nutzbar", "Bestandteil der Basisintegration."),
        ("DS4", "Hochschulen OSM", "Adresse/OSM", "fachlich_nicht_sinnvoll", "nicht erneut genutzt", "Durch stabilere DS4b-Quelle ersetzt; bewusste Dublettenvermeidung."),
        ("DS4b", "Hochschulen amtlich", "Kommune", "Kommune_direkt", "direkt kommunal nutzbar", "Bestandteil der Basisintegration."),
        ("DS5", "Forschungseinrichtungen", "Kommune", "Kommune_direkt", "direkt kommunal nutzbar", "Bestandteil der Basisintegration."),
        ("DS6", "Mietpreise", "Kreis/kreisfreie Stadt", "Kreis_vererbt", "auf Kommunen vererbbar", "Kreis-/Stadtwerte werden als Wohnkontext vererbt."),
        ("DS7", "Kaufpreise/Immobilienrichtwerte klein", "Kommune", "Kommune_abgeleitet", "kommunal ableitbar", "Bleibt als Kontext, wird durch DS23/DS24 ergänzt."),
        ("DS8", "Bahnhöfe OSM", "Ort/Standort", "Kommune_abgeleitet", "kommunal ableitbar", "Bestandteil der Basisintegration."),
        ("DS8b", "Bahnhofsqualität", "Bahnhof/Ort", "Kommune_abgeleitet", "teilweise kommunal ableitbar", "Eindeutige Bahnhofsnamen werden Kommunen zugeordnet."),
        ("DS9", "Haltestellen OSM", "Ort/OSM", "Kommune_abgeleitet", "teilweise kommunal ableitbar", "Nur Zeilen mit eindeutigem Ortsnamen werden genutzt."),
        ("DS9b", "Haltestellen VRR", "Ort", "Kommune_abgeleitet", "kommunal ableitbar", "Bestandteil der Basisintegration."),
        ("DS9c", "GTFS-Haltestellen", "GTFS-Stopname", "Kommune_abgeleitet", "teilweise kommunal ableitbar", "Ort wird aus Stopname abgeleitet, wenn eindeutig."),
        ("DS10", "Bevölkerung", "Kommune/Kreis/Land", "Kommune_direkt", "direkt kommunal nutzbar", "Wichtige Bezugsgröße für Normierungen."),
        ("DS11", "Internetqualität", "Kreis", "Kreis_vererbt", "auf Kommunen vererbbar", "Kreiswerte werden als Digitalisierungskontext vererbt."),
        ("DS12", "Breitband-Infrastruktur", "Kreis", "Kreis_vererbt", "auf Kommunen vererbbar", "Alternative Breitbandquelle; Kontext mit Encoding-Hinweis."),
        ("DS13", "Supermärkte", "Adresse/PLZ/Ort", "Kommune_abgeleitet", "kommunal ableitbar", "Bestandteil der Basisintegration."),
        ("DS14", "Arbeitslosenquote", "Kommune/Kreis", "Kommune_direkt", "direkt oder vererbt nutzbar", "Bestandteil der Basisintegration."),
        ("DS15", "Einkommen", "Kommune/Kreis", "Kommune_direkt", "direkt oder vererbt nutzbar", "Bestandteil der Basisintegration."),
        ("DS16", "Krankenhäuser OSM", "Adresse/OSM", "fachlich_nicht_sinnvoll", "nicht erneut genutzt", "Durch stabilere DS16b-Quelle ersetzt; bewusste Dublettenvermeidung."),
        ("DS16b", "Krankenhäuser amtlich", "Kommune", "Kommune_direkt", "direkt kommunal nutzbar", "Bestandteil der Basisintegration."),
        ("DS17", "Ärzte", "Adresse/PLZ/Ort", "Kommune_abgeleitet", "kommunal ableitbar", "Bestandteil der Basisintegration."),
        ("DS18", "Wohngeld", "Kommune/Kreis", "Kommune_direkt", "direkt oder vererbt nutzbar", "Bestandteil der Basisintegration."),
        ("DS19", "Arbeitsvolumen", "Kreis/kreisfreie Stadt", "Kreis_vererbt", "auf Kommunen vererbbar", "Kreis-/Stadtwerte werden als Arbeitskontext vererbt."),
        ("DS20", "Arbeitslosenstatistik", "Kommune", "Kommune_direkt", "direkt kommunal nutzbar", "Bestandteil der Basisintegration."),
        ("DS21", "Einbürgerung", "Kommune/Kreis", "Kommune_direkt", "direkt oder vererbt nutzbar", "Neue Dimension Demografie/Integration."),
        ("DS22", "Luftqualität", "Messstation", "Station_abgeleitet", "teilweise stationär ableitbar", "Nur dokumentiert zuordenbare Stationscodes werden genutzt."),
        ("DS23", "Bodenrichtwerte", "Kommune", "Kommune_direkt", "direkt kommunal nutzbar", "Großer Geometrieexport wird streaming-basiert aggregiert."),
        ("DS24", "Immobilienrichtwerte", "Kommune", "Kommune_direkt", "direkt kommunal nutzbar", "Großer Geometrieexport wird streaming-basiert aggregiert."),
    ]
    rows = []
    for ds, topic, original, classification, decision, reason in registry:
        rows.append(
            {
                "datensatznummer": ds,
                "thema": topic,
                "raumebene_original": original,
                "klassifikation": classification,
                "entscheidung": decision,
                "anzahl_erzeugter_kommunalwerte": summary.get(ds, {}).get("rows", 0),
                "hinweis": reason,
            }
        )
    return rows


def write_docs(root: Path, reintegration_rows: list[dict[str, Any]], indicator_defs: dict[str, IndicatorDef], context_rows: list[dict[str, Any]], source_summary: dict[str, dict[str, Any]]) -> None:
    docs = root / "data/processed/audit"
    processed = root / "data/processed"
    dims = sorted({indicator.dimension for indicator in indicator_defs.values()})
    level_counts = Counter(row["zuordnungsmethode"] for row in context_rows)
    dim_rows = []
    for dim in dims:
        dim_context = [row for row in context_rows if row["dimension"] == dim]
        direct = sum(1 for row in dim_context if row["zuordnungsmethode"] in {"Direkter Gemeindeschlüssel aus SQLite", "Regionalcode direkt oder Kreiswert vererbt", "Gemeindeschlüssel_im_Geometrieexport", "Direkter amtlicher Gemeindeschlüssel."} and row["vererbter_wert_bool"] == "false")
        inherited = sum(1 for row in dim_context if row["vererbter_wert_bool"] == "true")
        derived = sum(1 for row in dim_context if row["vererbter_wert_bool"] == "false" and row["zuordnungsmethode"] not in {"Direkter Gemeindeschlüssel aus SQLite", "Gemeindeschlüssel_im_Geometrieexport", "Direkter amtlicher Gemeindeschlüssel."})
        if direct:
            status = "direkt/hoch belastbar"
        elif derived:
            status = "abgeleitet/bedingt belastbar"
        elif inherited:
            status = "Kontext-/Orientierungsdimension"
        else:
            status = "offen"
        dim_rows.append([dim, len({row["gemeindeschluessel"] for row in dim_context}), direct, derived, inherited, status])

    (docs / "datenquellen_reintegration_alle_quellen.md").write_text(
        "\n".join(
            [
                "# Re-Integration aller bewusst ausgewählten Datenquellen",
                "",
                "Die Integrationslogik verwirft Quellen nicht allein deshalb, weil sie nicht direkt auf Kommunalebene vorliegen. Stattdessen wird die vorhandene Raumebene dokumentiert und, soweit nachvollziehbar, als Kontext auf Kommunen übertragen.",
                "",
                markdown_table(
                    ["DS", "Thema", "Originale Raumebene", "Klassifikation", "Entscheidung", "Kommunalwerte", "Hinweis"],
                    [[row["datensatznummer"], row["thema"], row["raumebene_original"], row["klassifikation"], row["entscheidung"], row["anzahl_erzeugter_kommunalwerte"], row["hinweis"]] for row in reintegration_rows],
                ),
                "",
                "Wichtig: Vererbte Werte werden nicht als originär kommunal gemessene Werte dargestellt. Sie bleiben Kontext- oder Orientierungswerte.",
                "",
            ]
        ),
        encoding="utf-8",
    )

    (docs / "raumebenen_und_vererbungslogik.md").write_text(
        "\n".join(
            [
                "# Raumebenen und Vererbungslogik",
                "",
                "Jeder Indikator erhält Metadaten zur Originalraumebene, Dashboard-Raumebene und Zuordnungsmethode. Kreis-, Regions-, Polizeibehörden- oder Stationswerte dürfen genutzt werden, müssen aber sichtbar als Kontext gekennzeichnet werden.",
                "",
                "## Raumebenen im Dashboard",
                "",
                markdown_table(
                    ["Raumebene", "Bedeutung", "Qualitätsfaktor"],
                    [
                        ["Kommune_direkt", "Direkter kommunaler Wert oder eindeutiger Gemeindeschlüssel.", 1.0],
                        ["Kommune_abgeleitet", "Kommunale Zuordnung über Ort, PLZ, Adresse, Bahnhofsnamen oder Stopnamen.", 0.8],
                        ["Kreis_vererbt", "Kreiswert wird allen Kommunen des Kreises zugeordnet.", 0.6],
                        ["Region_vererbt", "Regionalwert wird transparent auf Kommunen übertragen.", 0.6],
                        ["Polizeibehoerde_vererbt", "Polizeibehörden-/Kreiswert wird historisch und warnpflichtig vererbt.", 0.5],
                        ["Station_abgeleitet", "Messstationswert wird einer Kommune zugeordnet.", 0.5],
                        ["Landeskontext", "Landeswert ist nur allgemeiner Kontext.", 0.4],
                        ["nicht_zuordenbar", "Keine belastbare Zuordnung möglich.", 0.0],
                    ],
                ),
                "",
                "## Erzeugte Zuordnungsmethoden",
                "",
                markdown_table(["Zuordnungsmethode", "Zeilen"], [[key, value] for key, value in sorted(level_counts.items())]),
                "",
                "Beispiel für einen Kreiswert: `raumebene_original = Kreis`, `raumebene_dashboard = Kommune`, `vererbter_wert_bool = true`. Der methodische Hinweis muss erklären, dass der Wert den Kreis beschreibt und nur der Kommune zugeordnet wurde.",
                "",
            ]
        ),
        encoding="utf-8",
    )

    (docs / "dimensionen_neubewertung_mit_kontextvererbung.md").write_text(
        "\n".join(
            [
                "# Dimensionen-Neubewertung mit Kontextvererbung",
                "",
                "Direkte Kommunaldaten bleiben am belastbarsten, abgeleitete Kommunaldaten sind bedingt belastbar und vererbte Kreis-/Regionsdaten bilden eine Orientierungsebene.",
                "",
                markdown_table(["Dimension", "Kommunen mit Werten", "direkte Werte", "abgeleitete Werte", "vererbte Werte", "Einordnung"], dim_rows),
                "",
                "Bildung und Gesundheit bleiben starke Kernbereiche. Wohnen, Arbeit und Mobilität werden durch zusätzliche Quellen breiter. Digitalisierung, Sicherheit und Teile der Umwelt werden als Kontextdimensionen sichtbar, aber nicht als originäre Kommunalmessung.",
                "",
            ]
        ),
        encoding="utf-8",
    )

    indicator_rows = [
        [
            ind.code,
            ind.name,
            ind.dimension,
            ind.source,
            ind.calculation,
            ind.unit,
            ind.original_level,
            ind.dashboard_level,
            ind.mapping_method,
            "ja" if ind.higher_is_better else "nein",
            ind.score_use,
            ind.quality_status,
            ind.note,
        ]
        for ind in indicator_defs.values()
    ]
    (docs / "indikatorenkatalog.md").write_text(
        "\n".join(
            [
                "# Indikatorenkatalog",
                "",
                "Der Indikatorenkatalog enthält direkte, abgeleitete und vererbte Kontextindikatoren. Die Spalten zur Raumebene verhindern, dass Kreis- oder Stationswerte fälschlich als originäre Kommunalwerte gelesen werden.",
                "",
                markdown_table(
                    ["Code", "Name", "Dimension", "Quelle", "Berechnung", "Einheit", "Originalraumebene", "Dashboard-Raumebene", "Zuordnung", "higher_is_better", "Score", "Qualität", "Hinweis"],
                    indicator_rows,
                ),
                "",
            ]
        ),
        encoding="utf-8",
    )


def main() -> None:
    raise_field_limit()
    root = repo_root()
    raw_dir = root / "data/raw"
    processed = root / "data/processed"
    db_path = processed / "livewise_nrw.sqlite"
    municipalities, by_name, by_kreis, kreis_name_map, _plz_or_name = load_municipalities(db_path)
    indicators = indicator_definitions()
    rows = load_existing_context(processed, municipalities, indicators)
    source_summary: dict[str, dict[str, Any]] = {"Basis": {"rows": len(rows)}}
    basis_source_counts: Counter[str] = Counter()
    for row in rows:
        for token in clean_text(row.get("quelle", "")).split("+"):
            token = token.strip()
            if token.startswith("DS"):
                basis_source_counts[token] += 1
    for source, count in sorted(basis_source_counts.items()):
        source_summary[source] = {"rows": count, "aus_basis": True}

    before = len(rows)
    source_summary["DS6"] = add_ds6_mietpreise(rows, raw_dir, municipalities, by_name, by_kreis, kreis_name_map, indicators) | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS8b"] = add_ds8b_bahnhofsqualitaet(rows, raw_dir, municipalities, by_name, indicators) | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS9"] = add_ds9_osm(rows, raw_dir, municipalities, by_name, indicators) | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS9c"] = add_ds9c_gtfs(rows, raw_dir, municipalities, by_name, indicators) | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS11"] = add_broadband_source(rows, raw_dir, municipalities, by_kreis, indicators, source="DS11") | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS12"] = add_broadband_source(rows, raw_dir, municipalities, by_kreis, indicators, source="DS12") | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS19"] = add_ds19_arbeitsvolumen(rows, raw_dir, municipalities, by_kreis, indicators) | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS21"] = add_ds21_einbuergerung(rows, raw_dir, municipalities, by_kreis, indicators) | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS22"] = add_ds22_luftqualitaet(rows, raw_dir, municipalities, by_name, indicators) | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS23"] = aggregate_large_value_file(raw_dir / "DS23_Bodenrichtwerte.csv", "bodenrichtwert_eur_qm", indicators["bodenrichtwert_median_eur_qm"], rows, municipalities) | {"rows": len(rows) - before}
    before = len(rows)
    source_summary["DS24"] = aggregate_large_value_file(raw_dir / "DS24_Immobilienrichtwerte.csv", "immobilienrichtwert_eur_qm", indicators["immobilienrichtwert_direkt_median_eur_qm"], rows, municipalities, year_column="stichtag") | {"rows": len(rows) - before}

    fieldnames = [
        "gemeindeschluessel",
        "kommune",
        "kreis_region",
        "dimension",
        "indikator_code",
        "indikator_name",
        "rohwert",
        "einheit",
        "quelle",
        "jahr",
        "raumebene_original",
        "raumebene_dashboard",
        "zuordnungsmethode",
        "vererbter_wert_bool",
        "methodischer_hinweis",
        "datenqualitaetsstatus",
        "score_status",
    ]
    rows.sort(key=lambda row: (row["gemeindeschluessel"], row["dimension"], row["indikator_code"], row["quelle"]))
    write_csv(processed / "all_context_indicators_long.csv", rows, fieldnames)

    reintegration_rows = build_source_reintegration(source_summary)
    write_csv(
        processed / "datenquellen_reintegration_alle_quellen.csv",
        reintegration_rows,
        ["datensatznummer", "thema", "raumebene_original", "klassifikation", "entscheidung", "anzahl_erzeugter_kommunalwerte", "hinweis"],
    )
    indicator_csv_rows = [
        {
            "indikator_code": ind.code,
            "indikator_name": ind.name,
            "dimension": ind.dimension,
            "quelle": ind.source,
            "berechnungslogik": ind.calculation,
            "einheit": ind.unit,
            "raumebene_original": ind.original_level,
            "raumebene_dashboard": ind.dashboard_level,
            "zuordnungsmethode": ind.mapping_method,
            "higher_is_better": "true" if ind.higher_is_better else "false",
            "score_verwendung": ind.score_use,
            "datenqualitaetsstatus": ind.quality_status,
            "methodischer_hinweis": ind.note,
        }
        for ind in indicators.values()
    ]
    write_csv(
        processed / "indikatorenkatalog.csv",
        indicator_csv_rows,
        [
            "indikator_code",
            "indikator_name",
            "dimension",
            "quelle",
            "berechnungslogik",
            "einheit",
            "raumebene_original",
            "raumebene_dashboard",
            "zuordnungsmethode",
            "higher_is_better",
            "score_verwendung",
            "datenqualitaetsstatus",
            "methodischer_hinweis",
        ],
    )
    write_docs(root, reintegration_rows, indicators, rows, source_summary)
    metadata = {
        "rows": len(rows),
        "municipalities": len({row["gemeindeschluessel"] for row in rows}),
        "indicators": len(indicators),
        "sources": source_summary,
        "quality_factors": QUALITY_FACTORS,
    }
    (processed / "all_context_indicators_long.metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
