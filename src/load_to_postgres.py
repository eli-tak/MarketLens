"""Phase 3: load companies, filings and financial_facts into PostgreSQL.
Safe to re-run: uses upsert (ON CONFLICT DO UPDATE), so no duplicate rows."""
import csv
import json
import re
import sys
import warnings
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from ingest_edgar import INDEX_CSV, FACTS_DIR

SCHEMA_SQL = settings.ROOT / "db" / "schema.sql"
HTML_DIR = settings.RAW_DIR / "10k_html"

# (column, kind, unit, tags in PRIORITY order)
# kind "flow"    = income statement item: must be an annual period (350-380 days)
# kind "instant" = balance sheet item: value on the period end date
METRICS = [
    ("revenue", "flow", "USD",
     ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
      "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"]),
    ("net_income", "flow", "USD", ["NetIncomeLoss", "ProfitLoss"]),
    ("operating_income", "flow", "USD", ["OperatingIncomeLoss"]),
    ("eps_basic", "flow", "USD/shares", ["EarningsPerShareBasic"]),
    ("eps_diluted", "flow", "USD/shares", ["EarningsPerShareDiluted"]),
    ("total_assets", "instant", "USD", ["Assets"]),
    ("total_liabilities", "instant", "USD", ["Liabilities"]),
    ("stockholders_equity", "instant", "USD",
     ["StockholdersEquity",
      "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]),
    ("cash", "instant", "USD",
     ["CashAndCashEquivalentsAtCarryingValue",
      "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"]),
]
METRIC_BY_COL = {m[0]: m for m in METRICS}
FACT_COLS = (["ticker", "fiscal_year", "period_end"]
             + [m[0] for m in METRICS] + ["shares_outstanding"])

# META cover page: "<N> shares of Class A common stock and <M> shares of Class B ..."
COVER_RE = re.compile(
    r"([\d,]{7,})\s+shares of Class A common stock and\s+([\d,]{7,})\s+"
    r"shares of Class B common stock outstanding", re.IGNORECASE)


def pick(entries, period_end, accession, kind):
    """Find the value for this period. Returns (value, 'own 10-K'/'later filing')."""
    cands = []
    for e in entries:
        if e.get("end") != period_end:
            continue
        if kind == "flow":
            if not e.get("start"):
                continue
            days = (date.fromisoformat(e["end"]) - date.fromisoformat(e["start"])).days
            if not 350 <= days <= 380:      # RULE: annual periods only
                continue
        cands.append(e)
    if not cands:
        return None
    own = [e for e in cands if e.get("accn") == accession]
    pool = own or cands
    best = max(pool, key=lambda e: e.get("filed", ""))
    return best["val"], ("own 10-K" if own else "later filing")


def pick_shares_from_cover(ticker, fy):
    """Last resort: read the first page of the 10-K text and add Class A + Class B."""
    path = HTML_DIR / f"{ticker}_{fy}.htm"
    if not path.exists():
        return None
    soup = BeautifulSoup(path.read_bytes(), "lxml")
    for tag in soup.find_all(["ix:header", "script", "style"]):
        tag.decompose()
    cover = re.sub(r"\s+", " ", soup.get_text(" "))[:30000]
    m = COVER_RE.search(cover)
    if not m:
        return None
    return int(m.group(1).replace(",", "")) + int(m.group(2).replace(",", ""))


def pick_shares(facts, accession, period_end, ticker, fy):
    """Shares outstanding: dei cover data, then balance sheet, then cover-page text."""
    dei = (facts.get("dei", {}).get("EntityCommonStockSharesOutstanding", {})
           .get("units", {}).get("shares", []))
    vals = {(e["end"], e["val"]) for e in dei if e.get("accn") == accession}
    if vals:
        total = sum(v for _, v in vals)
        return total, ("dei cover page" if len(vals) == 1
                       else f"dei cover page, {len(vals)} values SUMMED")
    gaap = facts.get("us-gaap", {}).get("CommonStockSharesOutstanding", {})
    got = pick(gaap.get("units", {}).get("shares", []), period_end, accession, "instant")
    if got:
        return got[0], "us-gaap CommonStockSharesOutstanding (balance sheet date)"
    cover = pick_shares_from_cover(ticker, fy)
    if cover:
        return cover, "10-K cover page text (Class A + Class B)"
    return None, None


def derive_total_liabilities(gaap, period_end, accession):
    """total_liabilities = LiabilitiesAndStockholdersEquity - equity.
    Used when a company (e.g. Amazon) has no 'Liabilities' tag."""
    def usd(tag):
        return gaap.get(tag, {}).get("units", {}).get("USD", [])

    total = pick(usd("LiabilitiesAndStockholdersEquity"), period_end, accession, "instant")
    if not total:
        return None
    for tag in ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
                "StockholdersEquity"]:
        eq = pick(usd(tag), period_end, accession, "instant")
        if eq:
            return int(total[0]) - int(eq[0])
    return None


def convert(col, v):
    if v is None:
        return None
    return Decimal(str(v)) if col.startswith("eps") else int(v)


