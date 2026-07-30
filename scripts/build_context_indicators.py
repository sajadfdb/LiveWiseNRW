#!/usr/bin/env python3
"""Build municipality-level context indicators for LiveWise NRW.

The script reads the existing SQLite database and selected raw CSV files. It
does not modify raw data or the existing database. Results are written as a
long CSV for downstream dashboard preparation plus a short methodology report.
"""

from __future__ import annotations

import argparse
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
from typing import Iterable


MISSING_TOKENS = {"", ".", "-", "--", "na", "n/a", "nan", "null", "none", ".,,"}

MOJIBAKE_REPLACEMENTS = {
    "DŸ": "Dü",
    "MŸ": "Mü",
    "dŸ": "dü",
    "mŸ": "mü",
    "Ÿ": "ü",
    "Š": "ä",
    "š": "ö",
    "Ž": "Ä",
    "ž": "Ö",
    "§": "ß",
}


@dataclass(frozen=True)
class Municipality:
    gemeindeschluessel: str
    kommune: str
    kreis_schluessel: str
    kreis_region: str
    bevoelkerung: float | None


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def raise_csv_field_limit() -> None:
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit //= 10


def clean_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    for bad, good in MOJIBAKE_REPLACEMENTS.items():
        text = text.replace(bad, good)
    if text.casefold() in MISSING_TOKENS:
        return None
    return text


def parse_float(value: object) -> float | None:
    text = clean_text(value)
    if text is None:
        return None
    text = text.replace("\u00a0", " ").strip()
    if text.startswith("<"):
        return None
    text = re.sub(r"[^0-9,.\-]", "", text)
    text = text.strip(",")
    if not text or text in {"-", ".", ","}:
        return None
    if "," in text and "." in text:
        # German thousands/decimal style: 1.234,5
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
        value_float = float(text)
    except ValueError:
        return None
    if not math.isfinite(value_float):
        return None
    return value_float


