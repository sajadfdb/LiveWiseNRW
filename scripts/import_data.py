#!/usr/bin/env python3
"""Import cleaned LiveWiseNRW CSV files into the SQLite target database."""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Callable


Converter = Callable[[Any], Any]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def clean_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def to_int(value: Any) -> int | None:
    text = clean_value(value)
    if text is None:
        return None
    return int(float(text.replace(",", ".")))


def to_float(value: Any) -> float | None:
    text = clean_value(value)
    if text is None:
        return None
    return float(text.replace(",", "."))


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"Missing cleaned file: {path}")
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def row_values(row: dict[str, Any], fields: list[str], converters: dict[str, Converter] | None = None) -> list[Any]:
    converters = converters or {}
    values: list[Any] = []
    for field in fields:
        converter = converters.get(field, clean_value)
        values.append(converter(row.get(field)))
    return values


def insert_rows(
    conn: sqlite3.Connection,
    table: str,
    fields: list[str],
    rows: list[dict[str, Any]],
    converters: dict[str, Converter] | None = None,
) -> int:
    placeholders = ", ".join("?" for _field in fields)
    columns = ", ".join(fields)
    sql = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"
    count = 0
    for row in rows:
        conn.execute(sql, row_values(row, fields, converters))
        count += 1
    return count


def key_map(conn: sqlite3.Connection, table: str, key_field: str, id_field: str) -> dict[str, int]:
    rows = conn.execute(f"SELECT {key_field}, {id_field} FROM {table}").fetchall()
    return {str(row[key_field]): int(row[id_field]) for row in rows}


