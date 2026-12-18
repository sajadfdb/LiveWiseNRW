# LiveWise NRW

LiveWise NRW vergleicht die 396 Kommunen Nordrhein-Westfalens anhand
verschiedener Standortfaktoren. Die Anwendung berechnet Indikator-,
Dimensions- und Passungsscores beim lokalen Start aus dem freigegebenen
Datenstand.
For a comprehensive overview of the project, including its objectives, methodology, data engineering, scoring model, technical implementation and results, please refer to the full project report.

📄 [View the Full Project Report](docs/LiveWiseNRW_Project_Report.pdf)

## Projektstruktur

- `data/raw`: 31 unveränderte CSV-Quellen sowie das ergänzende amtliche
  Gemeindeverzeichnis
- `scripts`: reproduzierbare ETL-Pipeline für Profiling, Harmonisierung,
  Integration und Validierung
- `db/schema.sql`: relationales SQLite-Zielschema
- `data/release`: einziger freigegebener Laufzeitdatenstand
- `dashboard_app`: Anwendung, Scoring und Visualisierung
- `tests`: automatisierte Daten-, Integritäts- und Scoringtests

Die beiden größten CSV-Quellen sind ausschließlich wegen der
Git-Dateigrößenbegrenzung verlustfrei als `.xz` beziehungsweise `.gz`
gespeichert. Die Pipeline entpackt sie automatisch und verändert ihren Inhalt
nicht.

## ETL-Pipeline ausführen

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/run_etl.py
```

Der Pipeline-Lauf führt nacheinander aus:

1. Profiling der 31 CSV-Quellen
2. Vereinheitlichung von Encoding, Trennzeichen, Datentypen, Unicode,
   Leerzeichen und Schlüsseln
3. Aufbau schemaorientierter Zwischendaten
4. Import in SQLite
5. Prüfung von Fremdschlüsseln, Dubletten und Beziehungen
6. Integration auf Basis des achtstelligen Gemeindeschlüssels
7. Kennzeichnung von Raumbezug, Methode und Qualitätsfaktor
8. Erzeugung und Prüfung des finalen Laufzeitdatenstands
9. Ausführung der automatisierten Tests

Die Rohdaten bleiben unverändert. Reproduzierbare Zwischenergebnisse entstehen
unter `data/processed` und werden nicht versioniert. Der freigegebene Stand
unter `data/release` wird dagegen mit dem Projekt versioniert.

## Laufzeitdaten

Die Anwendung liest ausschließlich:

- `indikatorwerte.csv`
- `indikatoren.csv`
- `kommunen.csv`
- `nachbarschaften.csv`
- `abonnementplaene.csv`

`integritaetspruefung.json` dokumentiert die abschließenden technischen
Prüfungen und Mengen.

Der Qualitätsfaktor wird während der ETL anhand der räumlichen Methodenklasse
bestimmt und im finalen Indikatordatensatz gespeichert. Nutzergewichtungen
werden nicht vorab gespeichert; sie fließen erst zur Laufzeit in den
Passungsscore ein.

## Anwendung starten

macOS:

```bash
./start_mac.sh
```

Windows:

```bat
start_windows.bat
```

Alternativ:

```bash
streamlit run app.py
```

## Tests

```bash
python -m unittest discover -s tests -v
```
