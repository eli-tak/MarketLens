"""Phase 4: 10-K HTML -> sections -> chunks -> embeddings -> Chroma.
Safe to re-run: old chunks of a (ticker, year, section) are deleted, then upserted.
Use --ticker AAPL to rebuild only one company."""
import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from ingest_edgar import INDEX_CSV
from sections import extract_sections, chunk_text
from search import get_model, get_collection

HTML_DIR = settings.RAW_DIR / "10k_html"
STATS_CSV = settings.ROOT / "data" / "section_stats.csv"
STAT_COLS = ["ticker", "fiscal_year", "section", "chars", "chunks",
             "start_heading", "end_heading", "warnings"]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ticker", help="only this company, e.g. AAPL")
    args = ap.parse_args()

    with open(INDEX_CSV, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if args.ticker:
        rows = [r for r in rows if r["ticker"] == args.ticker.upper()]
        if not rows:
            print(f"Ticker {args.ticker} not in index.")
            sys.exit(1)

    print("Loading embedding model (first time it downloads ~90 MB) ...")
    model = get_model()
    col = get_collection(create=True)

    stats = {}
    if STATS_CSV.exists():   # keep stats of companies we do not rebuild now
        with open(STATS_CSV, encoding="utf-8", newline="") as fh:
            for s in csv.DictReader(fh):
                stats[(s["ticker"], int(s["fiscal_year"]), s["section"])] = s

    all_warnings = []
    t0 = time.time()
    for n, r in enumerate(rows, 1):
        t, fy = r["ticker"], int(r["fiscal_year"])
        print(f"\n[{n}/{len(rows)}] {t} FY{fy}")
        secs = extract_sections(HTML_DIR / f"{t}_{fy}.htm")
        for sec, info in secs.items():
            chunks = chunk_text(info["text"]) if info["text"] else []
            col.delete(where={"$and": [{"ticker": t}, {"fiscal_year": fy},
                                       {"section": sec}]})
            if chunks:
                emb = model.encode(chunks, batch_size=32, normalize_embeddings=True,
                                   show_progress_bar=False).tolist()
                col.upsert(
                    ids=[f"{t}_{fy}_{sec}_{i:04d}" for i in range(len(chunks))],
                    documents=chunks, embeddings=emb,
                    metadatas=[{"ticker": t, "fiscal_year": fy, "section": sec,
                                "chunk_index": i} for i in range(len(chunks))])
            print(f"   {sec:<8} {len(info['text']):>9,} chars -> {len(chunks):>4} chunks"
                  f"   end: {info['end_heading'][:38]!r}")
            for w in info["warnings"]:
                print(f"   WARNING {sec}: {w}")
                all_warnings.append(f"{t} FY{fy} {sec}: {w}")
            stats[(t, fy, sec)] = {
                "ticker": t, "fiscal_year": fy, "section": sec,
                "chars": len(info["text"]), "chunks": len(chunks),
                "start_heading": info["start_heading"],
                "end_heading": info["end_heading"],
                "warnings": " | ".join(info["warnings"])}

    with open(STATS_CSV, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=STAT_COLS)
        w.writeheader()
        for k in sorted(stats):
            w.writerow(stats[k])

    print(f"\nDone in {time.time() - t0:.0f}s. Chunks in collection now: {col.count()}")
    print(f"Warnings: {len(all_warnings)}")
    for w in all_warnings:
        print("  -", w)


if __name__ == "__main__":
    main()