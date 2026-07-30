#!/usr/bin/env python3
"""Clean raw LiveWiseNRW data into schema-oriented intermediate CSV files.

The raw files are never modified. The script writes curated, cleaned output to
data/processed/cleaned for the import step.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable


MISSING_TOKENS = {"", ".", "-", "--", "na", "n/a", "nan", "null", "none"}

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
    "": "ü",
    "": "ö",
    "": "ä",
    "": "-",
    "": "-",
}

SOURCE_URLS = {
    "DS1": "https://open.nrw/dataset/sicherheit_im_fokus_1568115063",
    "DS2": "https://overpass-turbo.eu",
    "DS2b": "https://open.nrw/dataset/schulgrunddaten_nrw_1572515479",
    "DS3": "https://overpass-turbo.eu",
    "DS3b": "https://open.nrw/dataset/533851dd-b10e-4a3c-9d23-70d516e35460",
    "DS4": "https://overpass-turbo.eu",
    "DS4b": "https://open.nrw/dataset/hochschulstandorte_nrw_1657113839",
    "DS5": "https://open.nrw/dataset/gefoerderte-forschungseinrichtungen",
    "DS6": "https://open.nrw/dataset/zusatzprogramm-des-mikrozensus-hauptmieterhaushalte-mitangaben-zur-jeweiligen-miete",
    "DS7": "https://www.opengeodata.nrw.de/produkte/infrastruktur_bauen_wohnen/boris/IRW/",
    "DS8": "https://overpass-turbo.eu",
    "DS8b": "https://open.nrw/dataset/qualitaets_bericht_vrr-oepnv",
    "DS9": "https://overpass-turbo.eu",
    "DS9b": "https://open.nrw/dataset/haltestellen-vrr-oepnv",
    "DS9c": "https://open.nrw/dataset/soll-fahrplandaten-nrw-oepnv",
    "DS10": "https://www.destatis.de/DE/Themen/Gesellschaft-Umwelt/Bevoelkerung/Zensus2022/Publikationen/publikationen-akkordeon-regionaltabellen.html",
    "DS11": "https://gigabitgrundbuch.bund.de/GIGA/DE/Downloads_Suche/start.html",
    "DS12": "https://gigabitgrundbuch.bund.de/GIGA/DE/Downloads_Suche/start.html",
    "DS13": "https://overpass-turbo.eu",
    "DS14": "https://www.landesdatenbank.nrw.de/ldbnrwws/downloader/00/tables/13211-07i_00.csv",
    "DS15": "https://www.regionalstatistik.de/genesis/online",
    "DS16": "https://overpass-turbo.eu",
    "DS16b": "https://www.opengeodata.nrw.de/produkte/gesundheit/krankenhaeuser/",
    "DS17": "https://overpass-turbo.eu",
    "DS18": "https://www.landesdatenbank.nrw.de/ldbnrw/online?operation=table&code=22311-01i",
    "DS19": "https://www.landesdatenbank.nrw.de/ldbnrw/online?operation=table&code=13314-01i",
    "DS20": "https://www.landesdatenbank.nrw.de/ldbnrw/online?operation=table&code=13211-06i",
    "DS21": "https://www.landesdatenbank.nrw.de/ldbnrw/online?operation=table&code=12511-01i",
    "DS22": "https://www.opengeodata.nrw.de/produkte/umwelt_klima/luftqualitaet/luqs/aktuelle_luftqualitaet/",
    "DS23": "https://open.nrw/dataset/bodenrichtwerte-nrw-w",
    "DS24": "https://prod.ckan259.open.nrw.de/dataset/bcffbad3-4186-4b2f-b5e6-83bb154e3401",
}

SOURCE_CATEGORIES = {
    "DS2": ["bildung"],
    "DS2b": ["bildung"],
    "DS3": ["bildung"],
    "DS3b": ["bildung"],
    "DS4": ["bildung"],
    "DS4b": ["bildung"],
    "DS5": ["bildung"],
    "DS16": ["gesundheit"],
    "DS16b": ["gesundheit"],
    "DS17": ["gesundheit"],
}

CATEGORY_ROWS = [
    {"kategorie_code": "bildung", "name": "Bildung", "beschreibung": "Schulen, Kitas, Hochschulen und Forschungseinrichtungen"},
    {"kategorie_code": "gesundheit", "name": "Gesundheit", "beschreibung": "Krankenhaeuser und Arztpraxen"},
    {"kategorie_code": "freizeit", "name": "Freizeit", "beschreibung": "Freizeitangebote; in den aktuellen Rohdaten nicht als eigene Quelle belegt"},
]

FACILITY_TYPES = [
    {"einrichtungstyp_code": "schule", "kategorie_code": "bildung", "name": "Schule", "beschreibung": "Schulen aus Schulgrunddaten NRW"},
    {"einrichtungstyp_code": "kita", "kategorie_code": "bildung", "name": "Kita", "beschreibung": "Kindertageseinrichtungen"},
    {"einrichtungstyp_code": "hochschule", "kategorie_code": "bildung", "name": "Hochschule", "beschreibung": "Hochschulstandorte"},
    {"einrichtungstyp_code": "forschungseinrichtung", "kategorie_code": "bildung", "name": "Forschungseinrichtung", "beschreibung": "Ausseruniversitaere Forschungseinrichtungen"},
    {"einrichtungstyp_code": "krankenhaus", "kategorie_code": "gesundheit", "name": "Krankenhaus", "beschreibung": "Krankenhausbetriebsstaetten"},
    {"einrichtungstyp_code": "arztpraxis", "kategorie_code": "gesundheit", "name": "Arztpraxis", "beschreibung": "Arzt-/Praxisstandorte aus OSM"},
    {"einrichtungstyp_code": "freizeitangebot", "kategorie_code": "freizeit", "name": "Freizeitangebot", "beschreibung": "Reservierter Typ fuer spaetere Freizeitdaten"},
]

INDICATORS = [
    ("anzahl_schulen", "bildung", "Anzahl Schulen", "Anzahl", "hoch_besser", "count"),
    ("anzahl_kitas", "bildung", "Anzahl Kitas", "Anzahl", "hoch_besser", "count"),
    ("anzahl_hochschulen", "bildung", "Anzahl Hochschulen", "Anzahl", "hoch_besser", "count"),
    ("anzahl_forschungseinrichtungen", "bildung", "Anzahl Forschungseinrichtungen", "Anzahl", "hoch_besser", "count"),
    ("u3_plaetze_anzahl", "bildung", "U3-Plaetze", "Anzahl", "hoch_besser", "sum"),
    ("ue3_plaetze_anzahl", "bildung", "UE3-Plaetze", "Anzahl", "hoch_besser", "sum"),
    ("schulkinder_plaetze_anzahl", "bildung", "Schulkinder-Plaetze", "Anzahl", "hoch_besser", "sum"),
    ("anzahl_krankenhaeuser", "gesundheit", "Anzahl Krankenhaeuser", "Anzahl", "hoch_besser", "count"),
    ("anzahl_arztpraxen", "gesundheit", "Anzahl Arztpraxen", "Anzahl", "hoch_besser", "count"),
    ("fachrichtungen_anzahl", "gesundheit", "Anzahl Fachrichtungen", "Anzahl", "hoch_besser", "count"),
    ("anzahl_freizeitangebote", "freizeit", "Anzahl Freizeitangebote", "Anzahl", "hoch_besser", "count"),
]

CSV_FIELDS = {
    "kategorie.csv": ["kategorie_code", "name", "beschreibung"],
    "einrichtungstyp.csv": ["einrichtungstyp_code", "kategorie_code", "name", "beschreibung"],
    "datenquelle.csv": [
        "datensatznummer",
        "rohdatei",
        "quelle_url",
        "dateiformat",
        "zeichensatz",
        "trennzeichen",
        "anzahl_datensaetze",
        "anzahl_attribute",
        "projekt_relevanz",
        "fachliche_einordnung",
    ],
    "datenquelle_kategorie.csv": ["datensatznummer", "kategorie_code"],
    "kreis_region.csv": ["kreis_schluessel", "name", "regionstyp"],
    "kommune.csv": ["gemeindeschluessel", "kreis_schluessel", "name", "gemeindetyp", "bevoelkerung_anzahl"],
    "einrichtung.csv": [
        "source_dataset",
        "source_key",
        "source_key_type",
        "einrichtungstyp_code",
        "gemeindeschluessel",
        "name",
        "betreiber",
        "traeger",
        "ort",
        "plz",
        "strasse",
        "hausnummer",
        "latitude",
        "longitude",
        "zuordnungsart",
        "zuordnungsqualitaet",
        "bemerkung",
        "zeilen_hash",
    ],
    "schule.csv": ["source_dataset", "source_key", "schulnummer", "schulform_code", "rechtsform_code", "traegernummer", "schulbetriebsschluessel"],
    "kita.csv": ["source_dataset", "source_key", "kita_id", "landesgefoerdert", "u3_plaetze_anzahl", "ue3_plaetze_anzahl", "schulkinder_plaetze_anzahl"],
    "hochschule.csv": ["source_dataset", "source_key", "hochschulkategorie", "standort_bezeichnung", "website_url"],
    "forschungseinrichtung.csv": ["source_dataset", "source_key", "forschungsbereich", "quellen_url"],
    "krankenhaus.csv": ["source_dataset", "source_key", "krankenhaus_id", "krankenhaus_art", "traeger_name", "traeger_rechtsform", "betriebsstaette_name"],
    "arztpraxis.csv": ["source_dataset", "source_key"],
    "arztpraxis_fachrichtung.csv": ["source_dataset", "source_key", "fachrichtung"],
    "indikator.csv": ["indikator_code", "kategorie_code", "name", "beschreibung", "einheit", "richtung"],
    "indikatorwert.csv": ["gemeindeschluessel", "indikator_code", "haupt_datenquelle", "zeitbezug", "wert", "werttyp", "aggregation_methode", "raumbezug", "bemerkung"],
}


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


def detect_encoding(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()[:65536]
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin1"):
        try:
            return encoding, raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return "latin1", raw.decode("latin1", errors="replace")


def detect_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        first_line = sample.splitlines()[0] if sample.splitlines() else ""
        counts = {delimiter: first_line.count(delimiter) for delimiter in [",", ";", "\t", "|"]}
        delimiter = max(counts, key=counts.get)
        return delimiter if counts[delimiter] else ","


def raw_files(raw_dir: Path) -> list[Path]:
    return sorted(
        path for path in raw_dir.iterdir()
        if path.is_file() and path.suffix.casefold() in {".csv", ".json", ".xml"}
    )


def dataset_number(path: Path) -> str:
    return path.stem.split("_", 1)[0]


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.casefold() in MISSING_TOKENS:
        return None
    for bad, good in MOJIBAKE_REPLACEMENTS.items():
        text = text.replace(bad, good)
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def normalize_city(value: Any) -> str | None:
    text = clean_text(value)
    if not text:
        return None
    text = re.sub(r"^Reg\.-Bez\.\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(Kreisfreie Stadt|Stadt|Gemeinde|Kreis)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r",\s*(Stadt|Kreis|Regierungsbezirk)$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"/(Ruhr|Rhein|Westf\.?|Westfalen|Sauerland|Rhld\.?)\b", " ", text, flags=re.IGNORECASE)
    text = text.split(",", 1)[0]
    text = text.replace("a. d. Ruhr", "an der Ruhr").replace("a.d.Ruhr", "an der Ruhr")
    text = text.replace("–", "-").replace("—", "-")
    text = re.sub(r"\s+", " ", text).strip(" ,")
    text = text.casefold()
    text = text.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip() or None


def normalize_code(value: Any, width: int) -> str | None:
    text = clean_text(value)
    if not text:
        return None
    digits = re.sub(r"\D", "", text)
    if not digits:
        return None
    if len(digits) > width:
        digits = digits[-width:]
    return digits.zfill(width)


def normalize_plz(value: Any) -> str | None:
    return normalize_code(value, 5)


def parse_float(value: Any) -> float | None:
    text = clean_text(value)
    if not text:
        return None
    text = text.replace(" ", "")
    if re.fullmatch(r"[+-]?\d+,\d+", text):
        text = text.replace(",", ".")
    if re.fullmatch(r"[+-]?\d+(\.\d+)?", text):
        return float(text)
    return None


def parse_int(value: Any) -> int | None:
    number = parse_float(value)
    if number is None:
        return None
    return int(round(number))


def parse_yes_no(value: Any) -> int | None:
    text = clean_text(value)
    if text is None:
        return None
    lowered = text.casefold()
    if lowered in {"ja", "yes", "true", "1"}:
        return 1
    if lowered in {"nein", "no", "false", "0"}:
        return 0
    return None


def row_hash(row: dict[str, Any]) -> str:
    payload = json.dumps(row, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def iter_csv(path: Path) -> Iterable[dict[str, str]]:
    raise_csv_field_limit()
    encoding, sample = detect_encoding(path)
    delimiter = detect_delimiter(sample)
    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        for row in reader:
            yield dict(row)


def csv_shape(path: Path) -> tuple[str, str, int, int]:
    raise_csv_field_limit()
    encoding, sample = detect_encoding(path)
    delimiter = detect_delimiter(sample)
    rows = 0
    columns = 0
    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        try:
            header = next(reader)
            columns = len(header)
        except StopIteration:
            return encoding, delimiter, 0, 0
        for _row in reader:
            rows += 1
    return encoding, delimiter, rows, columns


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: "" if row.get(field) is None else row.get(field) for field in fields})


def add_municipality_rows(path: Path, code_counts: dict[str, Counter[str]], plz_to_codes: dict[str, set[str]]) -> None:
    for row in iter_csv(path):
        code = normalize_code(row.get("gemeindeschluessel"), 8)
        name = clean_text(row.get("gemeindename"))
        if code and name:
            code_counts[code][name] += 1
        plz = normalize_plz(row.get("plz"))
        if code and plz:
            plz_to_codes[plz].add(code)


def build_municipalities(raw_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str], dict[str, str], dict[str, Any]]:
    code_counts: dict[str, Counter[str]] = defaultdict(Counter)
    plz_to_codes: dict[str, set[str]] = defaultdict(set)
    for filename in ["DS23_Bodenrichtwerte.csv", "DS24_Immobilienrichtwerte.csv", "DS2b_Basisdaten_Schulen.csv"]:
        path = raw_dir / filename
        if path.exists():
            add_municipality_rows(path, code_counts, plz_to_codes)

    municipality_by_code: dict[str, dict[str, Any]] = {}
    for code, names in code_counts.items():
        name = names.most_common(1)[0][0]
        municipality_by_code[code] = {
            "gemeindeschluessel": code,
            "kreis_schluessel": code[:5],
            "name": name,
            "gemeindetyp": "kreisfreie_stadt" if code.endswith("000") else "gemeinde",
            "bevoelkerung_anzahl": None,
        }

    city_to_code: dict[str, str] = {}
    ambiguous_city_names: dict[str, list[str]] = {}
    name_to_codes: dict[str, set[str]] = defaultdict(set)
    for code, municipality in municipality_by_code.items():
        normalized = normalize_city(municipality["name"])
        if normalized:
            name_to_codes[normalized].add(code)
    for normalized, codes in name_to_codes.items():
        if len(codes) == 1:
            city_to_code[normalized] = next(iter(codes))
        else:
            ambiguous_city_names[normalized] = sorted(codes)

    population_path = raw_dir / "DS10_Bevölkerung.csv"
    if population_path.exists():
        for row in iter_csv(population_path):
            if clean_text(row.get("raumebene")) != "Gemeinde":
                continue
            code = city_to_code.get(normalize_city(row.get("raumname")) or "")
            population = parse_int(row.get("bevoelkerung_anzahl"))
            if code and population is not None:
                municipality_by_code[code]["bevoelkerung_anzahl"] = population

    regions: dict[str, dict[str, Any]] = {}
    for municipality in municipality_by_code.values():
        key = municipality["kreis_schluessel"]
        if key not in regions:
            regions[key] = {
                "kreis_schluessel": key,
                "name": f"Kreis/Region {key}",
                "regionstyp": "kreis",
            }
        if municipality["gemeindeschluessel"].endswith("000"):
            regions[key] = {
                "kreis_schluessel": key,
                "name": municipality["name"],
                "regionstyp": "kreisfreie_stadt",
            }

    unique_plz_to_code = {
        plz: next(iter(codes))
        for plz, codes in plz_to_codes.items()
        if len(codes) == 1
    }

    summary = {
        "municipalities": len(municipality_by_code),
        "regions": len(regions),
        "population_values_joined": sum(1 for row in municipality_by_code.values() if row["bevoelkerung_anzahl"] is not None),
        "ambiguous_city_names": len(ambiguous_city_names),
        "unique_plz_mappings": len(unique_plz_to_code),
    }
    return (
        sorted(regions.values(), key=lambda row: row["kreis_schluessel"]),
        sorted(municipality_by_code.values(), key=lambda row: row["gemeindeschluessel"]),
        city_to_code,
        unique_plz_to_code,
        summary,
    )


def resolve_municipality(
    city_to_code: dict[str, str],
    plz_to_code: dict[str, str],
    direct_code: Any = None,
    city: Any = None,
    plz: Any = None,
) -> tuple[str | None, str | None, float | None]:
    code = normalize_code(direct_code, 8)
    if code and code in set(city_to_code.values()):
        return code, "direkt", 1.0
    normalized_city = normalize_city(city)
    if normalized_city and normalized_city in city_to_code:
        return city_to_code[normalized_city], "adresse", 0.9
    normalized_plz = normalize_plz(plz)
    if normalized_plz and normalized_plz in plz_to_code:
        return plz_to_code[normalized_plz], "plz", 0.65
    return None, None, None


def make_source_manifest(raw_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    source_rows: list[dict[str, Any]] = []
    source_category_rows: list[dict[str, str]] = []
    for path in raw_files(raw_dir):
        ds = dataset_number(path)
        encoding = delimiter = ""
        row_count = column_count = 0
        if path.suffix.casefold() == ".csv":
            encoding, delimiter, row_count, column_count = csv_shape(path)
        source_rows.append({
            "datensatznummer": ds,
            "rohdatei": path.name,
            "quelle_url": SOURCE_URLS.get(ds, "https://open.nrw/"),
            "dateiformat": path.suffix.casefold().lstrip(".").upper() or "UNKNOWN",
            "zeichensatz": encoding,
            "trennzeichen": delimiter,
            "anzahl_datensaetze": row_count,
            "anzahl_attribute": column_count,
            "projekt_relevanz": ", ".join(SOURCE_CATEGORIES.get(ds, [])) or "Kontextdaten oder nicht im aktuellen Kategoriemodell geladen",
            "fachliche_einordnung": ", ".join(SOURCE_CATEGORIES.get(ds, [])) or "Kontext",
        })
        for category in SOURCE_CATEGORIES.get(ds, []):
            source_category_rows.append({"datensatznummer": ds, "kategorie_code": category})
    return source_rows, source_category_rows


def split_address(address: Any) -> tuple[str | None, str | None]:
    text = clean_text(address)
    if not text:
        return None, None
    return text, None


def parse_lat_lon(value: Any) -> tuple[float | None, float | None]:
    text = clean_text(value)
    if not text:
        return None, None
    parts = [part.strip() for part in text.split(",")]
    if len(parts) != 2:
        return None, None
    return parse_float(parts[0]), parse_float(parts[1])


def stable_key(*parts: Any) -> str:
    text = "|".join(clean_text(part) or "" for part in parts)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def add_facility(
    facilities: list[dict[str, Any]],
    details: dict[str, list[dict[str, Any]]],
    summary: dict[str, Counter[str]],
    *,
    source_dataset: str,
    source_key: str | None,
    source_key_type: str,
    einrichtungstyp_code: str,
    gemeindeschluessel: str | None,
    name: Any = None,
    betreiber: Any = None,
    traeger: Any = None,
    ort: Any = None,
    plz: Any = None,
    strasse: Any = None,
    hausnummer: Any = None,
    latitude: Any = None,
    longitude: Any = None,
    zuordnungsart: str | None = None,
    zuordnungsqualitaet: float | None = None,
    bemerkung: str | None = None,
    detail_table: str | None = None,
    detail_row: dict[str, Any] | None = None,
    raw_row: dict[str, Any] | None = None,
) -> bool:
    if not source_key:
        summary["skipped"][f"{source_dataset}:missing_source_key"] += 1
        return False
    if not gemeindeschluessel:
        summary["skipped"][f"{source_dataset}:unmapped_municipality"] += 1
        return False
    row = {
        "source_dataset": source_dataset,
        "source_key": source_key,
        "source_key_type": source_key_type,
        "einrichtungstyp_code": einrichtungstyp_code,
        "gemeindeschluessel": gemeindeschluessel,
        "name": clean_text(name),
        "betreiber": clean_text(betreiber),
        "traeger": clean_text(traeger),
        "ort": clean_text(ort),
        "plz": normalize_plz(plz),
        "strasse": clean_text(strasse),
        "hausnummer": clean_text(hausnummer),
        "latitude": latitude,
        "longitude": longitude,
        "zuordnungsart": zuordnungsart or "direkt",
        "zuordnungsqualitaet": zuordnungsqualitaet,
        "bemerkung": bemerkung,
        "zeilen_hash": row_hash(raw_row or {}),
    }
    facilities.append(row)
    summary["loaded"][source_dataset] += 1
    if detail_table and detail_row is not None:
        detail = {"source_dataset": source_dataset, "source_key": source_key}
        detail.update(detail_row)
        details[detail_table].append(detail)
    return True


def build_facilities(raw_dir: Path, city_to_code: dict[str, str], plz_to_code: dict[str, str]) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, Any]]:
    facilities: list[dict[str, Any]] = []
    details: dict[str, list[dict[str, Any]]] = defaultdict(list)
    summary: dict[str, Counter[str]] = {"loaded": Counter(), "skipped": Counter()}

    # Schools: authoritative source with direct municipality key.
    for row in iter_csv(raw_dir / "DS2b_Basisdaten_Schulen.csv"):
        source_key = clean_text(row.get("schulnummer"))
        code, method, quality = resolve_municipality(city_to_code, plz_to_code, direct_code=row.get("gemeindeschluessel"), city=row.get("ort"), plz=row.get("plz"))
        name = " ".join(filter(None, [clean_text(row.get("schulbezeichnung_1")), clean_text(row.get("schulbezeichnung_2")), clean_text(row.get("schulbezeichnung_3"))]))
        if not name:
            name = clean_text(row.get("kurzbezeichnung"))
        add_facility(
            facilities, details, summary,
            source_dataset="DS2b",
            source_key=source_key,
            source_key_type="schulnummer",
            einrichtungstyp_code="schule",
            gemeindeschluessel=code,
            name=name,
            traeger=row.get("traegernummer"),
            ort=row.get("ort"),
            plz=row.get("plz"),
            strasse=row.get("strasse_hausnummer"),
            zuordnungsart=method,
            zuordnungsqualitaet=quality,
            detail_table="schule",
            detail_row={
                "schulnummer": source_key,
                "schulform_code": clean_text(row.get("schulform_code")),
                "rechtsform_code": clean_text(row.get("rechtsform_code")),
                "traegernummer": clean_text(row.get("traegernummer")),
                "schulbetriebsschluessel": clean_text(row.get("schulbetriebsschluessel")),
            },
            raw_row=row,
        )

    # Kitas: use city/PLZ mapping and keep place counts.
    for row in iter_csv(raw_dir / "DS3b_Kindertageseinrichtungen.csv"):
        source_key = clean_text(row.get("kita_id"))
        code, method, quality = resolve_municipality(city_to_code, plz_to_code, city=row.get("ort"), plz=row.get("plz"))
        lat, lon = parse_lat_lon(row.get("geokoordinate_lat_lon"))
        add_facility(
            facilities, details, summary,
            source_dataset="DS3b",
            source_key=source_key,
            source_key_type="kita_id",
            einrichtungstyp_code="kita",
            gemeindeschluessel=code,
            name=row.get("einrichtung_name"),
            ort=row.get("ort"),
            plz=row.get("plz"),
            strasse=row.get("strasse_hausnummer"),
            latitude=lat,
            longitude=lon,
            zuordnungsart=method,
            zuordnungsqualitaet=quality,
            detail_table="kita",
            detail_row={
                "kita_id": source_key,
                "landesgefoerdert": parse_yes_no(row.get("landesgefoerdert")),
                "u3_plaetze_anzahl": parse_int(row.get("u3_plaetze_anzahl")),
                "ue3_plaetze_anzahl": parse_int(row.get("ue3_plaetze_anzahl")),
                "schulkinder_plaetze_anzahl": parse_int(row.get("schulkinder_plaetze_anzahl")),
            },
            raw_row=row,
        )

    # Universities.
    for row in iter_csv(raw_dir / "DS4b_Hochschulen.csv"):
        source_key = clean_text(row.get("dateiinterne_id"))
        code, method, quality = resolve_municipality(city_to_code, plz_to_code, city=row.get("ort"), plz=row.get("plz"))
        add_facility(
            facilities, details, summary,
            source_dataset="DS4b",
            source_key=source_key,
            source_key_type="dateiinterne_id",
            einrichtungstyp_code="hochschule",
            gemeindeschluessel=code,
            name=row.get("hochschule_name"),
            ort=row.get("ort"),
            plz=row.get("plz"),
            strasse=row.get("strasse_hausnummer"),
            zuordnungsart=method,
            zuordnungsqualitaet=quality,
            detail_table="hochschule",
            detail_row={
                "hochschulkategorie": clean_text(row.get("hochschulkategorie")),
                "standort_bezeichnung": clean_text(row.get("standort_bezeichnung")),
                "website_url": clean_text(row.get("website_url")),
            },
            raw_row=row,
        )

    # Research institutions.
    for index, row in enumerate(iter_csv(raw_dir / "DS5_Forschungseinrichtungen.csv"), start=1):
        address = clean_text(row.get("anschrift"))
        plz_match = re.search(r"(\d{5})\s+([^,]+)\s*$", address or "")
        plz = plz_match.group(1) if plz_match else None
        city = plz_match.group(2) if plz_match else None
        code, method, quality = resolve_municipality(city_to_code, plz_to_code, city=city, plz=plz)
        source_key = stable_key(index, row.get("forschungseinrichtung_name"), row.get("anschrift"))
        add_facility(
            facilities, details, summary,
            source_dataset="DS5",
            source_key=source_key,
            source_key_type="row_hash",
            einrichtungstyp_code="forschungseinrichtung",
            gemeindeschluessel=code,
            name=row.get("forschungseinrichtung_name"),
            ort=city,
            plz=plz,
            strasse=address,
            zuordnungsart=method,
            zuordnungsqualitaet=quality,
            detail_table="forschungseinrichtung",
            detail_row={
                "forschungsbereich": clean_text(row.get("forschungsbereich")),
                "quellen_url": clean_text(row.get("quellen_url")),
            },
            raw_row=row,
        )

    # Hospitals. Duplicate hospital ids are retained in source_key, but only the
    # first value is used in the UNIQUE detail column.
    seen_hospital_ids: set[str] = set()
    for row in iter_csv(raw_dir / "DS16b_Krankenhaeuser.csv"):
        hospital_id = clean_text(row.get("krankenhaus_id"))
        source_key = "|".join(filter(None, [
            hospital_id,
            clean_text(row.get("betriebsstaette_plz")),
            clean_text(row.get("betriebsstaette_strasse_hausnummer")),
            clean_text(row.get("betriebsstaette_name")),
        ]))
        code, method, quality = resolve_municipality(city_to_code, plz_to_code, city=row.get("betriebsstaette_ort"), plz=row.get("betriebsstaette_plz"))
        detail_hospital_id = hospital_id if hospital_id and hospital_id not in seen_hospital_ids else None
        if hospital_id:
            seen_hospital_ids.add(hospital_id)
        add_facility(
            facilities, details, summary,
            source_dataset="DS16b",
            source_key=source_key,
            source_key_type="krankenhaus_id_adresse",
            einrichtungstyp_code="krankenhaus",
            gemeindeschluessel=code,
            name=row.get("krankenhaus_name"),
            traeger=row.get("traeger_name"),
            ort=row.get("betriebsstaette_ort"),
            plz=row.get("betriebsstaette_plz"),
            strasse=row.get("betriebsstaette_strasse_hausnummer"),
            zuordnungsart=method,
            zuordnungsqualitaet=quality,
            detail_table="krankenhaus",
            detail_row={
                "krankenhaus_id": detail_hospital_id,
                "krankenhaus_art": clean_text(row.get("krankenhaus_art")),
                "traeger_name": clean_text(row.get("traeger_name")),
                "traeger_rechtsform": clean_text(row.get("traeger_rechtsform")),
                "betriebsstaette_name": clean_text(row.get("betriebsstaette_name")),
            },
            raw_row=row,
        )

    # Doctors from OSM. Malformed non-numeric osm_id rows are skipped.
    seen_doctors: set[str] = set()
    for row in iter_csv(raw_dir / "DS17_Aerzte.csv"):
        source_key = clean_text(row.get("osm_id"))
        if not source_key or not re.fullmatch(r"\d+", source_key) or source_key in seen_doctors:
            summary["skipped"]["DS17:invalid_or_duplicate_osm_id"] += 1
            continue
        seen_doctors.add(source_key)
        code, method, quality = resolve_municipality(city_to_code, plz_to_code, city=row.get("ort"), plz=row.get("plz"))
        lat = parse_float(row.get("breitengrad"))
        lon = parse_float(row.get("laengengrad"))
        loaded = add_facility(
            facilities, details, summary,
            source_dataset="DS17",
            source_key=source_key,
            source_key_type="osm_id",
            einrichtungstyp_code="arztpraxis",
            gemeindeschluessel=code,
            name=row.get("arztpraxis_name"),
            betreiber=row.get("betreiber"),
            ort=row.get("ort"),
            plz=row.get("plz"),
            strasse=row.get("strasse"),
            hausnummer=row.get("hausnummer"),
            latitude=lat,
            longitude=lon,
            zuordnungsart=method,
            zuordnungsqualitaet=quality,
            detail_table="arztpraxis",
            detail_row={},
            raw_row=row,
        )
        if loaded:
            specialty_text = clean_text(row.get("fachrichtung"))
            if specialty_text:
                for specialty in re.split(r"[;,]", specialty_text):
                    specialty = clean_text(specialty)
                    if specialty:
                        details["arztpraxis_fachrichtung"].append({
                            "source_dataset": "DS17",
                            "source_key": source_key,
                            "fachrichtung": specialty,
                        })

    return facilities, details, {
        "loaded": dict(summary["loaded"]),
        "skipped": dict(summary["skipped"]),
    }


def build_indicators(facilities: list[dict[str, Any]], details: dict[str, list[dict[str, Any]]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    indicator_rows = [
        {
            "indikator_code": code,
            "kategorie_code": category,
            "name": name,
            "beschreibung": f"Aus bereinigten Rohdaten abgeleiteter Indikator: {name}",
            "einheit": unit,
            "richtung": direction,
        }
        for code, category, name, unit, direction, _aggregation in INDICATORS
    ]
    source_by_indicator = {
        "anzahl_schulen": "DS2b",
        "anzahl_kitas": "DS3b",
        "anzahl_hochschulen": "DS4b",
        "anzahl_forschungseinrichtungen": "DS5",
        "u3_plaetze_anzahl": "DS3b",
        "ue3_plaetze_anzahl": "DS3b",
        "schulkinder_plaetze_anzahl": "DS3b",
        "anzahl_krankenhaeuser": "DS16b",
        "anzahl_arztpraxen": "DS17",
        "fachrichtungen_anzahl": "DS17",
        "anzahl_freizeitangebote": "DS13",
    }
    aggregation_by_indicator = {code: aggregation for code, *_rest, aggregation in INDICATORS}

    facility_by_key = {(row["source_dataset"], row["source_key"]): row for row in facilities}
    counters: dict[str, Counter[str]] = defaultdict(Counter)
    sums: dict[str, Counter[str]] = defaultdict(Counter)
    specialties_by_city: dict[str, set[str]] = defaultdict(set)

    for row in facilities:
        city = row["gemeindeschluessel"]
        typ = row["einrichtungstyp_code"]
        if typ == "schule":
            counters["anzahl_schulen"][city] += 1
        elif typ == "kita":
            counters["anzahl_kitas"][city] += 1
        elif typ == "hochschule":
            counters["anzahl_hochschulen"][city] += 1
        elif typ == "forschungseinrichtung":
            counters["anzahl_forschungseinrichtungen"][city] += 1
        elif typ == "krankenhaus":
            counters["anzahl_krankenhaeuser"][city] += 1
        elif typ == "arztpraxis":
            counters["anzahl_arztpraxen"][city] += 1
        elif typ == "freizeitangebot":
            counters["anzahl_freizeitangebote"][city] += 1

    for row in details.get("kita", []):
        facility = facility_by_key.get((row["source_dataset"], row["source_key"]))
        if not facility:
            continue
        city = facility["gemeindeschluessel"]
        for field in ["u3_plaetze_anzahl", "ue3_plaetze_anzahl", "schulkinder_plaetze_anzahl"]:
            value = parse_int(row.get(field))
            if value is not None:
                sums[field][city] += value

    for row in details.get("arztpraxis_fachrichtung", []):
        facility = facility_by_key.get((row["source_dataset"], row["source_key"]))
        if facility:
            specialties_by_city[facility["gemeindeschluessel"]].add(row["fachrichtung"])
    for city, values in specialties_by_city.items():
        counters["fachrichtungen_anzahl"][city] = len(values)

    indicator_values: list[dict[str, Any]] = []
    for indicator_code, city_values in {**counters, **sums}.items():
        for city, value in sorted(city_values.items()):
            if value <= 0:
                continue
            indicator_values.append({
                "gemeindeschluessel": city,
                "indikator_code": indicator_code,
                "haupt_datenquelle": source_by_indicator[indicator_code],
                "zeitbezug": "quelle_ohne_eindeutigen_stichtag",
                "wert": float(value),
                "werttyp": "aggregiert",
                "aggregation_methode": aggregation_by_indicator[indicator_code],
                "raumbezug": "standort_aggregiert",
                "bemerkung": "Aus bereinigten Standortdaten je Kommune aggregiert",
            })
    return indicator_rows, indicator_values


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    parser = argparse.ArgumentParser(description="Clean raw data into data/processed/cleaned.")
    parser.add_argument("--raw-dir", type=Path, default=root / "data" / "raw")
    parser.add_argument("--output-dir", type=Path, default=root / "data" / "processed" / "cleaned")
    args = parser.parse_args(argv)

    raw_dir = args.raw_dir
    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    print("Building source manifest...", file=sys.stderr)
    source_rows, source_category_rows = make_source_manifest(raw_dir)

    print("Building municipality mapping...", file=sys.stderr)
    regions, municipalities, city_to_code, plz_to_code, municipality_summary = build_municipalities(raw_dir)

    print("Cleaning facility datasets...", file=sys.stderr)
    facilities, details, facility_summary = build_facilities(raw_dir, city_to_code, plz_to_code)

    print("Deriving indicators...", file=sys.stderr)
    indicator_rows, indicator_value_rows = build_indicators(facilities, details)

    write_csv(output_dir / "kategorie.csv", CATEGORY_ROWS, CSV_FIELDS["kategorie.csv"])
    write_csv(output_dir / "einrichtungstyp.csv", FACILITY_TYPES, CSV_FIELDS["einrichtungstyp.csv"])
    write_csv(output_dir / "datenquelle.csv", source_rows, CSV_FIELDS["datenquelle.csv"])
    write_csv(output_dir / "datenquelle_kategorie.csv", source_category_rows, CSV_FIELDS["datenquelle_kategorie.csv"])
    write_csv(output_dir / "kreis_region.csv", regions, CSV_FIELDS["kreis_region.csv"])
    write_csv(output_dir / "kommune.csv", municipalities, CSV_FIELDS["kommune.csv"])
    write_csv(output_dir / "einrichtung.csv", facilities, CSV_FIELDS["einrichtung.csv"])
    for filename in [
        "schule.csv",
        "kita.csv",
        "hochschule.csv",
        "forschungseinrichtung.csv",
        "krankenhaus.csv",
        "arztpraxis.csv",
        "arztpraxis_fachrichtung.csv",
    ]:
        write_csv(output_dir / filename, details.get(filename[:-4], []), CSV_FIELDS[filename])
    write_csv(output_dir / "indikator.csv", indicator_rows, CSV_FIELDS["indikator.csv"])
    write_csv(output_dir / "indikatorwert.csv", indicator_value_rows, CSV_FIELDS["indikatorwert.csv"])

    summary = {
        "raw_files": len(raw_files(raw_dir)),
        "output_dir": str(output_dir),
        "municipalities": municipality_summary,
        "facilities": facility_summary,
        "output_rows": {
            "datenquelle": len(source_rows),
            "kommune": len(municipalities),
            "einrichtung": len(facilities),
            "indikatorwert": len(indicator_value_rows),
        },
        "category_note": "Freizeit ist im Schema vorhanden, aber in den aktuellen Rohdaten nicht als eigene Standortquelle belegt.",
    }
    (output_dir / "cleaning_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
