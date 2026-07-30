#!/usr/bin/env python3
"""Profile raw CSV/JSON/XML files and write a data-quality markdown report.

The script is intentionally dependency-free and streams CSV input so large raw
files can be inspected without modifying them or loading them fully into memory.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


MISSING_TOKENS = {
    "",
    ".",
    "-",
    "--",
    "na",
    "n/a",
    "nan",
    "null",
    "none",
    "nicht verfuegbar",
    "nicht verfügbar",
    "k.a.",
    "keine angabe",
    "unknown",
}

NOTE_LABELS = {
    "all missing": "vollstaendig fehlend",
    "leading/trailing whitespace": "fuehrende/nachgestellte Leerzeichen",
    "leading zero in key": "fuehrende Null im Schluessel",
    "decimal comma": "Dezimalkomma",
    "malformed trailing separator in number": "fehlerhafter nachgestellter Trenner in Zahl",
    "possible mojibake/encoding artifact": "moegliches Encoding-/Mojibake-Artefakt",
    "control characters": "Steuerzeichen",
    "embedded newline": "eingebetteter Zeilenumbruch",
    "semicolon leakage": "Semikolon-Leckage",
    "pipe leakage": "Pipe-Leckage",
}

GERMAN_MONTHS = {
    "januar",
    "februar",
    "maerz",
    "marz",
    "märz",
    "april",
    "mai",
    "juni",
    "juli",
    "august",
    "september",
    "oktober",
    "november",
    "dezember",
}

CITY_COLUMNS = {
    "ort",
    "gemeindename",
    "gemeinde",
    "raumname",
    "gebiet_name",
    "betriebsstaette_ort",
    "standort",
}

KEY_NAME_RE = re.compile(
    r"(?:^|_)(id|ags|code|schluessel|schlussel|nummer|nr|plz|zonennummer)(?:$|_)",
    re.IGNORECASE,
)
LIKELY_UNIQUE_KEYS = {
    "ags",
    "osm_id",
    "schulnummer",
    "kita_id",
    "krankenhaus_id",
    "gtfs_stop_id",
    "dateiinterne_id",
}
URL_RE = re.compile(r"^https?://", re.IGNORECASE)
INT_RE = re.compile(r"^[+-]?\d+$")
DECIMAL_DOT_RE = re.compile(r"^[+-]?\d+\.\d+$")
DECIMAL_COMMA_RE = re.compile(r"^[+-]?\d+,\d+$")
TRAILING_COMMA_NUMBER_RE = re.compile(r"^[+-]?\d+(?:,\d+)?[,;]+$")
DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATE_DE_RE = re.compile(r"^\d{1,2}\.\d{1,2}\.\d{2,4}$")
YEAR_RE = re.compile(r"^(19|20)\d{2}$")
MONTH_YEAR_RE = re.compile(r"^[A-Za-zÄÖÜäöüß]+ \d{4}$")
WKT_RE = re.compile(r"^(POINT|LINESTRING|POLYGON|MULTI\w+)\s*\(", re.IGNORECASE)
MOJIBAKE_RE = re.compile(r"[�ÃÂ]|[ŸŠŽœž]")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def trim(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def is_missing(value: Any) -> bool:
    value_str = trim(value)
    return value_str.casefold() in MISSING_TOKENS


def shorten(value: Any, limit: int = 80) -> str:
    value_str = str(value).replace("\n", "\\n").replace("\r", "\\r")
    if len(value_str) <= limit:
        return value_str
    return value_str[: limit - 3] + "..."


def md_escape(value: Any) -> str:
    text = shorten(value, 120)
    return text.replace("|", "\\|")


def note_label(key: str) -> str:
    return NOTE_LABELS.get(key, key)


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"\s+", " ", value.strip())
    return value


def normalize_city(value: str) -> str:
    city = normalize_text(value)
    city = re.sub(r"^Reg\.-Bez\.\s+", "", city, flags=re.IGNORECASE)
    city = re.sub(r"^(Kreisfreie Stadt|Stadt|Gemeinde|Kreis)\s+", "", city, flags=re.IGNORECASE)
    city = re.sub(r",\s*(Stadt|Kreis|Regierungsbezirk)$", "", city, flags=re.IGNORECASE)
    city = re.sub(r"^Land Nordrhein-Westfalen$", "Nordrhein-Westfalen", city, flags=re.IGNORECASE)
    return city.strip(" ,").casefold()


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
        counts = {d: first_line.count(d) for d in [",", ";", "\t", "|"]}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ","


def raise_csv_field_limit() -> None:
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit = limit // 10


def infer_value_type(value: str) -> str:
    value = trim(value)
    if not value:
        return "empty"
    if URL_RE.match(value):
        return "url"
    if WKT_RE.match(value):
        return "wkt"
    low = value.casefold()
    if low in {"true", "false", "ja", "nein", "yes", "no"}:
        return "boolean"
    if INT_RE.match(value):
        if YEAR_RE.match(value):
            return "year"
        return "integer"
    if DECIMAL_DOT_RE.match(value) or DECIMAL_COMMA_RE.match(value):
        return "decimal"
    if DATE_ISO_RE.match(value) or DATE_DE_RE.match(value):
        return "date"
    if MONTH_YEAR_RE.match(value):
        month = value.split()[0].casefold()
        return "date_period" if month in GERMAN_MONTHS else "text"
    return "text"


def cast_number(value: str) -> float | None:
    value = trim(value)
    if DECIMAL_COMMA_RE.match(value):
        value = value.replace(",", ".")
    if INT_RE.match(value) or DECIMAL_DOT_RE.match(value):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def dominant_type(type_counts: Counter[str], non_missing: int) -> str:
    if non_missing == 0:
        return "empty"
    groups = {
        "numeric": type_counts["integer"] + type_counts["decimal"] + type_counts["year"],
        "date": type_counts["date"] + type_counts["date_period"] + type_counts["year"],
        "url": type_counts["url"],
        "wkt": type_counts["wkt"],
        "boolean": type_counts["boolean"],
        "text": type_counts["text"],
    }
    if groups["wkt"] / non_missing >= 0.5:
        return "wkt"
    if groups["url"] / non_missing >= 0.5:
        return "url"
    if groups["boolean"] / non_missing >= 0.8:
        return "boolean"
    if groups["numeric"] / non_missing >= 0.8:
        return "numeric"
    if groups["date"] / non_missing >= 0.8:
        return "date/period"
    if groups["numeric"] > 0 and groups["text"] > 0:
        return "mixed numeric/text"
    return "text"


@dataclass
class ColumnProfile:
    name: str
    missing: int = 0
    non_missing: int = 0
    samples: list[str] = field(default_factory=list)
    sample_seen: set[str] = field(default_factory=set)
    type_counts: Counter[str] = field(default_factory=Counter)
    format_counts: Counter[str] = field(default_factory=Counter)
    distinct_values: set[str] = field(default_factory=set)
    distinct_overflow: bool = False
    max_distinct: int = 20000
    min_number: float | None = None
    max_number: float | None = None
    value_length_min: int | None = None
    value_length_max: int | None = None
    id_lengths: Counter[int] = field(default_factory=Counter)
    date_formats: Counter[str] = field(default_factory=Counter)

    def update(self, raw_value: Any, delimiter: str) -> None:
        raw = "" if raw_value is None else str(raw_value)
        value = raw.strip()
        if raw != value:
            self.format_counts["leading/trailing whitespace"] += 1
        if is_missing(value):
            self.missing += 1
            return

        self.non_missing += 1
        if len(self.samples) < 4 and value not in self.sample_seen:
            self.samples.append(value)
            self.sample_seen.add(value)
        if len(self.distinct_values) < self.max_distinct:
            self.distinct_values.add(value)
        else:
            self.distinct_overflow = True

        value_len = len(value)
        self.value_length_min = value_len if self.value_length_min is None else min(self.value_length_min, value_len)
        self.value_length_max = value_len if self.value_length_max is None else max(self.value_length_max, value_len)

        value_type = infer_value_type(value)
        self.type_counts[value_type] += 1

        number = cast_number(value)
        if number is not None:
            self.min_number = number if self.min_number is None else min(self.min_number, number)
            self.max_number = number if self.max_number is None else max(self.max_number, number)

        if KEY_NAME_RE.search(self.name) and INT_RE.match(value):
            self.id_lengths[len(value)] += 1
            if value.startswith("0") and len(value) > 1:
                self.format_counts["leading zero in key"] += 1

        if DECIMAL_COMMA_RE.match(value):
            self.format_counts["decimal comma"] += 1
        if TRAILING_COMMA_NUMBER_RE.match(value):
            self.format_counts["malformed trailing separator in number"] += 1
        if DATE_ISO_RE.match(value):
            self.date_formats["YYYY-MM-DD"] += 1
        elif DATE_DE_RE.match(value):
            self.date_formats["DD.MM.YY/YYYY"] += 1
        elif YEAR_RE.match(value):
            self.date_formats["YYYY"] += 1
        elif MONTH_YEAR_RE.match(value):
            self.date_formats["Month YYYY"] += 1
        if MOJIBAKE_RE.search(value):
            self.format_counts["possible mojibake/encoding artifact"] += 1
        if CONTROL_RE.search(value):
            self.format_counts["control characters"] += 1
        if "\n" in raw or "\r" in raw:
            self.format_counts["embedded newline"] += 1
        if delimiter != ";" and value.count(";") >= 3:
            self.format_counts["semicolon leakage"] += 1
        if delimiter != "|" and value.count("|") >= 2:
            self.format_counts["pipe leakage"] += 1

    @property
    def distinct_label(self) -> str:
        label = str(len(self.distinct_values))
        return label + "+" if self.distinct_overflow else label

    def inferred_type(self) -> str:
        return dominant_type(self.type_counts, self.non_missing)

    def issue_notes(self) -> list[str]:
        notes: list[str] = []
        if self.non_missing == 0:
            notes.append(note_label("all missing"))
        if self.format_counts:
            top = [f"{note_label(k)}: {v}" for k, v in self.format_counts.most_common(4)]
            notes.extend(top)
        if len(self.id_lengths) > 1:
            lengths = ", ".join(f"{k}:{v}" for k, v in sorted(self.id_lengths.items()))
            notes.append(f"gemischte Schluessellaengen ({lengths})")
        if len(self.date_formats) > 1:
            formats = ", ".join(f"{k}:{v}" for k, v in self.date_formats.most_common())
            notes.append(f"gemischte Datumsformate ({formats})")
        if self.inferred_type() == "mixed numeric/text":
            notes.append("gemischte Zahlen-/Textwerte")
        return notes


@dataclass
class KeyStats:
    columns: tuple[str, ...]
    seen: set[tuple[str, ...]] = field(default_factory=set)
    duplicates: int = 0
    examples: list[tuple[str, ...]] = field(default_factory=list)
    overflow: bool = False
    max_seen: int = 250000

    def update(self, row_map: dict[str, str]) -> None:
        values = tuple(trim(row_map.get(col, "")) for col in self.columns)
        if any(is_missing(v) for v in values):
            return
        if values in self.seen:
            self.duplicates += 1
            if len(self.examples) < 5 and values not in self.examples:
                self.examples.append(values)
            return
        if len(self.seen) < self.max_seen:
            self.seen.add(values)
        else:
            self.overflow = True


@dataclass
class FileProfile:
    path: Path
    file_type: str
    size_bytes: int
    encoding: str | None = None
    delimiter: str | None = None
    rows: int = 0
    columns: list[str] = field(default_factory=list)
    column_profiles: dict[str, ColumnProfile] = field(default_factory=dict)
    row_length_mismatches: int = 0
    exact_duplicate_rows: int = 0
    exact_duplicate_examples: list[int] = field(default_factory=list)
    row_hashes_seen: set[str] = field(default_factory=set)
    row_hash_overflow: bool = False
    key_stats: list[KeyStats] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def update_row(self, values: list[Any], delimiter: str = ",") -> None:
        self.rows += 1
        full_hash = hashlib.blake2b(
            json.dumps(values, ensure_ascii=False, default=str).encode("utf-8", errors="replace"),
            digest_size=16,
        ).hexdigest()
        if full_hash in self.row_hashes_seen:
            self.exact_duplicate_rows += 1
            if len(self.exact_duplicate_examples) < 5:
                self.exact_duplicate_examples.append(self.rows)
        elif len(self.row_hashes_seen) < 250000:
            self.row_hashes_seen.add(full_hash)
        else:
            self.row_hash_overflow = True

        if len(values) != len(self.columns):
            self.row_length_mismatches += 1
        padded = list(values[: len(self.columns)])
        if len(padded) < len(self.columns):
            padded.extend([""] * (len(self.columns) - len(padded)))
        row_map = {}
        for name, value in zip(self.columns, padded):
            row_map[name] = "" if value is None else str(value)
            self.column_profiles[name].update(value, delimiter)
        for stats in self.key_stats:
            stats.update(row_map)


def key_candidates(columns: list[str]) -> list[tuple[str, ...]]:
    lower_to_original = {c.casefold(): c for c in columns}
    candidates: list[tuple[str, ...]] = []

    for col in columns:
        low = col.casefold()
        if low in LIKELY_UNIQUE_KEYS or (low.endswith("_id") and low not in {"dokument_id", "parent_station_id"}):
            candidates.append((col,))

    def add_if_present(*cols: str) -> None:
        selected = []
        for col in cols:
            original = lower_to_original.get(col.casefold())
            if original is None:
                return
            selected.append(original)
        candidates.append(tuple(selected))

    add_if_present("regionalcode", "jahr")
    add_if_present("regionalcode", "stichtag")
    add_if_present("gemeindeschluessel", "zonennummer", "stichtag")
    add_if_present("osm_id", "osm_objekttyp")
    add_if_present("gtfs_stop_id", "haltestelle_name")
    if "regionalcode" in lower_to_original and not any(name in lower_to_original for name in ("jahr", "stichtag", "monat")):
        candidates.append((lower_to_original["regionalcode"],))

    deduped: list[tuple[str, ...]] = []
    seen = set()
    for candidate in candidates:
        if candidate not in seen:
            deduped.append(candidate)
            seen.add(candidate)
    return deduped[:20]


def make_unique_columns(columns: list[str]) -> list[str]:
    seen: Counter[str] = Counter()
    out = []
    for index, col in enumerate(columns, start=1):
        base = trim(col) or f"unnamed_{index}"
        seen[base] += 1
        out.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
    return out


def profile_csv(path: Path) -> FileProfile:
    raise_csv_field_limit()
    encoding, sample = detect_encoding(path)
    delimiter = detect_delimiter(sample)
    profile = FileProfile(
        path=path,
        file_type="csv",
        size_bytes=path.stat().st_size,
        encoding=encoding,
        delimiter=delimiter,
    )
    try:
        with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
            reader = csv.reader(handle, delimiter=delimiter)
            try:
                raw_header = next(reader)
            except StopIteration:
                profile.warnings.append("empty file")
                return profile
            profile.columns = make_unique_columns(raw_header)
            profile.column_profiles = {
                col: ColumnProfile(name=col) for col in profile.columns
            }
            profile.key_stats = [KeyStats(columns=candidate) for candidate in key_candidates(profile.columns)]
            for row in reader:
                profile.update_row(row, delimiter)
    except Exception as exc:  # pragma: no cover - defensive report path
        profile.warnings.append(f"read error: {exc}")
    return profile


def flatten_json_record(record: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(record, dict):
        out: dict[str, Any] = {}
        for key, value in record.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, dict):
                out.update(flatten_json_record(value, name))
            elif isinstance(value, list):
                out[name] = json.dumps(value, ensure_ascii=False)
            else:
                out[name] = value
        return out
    return {prefix or "value": record}


def profile_json(path: Path) -> FileProfile:
    encoding, _sample = detect_encoding(path)
    profile = FileProfile(path=path, file_type="json", size_bytes=path.stat().st_size, encoding=encoding)
    records: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding=encoding, errors="replace") as handle:
            text = handle.read()
        try:
            loaded = json.loads(text)
            if isinstance(loaded, list):
                records = [flatten_json_record(item) for item in loaded]
            elif isinstance(loaded, dict):
                candidate = next((v for v in loaded.values() if isinstance(v, list)), None)
                records = [flatten_json_record(item) for item in candidate] if candidate else [flatten_json_record(loaded)]
        except json.JSONDecodeError:
            for line in text.splitlines():
                if line.strip():
                    records.append(flatten_json_record(json.loads(line)))
    except Exception as exc:  # pragma: no cover - defensive report path
        profile.warnings.append(f"read error: {exc}")
        return profile

    columns = sorted({key for record in records for key in record.keys()})
    profile.columns = make_unique_columns(columns)
    profile.column_profiles = {col: ColumnProfile(name=col) for col in profile.columns}
    profile.key_stats = [KeyStats(columns=candidate) for candidate in key_candidates(profile.columns)]
    for record in records:
        profile.update_row([record.get(col, "") for col in profile.columns])
    return profile


def strip_xml_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def flatten_xml_element(element: ET.Element) -> dict[str, Any]:
    record: dict[str, Any] = {f"@{strip_xml_tag(k)}": v for k, v in element.attrib.items()}
    children = list(element)
    if children:
        for child in children:
            name = strip_xml_tag(child.tag)
            value = (child.text or "").strip()
            if list(child):
                nested = flatten_xml_element(child)
                for key, nested_value in nested.items():
                    record[f"{name}.{key}"] = nested_value
            else:
                if name in record:
                    record[name] = f"{record[name]}; {value}"
                else:
                    record[name] = value
    else:
        record["text"] = (element.text or "").strip()
    return record


def profile_xml(path: Path) -> FileProfile:
    profile = FileProfile(path=path, file_type="xml", size_bytes=path.stat().st_size)
    records: list[dict[str, Any]] = []
    try:
        tree = ET.parse(path)
        root = tree.getroot()
        for child in list(root):
            records.append(flatten_xml_element(child))
    except Exception as exc:  # pragma: no cover - defensive report path
        profile.warnings.append(f"read error: {exc}")
        return profile

    columns = sorted({key for record in records for key in record.keys()})
    profile.columns = make_unique_columns(columns)
    profile.column_profiles = {col: ColumnProfile(name=col) for col in profile.columns}
    profile.key_stats = [KeyStats(columns=candidate) for candidate in key_candidates(profile.columns)]
    for record in records:
        profile.update_row([record.get(col, "") for col in profile.columns])
    return profile


def discover_files(raw_dir: Path) -> list[Path]:
    extensions = {".csv", ".json", ".xml"}
    return sorted(path for path in raw_dir.iterdir() if path.is_file() and path.suffix.casefold() in extensions)


def collect_city_variants(profiles: list[FileProfile]) -> dict[str, dict[str, Any]]:
    variants: dict[str, dict[str, Any]] = defaultdict(lambda: {"raw": Counter(), "files": Counter()})
    for profile in profiles:
        for col in profile.columns:
            if col.casefold() not in CITY_COLUMNS and not any(token in col.casefold() for token in ("ort", "gemeinde", "raumname", "gebiet_name")):
                continue
            column = profile.column_profiles[col]
            for value in list(column.distinct_values)[:20000]:
                if is_missing(value):
                    continue
                normalized = normalize_city(value)
                if not normalized:
                    continue
                variants[normalized]["raw"][value] += 1
                variants[normalized]["files"][profile.path.name] += 1
    return variants


def file_issue_summary(profile: FileProfile) -> list[str]:
    issues: list[str] = []
    if profile.row_length_mismatches:
        issues.append(f"{profile.row_length_mismatches} Zeilen mit unerwarteter Spaltenanzahl")
    if profile.exact_duplicate_rows:
        issues.append(f"{profile.exact_duplicate_rows} exakte Duplikatzeilen")
    warning_count = len(profile.warnings)
    if warning_count:
        issues.append(f"{warning_count} Lesewarnungen")
    high_missing = [
        col.name
        for col in profile.column_profiles.values()
        if profile.rows and col.missing / profile.rows >= 0.5
    ]
    if high_missing:
        issues.append(f"{len(high_missing)} Spalten >=50% fehlend")
    format_cols = [
        col.name
        for col in profile.column_profiles.values()
        if col.issue_notes()
    ]
    if format_cols:
        issues.append(f"{len(format_cols)} Spalten mit Format-/Typ-Hinweisen")
    key_dups = sum(1 for stats in profile.key_stats if stats.duplicates)
    if key_dups:
        issues.append(f"{key_dups} Schluesselkandidaten mit doppelten Werten")
    return issues


def format_size(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def build_markdown(profiles: list[FileProfile], raw_dir: Path) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    city_variants = collect_city_variants(profiles)
    variant_rows = []
    for normalized, info in sorted(city_variants.items()):
        raw_values = list(info["raw"].keys())
        if len(raw_values) <= 1:
            continue
        if normalized in {"", "nordrhein-westfalen"}:
            continue
        variant_rows.append((normalized, raw_values, list(info["files"].keys())))

    total_rows = sum(profile.rows for profile in profiles)
    total_columns = sum(len(profile.columns) for profile in profiles)
    duplicate_files = [p for p in profiles if p.exact_duplicate_rows]
    mismatch_files = [p for p in profiles if p.row_length_mismatches]
    mojibake_files = [
        p for p in profiles
        if any(col.format_counts["possible mojibake/encoding artifact"] for col in p.column_profiles.values())
    ]

    lines: list[str] = []
    lines.append("# Datenqualitaet der Rohdaten")
    lines.append("")
    lines.append(f"Erstellt: {now}")
    lines.append("")
    lines.append(f"Untersucht wurden alle CSV/JSON/XML-Dateien in `{raw_dir}`. Die Rohdaten wurden nur gelesen und nicht veraendert.")
    lines.append("")
    lines.append("## Kurzfazit")
    lines.append("")
    lines.append(f"- Dateien: {len(profiles)}")
    lines.append(f"- Zeilen ohne Kopfzeilen: {total_rows:,}".replace(",", "."))
    lines.append(f"- Profilierte Spalten: {total_columns:,}".replace(",", "."))
    lines.append(f"- Dateien mit exakten Duplikatzeilen: {len(duplicate_files)}")
    lines.append(f"- Dateien mit abweichender Spaltenanzahl in Datenzeilen: {len(mismatch_files)}")
    lines.append(f"- Dateien mit moeglichen Encoding-/Mojibake-Artefakten: {len(mojibake_files)}")
    lines.append(f"- Uneinheitliche Orts-/Gemeindenamen-Varianten: {len(variant_rows)}")
    lines.append("")
    lines.append("Die wichtigsten Bereinigungsschritte vor dem Laden ins Datenbankschema sind: Schluessel als Text normalisieren, Orts-/Gemeindenamen gegen eine Gemeindeschluessel-Mappingtabelle abgleichen, deutsche Zahlen- und Datumsformate vereinheitlichen, potentielle Encoding-Artefakte pruefen und Duplikate je fachlichem Schluessel bereinigen.")
    lines.append("")
    lines.append("## Durchgefuehrte Checks")
    lines.append("")
    lines.append("- Encoding- und Delimiter-Erkennung je Datei")
    lines.append("- Spaltenprofil mit abgeleitetem Datentyp, Fehlwertquote, approximativer Kardinalitaet und Beispielwerten")
    lines.append("- Exakte Duplikatzeilen per Zeilenhash")
    lines.append("- Duplikate auf potenziellen Schluesselspalten und haeufigen zusammengesetzten Schluesseln")
    lines.append("- Formatrisiken: gemischte Schluessellaengen, Dezimalkomma, fehlerhafte Zahlen mit nachgestelltem Trenner, gemischte Datumsformate, Trennzeichen-Leckage, Whitespace und moegliche Mojibake-Artefakte")
    lines.append("- Stadt-/Gemeindenamen-Varianten nach einfacher Normalisierung")
    lines.append("")
    lines.append("## Dateiuebersicht")
    lines.append("")
    lines.append("| Datei | Format | Groesse | Zeilen | Spalten | Encoding | Delimiter | Auffaelligkeiten |")
    lines.append("|---|---:|---:|---:|---:|---|---|---|")
    for profile in profiles:
        issues = file_issue_summary(profile)
        lines.append(
            "| "
            + " | ".join(
                [
                    md_escape(profile.path.name),
                    profile.file_type,
                    format_size(profile.size_bytes),
                    str(profile.rows),
                    str(len(profile.columns)),
                    md_escape(profile.encoding or ""),
                    md_escape(profile.delimiter or ""),
                    md_escape("; ".join(issues[:5]) if issues else "keine grobe Auffaelligkeit"),
                ]
            )
            + " |"
        )

    lines.append("")
    lines.append("## Uebergreifende Befunde")
    lines.append("")

    if mismatch_files:
        lines.append("### Problematische Zeilenformate")
        lines.append("")
        lines.append("| Datei | Betroffene Zeilen | Risiko |")
        lines.append("|---|---:|---|")
        for profile in mismatch_files:
            lines.append(f"| {md_escape(profile.path.name)} | {profile.row_length_mismatches} | CSV-Zeilen passen nicht zur Kopfzeile; Import kann Spalten verschieben. |")
        lines.append("")

    if duplicate_files:
        lines.append("### Exakte Duplikatzeilen")
        lines.append("")
        lines.append("| Datei | Doppelte Zeilen | Beispiel-Zeilennummern |")
        lines.append("|---|---:|---|")
        for profile in duplicate_files:
            examples = ", ".join(str(x) for x in profile.exact_duplicate_examples)
            lines.append(f"| {md_escape(profile.path.name)} | {profile.exact_duplicate_rows} | {examples} |")
        lines.append("")

    lines.append("### Potenzielle Schluesselduplikate")
    lines.append("")
    lines.append("Die folgenden Treffer sind Kandidaten fuer fachliche Duplikate. Einige sind erwartbar, wenn die tatsaechliche Granularitaet aus mehreren Spalten besteht, z. B. `regionalcode` plus `jahr`.")
    lines.append("")
    lines.append("| Datei | Kandidat | Doppelte Werte | Beispiele |")
    lines.append("|---|---|---:|---|")
    key_dup_rows = 0
    for profile in profiles:
        for stats in profile.key_stats:
            if not stats.duplicates:
                continue
            key_dup_rows += 1
            examples = "; ".join(" / ".join(item) for item in stats.examples[:3])
            lines.append(f"| {md_escape(profile.path.name)} | {md_escape(' + '.join(stats.columns))} | {stats.duplicates} | {md_escape(examples)} |")
    if key_dup_rows == 0:
        lines.append("| keine | - | 0 | - |")
    lines.append("")

    if variant_rows:
        lines.append("### Uneinheitliche Stadt- und Gemeindenamen")
        lines.append("")
        lines.append("Die Varianten wurden heuristisch normalisiert. Sie sollten vor dem Laden ueber einen amtlichen Gemeindeschluessel aufgeloest werden.")
        lines.append("")
        lines.append("| Normalisiert | Varianten | Dateien |")
        lines.append("|---|---|---|")
        for normalized, raw_values, files in variant_rows[:80]:
            variants_text = "; ".join(sorted(raw_values)[:8])
            files_text = "; ".join(sorted(files)[:8])
            lines.append(f"| {md_escape(normalized)} | {md_escape(variants_text)} | {md_escape(files_text)} |")
        if len(variant_rows) > 80:
            lines.append(f"| ... | weitere {len(variant_rows) - 80} Varianten | gekuerzt |")
        lines.append("")

    if mojibake_files:
        lines.append("### Encoding- und Mojibake-Hinweise")
        lines.append("")
        lines.append("| Datei | Spalten mit Hinweis |")
        lines.append("|---|---|")
        for profile in mojibake_files:
            cols = [
                f"{col.name} ({col.format_counts['possible mojibake/encoding artifact']})"
                for col in profile.column_profiles.values()
                if col.format_counts["possible mojibake/encoding artifact"]
            ]
            lines.append(f"| {md_escape(profile.path.name)} | {md_escape('; '.join(cols[:10]))} |")
        lines.append("")

    lines.append("## Empfohlene Bereinigung vor dem Datenbank-Load")
    lines.append("")
    lines.append("1. Amtliche Schluessel als Text laden und normalisieren: AGS/Gemeindeschluessel mit fuehrenden Nullen erhalten, Kreiscode und Gemeindecode getrennt pruefen.")
    lines.append("2. Orts- und Gemeindenamen nicht als Primaerjoin verwenden; stattdessen auf `gemeindeschluessel` mappen und Varianten wie `Düsseldorf`, `Düsseldorf, Stadt` und `Kreisfreie Stadt Düsseldorf` zusammenfuehren.")
    lines.append("3. Zahlenwerte vor dem Laden bereinigen: Dezimalkomma in Punkt umwandeln, Werte wie `7,8,` manuell/regulaer korrigieren und leere Sondertokens als NULL behandeln.")
    lines.append("4. Datumswerte in ISO-Format `YYYY-MM-DD` oder eindeutige Periodenfelder transformieren; Jahreswerte, Monatsnamen und Stichtage getrennt behandeln.")
    lines.append("5. Encoding-Artefakte pruefen, besonders Dateien mit sichtbaren Zeichen wie `DŸsseldorf`, `StŠdtische` oder `Stra§e`; diese Werte nicht ungeprueft als neue Kategorien laden.")
    lines.append("6. Standortdaten vor Aggregation deduplizieren: OSM-IDs, Schulnummern, Kita-IDs, Krankenhaus-IDs und GTFS-Stop-IDs je Quelle pruefen.")
    lines.append("7. Standortobjekte mit Koordinaten/Adresse erst auf Kommune mappen, dann aggregierte Indikatoren bilden; Kreis- oder Landeswerte als Kontextwerte kennzeichnen.")
    lines.append("8. Bei sehr breiten Dateien wie Luftqualitaet oder Richtwertzonen eine fachliche Spaltenauswahl und ggf. Long-Format-Transformation vornehmen.")
    lines.append("")
    lines.append("## Spaltenprofile je Datei")
    lines.append("")

    for profile in profiles:
        lines.append(f"### {profile.path.name}")
        lines.append("")
        lines.append(f"- Format: `{profile.file_type}`")
        if profile.encoding:
            lines.append(f"- Encoding: `{profile.encoding}`")
        if profile.delimiter:
            lines.append(f"- Delimiter: `{profile.delimiter}`")
        lines.append(f"- Zeilen: {profile.rows}")
        lines.append(f"- Spalten: {len(profile.columns)}")
        if profile.warnings:
            lines.append(f"- Warnungen: {'; '.join(profile.warnings)}")
        lines.append("")
        lines.append("| Spalte | Typ | Fehlwerte | Distinct | Beispielwerte | Hinweise |")
        lines.append("|---|---|---:|---:|---|---|")
        for col_name in profile.columns:
            col = profile.column_profiles[col_name]
            missing_rate = (col.missing / profile.rows * 100) if profile.rows else 0
            samples = "; ".join(md_escape(sample) for sample in col.samples) or "-"
            notes = "; ".join(col.issue_notes()[:6]) or "-"
            lines.append(
                f"| {md_escape(col.name)} | {col.inferred_type()} | "
                f"{col.missing} ({missing_rate:.1f}%) | {col.distinct_label} | {samples} | {md_escape(notes)} |"
            )
        lines.append("")

    lines.append("## Reproduzierbarkeit")
    lines.append("")
    lines.append("Der Report kann mit folgendem Befehl neu erzeugt werden:")
    lines.append("")
    lines.append("```bash")
    lines.append("python3 scripts/profile_data.py")
    lines.append("```")
    lines.append("")
    lines.append("Optionale Parameter:")
    lines.append("")
    lines.append("```bash")
    lines.append(
        "python3 scripts/profile_data.py --raw-dir data/raw "
        "--output data/processed/audit/rohdatenprofil.md"
    )
    lines.append("```")
    lines.append("")
    lines.append("## Annahmen und Grenzen")
    lines.append("")
    lines.append("- Die Datentypen sind aus Rohwerten abgeleitet und ersetzen keine fachliche Validierung.")
    lines.append("- Duplikate auf Kandidatenschluesseln sind Hinweise; die endgueltige Grain-Definition muss je Datensatz festgelegt werden.")
    lines.append("- Stadtvarianten werden heuristisch erkannt und muessen gegen amtliche Gemeindeschluessel verifiziert werden.")
    lines.append("- Fuer sehr grosse Dateien wird die Kardinalitaet pro Spalte bei mehr als 20.000 unterschiedlichen beobachteten Werten als `20000+` markiert.")
    lines.append("")
    return "\n".join(lines)


def profile_file(path: Path) -> FileProfile:
    suffix = path.suffix.casefold()
    if suffix == ".csv":
        return profile_csv(path)
    if suffix == ".json":
        return profile_json(path)
    if suffix == ".xml":
        return profile_xml(path)
    raise ValueError(f"Unsupported file type: {path}")


def parse_args(argv: list[str]) -> argparse.Namespace:
    root = repo_root()
    parser = argparse.ArgumentParser(
        description="Profile raw data files and write an ETL audit report."
    )
    parser.add_argument("--raw-dir", type=Path, default=root / "data" / "raw")
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "data" / "processed" / "audit" / "rohdatenprofil.md",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    raw_dir = args.raw_dir
    output = args.output
    if not raw_dir.exists():
        raise SystemExit(f"Raw data directory not found: {raw_dir}")

    files = discover_files(raw_dir)
    if not files:
        raise SystemExit(f"No CSV/JSON/XML files found in: {raw_dir}")

    profiles: list[FileProfile] = []
    for path in files:
        print(f"Profiling {path.name}...", file=sys.stderr)
        profiles.append(profile_file(path))

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(build_markdown(profiles, raw_dir), encoding="utf-8")
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
