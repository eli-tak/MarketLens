"""Phase 2 gate: 56 filings (7 x 8), files on disk, no FAILED downloads."""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from ingest_edgar import INDEX_CSV, FACTS_DIR

HTML_DIR = settings.RAW_DIR / "10k_html"
ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")


rows = list(csv.DictReader(open(INDEX_CSV, encoding="utf-8", newline="")))
check("index has 56 rows", len(rows) == 56, f"(found {len(rows)})")
pairs = {(r["ticker"], int(r["fiscal_year"])) for r in rows}
expected = {(t, y) for t in settings.TICKERS for y in settings.FISCAL_YEARS}
check("no duplicate rows", len(pairs) == len(rows))
check("every company x year present", pairs == expected,
      f"missing: {sorted(expected - pairs)}" if pairs != expected else "")

years = settings.FISCAL_YEARS
by = {(r["ticker"], int(r["fiscal_year"])): r for r in rows}

print("\nHTML file size (MB) per company/year:")
print("TICKER " + " ".join(f"{y:>7}" for y in years))
bad = 0
for t in settings.TICKERS:
    cells = []
    for y in years:
        p = HTML_DIR / f"{t}_{y}.htm"
        if p.exists() and p.stat().st_size >= 100_000:
            cells.append(f"{p.stat().st_size / 1e6:6.1f}M")
        else:
            cells.append("MISSING")
            bad += 1
    print(f"{t:<6} " + " ".join(f"{c:>7}" for c in cells))
check("all 56 HTML files exist and are valid", bad == 0, f"({bad} missing)")

print("\nPeriod END date per filing (fiscal_year = year of this date):")
print("TICKER " + " ".join(f"{y:>11}" for y in years))
for t in settings.TICKERS:
    print(f"{t:<6} " + " ".join(f"{by[(t, y)]['period_end']:>11}" if (t, y) in by
                                else f"{'-':>11}" for y in years))

print("\ncompanyfacts files:")
for t in settings.TICKERS:
    p = FACTS_DIR / f"{t}.json"
    if not p.exists():
        check(f"{t} companyfacts", False, "missing")
        continue
    facts = json.loads(p.read_text(encoding="utf-8"))["facts"].get("us-gaap", {})
    r1 = "RevenueFromContractWithCustomerExcludingAssessedTax" in facts
    r2 = "Revenues" in facts
    check(f"{t} companyfacts", len(facts) > 100,
          f"us-gaap tags: {len(facts)} | RevenueFromContract...: {r1} | Revenues: {r2}")

print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")
