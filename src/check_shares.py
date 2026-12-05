"""Show shares_outstanding from the database, and what SEC has for META and GOOGL."""
import json
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from ingest_edgar import FACTS_DIR

years = settings.FISCAL_YEARS
print("shares_outstanding in millions (from database):")
print(f"{'':<6}" + "".join(f"{y:>9}" for y in years))
with psycopg.connect(settings.DATABASE_URL) as conn:
    for t in settings.TICKERS:
        vals = dict(conn.execute(
            "SELECT fiscal_year, shares_outstanding FROM financial_facts "
            "WHERE ticker=%s", (t,)).fetchall())
        print(f"{t:<6}" + "".join(
            f"{(vals[y] / 1e6 if vals.get(y) else float('nan')):>9,.0f}" for y in years))

for t in ("META", "GOOGL"):
    facts = json.loads((FACTS_DIR / f"{t}.json").read_text(encoding="utf-8"))["facts"]
    print(f"\n{t}: tags with 'Shares' that have unit 'shares':")
    for tax in ("dei", "us-gaap"):
        for tag, body in facts.get(tax, {}).items():
            if "Shares" in tag and "shares" in body.get("units", {}):
                n = len(body["units"]["shares"])
                last = max(e["end"] for e in body["units"]["shares"])
                print(f"   {tax}:{tag:<55} entries={n:<4} last_end={last}")