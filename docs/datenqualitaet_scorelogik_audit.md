# Datenqualitaet und Scorelogik: Audit

Stand: 2026-07-01

## Kurzbefund

Die Datenbasis war nicht kaputt, aber ungleich vollstaendig. Die Kernindikatoren
fuer Bildung, Gesundheit, Versorgung und mehrere Mobilitaets-/Wohnindikatoren
lagen fuer alle 396 NRW-Kommunen vor. Einige Zusatzindikatoren waren dagegen nur
punktuell vorhanden, zum Beispiel Immobilienrichtwert alt, OSM-Haltestellen,
Bahnhofsqualitaet, Einkommen und Luftqualitaet.

Die wichtigste fachliche Aenderung ist deshalb: Fehlende Werte werden nicht mehr
unsichtbar leer gelassen, sondern als dokumentierte Kreis-/NRW-Ersatzwerte
ergaenzt. Diese Ersatzwerte haben niedrigere Qualitaetsfaktoren und werden in
der Scorelogik abgeschwaecht.

## Regeln fuer Ergaenzungen

- Direkter Kommunalwert bleibt bevorzugt.
- Wenn ein Kommunalwert fehlt, wird zuerst der Median vorhandener Werte im
  gleichen Kreis/der gleichen Region genutzt.
- Wenn auch das nicht moeglich ist, wird der Median vorhandener NRW-Werte
  genutzt.
- Ersatzwerte werden in `methodenklasse`, `datenqualitaetsstatus`,
  `zuordnungsmethode` und `methodischer_hinweis` sichtbar markiert.
- Kreis-Ersatzwerte zaehlen mit Qualitaetsfaktor `0.45`.
- NRW-Ersatzwerte zaehlen mit Qualitaetsfaktor `0.25`.

## Scorelogik

- Indikatoren werden je Indikator auf eine 1-100-Skala normiert.
- Ausreisser werden ueber das 5%- und 95%-Quantil begrenzt.
- Wenn viele Ersatzwerte das 5%- und 95%-Quantil identisch machen, faellt die
  Normierung auf Min/Max zurueck. Wenn ein Indikator wirklich konstant ist, wird
  neutral `50` vergeben.
- Dimensionsscores sind qualitaetsgewichtete Mittelwerte.
- Der Gesamtscore gewichtet nicht nur nach Nutzerpraeferenz, sondern auch nach
  Datenqualitaet der Dimension. Dadurch koennen schwache Kontext-/Ersatzwerte
  ein Ranking nicht so stark treiben wie direkte Kommunalwerte.

## Nachbarschaftslogik

- Nachbarschaft bleibt eine Luftlinien-Naeherung bis 30 km.
- Distanzgewichte werden weiter genutzt.
- Neu: Nachbarwerte werden auch nach Datenqualitaet gewichtet.
- Wenn ein eigener Dimensionsscore fehlt, kann ein Nachbarschaftsscore als
  gekennzeichneter Kontextwert einspringen.
- Die Logik ersetzt keine Fahrzeit- oder Routingbewertung.

## Verlaessliche Quellen fuer echte Nachpflege

- IT.NRW/Landesdatenbank NRW fuer amtliche Gemeinde-, Kreis-, Sozial- und
  Einkommensdaten.
- OpenGeodata.NRW/BORIS fuer Bodenrichtwerte und Immobilienrichtwerte.
- OpenGeodata.NRW/LUQS fuer Luftqualitaetsdaten.
- Statistik der Bundesagentur fuer Arbeit fuer Arbeitsmarktkennzahlen.

## Wichtig fuer die Interpretation

Vollstaendige Tabellen bedeuten nicht, dass jeder Wert gleich belastbar ist.
Die App zeigt deshalb die Datenbasis je Kennzahl an. Direkte Kommunalwerte sind
am staerksten, abgeleitete Standortwerte etwas schwaecher, Kreis-/Polizei-/
Stationskontextwerte deutlich schwaecher und reine Ersatzwerte am schwaechsten.
