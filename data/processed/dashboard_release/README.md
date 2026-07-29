# LiveWise NRW: Dashboard-Daten

Dieser Ordner enthaelt die vorbereitete Dashboard-Datenbasis. Die App
berechnet Scores und Rankings beim Start aus den Rohwerten neu. Vorberechnete
Exporte bleiben als Validierungs- und Uebergabeartefakte erhalten, werden aber
nicht als kanonisches Laufzeitranking verwendet.

## Laufzeitdateien

| Datei | Zweck |
|---|---|
| `dashboard_indikatoren_long_v2.csv` | Rohwerte, Herkunft und Datenqualitaet je Kommune und Indikator |
| `finale_indikatorliste_v2.csv` | Fachliche Beschreibung und Bewertungsrichtung der Indikatoren |
| `dashboard_kommunen_final_v2.csv` | Kommunennamen, Regionen und vorbereitete Uebersichtswerte |
| `dashboard_kommunen_final_mit_nachbarschaft.csv` | Koordinaten und Einwohnerzahlen fuer Karte und Detailansicht |
| `kommunen_basisdaten_2024.csv` | Amtliche Einwohnerzahlen, Flaechen und Koordinaten |
| `kommune_nachbarschaft_distanzen.csv` | Distanzbeziehungen fuer den optionalen Nachbarschaftseinfluss |
| `subscription_plans.csv` | Planarten fuer den prototypischen Zugangsdialog |

## Metadaten und erweiterte Daten

| Datei | Zweck |
|---|---|
| `dashboard_metadata_v2.json` | Abdeckung und Regeln fuer dokumentierte Ersatzwerte |
| `kommunen_basisdaten_2024.metadata.json` | Quelle und Stichtag der Destatis-Daten |
| `all_context_indicators_long.csv` | Erweiterte Indikatoransicht ohne vorberechnete Score-Spalten |
| `all_context_indicators_long.metadata.json` | Metadaten zur erweiterten Indikatoransicht |
| `user_profile_weights_v2.json` | Gewichte der vorbereiteten Beispielprofile |
| `kommune_vergleichsalternativen_v2.csv` | Vorbereitete Vergleichsalternativen fuer Exploration und Validierung |

## Vorberechnete Validierungsexporte

Die Dateien `personalized_scores_*_v2.csv` und
`personalized_scores_*_mit_nachbarschaft.csv` dokumentieren feste
Beispielprofile. `nachbarschaft_scores_long.csv` und
`nachbarschaftseinfluss_metadata.json` dokumentieren die vorbereitete
Nachbarschaftsauswertung. Die Streamlit-App berechnet das sichtbare Ranking
trotzdem dynamisch aus den aktuellen Nutzerpraeferenzen.

## Aufbereitung

- `scripts/complete_dashboard_release_values.py` vervollstaendigt das
  Kommune-Indikator-Raster, kennzeichnet Ersatzwerte und aktualisiert die
  Validierungsexporte.
- `scripts/update_population_from_destatis.py` aktualisiert die amtlichen
  Einwohnerzahlen aus der versionierten Destatis-Datei.

## Fachliche Grenzen

- Bildung und Gesundheit bilden den belastbarsten Kern.
- Wohnen, Arbeit, Mobilitaet und Versorgung sind Orientierungsebenen.
- Digitalisierung, Sicherheit und Umwelt enthalten teilweise Kontext- oder
  abgeleitete Werte.
- Der Nachbarschaftseinfluss basiert auf Luftlinie und ersetzt keine Fahrzeit-
  oder Routinganalyse.
