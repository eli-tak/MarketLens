"""Pick random numbers from the database and look for them in the 10-K text.
10-K tables are in millions, so 394,328,000,000 is searched as '394,328'."""
import argparse
import random
import re
import sys
import warnings
from pathlib import Path

import psycopg
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from psycopg.rows import dict_row

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings

MONEY = ["revenue", "net_income", "total_assets", "total_liabilities",
         "stockholders_equity", "operating_income", "cash"]


def clean_text(path):
    soup = BeautifulSoup(path.read_bytes(), "lxml")
    for tag in soup.find_all(["ix:header", "script", "style"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" "))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--n", type=int, default=3)
    args = ap.parse_args()
    rnd = random.Random(args.seed)

    with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
        rows = conn.execute("SELECT * FROM financial_facts").fetchall()
    pool = [(r["ticker"], r["fiscal_year"], c, r[c])
            for r in rows for c in MONEY if r[c] is not None]
    picks = rnd.sample(pool, args.n)

    for t, fy, col, val in picks:
        path = settings.RAW_DIR / "10k_html" / f"{t}_{fy}.htm"
        text = clean_text(path)
        num = f"{abs(val) / 1e6:,.0f}"
        pat = re.compile(r"(?<![\d,.])" + re.escape(num) + r"(?![\d,])")
        hits = list(pat.finditer(text))
        print("=" * 78)
        print(f"{t} FY{fy}  {col} = {val:,}  -> searching '{num}' in {path.name}")
        print(f"STATUS: {'FOUND' if hits else 'NOT FOUND'} ({len(hits)} occurrences)")
        for m in hits[:2]:
            s = text[max(0, m.start() - 110): m.end() + 40]
            print(f"   ...{s}...")


if __name__ == "__main__":
    main()