-- One row per reported number, after duplicates are removed.
CREATE TABLE facts (
    statement    TEXT    NOT NULL CHECK (statement IN ('income', 'balance', 'cashflow')),
    line_item    TEXT    NOT NULL,   -- our name, e.g. revenue
    period_start TEXT,               -- empty for balance-sheet items (a photo, not a video)
    period_end   TEXT    NOT NULL,   -- e.g. 2026-09-30
    months       INTEGER NOT NULL,   -- 0 = balance sheet; 3, 6, 9 or 12 = length of the period
    value        REAL    NOT NULL,   -- in USD
    tag          TEXT    NOT NULL,   -- the us-gaap tag it came from
    form         TEXT    NOT NULL,   -- 10-Q or 10-K (or an amended 10-Q/A, 10-K/A)
    filed        TEXT    NOT NULL,   -- date of the filing we took it from
    PRIMARY KEY (line_item, period_end, months)   -- the database refuses a second copy of the same number
);

-- Every value as each filing reported it, before duplicates are removed. A quarter calculated by
-- subtraction needs two figures on the same basis; this table shows how each figure was first reported.
CREATE TABLE vintages (
    line_item    TEXT    NOT NULL,
    period_end   TEXT    NOT NULL,
    months       INTEGER NOT NULL,
    value        REAL    NOT NULL,
    priority     INTEGER NOT NULL,   -- 0 = the preferred tag in config.py
    form         TEXT    NOT NULL,
    filed        TEXT    NOT NULL,
    accn         TEXT                -- the filing's accession number on EDGAR
);
CREATE INDEX vintages_figure ON vintages (line_item, period_end, months, filed);

-- One row per run: what went in, what came out.
CREATE TABLE load_log (
    loaded_at     TEXT    NOT NULL,
    snapshot      TEXT    NOT NULL,
    rows_before   INTEGER NOT NULL,
    rows_after    INTEGER NOT NULL
);