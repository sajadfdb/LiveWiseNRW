# LiveWise NRW

Ein einfacher Streamlit-Prototyp fuer ein NRW-Kommunenranking.

## Ziel

LiveWise NRW zeigt, wie Kommunen in NRW anhand verschiedener Standortfaktoren
verglichen werden koennen. Die Scores werden beim Start der App aus Basisdaten
neu berechnet. Die Nutzerpraeferenzen links im Dashboard sind nur Gewichtungen
von 1 bis 10 und keine Stadtbewertungen.

## Struktur

- `app.py`: Startpunkt fuer Streamlit
- `dashboard_app/`: Streamlit-App und Dashboard-Logik
- `data/processed/dashboard_release/`: vorbereitete Dashboard-Datenbasis
- `docs/`: Dokumentation und fachliche Hinweise, besonders `CODEDOKUMENTATION.md`
- `scripts/`: Hilfsskripte fuer Datenaufbereitung und Export
- `tests/`: Tests fuer Datenlogik und App-Helfer

## Lokaler Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Die App oeffnet sich dann im Browser unter `http://localhost:8501`.

## Wichtigste Logik

1. Rohwerte aus `dashboard_indikatoren_long_v2.csv` werden je Indikator auf
   0 bis 100 normiert.
2. Wenn ein niedriger Wert besser ist, wird die Skala umgedreht.
3. Datenqualitaetsfaktoren reduzieren den Einfluss unsicherer Werte.
4. Indikatoren werden zu Dimensionsscores je Kommune zusammengefasst.
5. Fuer das Ranking werden fehlende Dimensionswerte neutral mit dem
   NRW-Durchschnitt ergaenzt.
6. Optional wird ein Nachbarschaftsscore beigemischt.
7. Die Nutzerpraeferenzen von 1 bis 10 gewichten die Dimensionen zum
   Gesamtranking.

Karte und Top-10-Liste sind personalisiert. Die Detailansicht zeigt dagegen
feste kommunale Basis-Scores und die konkreten Kennzahlen.

Die Einwohnerzahlen werden aus dem Destatis-Gemeindeverzeichnis GV-ISys zum
Stichtag 31.12.2024 ergaenzt.

Die genaue Erklaerung steht in `docs/CODEDOKUMENTATION.md`.

## GitLab Remote

```bash
git@gitlab.tu-dortmund.de:fallstudie_informationssysteme/livewisenrw.git
```
