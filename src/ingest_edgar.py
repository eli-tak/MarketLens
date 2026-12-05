"""Phase 2a: download companyfacts + submissions, build the 10-K index.
Safe to re-run: existing files are skipped (use --refresh to download again)."""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from sec_client import SecClient, SecError, save_bytes

FACTS_DIR = settings.RAW_DIR / "companyfacts"
SUBS_DIR = settings.RAW_DIR / "submissions"
INDEX_CSV = settings.ROOT / "data" / "10k_index.csv"
KEYS = ["accessionNumber", "form", "filingDate", "reportDate", "primaryDocument"]


def rows_from_columnar(block):
    """SEC stores filings as columns (one list per field). Turn into row dicts."""
    n = len(block.get("accessionNumber", []))
    return [{k: block.get(k, [""] * n)[i] for k in KEYS} for i in range(n)]


def fetch_submissions(client, cik):
    main = client.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
    filings = rows_from_columnar(main["filings"]["recent"])
    for f in main["filings"].get("files", []):  # older filings live in extra files
        extra = client.get(f"https://data.sec.gov/submissions/{f['name']}").json()
        filings += rows_from_columnar(extra)
    return {"cik": cik, "name": main["name"], "filings": filings}


def build_index(ciks):
    rows = []
    for t in settings.TICKERS:
        path = SUBS_DIR / f"{t}.json"
        if not path.exists():
            print(f"WARNING: no submissions file for {t}, skipped in index")
            continue
        sub = json.loads(path.read_text(encoding="utf-8"))
        best = {}
        for f in sub["filings"]:
            if f["form"] != "10-K" or not f["reportDate"]:
                continue
            fy = int(f["reportDate"][:4])  # RULE: year of the period END date
            if fy not in settings.FISCAL_YEARS:
                continue
            if fy in best:
                print(f"WARNING: {t} has two 10-K for FY{fy}; keeping the later one")
                if f["filingDate"] <= best[fy]["filingDate"]:
                    continue
            best[fy] = f
        for fy in sorted(best):
            f = best[fy]
            acc = f["accessionNumber"].replace("-", "")
            url = (f"https://www.sec.gov/Archives/edgar/data/{sub['cik']}/"
                   f"{acc}/{f['primaryDocument']}")
            rows.append({
                "ticker": t, "cik": sub["cik"], "company_name": sub["name"],
                "fiscal_year": fy, "period_end": f["reportDate"],
                "filing_date": f["filingDate"],
                "accession": f["accessionNumber"],
                "primary_document": f["primaryDocument"], "url": url,
            })
        missing = [y for y in settings.FISCAL_YEARS if y not in best]
        print(f"{t}: {len(best)} filings in index"
              + (f"  MISSING years: {missing}" if missing else ""))
    INDEX_CSV.parent.mkdir(parents=True, exist_ok=True)
    cols = ["ticker", "cik", "company_name", "fiscal_year", "period_end",
            "filing_date", "accession", "primary_document", "url"]
    with open(INDEX_CSV, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"\nIndex written: {INDEX_CSV}  ({len(rows)} rows)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="download again")
    args = ap.parse_args()

    client = SecClient()
    failed = []

    print("Getting ticker -> CIK map ...")
    data = client.get("https://www.sec.gov/files/company_tickers.json").json()
    cik_map = {v["ticker"].upper(): int(v["cik_str"]) for v in data.values()}
    ciks = {}
    for t in settings.TICKERS:
        if t not in cik_map:
            print(f"FAILED: {t} not found in SEC ticker list")
            failed.append(t)
            continue
        ciks[t] = cik_map[t]
        print(f"  {t}: CIK {cik_map[t]}")

    for t, cik in ciks.items():
        print(f"\n== {t} ==")
        facts_path = FACTS_DIR / f"{t}.json"
        subs_path = SUBS_DIR / f"{t}.json"
        try:
            if facts_path.exists() and not args.refresh:
                print("  companyfacts: skip (exists)")
            else:
                url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
                content = client.get(url, timeout=120).content
                json.loads(content)  # make sure it is valid JSON
                save_bytes(facts_path, content)
                print(f"  companyfacts: saved ({len(content) / 1e6:.1f} MB)")
            if subs_path.exists() and not args.refresh:
                print("  submissions: skip (exists)")
            else:
                sub = fetch_submissions(client, cik)
                save_bytes(subs_path, json.dumps(sub).encode("utf-8"))
                print(f"  submissions: saved ({len(sub['filings'])} filings)")
        except (SecError, ValueError, KeyError) as e:
            print(f"  FAILED: {e}")
            failed.append(t)

    print("\n== Building 10-K index ==")
    build_index(ciks)
    if failed:
        print(f"\nFAILED tickers: {failed}")
        sys.exit(1)
    print("\nDONE without failures.")


if __name__ == "__main__":
    main()