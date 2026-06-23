# LiveWise NRW

Projektstruktur fuer den LiveWise-NRW-Dashboard-Prototyp.

## Ziel

LiveWise NRW soll eine einfache, datenbasierte Dashboard-Anwendung vorbereiten,
mit der Kommunen in NRW nach nutzerbezogenen Gewichtungen verglichen werden
koennen.

## Struktur

- `dashboard_app/`: spaetere Streamlit-App und Dashboard-Logik
- `data/processed/dashboard_release/`: vorbereitete Dashboard-Datenbasis
- `docs/`: Dokumentation und fachliche Hinweise
- `scripts/`: Hilfsskripte fuer Datenaufbereitung und Export
- `tests/`: Tests fuer Datenlogik und App-Helfer

## Lokaler Start spaeter

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

## GitLab Remote

```bash
git@gitlab.tu-dortmund.de:fallstudie_informationssysteme/livewisenrw.git
```
