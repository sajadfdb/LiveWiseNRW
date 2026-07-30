PRAGMA foreign_keys = ON;

-- Relationales Zielmodell fuer LiveWiseNRW.
-- Zentrale Bezugsgroesse ist die Kommune in NRW; Quell- und
-- Transformationsbezug bleiben ueber datenquelle_* nachvollziehbar.

CREATE TABLE kreis_region (
    kreis_schluessel TEXT PRIMARY KEY
        CHECK (
            length(kreis_schluessel) BETWEEN 1 AND 5
            AND kreis_schluessel NOT GLOB '*[^0-9]*'
        ),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    regionstyp TEXT NOT NULL
        CHECK (regionstyp IN (
            'land',
            'regierungsbezirk',
            'kreis',
            'kreisfreie_stadt'
        )),
    UNIQUE (name, regionstyp)
);

CREATE TABLE kommune (
    gemeindeschluessel TEXT PRIMARY KEY
        CHECK (gemeindeschluessel GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'),
    kreis_schluessel TEXT NOT NULL
        CHECK (kreis_schluessel GLOB '[0-9][0-9][0-9][0-9][0-9]')
        REFERENCES kreis_region (kreis_schluessel)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    gemeindetyp TEXT
        CHECK (gemeindetyp IS NULL OR gemeindetyp IN (
            'gemeinde',
            'stadt',
            'kreisfreie_stadt'
        )),
    bundesland_code TEXT NOT NULL DEFAULT '05'
        CHECK (bundesland_code = '05'),
    bevoelkerung_anzahl INTEGER
        CHECK (bevoelkerung_anzahl IS NULL OR bevoelkerung_anzahl >= 0),
    latitude REAL
        CHECK (latitude IS NULL OR latitude BETWEEN -90.0 AND 90.0),
    longitude REAL
        CHECK (longitude IS NULL OR longitude BETWEEN -180.0 AND 180.0),
    UNIQUE (kreis_schluessel, name),
    CHECK (
        (latitude IS NULL AND longitude IS NULL)
        OR (latitude IS NOT NULL AND longitude IS NOT NULL)
    )
);

CREATE TABLE kommune_nachbarschaft (
    gemeindeschluessel TEXT NOT NULL
        REFERENCES kommune (gemeindeschluessel)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    nachbar_gemeindeschluessel TEXT NOT NULL
        REFERENCES kommune (gemeindeschluessel)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    nachbar_rank INTEGER NOT NULL CHECK (nachbar_rank > 0),
    distanz_km REAL NOT NULL CHECK (distanz_km >= 0),
    PRIMARY KEY (gemeindeschluessel, nachbar_gemeindeschluessel),
    UNIQUE (gemeindeschluessel, nachbar_rank),
    CHECK (gemeindeschluessel <> nachbar_gemeindeschluessel)
);

CREATE TABLE kategorie (
    kategorie_code TEXT PRIMARY KEY
        CHECK (kategorie_code IN ('bildung', 'gesundheit', 'freizeit')),
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0),
    beschreibung TEXT
);

CREATE TABLE datenquelle (
    datenquelle_id INTEGER PRIMARY KEY,
    datensatznummer TEXT NOT NULL UNIQUE
        CHECK (datensatznummer GLOB 'DS[0-9]*'),
    rohdatei TEXT NOT NULL UNIQUE CHECK (length(trim(rohdatei)) > 0),
    quelle_url TEXT NOT NULL CHECK (quelle_url LIKE 'http%'),
    anbieter TEXT,
    lizenz TEXT,
    aktualitaet TEXT,
    dateiformat TEXT NOT NULL DEFAULT 'CSV'
        CHECK (dateiformat IN ('CSV', 'XLSX', 'JSON', 'XML', 'SHAPE', 'UNKNOWN')),
    zeichensatz TEXT,
    trennzeichen TEXT,
    api_verfuegbarkeit TEXT,
    anzahl_datensaetze INTEGER
        CHECK (anzahl_datensaetze IS NULL OR anzahl_datensaetze >= 0),
    anzahl_attribute INTEGER
        CHECK (anzahl_attribute IS NULL OR anzahl_attribute >= 0),
    primaerschluessel_hinweis TEXT,
    fremdschluessel_hinweis TEXT,
    raeumliche_granularitaet TEXT,
    zeitliche_granularitaet TEXT,
    beschreibung TEXT,
    projekt_relevanz TEXT,
    fachliche_einordnung TEXT
);

