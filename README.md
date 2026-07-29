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
- `tests/`: automatisierte Tests fuer Daten- und Scorelogik

## Lokaler Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Die App oeffnet sich dann im Browser unter `http://localhost:8501`.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Wichtigste Logik

1. Rohwerte aus `dashboard_indikatoren_long_v2.csv` werden je Indikator auf
   1 bis 100 normiert.
2. Dominieren identische Ersatz- oder Kontextwerte eine Verteilung, nutzt die
   Normierung Minimum und Maximum statt der Quantile.
3. Wenn ein niedriger Wert besser ist, wird die Skala umgedreht.
4. Datenqualitaetsfaktoren reduzieren den Einfluss unsicherer Werte.
5. Indikatoren werden zu Dimensionsscores je Kommune zusammengefasst.
6. Fuer das Ranking werden fehlende Dimensionswerte neutral mit dem
   NRW-Durchschnitt ergaenzt.
7. Optional wird ein Nachbarschaftsscore beigemischt.
8. Die Nutzerpraeferenzen von 1 bis 10 gewichten die Dimensionen zum
   Gesamtranking.
9. Optional begrenzt ein Kommunengroessenfilter die Vergleichsgruppe und
   vergibt die Rangnummern innerhalb dieser Gruppe neu.

Karte und Top-10-Liste sind personalisiert. Die Detailansicht zeigt dagegen
feste kommunale Basis-Scores und die konkreten Kennzahlen.

Die Einwohnerzahlen werden aus dem Destatis-Gemeindeverzeichnis GV-ISys zum
Stichtag 31.12.2024 ergaenzt.

Die genaue Erklaerung steht in `docs/CODEDOKUMENTATION.md`.

## GitLab Remote

```bash
git@gitlab.tu-dortmund.de:fallstudie_informationssysteme/livewisenrw.git
```
