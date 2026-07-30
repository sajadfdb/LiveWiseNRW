#!/usr/bin/env python3
"""Erzeugt den kompakten, von der lokalen Anwendung gelesenen Datenstand."""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import sqlite3
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
RELEASE = DATA / "release"
BUILD_DIR = DATA / ".release_build"

QUALITY_BY_METHOD = {
    "Kommune_direkt": 1.0,
    "Kommune_abgeleitet": 0.8,
    "Kreis_vererbt": 0.6,
    "Region_vererbt": 0.6,
    "Polizeibehoerde_vererbt": 0.5,
    "Station_abgeleitet": 0.5,
    "Landeskontext": 0.4,
}

VALUE_COLUMNS = [
    "gemeindeschluessel",
    "kommune",
    "kreis_region",
    "dimension",
    "indikator_code",
    "indikator_name",
    "rohwert",
    "qualitaetsfaktor",
    "methodenklasse",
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

ACCESS_PLANS = [
    {
        "plan_id": "private",
        "plan_name": "Privatzugang",
        "target_user_type": "private",
        "monthly_price_eur": 0,
        "included_seats": 1,
        "requires_subscription": 0,
        "description": "Privater Zugang zur lokalen Anwendung.",
    },
    {
        "plan_id": "advisory_basic",
        "plan_name": "Beratungsabo Basis",
        "target_user_type": "advisory_institution",
        "monthly_price_eur": 49,
        "included_seats": 3,
        "requires_subscription": 1,
        "description": "Basiszugang fuer Beratungsinstitutionen.",
    },
    {
        "plan_id": "advisory_team",
        "plan_name": "Beratungsabo Team",
        "target_user_type": "advisory_institution",
        "monthly_price_eur": 149,
        "included_seats": 10,
        "requires_subscription": 1,
        "description": "Teamzugang fuer Beratungsinstitutionen.",
    },
]


def read_csv(path: Path) -> pd.DataFrame:
    """Liest CSV-Dateien und erhaelt fuehrende Nullen im Gemeindeschluessel."""

    return pd.read_csv(path, dtype={"gemeindeschluessel": str}, low_memory=False)


def method_class(row: pd.Series) -> str:
    """Leitet die räumliche Methodenklasse eines Indikatorwerts ab."""

    method = str(row.get("zuordnungsmethode", ""))
    original = str(row.get("raumebene_original", ""))
    inherited = str(row.get("vererbter_wert_bool", "")).casefold() == "true"
    if "Stationscode" in method or original == "Messstation":
        return "Station_abgeleitet"
    if "Polizeibeh" in method:
        return "Polizeibehoerde_vererbt"
    if inherited and "Kreis" in original:
        return "Kreis_vererbt"
    if inherited and ("Region" in original or "Land" in original):
        return "Region_vererbt"
    if "abgeleitet" in method or row.get("datenqualitaetsstatus") in {
        "abgeleitet",
        "stationswert",
    }:
        return "Kommune_abgeleitet"
    return "Kommune_direkt"


def mode_or_default(series: pd.Series, default: str) -> str:
    values = series.dropna().astype(str)
    return default if values.empty else str(values.mode().iloc[0])


def complete_indicator_grid(
    values: pd.DataFrame,
    catalog: pd.DataFrame,
    communes: pd.DataFrame,
) -> pd.DataFrame:
    """Vervollstaendigt Kommune × Indikator mit klar markierten Ersatzwerten."""

    values = values.copy()
    values["rohwert"] = pd.to_numeric(values["rohwert"], errors="coerce")
    values["methodenklasse"] = values.apply(method_class, axis=1)
    values["qualitaetsfaktor"] = values["methodenklasse"].map(QUALITY_BY_METHOD)

    if values["qualitaetsfaktor"].isna().any():
        missing = sorted(values.loc[values["qualitaetsfaktor"].isna(), "methodenklasse"].unique())
        raise ValueError(f"Unbekannte Methodenklassen: {missing}")

    key_columns = ["gemeindeschluessel", "indikator_code"]
    if values.duplicated(key_columns).any():
        raise ValueError("Doppelte Kommune-Indikator-Kombinationen im integrierten Datenstand")

    existing = values.set_index(key_columns, drop=False)
    district_medians = values.groupby(["kreis_region", "indikator_code"])["rohwert"].median()
    state_medians = values.groupby("indikator_code")["rohwert"].median()
    year_lookup = values.groupby("indikator_code")["jahr"].agg(
        lambda series: mode_or_default(series, "Datenstand Quelle")
    )

    rows: list[dict[str, object]] = []
    for _, commune in communes.iterrows():
        for _, indicator in catalog.iterrows():
            key = (commune["gemeindeschluessel"], indicator["indikator_code"])
            if key in existing.index:
                rows.append(existing.loc[key].to_dict())
                continue

            district_key = (commune["kreis_region"], indicator["indikator_code"])
            if district_key in district_medians.index and pd.notna(
                district_medians.loc[district_key]
            ):
                raw_value = float(district_medians.loc[district_key])
                quality = 0.45
                method = "Kreis_Ersatzwert"
                quality_status = "ersatz_kreis_median"
                assignment = (
                    "Fehlender Kommunalwert durch Median vorhandener Werte "
                    "im Kreis bzw. in der Region ersetzt"
                )
            else:
                state_value = state_medians.get(indicator["indikator_code"])
                if pd.isna(state_value):
                    raise ValueError(
                        f"Kein Ausgangswert fuer Indikator {indicator['indikator_code']}"
                    )
                raw_value = float(state_value)
                quality = 0.25
                method = "NRW_Ersatzwert"
                quality_status = "ersatz_nrw_median"
                assignment = (
                    "Fehlender Kommunalwert durch Median vorhandener NRW-Werte ersetzt"
                )

            rows.append(
                {
                    "gemeindeschluessel": commune["gemeindeschluessel"],
                    "kommune": commune["kommune"],
                    "kreis_region": commune["kreis_region"],
                    "dimension": indicator["dimension"],
                    "indikator_code": indicator["indikator_code"],
                    "indikator_name": indicator["indikator_name"],
                    "rohwert": raw_value,
                    "qualitaetsfaktor": quality,
                    "methodenklasse": method,
                    "einheit": indicator["einheit"],
                    "quelle": f"{indicator['quelle']} + dokumentierter Ersatzwert",
                    "jahr": year_lookup.get(
                        indicator["indikator_code"],
                        "Datenstand Quelle",
                    ),
                    "raumebene_original": "Kreis/NRW-Ersatzwert",
                    "raumebene_dashboard": "Kommune_Ersatzwert",
                    "zuordnungsmethode": assignment,
                    "vererbter_wert_bool": True,
                    "methodischer_hinweis": (
                        "Kein belastbarer Einzelwert vorhanden; der Ersatzwert "
                        "zaehlt mit reduziertem Qualitaetsfaktor."
                    ),
                    "datenqualitaetsstatus": quality_status,
                    "score_status": "bedingt_nutzbar",
                }
            )

    completed = pd.DataFrame(rows)[VALUE_COLUMNS]
    completed["rohwert"] = pd.to_numeric(completed["rohwert"], errors="coerce")
    completed["qualitaetsfaktor"] = pd.to_numeric(
        completed["qualitaetsfaktor"],
        errors="coerce",
    )
    return completed.sort_values(key_columns).reset_index(drop=True)


def _code(value: object, width: int) -> str:
    if value in (None, "") or pd.isna(value):
        return "".zfill(width)
    return str(int(float(value))).zfill(width)


def _column_index(cell_reference: str) -> int:
    letters = "".join(character for character in cell_reference if character.isalpha())
    index = 0
    for character in letters:
        index = index * 26 + ord(character.upper()) - ord("A") + 1
    return index - 1


def _xlsx_rows(path: Path, sheet_name: str) -> list[dict[int, str]]:
    """Liest ein XLSX-Arbeitsblatt ohne zusaetzliche Excel-Bibliothek."""

    spreadsheet_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    relationship_ns = (
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    )
    package_relationship_ns = (
        "http://schemas.openxmlformats.org/package/2006/relationships"
    )
    ns = {"x": spreadsheet_ns, "r": relationship_ns}

    with zipfile.ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        relationship_id = None
        for sheet in workbook.findall("x:sheets/x:sheet", ns):
            if sheet.attrib.get("name") == sheet_name:
                relationship_id = sheet.attrib.get(f"{{{relationship_ns}}}id")
                break
        if relationship_id is None:
            raise ValueError(f"Excel-Arbeitsblatt fehlt: {sheet_name}")

        relationships = ET.fromstring(
            archive.read("xl/_rels/workbook.xml.rels")
        )
        target = None
        for relationship in relationships.findall(
            f"{{{package_relationship_ns}}}Relationship"
        ):
            if relationship.attrib.get("Id") == relationship_id:
                target = relationship.attrib["Target"]
                break
        if target is None:
            raise ValueError(f"Excel-Beziehung fehlt: {relationship_id}")
        worksheet_path = target.lstrip("/")
        if not worksheet_path.startswith("xl/"):
            worksheet_path = f"xl/{worksheet_path}"

        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in shared_root.findall(f"{{{spreadsheet_ns}}}si"):
                shared_strings.append(
                    "".join(
                        text.text or ""
                        for text in item.iter(f"{{{spreadsheet_ns}}}t")
                    )
                )

        worksheet = ET.fromstring(archive.read(worksheet_path))
        rows: list[dict[int, str]] = []
        for row in worksheet.iter(f"{{{spreadsheet_ns}}}row"):
            values: dict[int, str] = {}
            for cell in row.findall(f"{{{spreadsheet_ns}}}c"):
                column = _column_index(cell.attrib.get("r", ""))
                value_node = cell.find(f"{{{spreadsheet_ns}}}v")
                value = value_node.text if value_node is not None else ""
                if cell.attrib.get("t") == "s" and value:
                    value = shared_strings[int(value)]
                elif cell.attrib.get("t") == "inlineStr":
                    value = "".join(
                        text.text or ""
                        for text in cell.iter(f"{{{spreadsheet_ns}}}t")
                    )
                values[column] = value
            rows.append(values)
    return rows


def load_population() -> pd.DataFrame:
    """Liest die amtlichen Einwohnerzahlen aus dem unveraenderten Excel-Export."""

    source = RAW / "Gemeindeverzeichnis_2024.xlsx"
    raw_rows = _xlsx_rows(
        source,
        "Onlineprodukt_Gemeinden31122024",
    )
    records = []
    for row in raw_rows:
        if str(row.get(0, "")).strip() != "60":
            continue
        if _code(row.get(2), 2) != "05":
            continue
        records.append(
            {
                "gemeindeschluessel": (
                    _code(row.get(2), 2)
                    + _code(row.get(3), 1)
                    + _code(row.get(4), 2)
                    + _code(row.get(6), 3)
                ),
                "einwohnerzahl": row.get(9),
            }
        )
    result = pd.DataFrame(records)
    result["einwohnerzahl"] = pd.to_numeric(
        result["einwohnerzahl"],
        errors="coerce",
    ).astype("Int64")
    return result


def build_communes(base: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "gemeindeschluessel",
        "kommune",
        "kreis_region",
        "repr_latitude",
        "repr_longitude",
    ]
    communes = base[columns].drop_duplicates("gemeindeschluessel").copy()
    communes = communes.merge(load_population(), on="gemeindeschluessel", how="left")
    for column in ["repr_latitude", "repr_longitude", "einwohnerzahl"]:
        communes[column] = pd.to_numeric(communes[column], errors="coerce")
    return communes.sort_values("gemeindeschluessel").reset_index(drop=True)


def haversine_km(
    latitude_a: float,
    longitude_a: float,
    latitude_b: float,
    longitude_b: float,
) -> float:
    radius = 6371.0088
    phi_a = math.radians(latitude_a)
    phi_b = math.radians(latitude_b)
    delta_phi = math.radians(latitude_b - latitude_a)
    delta_lambda = math.radians(longitude_b - longitude_a)
    value = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi_a)
        * math.cos(phi_b)
        * math.sin(delta_lambda / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def distance_weight(distance: float) -> float | None:
    if distance <= 10:
        return 1.0
    if distance <= 20:
        return 0.5
    if distance <= 30:
        return 0.25
    return None


def build_neighbors(communes: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for _, base in communes.iterrows():
        for _, neighbor in communes.iterrows():
            if base["gemeindeschluessel"] == neighbor["gemeindeschluessel"]:
                continue
            distance = haversine_km(
                float(base["repr_latitude"]),
                float(base["repr_longitude"]),
                float(neighbor["repr_latitude"]),
                float(neighbor["repr_longitude"]),
            )
            weight = distance_weight(distance)
            if weight is None:
                continue
            rows.append(
                {
                    "gemeindeschluessel_basis": base["gemeindeschluessel"],
                    "gemeindeschluessel_nachbar": neighbor["gemeindeschluessel"],
                    "distanz_km": round(distance, 4),
                    "distanzgewicht": weight,
                }
            )
    return pd.DataFrame(rows).sort_values(
        ["gemeindeschluessel_basis", "distanz_km", "gemeindeschluessel_nachbar"]
    )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def raw_source_files() -> list[Path]:
    sources: dict[str, Path] = {}
    for path in sorted(RAW.iterdir()):
        match = re.match(r"^(DS\d+[bc]?)_", path.name)
        if not match:
            continue
        source_id = match.group(1)
        current = sources.get(source_id)
        if current is None or (
            path.name.endswith(".csv")
            and not current.name.endswith(".csv")
        ):
            sources[source_id] = path
    return [sources[source_id] for source_id in sorted(sources)]


def integrity_checks(
    values: pd.DataFrame,
    catalog: pd.DataFrame,
    communes: pd.DataFrame,
    neighbors: pd.DataFrame,
) -> dict[str, object]:
    database = PROCESSED / "livewise_nrw.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        foreign_key_violations = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

    key_columns = ["gemeindeschluessel", "indikator_code"]
    raw_files = raw_source_files()
    checks = {
        "raw_sources_are_31": bool(len(raw_files) == 31),
        "municipalities_are_396": bool(
            len(communes) == 396
            and communes["gemeindeschluessel"].nunique() == 396
        ),
        "indicator_grid_is_complete": bool(
            len(values) == len(communes) * catalog["indikator_code"].nunique()
        ),
        "indicator_keys_are_unique": bool(
            not values.duplicated(key_columns).any()
        ),
        "required_commune_values_present": bool(
            not communes[
                ["repr_latitude", "repr_longitude", "einwohnerzahl"]
            ].isna().any().any()
        ),
        "raw_indicator_values_present": bool(
            not values["rohwert"].isna().any()
        ),
        "quality_factors_valid": bool(
            values["qualitaetsfaktor"].between(0, 1).all()
        ),
        "foreign_keys_valid": bool(not foreign_key_violations),
        "neighbors_present": bool(not neighbors.empty),
        "neighbor_weights_valid": bool(
            neighbors["distanzgewicht"].between(0, 1).all()
        ),
    }
    failures = [name for name, passed in checks.items() if not passed]
    return {
        "status": "ok" if not failures else "fehler",
        "checks": checks,
        "failures": failures,
        "counts": {
            "raw_sources": len(raw_files),
            "municipalities": int(communes["gemeindeschluessel"].nunique()),
            "indicators": int(catalog["indikator_code"].nunique()),
            "indicator_values": len(values),
            "neighbor_relations": len(neighbors),
            "sqlite_foreign_key_violations": len(foreign_key_violations),
        },
        "quality_factors": {
            key: float(value)
            for key, value in values.groupby("methodenklasse")[
                "qualitaetsfaktor"
            ].first().sort_index().items()
        },
        "raw_file_sha256": {
            path.name: file_sha256(path)
            for path in raw_files
        },
    }


def main() -> int:
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    BUILD_DIR.mkdir(parents=True)

    context_values = read_csv(PROCESSED / "all_context_indicators_long.csv")
    catalog = read_csv(PROCESSED / "indikatorenkatalog.csv")
    base_communes = read_csv(PROCESSED / "dashboard_kommunen_final.csv")

    communes = build_communes(base_communes)
    values = complete_indicator_grid(context_values, catalog, communes)
    neighbors = build_neighbors(communes)
    plans = pd.DataFrame(ACCESS_PLANS)

    values.to_csv(BUILD_DIR / "indikatorwerte.csv", index=False)
    catalog.to_csv(BUILD_DIR / "indikatoren.csv", index=False)
    communes.to_csv(BUILD_DIR / "kommunen.csv", index=False)
    neighbors.to_csv(BUILD_DIR / "nachbarschaften.csv", index=False)
    plans.to_csv(BUILD_DIR / "abonnementplaene.csv", index=False)

    checks = integrity_checks(values, catalog, communes, neighbors)
    (BUILD_DIR / "integritaetspruefung.json").write_text(
        json.dumps(checks, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if checks["status"] != "ok":
        raise RuntimeError(
            "Integritaetspruefung fehlgeschlagen: "
            + ", ".join(checks["failures"])
        )

    if RELEASE.exists():
        shutil.rmtree(RELEASE)
    BUILD_DIR.replace(RELEASE)
    print(json.dumps(checks["counts"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
