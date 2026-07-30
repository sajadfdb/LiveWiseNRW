#!/usr/bin/env python3
"""Fuehrt Profiling, Bereinigung, SQLite-Import und Release-Build aus."""

from __future__ import annotations

import gzip
import lzma
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
SCRIPTS = ROOT / "scripts"

COMPRESSED_RAW_FILES = [
    (
        RAW / "DS23_Bodenrichtwerte.csv.xz",
        RAW / "DS23_Bodenrichtwerte.csv",
        lzma.open,
    ),
    (
        RAW / "DS24_Immobilienrichtwerte.csv.gz",
        RAW / "DS24_Immobilienrichtwerte.csv",
        gzip.open,
    ),
]


def expand_large_raw_files() -> list[Path]:
    """Entpackt grosse, verlustfrei versionierte Rohdateien temporaer."""

    created: list[Path] = []
    for archive, target, opener in COMPRESSED_RAW_FILES:
        if target.exists():
            continue
        if not archive.exists():
            raise FileNotFoundError(f"Rohdatenarchiv fehlt: {archive}")
        with opener(archive, "rb") as source, target.open("wb") as destination:
            shutil.copyfileobj(source, destination)
        created.append(target)
    return created


def run_script(name: str, *arguments: str) -> None:
    command = [sys.executable, str(SCRIPTS / name), *arguments]
    print(f"\n=== {name} ===", flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def main() -> int:
    expanded_files = expand_large_raw_files()
    try:
        if PROCESSED.exists():
            shutil.rmtree(PROCESSED)
        (PROCESSED / "audit").mkdir(parents=True)

        run_script(
            "profile_data.py",
            "--output",
            "data/processed/audit/rohdatenprofil.md",
        )
        run_script("clean_data.py")
        run_script("import_data.py")
        run_script("build_dashboard_dataset.py")
        run_script("integrate_all_context_sources.py")
        run_script("build_runtime_release.py")

        print("\n=== Automatisierte Tests ===", flush=True)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
                "-v",
            ],
            cwd=ROOT,
            check=True,
        )
    finally:
        for path in expanded_files:
            path.unlink(missing_ok=True)

    print("\nETL-Pipeline und Integritaetspruefung erfolgreich abgeschlossen.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