CREATE TABLE datenquelle_kategorie (
    datenquelle_id INTEGER NOT NULL
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    kategorie_code TEXT NOT NULL
        REFERENCES kategorie (kategorie_code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    PRIMARY KEY (datenquelle_id, kategorie_code)
);

CREATE TABLE datenquelle_attribut (
    datenquelle_attribut_id INTEGER PRIMARY KEY,
    datenquelle_id INTEGER NOT NULL
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    attribut_name TEXT NOT NULL CHECK (length(trim(attribut_name)) > 0),
    beschreibung TEXT,
    datentyp TEXT NOT NULL CHECK (length(trim(datentyp)) > 0),
    wertebereich TEXT,
    einheit TEXT,
    nullable INTEGER NOT NULL CHECK (nullable IN (0, 1)),
    skalenniveau TEXT
        CHECK (skalenniveau IS NULL OR skalenniveau IN (
            'nominal',
            'ordinal',
            'metrisch',
            'datum_zeit',
            'unbekannt'
        )),
    verwendungszweck TEXT,
    beziehung_hinweis TEXT,
    nullanteil_prozent REAL
        CHECK (nullanteil_prozent IS NULL OR nullanteil_prozent BETWEEN 0 AND 100),
    kardinalitaet INTEGER
        CHECK (kardinalitaet IS NULL OR kardinalitaet >= 0),
    UNIQUE (datenquelle_id, attribut_name)
);

CREATE TABLE datenqualitaetsproblem (
    datenqualitaetsproblem_id INTEGER PRIMARY KEY,
    datenquelle_id INTEGER
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    problem TEXT NOT NULL CHECK (length(trim(problem)) > 0),
    attribute TEXT,
    ursache TEXT,
    auswirkung TEXT,
    moegliche_loesung TEXT,
    prioritaet TEXT NOT NULL
        CHECK (prioritaet IN ('niedrig', 'mittel', 'hoch')),
    reproduktionshinweis TEXT
);

CREATE TABLE einrichtungstyp (
    einrichtungstyp_code TEXT PRIMARY KEY
        CHECK (einrichtungstyp_code GLOB '[a-z0-9_]*'),
    kategorie_code TEXT NOT NULL
        REFERENCES kategorie (kategorie_code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0),
    beschreibung TEXT
);

CREATE TABLE standort (
    standort_id INTEGER PRIMARY KEY,
    gemeindeschluessel TEXT NOT NULL
        REFERENCES kommune (gemeindeschluessel)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    ort TEXT,
    plz TEXT
        CHECK (plz IS NULL OR plz GLOB '[0-9][0-9][0-9][0-9][0-9]'),
    strasse TEXT,
    hausnummer TEXT,
    latitude REAL
        CHECK (latitude IS NULL OR latitude BETWEEN -90.0 AND 90.0),
    longitude REAL
        CHECK (longitude IS NULL OR longitude BETWEEN -180.0 AND 180.0),
    geometrie_wkt TEXT,
    zuordnungsart TEXT NOT NULL DEFAULT 'direkt'
        CHECK (zuordnungsart IN (
            'direkt',
            'adresse',
            'koordinate',
            'plz',
            'naechste_kommune',
            'manuell'
        )),
    zuordnungsqualitaet REAL
        CHECK (zuordnungsqualitaet IS NULL OR zuordnungsqualitaet BETWEEN 0 AND 1),
    CHECK (
        (latitude IS NULL AND longitude IS NULL)
        OR (latitude IS NOT NULL AND longitude IS NOT NULL)
    )
);

CREATE TABLE einrichtung (
    einrichtung_id INTEGER PRIMARY KEY,
    einrichtungstyp_code TEXT NOT NULL
        REFERENCES einrichtungstyp (einrichtungstyp_code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    standort_id INTEGER NOT NULL
        REFERENCES standort (standort_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    name TEXT,
    betreiber TEXT,
    traeger TEXT,
    aktiv INTEGER NOT NULL DEFAULT 1 CHECK (aktiv IN (0, 1)),
    bemerkung TEXT,
    UNIQUE (einrichtungstyp_code, standort_id, name)
);

CREATE TABLE einrichtung_datenquelle (
    einrichtung_id INTEGER NOT NULL
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    datenquelle_id INTEGER NOT NULL
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    externer_schluessel_typ TEXT NOT NULL
        CHECK (length(trim(externer_schluessel_typ)) > 0),
    externer_schluessel TEXT NOT NULL
        CHECK (length(trim(externer_schluessel)) > 0),
    original_objekttyp TEXT,
    quellen_url TEXT,
    zeilen_hash TEXT,
    PRIMARY KEY (
        einrichtung_id,
        datenquelle_id,
        externer_schluessel_typ,
        externer_schluessel
    ),
    UNIQUE (datenquelle_id, externer_schluessel_typ, externer_schluessel)
);

CREATE TABLE schlagwort (
    schlagwort_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
);

CREATE TABLE einrichtung_schlagwort (
    einrichtung_id INTEGER NOT NULL
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    schlagwort_id INTEGER NOT NULL
        REFERENCES schlagwort (schlagwort_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    datenquelle_id INTEGER
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    PRIMARY KEY (einrichtung_id, schlagwort_id)
);

CREATE TABLE schule (
    einrichtung_id INTEGER PRIMARY KEY
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    schulnummer TEXT UNIQUE,
    schulform_code TEXT,
    rechtsform_code TEXT,
    traegernummer TEXT,
    schulbetriebsschluessel TEXT
);

CREATE TABLE kita (
    einrichtung_id INTEGER PRIMARY KEY
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    kita_id TEXT UNIQUE,
    landesgefoerdert INTEGER
        CHECK (landesgefoerdert IS NULL OR landesgefoerdert IN (0, 1)),
    u3_plaetze_anzahl INTEGER
        CHECK (u3_plaetze_anzahl IS NULL OR u3_plaetze_anzahl >= 0),
    ue3_plaetze_anzahl INTEGER
        CHECK (ue3_plaetze_anzahl IS NULL OR ue3_plaetze_anzahl >= 0),
    schulkinder_plaetze_anzahl INTEGER
        CHECK (schulkinder_plaetze_anzahl IS NULL OR schulkinder_plaetze_anzahl >= 0)
);

CREATE TABLE hochschule (
    einrichtung_id INTEGER PRIMARY KEY
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    hochschulkategorie TEXT,
    standort_bezeichnung TEXT,
    website_url TEXT
);

CREATE TABLE forschungseinrichtung (
    einrichtung_id INTEGER PRIMARY KEY
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    forschungsbereich TEXT,
    quellen_url TEXT
);

CREATE TABLE krankenhaus (
    einrichtung_id INTEGER PRIMARY KEY
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    krankenhaus_id TEXT UNIQUE,
    krankenhaus_art TEXT,
    traeger_name TEXT,
    traeger_rechtsform TEXT,
    betriebsstaette_name TEXT
);

CREATE TABLE arztpraxis (
    einrichtung_id INTEGER PRIMARY KEY
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE
);

CREATE TABLE fachrichtung (
    fachrichtung_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
);

CREATE TABLE arztpraxis_fachrichtung (
    einrichtung_id INTEGER NOT NULL
        REFERENCES arztpraxis (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    fachrichtung_id INTEGER NOT NULL
        REFERENCES fachrichtung (fachrichtung_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    datenquelle_id INTEGER
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    PRIMARY KEY (einrichtung_id, fachrichtung_id)
);

CREATE TABLE freizeitangebot (
    einrichtung_id INTEGER PRIMARY KEY
        REFERENCES einrichtung (einrichtung_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    freizeitart TEXT NOT NULL CHECK (length(trim(freizeitart)) > 0),
    oeffentlich_zugaenglich INTEGER
        CHECK (oeffentlich_zugaenglich IS NULL OR oeffentlich_zugaenglich IN (0, 1))
);

CREATE TABLE indikator (
    indikator_code TEXT PRIMARY KEY
        CHECK (indikator_code GLOB '[a-z0-9_]*'),
    kategorie_code TEXT NOT NULL
        REFERENCES kategorie (kategorie_code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    beschreibung TEXT,
    einheit TEXT,
    richtung TEXT NOT NULL DEFAULT 'neutral'
        CHECK (richtung IN ('hoch_besser', 'niedrig_besser', 'neutral')),
    UNIQUE (kategorie_code, name)
);

CREATE TABLE kommunen_indikatorwert (
    indikatorwert_id INTEGER PRIMARY KEY,
    gemeindeschluessel TEXT NOT NULL
        REFERENCES kommune (gemeindeschluessel)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    indikator_code TEXT NOT NULL
        REFERENCES indikator (indikator_code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    haupt_datenquelle_id INTEGER NOT NULL
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    zeitbezug TEXT NOT NULL CHECK (length(trim(zeitbezug)) > 0),
    jahr INTEGER CHECK (jahr IS NULL OR jahr BETWEEN 1900 AND 2100),
    stichtag TEXT
        CHECK (
            stichtag IS NULL
            OR stichtag GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        ),
    wert REAL NOT NULL,
    werttyp TEXT NOT NULL
        CHECK (werttyp IN ('direkt', 'aggregiert', 'kreiswert', 'kontext', 'umfeld')),
    aggregation_methode TEXT
        CHECK (
            aggregation_methode IS NULL
            OR aggregation_methode IN ('count', 'sum', 'avg', 'median', 'min', 'max', 'manual')
        ),
    raumbezug TEXT NOT NULL
        CHECK (raumbezug IN (
            'gemeinde',
            'kreis',
            'nachbarschaft',
            'standort_aggregiert',
            'messstation_aggregiert'
        )),
    bemerkung TEXT,
    CHECK (werttyp <> 'aggregiert' OR aggregation_methode IS NOT NULL)
);

CREATE UNIQUE INDEX ux_kommunen_indikatorwert_eindeutig
ON kommunen_indikatorwert (
    gemeindeschluessel,
    indikator_code,
    haupt_datenquelle_id,
    zeitbezug,
    werttyp
);

CREATE TABLE indikatorwert_datenquelle (
    indikatorwert_id INTEGER NOT NULL
        REFERENCES kommunen_indikatorwert (indikatorwert_id)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    datenquelle_id INTEGER NOT NULL
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    quellenrolle TEXT NOT NULL DEFAULT 'hauptquelle'
        CHECK (quellenrolle IN ('hauptquelle', 'ergaenzung', 'validierung')),
    PRIMARY KEY (indikatorwert_id, datenquelle_id)
);

CREATE TABLE kontextindikator (
    kontextindikator_code TEXT PRIMARY KEY
        CHECK (kontextindikator_code GLOB '[a-z0-9_]*'),
    themenfeld TEXT NOT NULL CHECK (length(trim(themenfeld)) > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    einheit TEXT,
    richtung TEXT NOT NULL DEFAULT 'neutral'
        CHECK (richtung IN ('hoch_besser', 'niedrig_besser', 'neutral')),
    UNIQUE (themenfeld, name)
);

CREATE TABLE kreis_kontextwert (
    kontextwert_id INTEGER PRIMARY KEY,
    kreis_schluessel TEXT NOT NULL
        REFERENCES kreis_region (kreis_schluessel)
        ON UPDATE CASCADE
        ON DELETE CASCADE,
    kontextindikator_code TEXT NOT NULL
        REFERENCES kontextindikator (kontextindikator_code)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    datenquelle_id INTEGER NOT NULL
        REFERENCES datenquelle (datenquelle_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    zeitbezug TEXT NOT NULL CHECK (length(trim(zeitbezug)) > 0),
    jahr INTEGER CHECK (jahr IS NULL OR jahr BETWEEN 1900 AND 2100),
    stichtag TEXT
        CHECK (
            stichtag IS NULL
            OR stichtag GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        ),
    wert REAL NOT NULL,
    werttyp TEXT NOT NULL
        CHECK (werttyp IN ('kreiswert', 'regierungsbezirkwert', 'landeswert', 'kontext')),
    UNIQUE (kreis_schluessel, kontextindikator_code, datenquelle_id, zeitbezug, werttyp)
);

-- Finale Bewertungen, Stadt-Scores, Rankingpositionen und Nutzerergebnisse
-- werden bewusst nicht im Persistenzschema gespeichert. Das Backend berechnet
-- diese Werte spaeter dynamisch aus neutralen Indikatorwerten, Rollen-Defaults,
-- Nutzergewichtungen und Nachbarschaftsbeziehungen.

CREATE INDEX ix_kommune_kreis ON kommune (kreis_schluessel);
CREATE INDEX ix_nachbarschaft_nachbar ON kommune_nachbarschaft (nachbar_gemeindeschluessel);
CREATE INDEX ix_datenquelle_kategorie_kategorie ON datenquelle_kategorie (kategorie_code);
CREATE INDEX ix_datenquelle_attribut_quelle ON datenquelle_attribut (datenquelle_id);
CREATE INDEX ix_standort_kommune ON standort (gemeindeschluessel);
CREATE INDEX ix_einrichtung_typ ON einrichtung (einrichtungstyp_code);
CREATE INDEX ix_einrichtung_standort ON einrichtung (standort_id);
CREATE INDEX ix_einrichtung_datenquelle_quelle ON einrichtung_datenquelle (datenquelle_id);
CREATE INDEX ix_indikator_kategorie ON indikator (kategorie_code);
CREATE INDEX ix_indikatorwert_kommune ON kommunen_indikatorwert (gemeindeschluessel);
CREATE INDEX ix_indikatorwert_indikator ON kommunen_indikatorwert (indikator_code);
CREATE INDEX ix_kreis_kontextwert_kreis ON kreis_kontextwert (kreis_schluessel);