def normalize_name(value: object) -> str:
    text = clean_text(value) or ""
    text = text.casefold()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("ß", "ss")
    replacements = [
        ("kreisfreie stadt", ""),
        ("kreisfreie", ""),
        ("krfr. stadt", ""),
        ("kreis", ""),
        ("stadt", ""),
        ("gemeinde", ""),
        ("reg.-bez.", ""),
        ("regierungsbezirk", ""),
        ("staedteregion", ""),
        ("städteregion", ""),
    ]
    for old, new in replacements:
        text = text.replace(old, new)
    text = re.sub(r"\b(landkreis|bundesstadt|landeshauptstadt)\b", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def read_csv_dicts(path: Path, encoding: str, delimiter: str) -> Iterable[dict[str, str]]:
    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        for row in reader:
            yield {str(k).strip(): (v if v is not None else "") for k, v in row.items() if k is not None}


def load_municipalities(db_path: Path) -> tuple[dict[str, Municipality], dict[str, str], dict[str, list[str]], dict[str, str]]:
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
    name_candidates: dict[str, list[str]] = defaultdict(list)
    kreis_to_municipalities: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        population = row["bevoelkerung_anzahl"]
        municipality = Municipality(
            gemeindeschluessel=row["gemeindeschluessel"],
            kommune=row["kommune"],
            kreis_schluessel=row["kreis_schluessel"],
            kreis_region=row["kreis_region"],
            bevoelkerung=float(population) if population is not None else None,
        )
        municipalities[municipality.gemeindeschluessel] = municipality
        name_candidates[normalize_name(municipality.kommune)].append(municipality.gemeindeschluessel)
        kreis_to_municipalities[municipality.kreis_schluessel].append(municipality.gemeindeschluessel)

    unique_name_map = {name: keys[0] for name, keys in name_candidates.items() if len(keys) == 1 and name}

    plz_map: dict[str, str] = {}
    for row in conn.execute(
        """
        SELECT plz, COUNT(DISTINCT gemeindeschluessel) AS gemeinden,
               MIN(gemeindeschluessel) AS gemeindeschluessel
        FROM standort
        WHERE plz IS NOT NULL AND trim(plz) <> ''
        GROUP BY plz
        HAVING COUNT(DISTINCT gemeindeschluessel) = 1
        """
    ):
        plz_map[str(row["plz"]).strip()] = row["gemeindeschluessel"]
    conn.close()
    return municipalities, unique_name_map, kreis_to_municipalities, plz_map


def source_id_map(db_path: Path) -> dict[str, int]:
    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT datensatznummer, datenquelle_id FROM datenquelle").fetchall()
    conn.close()
    return {row[0]: int(row[1]) for row in rows}


def ags_from_regionalcode(code: object, municipalities: dict[str, Municipality]) -> str | None:
    text = clean_text(code)
    if text is None:
        return None
    digits = re.sub(r"\D", "", text)
    if len(digits) == 7:
        ags = "0" + digits
        return ags if ags in municipalities else None
    if len(digits) == 4:
        ags = "0" + digits + "000"
        return ags if ags in municipalities else None
    if len(digits) == 8:
        return digits if digits in municipalities else None
    return None


def kreis_from_regionalcode(code: object) -> str | None:
    text = clean_text(code)
    if text is None:
        return None
    digits = re.sub(r"\D", "", text)
    if len(digits) == 4:
        return "0" + digits
    if len(digits) == 5:
        return digits
    return None


def latest_key(row: dict[str, str]) -> tuple[int, str]:
    year_text = clean_text(row.get("jahr"))
    if year_text and year_text.isdigit():
        return int(year_text), ""
    stichtag = clean_text(row.get("stichtag")) or ""
    match = re.search(r"(\d{2})$", stichtag)
    year = 2000 + int(match.group(1)) if match else 0
    return year, stichtag


def add_row(
    rows: list[dict[str, object]],
    municipality: Municipality,
    *,
    dimension: str,
    indikator_code: str,
    indikator_name: str,
    rohwert: float | int | None,
    einheit: str,
    quelle: str,
    jahr: int | None,
    raeumliche_ebene: str,
    werttyp: str,
    berechnungslogik: str,
    fehlwertstatus: str,
    datenqualitaetsstatus: str,
    score_verwendung: str,
    hinweis: str,
) -> None:
    rows.append(
        {
            "gemeindeschluessel": municipality.gemeindeschluessel,
            "kommune": municipality.kommune,
            "kreis_schluessel": municipality.kreis_schluessel,
            "kreis_region": municipality.kreis_region,
            "dimension": dimension,
            "indikator_code": indikator_code,
            "indikator_name": indikator_name,
            "rohwert": "" if rohwert is None else round(float(rohwert), 6),
            "einheit": einheit,
            "quelle": quelle,
            "jahr": "" if jahr is None else int(jahr),
            "raeumliche_ebene": raeumliche_ebene,
            "werttyp": werttyp,
            "berechnungslogik": berechnungslogik,
            "fehlwertstatus": fehlwertstatus,
            "datenqualitaetsstatus": datenqualitaetsstatus,
            "score_verwendung": score_verwendung,
            "hinweis": hinweis,
        }
    )


def build_region_name_map(raw_dir: Path) -> dict[str, str]:
    """Map normalized Kreis names to five-digit Kreis keys using DS14 rows."""
    mapping: dict[str, str] = {}
    path = raw_dir / "DS14_Arbeitslosenquote.csv"
    if not path.exists():
        return mapping
    for row in read_csv_dicts(path, "cp1252", ";"):
        kreis = kreis_from_regionalcode(row.get("regionalcode"))
        if not kreis:
            continue
        name = normalize_name(row.get("raumname"))
        if name:
            mapping[name] = kreis
    return mapping


def append_regional_indicator(
    rows: list[dict[str, object]],
    raw_dir: Path,
    municipalities: dict[str, Municipality],
    *,
    filename: str,
    encoding: str,
    delimiter: str,
    value_column: str,
    source_code: str,
    dimension: str,
    indikator_code: str,
    indikator_name: str,
    einheit: str,
    direction_note: str,
    score_use: str,
) -> int:
    path = raw_dir / filename
    if not path.exists():
        return 0
    latest: dict[str, tuple[tuple[int, str], float, dict[str, str]]] = {}
    for row in read_csv_dicts(path, encoding, delimiter):
        ags = ags_from_regionalcode(row.get("regionalcode"), municipalities)
        if not ags:
            continue
        value = parse_float(row.get(value_column))
        if value is None:
            continue
        key = latest_key(row)
        if ags not in latest or key > latest[ags][0]:
            latest[ags] = (key, value, row)
    for ags, (key, value, raw_row) in latest.items():
        add_row(
            rows,
            municipalities[ags],
            dimension=dimension,
            indikator_code=indikator_code,
            indikator_name=indikator_name,
            rohwert=value,
            einheit=einheit,
            quelle=source_code,
            jahr=key[0] or None,
            raeumliche_ebene="kommune",
            werttyp="direkt",
            berechnungslogik=f"Neuester kommunaler Wert aus {filename}, Spalte {value_column}.",
            fehlwertstatus="wert_vorhanden",
            datenqualitaetsstatus="gut" if score_use == "ja" else "bedingt",
            score_verwendung=score_use,
            hinweis=direction_note,
        )
    return len(latest)


def append_population(rows: list[dict[str, object]], municipalities: dict[str, Municipality]) -> int:
    count = 0
    for municipality in municipalities.values():
        if municipality.bevoelkerung is None:
            continue
        count += 1
        add_row(
            rows,
            municipality,
            dimension="Bevoelkerung",
            indikator_code="bevoelkerung_anzahl",
            indikator_name="Einwohnerzahl",
            rohwert=municipality.bevoelkerung,
            einheit="Personen",
            quelle="DS10",
            jahr=2022,
            raeumliche_ebene="kommune",
            werttyp="direkt",
            berechnungslogik="Aus dem bestehenden Kommunenstamm uebernommen; Quelle ist die Bevölkerungsdatei DS10.",
            fehlwertstatus="wert_vorhanden",
            datenqualitaetsstatus="bedingt",
            score_verwendung="nein",
            hinweis="Basisgroesse fuer Normierungen, kein Bewertungsindikator.",
        )
    return count


def append_per_capita_from_regional_count(
    rows: list[dict[str, object]],
    raw_dir: Path,
    municipalities: dict[str, Municipality],
    *,
    filename: str,
    encoding: str,
    delimiter: str,
    value_column: str,
    source_code: str,
    dimension: str,
    indikator_code: str,
    indikator_name: str,
    factor: float,
    einheit: str,
    low_better: bool,
) -> int:
    path = raw_dir / filename
    if not path.exists():
        return 0
    latest: dict[str, tuple[tuple[int, str], float, dict[str, str]]] = {}
    for row in read_csv_dicts(path, encoding, delimiter):
        ags = ags_from_regionalcode(row.get("regionalcode"), municipalities)
        if not ags:
            continue
        value = parse_float(row.get(value_column))
        if value is None:
            continue
        key = latest_key(row)
        if ags not in latest or key > latest[ags][0]:
            latest[ags] = (key, value, row)
    count = 0
    for ags, (key, value, _raw_row) in latest.items():
        population = municipalities[ags].bevoelkerung
        if not population:
            continue
        count += 1
        normalized = value / population * factor
        add_row(
            rows,
            municipalities[ags],
            dimension=dimension,
            indikator_code=indikator_code,
            indikator_name=indikator_name,
            rohwert=normalized,
            einheit=einheit,
            quelle=source_code,
            jahr=key[0] or None,
            raeumliche_ebene="kommune",
            werttyp="berechnet",
            berechnungslogik=f"{value_column} / Einwohnerzahl * {int(factor)}.",
            fehlwertstatus="wert_vorhanden",
            datenqualitaetsstatus="bedingt",
            score_verwendung="ja",
            hinweis="Niedriger ist besser." if low_better else "Hoeher ist besser.",
        )
    return count


def map_place_or_plz(
    row: dict[str, str],
    name_map: dict[str, str],
    plz_map: dict[str, str],
    *,
    place_field: str = "ort",
    plz_field: str = "plz",
) -> str | None:
    place = normalize_name(row.get(place_field))
    if place in name_map:
        return name_map[place]
    plz = clean_text(row.get(plz_field))
    if plz and plz in plz_map:
        return plz_map[plz]
    return None


def append_point_counts(
    rows: list[dict[str, object]],
    raw_dir: Path,
    municipalities: dict[str, Municipality],
    name_map: dict[str, str],
    plz_map: dict[str, str],
    *,
    filename: str,
    encoding: str,
    delimiter: str,
    source_code: str,
    dimension: str,
    indikator_code: str,
    indikator_name: str,
    id_field: str,
    place_field: str,
    plz_field: str,
    score_use: str,
    note: str,
) -> tuple[int, int, int]:
    path = raw_dir / filename
    if not path.exists():
        return 0, 0, 0
    counts: Counter[str] = Counter()
    seen_ids: set[str] = set()
    duplicate_ids = 0
    unmapped = 0
    for row in read_csv_dicts(path, encoding, delimiter):
        external_id = clean_text(row.get(id_field))
        if external_id:
            if external_id in seen_ids:
                duplicate_ids += 1
                continue
            seen_ids.add(external_id)
        ags = map_place_or_plz(row, name_map, plz_map, place_field=place_field, plz_field=plz_field)
        if ags is None:
            unmapped += 1
            continue
        counts[ags] += 1
    for ags, municipality in municipalities.items():
        value = counts.get(ags, 0)
        add_row(
            rows,
            municipality,
            dimension=dimension,
            indikator_code=indikator_code,
            indikator_name=indikator_name,
            rohwert=value,
            einheit="Anzahl",
            quelle=source_code,
            jahr=None,
            raeumliche_ebene="kommune_aus_standort",
            werttyp="aggregiert",
            berechnungslogik=f"Zaehlung eindeutig zugeordneter Standortzeilen aus {filename} je Kommune.",
            fehlwertstatus="wert_vorhanden_oder_kein_gemappter_standort",
            datenqualitaetsstatus="bedingt",
            score_verwendung=score_use,
            hinweis=note,
        )
    return sum(counts.values()), unmapped, duplicate_ids


def append_transport_stop_counts(
    rows: list[dict[str, object]],
    raw_dir: Path,
    municipalities: dict[str, Municipality],
    name_map: dict[str, str],
) -> tuple[int, int]:
    path = raw_dir / "DS9b_Haltestellen.csv"
    if not path.exists():
        return 0, 0
    counts: Counter[str] = Counter()
    unmapped = 0
    for row in read_csv_dicts(path, "cp1252", ";"):
        place = normalize_name(row.get("ort"))
        ags = name_map.get(place)
        if ags:
            counts[ags] += 1
        else:
            unmapped += 1
    for ags, municipality in municipalities.items():
        add_row(
            rows,
            municipality,
            dimension="Mobilitaet",
            indikator_code="haltestellen_anzahl",
            indikator_name="Haltestellen",
            rohwert=counts.get(ags, 0),
            einheit="Anzahl",
            quelle="DS9b",
            jahr=None,
            raeumliche_ebene="kommune_aus_ortsname",
            werttyp="aggregiert",
            berechnungslogik="Zaehlung von Haltestellennamen je Ortsangabe; keine geometrische Validierung.",
            fehlwertstatus="wert_vorhanden_oder_kein_gemappter_standort",
            datenqualitaetsstatus="bedingt",
            score_verwendung="bedingt",
            hinweis="Nur mit Warnhinweis verwenden, da Ortsnamen statt Gemeindeschluessel genutzt werden.",
        )
    return sum(counts.values()), unmapped


def append_district_digital_indicators(
    rows: list[dict[str, object]],
    raw_dir: Path,
    municipalities: dict[str, Municipality],
    kreis_to_municipalities: dict[str, list[str]],
) -> int:
    path = raw_dir / "DS11_Internetqualitaet.csv"
    if not path.exists():
        return 0
    district_population: dict[str, float] = defaultdict(float)
    for municipality in municipalities.values():
        if municipality.bevoelkerung:
            district_population[municipality.kreis_schluessel] += municipality.bevoelkerung
    added = 0
    for row in read_csv_dicts(path, "utf-8-sig", ";"):
        kreis = kreis_from_regionalcode(row.get("ags"))
        if not kreis or kreis not in kreis_to_municipalities:
            continue
        population = district_population.get(kreis)
        fiber = parse_float(row.get("glasfaserleitung_km"))
        pops = parse_float(row.get("point_of_presence_anzahl"))
        if population and fiber is not None:
            value = fiber / population * 10000
            for ags in kreis_to_municipalities[kreis]:
                add_row(
                    rows,
                    municipalities[ags],
                    dimension="Digitalisierung",
                    indikator_code="glasfaser_km_je_10000_einwohner_kreis",
                    indikator_name="Glasfaserleitung je 10.000 Einwohner im Kreis",
                    rohwert=value,
                    einheit="km je 10.000 Einwohner",
                    quelle="DS11",
                    jahr=None,
                    raeumliche_ebene="kreis_auf_kommune_uebertragen",
                    werttyp="kreiswert",
                    berechnungslogik="Kreiswert Glasfaserleitung km / Kreisbevoelkerung * 10.000; Wert an Kommunen des Kreises vererbt.",
                    fehlwertstatus="wert_vorhanden",
                    datenqualitaetsstatus="bedingt",
                    score_verwendung="bedingt",
                    hinweis="Kein direkter Kommunalwert; nur als Kontextindikator zeigen.",
                )
                added += 1
        if population and pops is not None:
            value = pops / population * 100000
            for ags in kreis_to_municipalities[kreis]:
                add_row(
                    rows,
                    municipalities[ags],
                    dimension="Digitalisierung",
                    indikator_code="points_of_presence_je_100000_einwohner_kreis",
                    indikator_name="Points of Presence je 100.000 Einwohner im Kreis",
                    rohwert=value,
                    einheit="PoP je 100.000 Einwohner",
                    quelle="DS11",
                    jahr=None,
                    raeumliche_ebene="kreis_auf_kommune_uebertragen",
                    werttyp="kreiswert",
                    berechnungslogik="Kreiswert Points of Presence / Kreisbevoelkerung * 100.000; Wert an Kommunen des Kreises vererbt.",
                    fehlwertstatus="wert_vorhanden",
                    datenqualitaetsstatus="bedingt",
                    score_verwendung="bedingt",
                    hinweis="Kein direkter Kommunalwert; nur als Kontextindikator zeigen.",
                )
                added += 1
    return added


def append_real_estate_from_ds7(rows: list[dict[str, object]], raw_dir: Path, municipalities: dict[str, Municipality]) -> int:
    path = raw_dir / "DS7_Kaufpreise.csv"
    if not path.exists():
        return 0
    values: dict[str, list[float]] = defaultdict(list)
    stichtage: Counter[str] = Counter()
    for row in read_csv_dicts(path, "utf-8-sig", ","):
        ags = clean_text(row.get("gemeindeschluessel"))
        value = parse_float(row.get("immobilienrichtwert_eur_qm"))
        if ags in municipalities and value is not None:
            values[ags].append(value)
            stichtag = clean_text(row.get("stichtag"))
            if stichtag:
                stichtage[stichtag] += 1
    year = None
    if stichtage:
        match = re.search(r"(\d{4})", stichtage.most_common(1)[0][0])
        if match:
            year = int(match.group(1))
    for ags, vals in values.items():
        add_row(
            rows,
            municipalities[ags],
            dimension="Wohnen",
            indikator_code="immobilienrichtwert_median_eur_qm",
            indikator_name="Median Immobilienrichtwert",
            rohwert=median(vals),
            einheit="EUR/qm",
            quelle="DS7",
            jahr=year,
            raeumliche_ebene="kommune",
            werttyp="aggregiert",
            berechnungslogik="Median der Immobilienrichtwertzonen je Gemeindeschluessel.",
            fehlwertstatus="wert_vorhanden",
            datenqualitaetsstatus="bedingt",
            score_verwendung="ja",
            hinweis="Niedriger wird im Preis-/Wohnkostenkontext besser bewertet.",
        )
    return len(values)


def append_security_context(
    rows: list[dict[str, object]],
    raw_dir: Path,
    municipalities: dict[str, Municipality],
    kreis_to_municipalities: dict[str, list[str]],
) -> int:
    path = raw_dir / "DS1_Sicherheit_im_Fokus.csv"
    if not path.exists():
        return 0
    region_name_map = build_region_name_map(raw_dir)
    counts_by_kreis: Counter[str] = Counter()
    for row in read_csv_dicts(path, "cp1252", ","):
        authority = normalize_name(row.get("polizeibehoerde"))
        if authority == "nordrhein westfalen":
            continue
        kreis = region_name_map.get(authority)
        if not kreis:
            continue
        month = clean_text(row.get("monat")) or ""
        if "2019" not in month:
            continue
        cases = parse_float(row.get("bekanntgewordene_faelle_anzahl"))
        if cases is None:
            continue
        counts_by_kreis[kreis] += int(cases)

    district_population: dict[str, float] = defaultdict(float)
    for municipality in municipalities.values():
        if municipality.bevoelkerung:
            district_population[municipality.kreis_schluessel] += municipality.bevoelkerung

    added = 0
    for kreis, cases in counts_by_kreis.items():
        population = district_population.get(kreis)
        if not population:
            continue
        value = cases / population * 1000
        for ags in kreis_to_municipalities.get(kreis, []):
            add_row(
                rows,
                municipalities[ags],
                dimension="Sicherheit",
                indikator_code="polizeifaelle_je_1000_einwohner_2019_kreis",
                indikator_name="Polizeiliche Faelle je 1.000 Einwohner 2019 im Kreis",
                rohwert=value,
                einheit="Faelle je 1.000 Einwohner",
                quelle="DS1",
                jahr=2019,
                raeumliche_ebene="polizeibehoerde_kreis_auf_kommune_uebertragen",
                werttyp="kreiswert",
                berechnungslogik="Summe bekannter Faelle 2019 je Polizeibehoerde / Kreisbevoelkerung * 1.000; auf Kommunen uebertragen.",
                fehlwertstatus="wert_vorhanden",
                datenqualitaetsstatus="kritisch",
                score_verwendung="nein",
                hinweis="Historischer Kontextwert, nicht als kommunaler Sicherheits-Score geeignet.",
            )
            added += 1
    return added


def append_not_operationalized(metadata: dict[str, object]) -> None:
    metadata["not_operationalized"] = [
        {
            "quelle": "DS6",
            "thema": "Mietpreise",
            "grund": "Quelle enthaelt nur aggregierte Raum-/Haushaltstypwerte ohne Gemeindeschluessel; kein belastbarer Kommunalbezug.",
        },
        {
            "quelle": "DS12",
            "thema": "Breitband-Infrastruktur",
            "grund": "Inhaltlich weitgehend Alternative zu DS11; DS11 wird wegen saubererem Encoding und gleicher Kreisstruktur fuehrend genutzt.",
        },
        {
            "quelle": "DS19",
            "thema": "Arbeitsvolumen",
            "grund": "Nur Kreis-/Regierungsbezirks-/Landesebene; fuer kommunale Scores zu grob.",
        },
        {
            "quelle": "DS21",
            "thema": "Einbuergerung",
            "grund": "Nicht Teil der geforderten Kerndimensionen; kann spaeter als Integrations-/Demografiekontext ergaenzt werden.",
        },
        {
            "quelle": "DS22",
            "thema": "Luftqualitaet",
            "grund": "Messstationsspalten ohne mitgelieferte Station-zu-Kommune-Zuordnung; keine stille raeumliche Annahme.",
        },
        {
            "quelle": "DS23",
            "thema": "Bodenrichtwerte",
            "grund": "Fachlich kommunal aggregierbar, aber 513-MB-Geometrieexport mit sehr schweren WKT-Feldern; gesonderte performante Extraktion noetig.",
        },
        {
            "quelle": "DS24",
            "thema": "Immobilienrichtwerte",
            "grund": "Fachlich kommunal aggregierbar, aber 138-MB-Geometrieexport; DS7 liefert nur eine kleine Teilauswahl und ersetzt diese Quelle nicht.",
        },
    ]


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "gemeindeschluessel",
        "kommune",
        "kreis_schluessel",
        "kreis_region",
        "dimension",
        "indikator_code",
        "indikator_name",
        "rohwert",
        "einheit",
        "quelle",
        "jahr",
        "raeumliche_ebene",
        "werttyp",
        "berechnungslogik",
        "fehlwertstatus",
        "datenqualitaetsstatus",
        "score_verwendung",
        "hinweis",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_report(path: Path, rows: list[dict[str, object]], metadata: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    by_indicator = Counter(str(row["indikator_code"]) for row in rows)
    by_dimension = Counter(str(row["dimension"]) for row in rows)
    lines = [
        "# Kontextindikatoren: Operationalisierung",
        "",
        "Diese Datei dokumentiert, welche bisher nicht als kommunale Indikatorwerte importierten Rohdaten in diesem Arbeitsblock belastbar auf Kommunen bezogen werden konnten. Die bestehende SQLite-Datenbank wird dabei nicht veraendert; die erzeugten Werte stehen in `data/processed/context_indicators_long.csv`.",
        "",
        "## Ergebnisueberblick",
        "",
        f"- erzeugte Kontext-Indikatorzeilen: {len(rows)}",
        f"- abgedeckte Indikatorcodes: {len(by_indicator)}",
        f"- abgedeckte Dimensionen: {', '.join(sorted(by_dimension))}",
        "",
        "| Indikator | Zeilen | Hinweis |",
        "|---|---:|---|",
    ]
    notes = {
        "bevoelkerung_anzahl": "Basis fuer Normierung, nicht fuer Score.",
        "arbeitslosenquote_prozent": "Direkter kommunaler Statistikwert.",
        "arbeitslose_je_1000_einwohner": "Berechnet aus Arbeitslosenanzahl und Einwohnerzahl.",
        "einkommen_eur_je_einwohner": "Direkter kommunaler Statistikwert, sofern vorhanden.",
        "wohngeldanspruch_eur_monat": "Kommunaler Wohn-/Sozialkontext.",
        "wohngeldhaushalte_je_1000_einwohner": "Berechnet und nur mit Einwohnerzahl moeglich.",
        "immobilienrichtwert_median_eur_qm": "Median aus DS7-Zonen je Gemeindeschluessel.",
        "supermaerkte_anzahl": "OSM-Standorte, ueber Ort/PLZ zugeordnet.",
        "bahnhoefe_anzahl": "OSM-Bahnhoefe, ueber Ort/PLZ zugeordnet.",
        "haltestellen_anzahl": "Haltestellen ueber Ortsangabe, ohne Geometrievalidierung.",
        "glasfaser_km_je_10000_einwohner_kreis": "Kreiswert, an Kommunen vererbt.",
        "points_of_presence_je_100000_einwohner_kreis": "Kreiswert, an Kommunen vererbt.",
        "polizeifaelle_je_1000_einwohner_2019_kreis": "Historischer Polizeibehoerden-Kontext, nicht scorefaehig.",
    }
    for code, count in sorted(by_indicator.items()):
        lines.append(f"| `{code}` | {count} | {notes.get(code, '')} |")

    lines.extend(
        [
            "",
            "## Nicht operationalisierte Quellen",
            "",
            "Nicht jede Rohdatei wurde in einen kommunalen Indikator ueberfuehrt. Wenn der Gemeindebezug nicht belastbar war oder die Verarbeitung eine gesonderte Geometrie-/Performance-Behandlung erfordert, wurde kein Wert erzwungen.",
            "",
            "| Quelle | Thema | Begruendung |",
            "|---|---|---|",
        ]
    )
    for item in metadata.get("not_operationalized", []):
        lines.append(f"| {item['quelle']} | {item['thema']} | {item['grund']} |")

    lines.extend(
        [
            "",
            "## Methodische Leitplanken",
            "",
            "- Direkte Gemeindeschluessel haben Vorrang vor Namens- oder PLZ-Zuordnungen.",
            "- Kreiswerte werden nur als Kontext gekennzeichnet und nicht als direkte Kommunalmessung ausgegeben.",
            "- Standortzaehlungen aus OSM- oder Ortsnamenquellen erhalten den Status `bedingt`, weil Abdeckung und Schreibweisen nicht amtlich garantiert sind.",
            "- Werte mit unklarem Raumbezug werden dokumentiert, aber nicht in Scores eingerechnet.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def run(
    *,
    db_path: Path,
    raw_dir: Path,
    output_csv: Path,
    report_path: Path,
) -> dict[str, object]:
    raise_csv_field_limit()
    municipalities, name_map, kreis_to_municipalities, plz_map = load_municipalities(db_path)
    rows: list[dict[str, object]] = []
    metadata: dict[str, object] = {"counts": {}}

    metadata["counts"]["population"] = append_population(rows, municipalities)
    metadata["counts"]["arbeitslosenquote"] = append_regional_indicator(
        rows,
        raw_dir,
        municipalities,
        filename="DS14_Arbeitslosenquote.csv",
        encoding="cp1252",
        delimiter=";",
        value_column="arbeitslosenquote_prozent",
        source_code="DS14",
        dimension="Arbeit",
        indikator_code="arbeitslosenquote_prozent",
        indikator_name="Arbeitslosenquote",
        einheit="Prozent",
        direction_note="Niedriger ist besser.",
        score_use="ja",
    )
    metadata["counts"]["arbeitslose_per_capita"] = append_per_capita_from_regional_count(
        rows,
        raw_dir,
        municipalities,
        filename="DS20_Arbeitslosenstatistik.csv",
        encoding="cp1252",
        delimiter=";",
        value_column="arbeitslose_insgesamt_anzahl",
        source_code="DS20",
        dimension="Arbeit",
        indikator_code="arbeitslose_je_1000_einwohner",
        indikator_name="Arbeitslose je 1.000 Einwohner",
        factor=1000,
        einheit="Arbeitslose je 1.000 Einwohner",
        low_better=True,
    )
    metadata["counts"]["income"] = append_regional_indicator(
        rows,
        raw_dir,
        municipalities,
        filename="DS15_Einkommen.csv",
        encoding="cp1252",
        delimiter=";",
        value_column="verfuegbares_einkommen_eur_je_einwohner",
        source_code="DS15",
        dimension="Arbeit",
        indikator_code="einkommen_eur_je_einwohner",
        indikator_name="Verfuegbares Einkommen je Einwohner",
        einheit="EUR je Einwohner",
        direction_note="Hoeher ist besser.",
        score_use="ja",
    )
    metadata["counts"]["housing_allowance"] = append_regional_indicator(
        rows,
        raw_dir,
        municipalities,
        filename="DS18_Wohngeld.csv",
        encoding="cp1252",
        delimiter=";",
        value_column="durchschnittlicher_wohngeldanspruch_eur_monat",
        source_code="DS18",
        dimension="Wohnen",
        indikator_code="wohngeldanspruch_eur_monat",
        indikator_name="Durchschnittlicher Wohngeldanspruch",
        einheit="EUR pro Monat",
        direction_note="Niedriger wird als geringere Belastungsanzeige interpretiert.",
        score_use="bedingt",
    )
    metadata["counts"]["housing_allowance_households"] = append_per_capita_from_regional_count(
        rows,
        raw_dir,
        municipalities,
        filename="DS18_Wohngeld.csv",
        encoding="cp1252",
        delimiter=";",
        value_column="wohngeldhaushalte_anzahl",
        source_code="DS18",
        dimension="Wohnen",
        indikator_code="wohngeldhaushalte_je_1000_einwohner",
        indikator_name="Wohngeldhaushalte je 1.000 Einwohner",
        factor=1000,
        einheit="Haushalte je 1.000 Einwohner",
        low_better=True,
    )
    metadata["counts"]["real_estate_ds7"] = append_real_estate_from_ds7(rows, raw_dir, municipalities)
    metadata["counts"]["digital_district"] = append_district_digital_indicators(rows, raw_dir, municipalities, kreis_to_municipalities)
    mapped, unmapped, duplicates = append_point_counts(
        rows,
        raw_dir,
        municipalities,
        name_map,
        plz_map,
        filename="DS13_Supermaerkte.csv",
        encoding="utf-8-sig",
        delimiter=",",
        source_code="DS13",
        dimension="Versorgung",
        indikator_code="supermaerkte_anzahl",
        indikator_name="Supermaerkte",
        id_field="osm_id",
        place_field="ort",
        plz_field="plz",
        score_use="bedingt",
        note="OSM-Standortdaten, als Versorgungskontext mit Warnhinweis nutzbar.",
    )
    metadata["counts"]["supermarkets"] = {"mapped": mapped, "unmapped": unmapped, "duplicate_ids": duplicates}
    mapped, unmapped, duplicates = append_point_counts(
        rows,
        raw_dir,
        municipalities,
        name_map,
        plz_map,
        filename="DS8_HBF.csv",
        encoding="cp1252",
        delimiter="|",
        source_code="DS8",
        dimension="Mobilitaet",
        indikator_code="bahnhoefe_anzahl",
        indikator_name="Bahnhoefe",
        id_field="osm_id",
        place_field="ort",
        plz_field="plz",
        score_use="bedingt",
        note="OSM-Bahnhoefe, als Mobilitaetskontext mit Warnhinweis nutzbar.",
    )
    metadata["counts"]["stations"] = {"mapped": mapped, "unmapped": unmapped, "duplicate_ids": duplicates}
    mapped, unmapped = append_transport_stop_counts(rows, raw_dir, municipalities, name_map)
    metadata["counts"]["stops"] = {"mapped": mapped, "unmapped": unmapped}
    metadata["counts"]["security_context"] = append_security_context(rows, raw_dir, municipalities, kreis_to_municipalities)
    append_not_operationalized(metadata)

    rows.sort(key=lambda item: (str(item["gemeindeschluessel"]), str(item["dimension"]), str(item["indikator_code"])))
    write_csv(output_csv, rows)
    write_report(report_path, rows, metadata)

    metadata_path = output_csv.with_suffix(".metadata.json")
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"rows": len(rows), "output_csv": str(output_csv), "report": str(report_path), "metadata": str(metadata_path)}


def main() -> None:
    root = repo_root()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=root / "data/processed/livewise_nrw.sqlite")
    parser.add_argument("--raw-dir", type=Path, default=root / "data/raw")
    parser.add_argument("--output", type=Path, default=root / "data/processed/context_indicators_long.csv")
    parser.add_argument(
        "--report",
        type=Path,
        default=root / "data/processed/audit/kontextindikatoren_operationalisierung.md",
    )
    args = parser.parse_args()
    result = run(db_path=args.db, raw_dir=args.raw_dir, output_csv=args.output, report_path=args.report)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
