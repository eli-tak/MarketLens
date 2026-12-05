"""Phase 3 gate: row counts, AAPL check, NULL table, suspicious values."""
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings

COLS = ["revenue", "net_income", "total_assets", "total_liabilities",
        "stockholders_equity", "operating_income", "eps_basic", "eps_diluted",
        "shares_outstanding", "cash"]
ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")


def b(x):  # billions, for readable messages
    return "NULL" if x is None else f"{float(x) / 1e9:,.1f}B"


with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
    n = {t: conn.execute(f"SELECT count(*) AS c FROM {t}").fetchone()["c"]
         for t in ("companies", "filings", "financial_facts")}
    check("companies = 7", n["companies"] == 7, f"(found {n['companies']})")
    check("filings = 56", n["filings"] == 56, f"(found {n['filings']})")
    check("financial_facts = 56", n["financial_facts"] == 56, f"(found {n['financial_facts']})")

    for fy, want in ((2022, 394_328_000_000), (2024, 391_035_000_000)):
        r = conn.execute("SELECT revenue FROM financial_facts "
                         "WHERE ticker='AAPL' AND fiscal_year=%s", (fy,)).fetchone()
        got = r["revenue"] if r else None
        check(f"AAPL revenue FY{fy} = {want:,}", got == want,
              f"(found {got:,})" if got else "(found NULL)")

    # ---- NULL table (rows = columns, columns = tickers) ----
    sel = ", ".join(f"count(*) FILTER (WHERE {c} IS NULL) AS {c}" for c in COLS)
    rows = conn.execute(f"SELECT ticker, count(*) AS total, {sel} "
                        f"FROM financial_facts GROUP BY ticker ORDER BY ticker").fetchall()
    print("\nNULL count per column per company (out of 8 years each):")
    print(f"{'column':<20}" + "".join(f"{r['ticker']:>7}" for r in rows))
    for c in COLS:
        print(f"{c:<20}" + "".join(f"{r[c]:>7}" for r in rows))

    # ---- suspicious values ----
    data = conn.execute("SELECT * FROM financial_facts ORDER BY ticker, fiscal_year").fetchall()

sus = []
prev = {}
for r in data:
    tag = f"{r['ticker']} FY{r['fiscal_year']}"
    A, L, E = r["total_assets"], r["total_liabilities"], r["stockholders_equity"]
    rev, ni, oi = r["revenue"], r["net_income"], r["operating_income"]
    if A and L is not None and E is not None:
        gap = A - E - L
        if abs(gap) > 0.05 * A:
            sus.append(f"{tag}: assets-equity-liabilities = {b(gap)} "
                       f"({gap / A:.0%} of assets). assets={b(A)} equity={b(E)} liabilities={b(L)}")
    if A is not None and A <= 0:
        sus.append(f"{tag}: total_assets <= 0")
    if A and E is not None and E > A:
        sus.append(f"{tag}: equity {b(E)} > assets {b(A)}")
    if A and r["cash"] is not None and r["cash"] > A:
        sus.append(f"{tag}: cash > assets")
    if rev is not None and rev <= 0:
        sus.append(f"{tag}: revenue <= 0")
    if rev and ni is not None and ni > rev:
        sus.append(f"{tag}: net_income {b(ni)} > revenue {b(rev)}")
    if rev and oi is not None and oi > rev:
        sus.append(f"{tag}: operating_income > revenue")
    eb, ed = r["eps_basic"], r["eps_diluted"]
    if eb is not None and ed is not None and eb > 0 and ed > eb:
        sus.append(f"{tag}: eps_diluted {ed} > eps_basic {eb}")
    if ni is not None and eb is not None and (ni > 0) != (eb > 0):
        sus.append(f"{tag}: net_income and eps_basic have different signs")
    if r["shares_outstanding"] is not None and r["shares_outstanding"] <= 0:
        sus.append(f"{tag}: shares_outstanding <= 0")
    p = prev.get(r["ticker"])
    if p and rev and p > 0:
        g = rev / p - 1
        if g > 1.0 or g < -0.4:
            sus.append(f"{tag}: revenue changed {g:+.0%} vs previous year")
    prev[r["ticker"]] = rev

print("\nSuspicious values:")
if not sus:
    print("  none found")
for s in sus:
    print("  -", s)

print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")
print("(Suspicious values are warnings: read them, they are not automatic failures.)")