def import_reference_data(conn: sqlite3.Connection, cleaned_dir: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    counts["kategorie"] = insert_rows(
        conn,
        "kategorie",
        ["kategorie_code", "name", "beschreibung"],
        read_csv(cleaned_dir / "kategorie.csv"),
    )
    counts["einrichtungstyp"] = insert_rows(
        conn,
        "einrichtungstyp",
        ["einrichtungstyp_code", "kategorie_code", "name", "beschreibung"],
        read_csv(cleaned_dir / "einrichtungstyp.csv"),
    )
    counts["kreis_region"] = insert_rows(
        conn,
        "kreis_region",
        ["kreis_schluessel", "name", "regionstyp"],
        read_csv(cleaned_dir / "kreis_region.csv"),
    )
    counts["kommune"] = insert_rows(
        conn,
        "kommune",
        ["gemeindeschluessel", "kreis_schluessel", "name", "gemeindetyp", "bevoelkerung_anzahl"],
        read_csv(cleaned_dir / "kommune.csv"),
        {"bevoelkerung_anzahl": to_int},
    )
    counts["datenquelle"] = insert_rows(
        conn,
        "datenquelle",
        [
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
        read_csv(cleaned_dir / "datenquelle.csv"),
        {"anzahl_datensaetze": to_int, "anzahl_attribute": to_int},
    )
    source_ids = key_map(conn, "datenquelle", "datensatznummer", "datenquelle_id")
    for row in read_csv(cleaned_dir / "datenquelle_kategorie.csv"):
        conn.execute(
            "INSERT INTO datenquelle_kategorie (datenquelle_id, kategorie_code) VALUES (?, ?)",
            (source_ids[row["datensatznummer"]], clean_value(row["kategorie_code"])),
        )
        counts["datenquelle_kategorie"] = counts.get("datenquelle_kategorie", 0) + 1
    counts["indikator"] = insert_rows(
        conn,
        "indikator",
        ["indikator_code", "kategorie_code", "name", "beschreibung", "einheit", "richtung"],
        read_csv(cleaned_dir / "indikator.csv"),
    )
    return counts


def import_facilities(
    conn: sqlite3.Connection,
    cleaned_dir: Path,
    source_ids: dict[str, int],
) -> tuple[dict[tuple[str, str], int], dict[str, int]]:
    facility_ids: dict[tuple[str, str], int] = {}
    counts = {"standort": 0, "einrichtung": 0, "einrichtung_datenquelle": 0}
    for row in read_csv(cleaned_dir / "einrichtung.csv"):
        conn.execute(
            """
            INSERT INTO standort (
                gemeindeschluessel, ort, plz, strasse, hausnummer,
                latitude, longitude, geometrie_wkt, zuordnungsart, zuordnungsqualitaet
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_value(row.get("gemeindeschluessel")),
                clean_value(row.get("ort")),
                clean_value(row.get("plz")),
                clean_value(row.get("strasse")),
                clean_value(row.get("hausnummer")),
                to_float(row.get("latitude")),
                to_float(row.get("longitude")),
                None,
                clean_value(row.get("zuordnungsart")) or "direkt",
                to_float(row.get("zuordnungsqualitaet")),
            ),
        )
        standort_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        counts["standort"] += 1

        conn.execute(
            """
            INSERT INTO einrichtung (
                einrichtungstyp_code, standort_id, name, betreiber, traeger, aktiv, bemerkung
            ) VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (
                clean_value(row.get("einrichtungstyp_code")),
                standort_id,
                clean_value(row.get("name")),
                clean_value(row.get("betreiber")),
                clean_value(row.get("traeger")),
                clean_value(row.get("bemerkung")),
            ),
        )
        einrichtung_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        counts["einrichtung"] += 1

        source_dataset = clean_value(row.get("source_dataset"))
        source_key = clean_value(row.get("source_key"))
        if source_dataset is None or source_key is None:
            raise ValueError(f"Facility without source reference: {row}")
        conn.execute(
            """
            INSERT INTO einrichtung_datenquelle (
                einrichtung_id, datenquelle_id, externer_schluessel_typ,
                externer_schluessel, zeilen_hash
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                einrichtung_id,
                source_ids[source_dataset],
                clean_value(row.get("source_key_type")) or "source_key",
                source_key,
                clean_value(row.get("zeilen_hash")),
            ),
        )
        facility_ids[(source_dataset, source_key)] = einrichtung_id
        counts["einrichtung_datenquelle"] += 1
    return facility_ids, counts


def facility_id(row: dict[str, Any], facility_ids: dict[tuple[str, str], int]) -> int | None:
    source_dataset = clean_value(row.get("source_dataset"))
    source_key = clean_value(row.get("source_key"))
    if source_dataset is None or source_key is None:
        return None
    return facility_ids.get((source_dataset, source_key))


def import_detail_tables(
    conn: sqlite3.Connection,
    cleaned_dir: Path,
    source_ids: dict[str, int],
    facility_ids: dict[tuple[str, str], int],
) -> dict[str, Any]:
    counts: dict[str, Any] = {
        "schule": 0,
        "kita": 0,
        "hochschule": 0,
        "forschungseinrichtung": 0,
        "krankenhaus": 0,
        "arztpraxis": 0,
        "fachrichtung": 0,
        "arztpraxis_fachrichtung": 0,
        "missing_cleaned_references": [],
    }

    for row in read_csv(cleaned_dir / "schule.csv"):
        eid = facility_id(row, facility_ids)
        if eid is None:
            counts["missing_cleaned_references"].append({"table": "schule", "row": row})
            continue
        conn.execute(
            """
            INSERT INTO schule (
                einrichtung_id, schulnummer, schulform_code, rechtsform_code,
                traegernummer, schulbetriebsschluessel
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                eid,
                clean_value(row.get("schulnummer")),
                clean_value(row.get("schulform_code")),
                clean_value(row.get("rechtsform_code")),
                clean_value(row.get("traegernummer")),
                clean_value(row.get("schulbetriebsschluessel")),
            ),
        )
        counts["schule"] += 1

    for row in read_csv(cleaned_dir / "kita.csv"):
        eid = facility_id(row, facility_ids)
        if eid is None:
            counts["missing_cleaned_references"].append({"table": "kita", "row": row})
            continue
        conn.execute(
            """
            INSERT INTO kita (
                einrichtung_id, kita_id, landesgefoerdert,
                u3_plaetze_anzahl, ue3_plaetze_anzahl, schulkinder_plaetze_anzahl
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                eid,
                clean_value(row.get("kita_id")),
                to_int(row.get("landesgefoerdert")),
                to_int(row.get("u3_plaetze_anzahl")),
                to_int(row.get("ue3_plaetze_anzahl")),
                to_int(row.get("schulkinder_plaetze_anzahl")),
            ),
        )
        counts["kita"] += 1

    for row in read_csv(cleaned_dir / "hochschule.csv"):
        eid = facility_id(row, facility_ids)
        if eid is None:
            counts["missing_cleaned_references"].append({"table": "hochschule", "row": row})
            continue
        conn.execute(
            """
            INSERT INTO hochschule (
                einrichtung_id, hochschulkategorie, standort_bezeichnung, website_url
            ) VALUES (?, ?, ?, ?)
            """,
            (
                eid,
                clean_value(row.get("hochschulkategorie")),
                clean_value(row.get("standort_bezeichnung")),
                clean_value(row.get("website_url")),
            ),
        )
        counts["hochschule"] += 1

    for row in read_csv(cleaned_dir / "forschungseinrichtung.csv"):
        eid = facility_id(row, facility_ids)
        if eid is None:
            counts["missing_cleaned_references"].append({"table": "forschungseinrichtung", "row": row})
            continue
        conn.execute(
            """
            INSERT INTO forschungseinrichtung (
                einrichtung_id, forschungsbereich, quellen_url
            ) VALUES (?, ?, ?)
            """,
            (
                eid,
                clean_value(row.get("forschungsbereich")),
                clean_value(row.get("quellen_url")),
            ),
        )
        counts["forschungseinrichtung"] += 1

    for row in read_csv(cleaned_dir / "krankenhaus.csv"):
        eid = facility_id(row, facility_ids)
        if eid is None:
            counts["missing_cleaned_references"].append({"table": "krankenhaus", "row": row})
            continue
        conn.execute(
            """
            INSERT INTO krankenhaus (
                einrichtung_id, krankenhaus_id, krankenhaus_art, traeger_name,
                traeger_rechtsform, betriebsstaette_name
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                eid,
                clean_value(row.get("krankenhaus_id")),
                clean_value(row.get("krankenhaus_art")),
                clean_value(row.get("traeger_name")),
                clean_value(row.get("traeger_rechtsform")),
                clean_value(row.get("betriebsstaette_name")),
            ),
        )
        counts["krankenhaus"] += 1

    for row in read_csv(cleaned_dir / "arztpraxis.csv"):
        eid = facility_id(row, facility_ids)
        if eid is None:
            counts["missing_cleaned_references"].append({"table": "arztpraxis", "row": row})
            continue
        conn.execute("INSERT INTO arztpraxis (einrichtung_id) VALUES (?)", (eid,))
        counts["arztpraxis"] += 1

    specialty_ids: dict[str, int] = {}
    for row in read_csv(cleaned_dir / "arztpraxis_fachrichtung.csv"):
        eid = facility_id(row, facility_ids)
        specialty = clean_value(row.get("fachrichtung"))
        if eid is None or specialty is None:
            counts["missing_cleaned_references"].append({"table": "arztpraxis_fachrichtung", "row": row})
            continue
        if specialty not in specialty_ids:
            conn.execute("INSERT OR IGNORE INTO fachrichtung (name) VALUES (?)", (specialty,))
            specialty_ids[specialty] = int(
                conn.execute("SELECT fachrichtung_id FROM fachrichtung WHERE name = ?", (specialty,)).fetchone()[0]
            )
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO arztpraxis_fachrichtung (
                einrichtung_id, fachrichtung_id, datenquelle_id
            ) VALUES (?, ?, ?)
            """,
            (eid, specialty_ids[specialty], source_ids[clean_value(row.get("source_dataset")) or "DS17"]),
        )
        counts["arztpraxis_fachrichtung"] += max(cursor.rowcount, 0)
    counts["fachrichtung"] = conn.execute("SELECT COUNT(*) FROM fachrichtung").fetchone()[0]
    counts["arztpraxis_fachrichtung"] = conn.execute("SELECT COUNT(*) FROM arztpraxis_fachrichtung").fetchone()[0]
    return counts


def import_indicator_values(
    conn: sqlite3.Connection,
    cleaned_dir: Path,
    source_ids: dict[str, int],
) -> dict[str, int]:
    counts = {"kommunen_indikatorwert": 0, "indikatorwert_datenquelle": 0}
    for row in read_csv(cleaned_dir / "indikatorwert.csv"):
        source_dataset = clean_value(row.get("haupt_datenquelle"))
        if source_dataset is None:
            raise ValueError(f"Indicator value without source reference: {row}")
        conn.execute(
            """
            INSERT INTO kommunen_indikatorwert (
                gemeindeschluessel, indikator_code, haupt_datenquelle_id,
                zeitbezug, jahr, stichtag, wert, werttyp, aggregation_methode,
                raumbezug, bemerkung
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_value(row.get("gemeindeschluessel")),
                clean_value(row.get("indikator_code")),
                source_ids[source_dataset],
                clean_value(row.get("zeitbezug")) or "quelle_ohne_eindeutigen_stichtag",
                None,
                None,
                to_float(row.get("wert")),
                clean_value(row.get("werttyp")) or "aggregiert",
                clean_value(row.get("aggregation_methode")),
                clean_value(row.get("raumbezug")) or "standort_aggregiert",
                clean_value(row.get("bemerkung")),
            ),
        )
        indicator_value_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        counts["kommunen_indikatorwert"] += 1
        conn.execute(
            """
            INSERT INTO indikatorwert_datenquelle (
                indikatorwert_id, datenquelle_id, quellenrolle
            ) VALUES (?, ?, 'hauptquelle')
            """,
            (indicator_value_id, source_ids[source_dataset]),
        )
        counts["indikatorwert_datenquelle"] += 1
    return counts


def rows_as_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [{key: row[key] for key in row.keys()} for row in rows]


def run_checks(conn: sqlite3.Connection) -> dict[str, Any]:
    category_rows = conn.execute(
        """
        SELECT k.kategorie_code,
               COUNT(DISTINCT e.einrichtung_id) AS einrichtungen,
               COUNT(DISTINCT ki.indikatorwert_id) AS indikatorwerte
        FROM kategorie k
        LEFT JOIN einrichtungstyp et ON et.kategorie_code = k.kategorie_code
        LEFT JOIN einrichtung e ON e.einrichtungstyp_code = et.einrichtungstyp_code
        LEFT JOIN indikator i ON i.kategorie_code = k.kategorie_code
        LEFT JOIN kommunen_indikatorwert ki ON ki.indikator_code = i.indikator_code
        GROUP BY k.kategorie_code
        ORDER BY k.kategorie_code
        """
    ).fetchall()
    duplicate_indicator_rows = conn.execute(
        """
        SELECT ki.gemeindeschluessel,
               i.kategorie_code,
               ki.indikator_code,
               ki.haupt_datenquelle_id,
               ki.zeitbezug,
               ki.werttyp,
               COUNT(*) AS anzahl
        FROM kommunen_indikatorwert ki
        JOIN indikator i ON i.indikator_code = ki.indikator_code
        GROUP BY
            ki.gemeindeschluessel, i.kategorie_code, ki.indikator_code,
            ki.haupt_datenquelle_id, ki.zeitbezug, ki.werttyp
        HAVING COUNT(*) > 1
        ORDER BY anzahl DESC
        """
    ).fetchall()
    foreign_key_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    source_duplicate_rows = conn.execute(
        """
        SELECT dq.datensatznummer,
               ed.externer_schluessel_typ,
               ed.externer_schluessel,
               COUNT(*) AS anzahl
        FROM einrichtung_datenquelle ed
        JOIN datenquelle dq ON dq.datenquelle_id = ed.datenquelle_id
        GROUP BY dq.datensatznummer, ed.externer_schluessel_typ, ed.externer_schluessel
        HAVING COUNT(*) > 1
        """
    ).fetchall()
    return {
        "imported_cities": conn.execute("SELECT COUNT(*) FROM kommune").fetchone()[0],
        "records_per_category": rows_as_dicts(category_rows),
        "foreign_key_violations": rows_as_dicts(foreign_key_rows),
        "duplicate_city_category_indicator_entries": rows_as_dicts(duplicate_indicator_rows),
        "duplicate_facility_source_entries": rows_as_dicts(source_duplicate_rows),
        "city_category_duplicate_rule": (
            "Mehrere Indikatoren je Stadt/Kategorie sind erlaubt; eindeutig sein muss "
            "die Kombination aus Stadt, Kategorie, Indikator, Quelle, Zeitbezug und Werttyp."
        ),
    }


def import_database(schema_path: Path, cleaned_dir: Path, db_path: Path) -> dict[str, Any]:
    if not schema_path.exists():
        raise FileNotFoundError(f"Missing schema: {schema_path}")
    if not cleaned_dir.exists():
        raise FileNotFoundError(f"Missing cleaned data directory: {cleaned_dir}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(schema_path.read_text(encoding="utf-8"))
        conn.execute("PRAGMA foreign_keys = ON")

        inserted = import_reference_data(conn, cleaned_dir)
        source_ids = key_map(conn, "datenquelle", "datensatznummer", "datenquelle_id")
        facility_ids, facility_counts = import_facilities(conn, cleaned_dir, source_ids)
        inserted.update(facility_counts)
        inserted.update(import_detail_tables(conn, cleaned_dir, source_ids, facility_ids))
        inserted.update(import_indicator_values(conn, cleaned_dir, source_ids))
        checks = run_checks(conn)

    return {
        "database": str(db_path),
        "schema": str(schema_path),
        "cleaned_dir": str(cleaned_dir),
        "inserted": inserted,
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    parser = argparse.ArgumentParser(description="Import cleaned data into SQLite.")
    parser.add_argument("--schema", type=Path, default=root / "db" / "schema.sql")
    parser.add_argument("--cleaned-dir", type=Path, default=root / "data" / "processed" / "cleaned")
    parser.add_argument("--db", type=Path, default=root / "data" / "processed" / "livewise_nrw.sqlite")
    parser.add_argument("--checks-output", type=Path, default=root / "data" / "processed" / "import_checks.json")
    args = parser.parse_args(argv)

    result = import_database(args.schema, args.cleaned_dir, args.db)
    args.checks_output.parent.mkdir(parents=True, exist_ok=True)
    args.checks_output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))

    checks = result["checks"]
    if checks["foreign_key_violations"] or checks["duplicate_city_category_indicator_entries"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
