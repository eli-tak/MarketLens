-- MarketLens schema. Safe to run many times (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS companies (
    ticker  TEXT PRIMARY KEY,
    cik     BIGINT NOT NULL UNIQUE,
    name    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS filings (
    ticker            TEXT    NOT NULL REFERENCES companies (ticker),
    fiscal_year       INTEGER NOT NULL,   -- year of period_end (NOT the SEC "fy")
    period_end        DATE    NOT NULL,
    filing_date       DATE    NOT NULL,
    accession         TEXT    NOT NULL UNIQUE,
    primary_document  TEXT    NOT NULL,
    url               TEXT    NOT NULL,
    PRIMARY KEY (ticker, fiscal_year)
);

-- Wide table: one row per company per fiscal year.
-- Money columns are in US dollars (not millions). EPS is dollars per share.
CREATE TABLE IF NOT EXISTS financial_facts (
    ticker               TEXT    NOT NULL,
    fiscal_year          INTEGER NOT NULL,
    period_end           DATE    NOT NULL,
    revenue              BIGINT,
    net_income           BIGINT,
    total_assets         BIGINT,
    total_liabilities    BIGINT,
    stockholders_equity  BIGINT,
    operating_income     BIGINT,
    eps_basic            NUMERIC(12, 4),
    eps_diluted          NUMERIC(12, 4),
    shares_outstanding   BIGINT,
    cash                 BIGINT,
    PRIMARY KEY (ticker, fiscal_year),
    FOREIGN KEY (ticker, fiscal_year) REFERENCES filings (ticker, fiscal_year)
);