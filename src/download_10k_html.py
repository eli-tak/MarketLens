"""Phase 2b: download the 56 10-K .htm files listed in data/10k_index.csv.
Safe to re-run: files that already exist and look valid are skipped."""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from sec_client import SecClient, SecError, save_bytes
from ingest_edgar import INDEX_CSV

OUT_DIR = settings.RAW_DIR / "10k_html"
MIN_BYTES = 100_000  # a real 10-K is much bigger than this


def main():
    if not INDEX_CSV.exists():
        print("Index not found. Run src\\ingest_edgar.py first.")
        sys.exit(1)
    with open(INDEX_CSV, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = SecClient()
    downloaded, skipped, failed = 0, 0, []

    for i, r in enumerate(rows, 1):
        label = f"{r['ticker']} FY{r['fiscal_year']}"
        dest = OUT_DIR / f"{r['ticker']}_{r['fiscal_year']}.htm"
        if dest.exists() and dest.stat().st_size >= MIN_BYTES:
            skipped += 1
            print(f"[{i}/{len(rows)}] {label}: skip (exists)")
            continue
        doc = r["primary_document"].lower()
        if not doc.endswith((".htm", ".html")):
            failed.append((label, f"primary document is not HTML: {doc}"))
            print(f"[{i}/{len(rows)}] {label}: FAILED not HTML")
            continue
        try:
            content = client.get(r["url"], timeout=120).content
            if len(content) < MIN_BYTES:
                raise SecError(f"file too small ({len(content)} bytes)")
            if b"10-K" not in content:
                raise SecError("text '10-K' not found in file")
            save_bytes(dest, content)
            downloaded += 1
            print(f"[{i}/{len(rows)}] {label}: saved ({len(content) / 1e6:.1f} MB)")
        except SecError as e:
            failed.append((label, str(e)))
            print(f"[{i}/{len(rows)}] {label}: FAILED {e}")

    print(f"\nDownloaded: {downloaded} | Skipped: {skipped} | FAILED: {len(failed)}")
    for label, why in failed:
        print(f"  FAILED {label}: {why}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()