def main():
    if not INDEX_CSV.exists():
        print("Index not found. Run Phase 2 first.")
        sys.exit(1)
    with open(INDEX_CSV, encoding="utf-8", newline="") as fh:
        index = list(csv.DictReader(fh))

    facts_cache = {}
    companies, filings, fact_rows = {}, [], []
    tag_usage = defaultdict(Counter)
    missing = defaultdict(list)
    share_notes = defaultdict(list)
    disagreements = []
    derived = defaultdict(list)

    for r in index:
        t, fy = r["ticker"], int(r["fiscal_year"])
        if t not in facts_cache:
            p = FACTS_DIR / f"{t}.json"
            facts_cache[t] = json.loads(p.read_text(encoding="utf-8"))["facts"]
        facts = facts_cache[t]
        gaap = facts.get("us-gaap", {})

        companies[t] = {"ticker": t, "cik": int(r["cik"]), "name": r["company_name"]}
        filings.append({
            "ticker": t, "fiscal_year": fy,
            "period_end": date.fromisoformat(r["period_end"]),
            "filing_date": date.fromisoformat(r["filing_date"]),
            "accession": r["accession"], "primary_document": r["primary_document"],
            "url": r["url"],
        })

        row = {"ticker": t, "fiscal_year": fy,
               "period_end": date.fromisoformat(r["period_end"])}
        for col, kind, unit, tags in METRICS:
            row[col] = None
            for tag in tags:
                entries = gaap.get(tag, {}).get("units", {}).get(unit, [])
                got = pick(entries, r["period_end"], r["accession"], kind)
                if got is not None:
                    row[col] = convert(col, got[0])
                    tag_usage[(t, col)][tag] += 1
                    break

        # Derived total_liabilities (Amazon has no "Liabilities" tag)
        if row["total_liabilities"] is None:
            value = derive_total_liabilities(gaap, r["period_end"], r["accession"])
            if value is not None:
                row["total_liabilities"] = value
                derived[(t, "total_liabilities")].append(fy)

        # Cross-check: does the "Revenues" tag give a different number?
        alt_entries = gaap.get("Revenues", {}).get("units", {}).get("USD", [])
        alt = pick(alt_entries, r["period_end"], r["accession"], "flow")
        if alt and row["revenue"] and abs(alt[0] - row["revenue"]) > 0.005 * row["revenue"]:
            disagreements.append((t, fy, row["revenue"], alt[0]))

        sh, note = pick_shares(facts, r["accession"], r["period_end"], t, fy)
        row["shares_outstanding"] = convert("shares_outstanding", sh)
        if sh is not None and note != "dei cover page":
            share_notes[(t, note)].append(fy)

        # Record every column that is still NULL after all attempts
        for col in [m[0] for m in METRICS] + ["shares_outstanding"]:
            if row[col] is None:
                missing[(t, col)].append(fy)
        fact_rows.append(row)

    # ---- write to PostgreSQL (one transaction) ----
    with psycopg.connect(settings.DATABASE_URL) as conn:
        conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO companies (ticker, cik, name) "
                "VALUES (%(ticker)s, %(cik)s, %(name)s) "
                "ON CONFLICT (ticker) DO UPDATE SET cik = EXCLUDED.cik, name = EXCLUDED.name",
                list(companies.values()))
            cur.executemany(
                "INSERT INTO filings (ticker, fiscal_year, period_end, filing_date, "
                "accession, primary_document, url) VALUES (%(ticker)s, %(fiscal_year)s, "
                "%(period_end)s, %(filing_date)s, %(accession)s, %(primary_document)s, %(url)s) "
                "ON CONFLICT (ticker, fiscal_year) DO UPDATE SET "
                "period_end = EXCLUDED.period_end, filing_date = EXCLUDED.filing_date, "
                "accession = EXCLUDED.accession, primary_document = EXCLUDED.primary_document, "
                "url = EXCLUDED.url", filings)
            sql = (f"INSERT INTO financial_facts ({', '.join(FACT_COLS)}) VALUES ("
                   + ", ".join(f"%({c})s" for c in FACT_COLS)
                   + ") ON CONFLICT (ticker, fiscal_year) DO UPDATE SET "
                   + ", ".join(f"{c} = EXCLUDED.{c}" for c in FACT_COLS[2:]))
            cur.executemany(sql, fact_rows)
        counts = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                  for t in ("companies", "filings", "financial_facts")}

    print("Rows in database now:", counts)

    print("\n== Tags used (revenue always; other columns only if a fallback tag was used) ==")
    for (t, col), cnt in sorted(tag_usage.items()):
        first = METRIC_BY_COL[col][3][0]
        if col == "revenue" or any(tag != first for tag in cnt):
            print(f"  {t:<5} {col:<19} " + ", ".join(f"{k} x{v}" for k, v in cnt.items()))

    print("\n== Values NOT found (stored as NULL) ==")
    if not missing:
        print("  none")
    for (t, col), years in sorted(missing.items()):
        print(f"  {t:<5} {col:<19} years: {years}")

    print("\n== Shares outstanding: unusual source ==")
    if not share_notes:
        print("  none")
    for (t, note), years in sorted(share_notes.items()):
        print(f"  {t:<5} {note}: years {years}")

    print("\n== Revenue tag disagreement (priority tag vs 'Revenues' tag differ >0.5%) ==")
    if not disagreements:
        print("  none")
    for t, fy, a, b in disagreements:
        print(f"  {t} FY{fy}: chosen={a:,}  Revenues-tag={b:,}")

    print("\n== Derived values (computed, not read directly) ==")
    if not derived:
        print("  none")
    for (t, col), years in sorted(derived.items()):
        print(f"  {t:<5} {col}: = LiabilitiesAndStockholdersEquity - equity, years {years}")


if __name__ == "__main__":
    main()