"""Phase 4 gate: chunk counts for the 21 company/section pairs, 10x rule,
metadata/id checks, section boundaries, and search tests."""
import csv
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from search import get_collection, search, SECTION_NAMES

ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")


col = get_collection()
data = col.get(include=["metadatas"])
ids, metas = data["ids"], data["metadatas"]
print(f"Total chunks in Chroma: {len(ids):,}")
check("collection is not empty", len(ids) > 0)
check("ids are unique", len(set(ids)) == len(ids))

# ---- metadata and id format
bad = 0
for _id, m in zip(ids, metas):
    keys_ok = all(k in m for k in ("ticker", "fiscal_year", "section", "chunk_index"))
    if not keys_ok or _id != f"{m['ticker']}_{m['fiscal_year']}_{m['section']}_{m['chunk_index']:04d}":
        bad += 1
check("every chunk has ticker/fiscal_year/section/chunk_index and a matching id", bad == 0,
      f"({bad} bad)")

# ---- 21 pairs table
pair = Counter((m["ticker"], m["section"]) for m in metas)
per_filing = Counter((m["ticker"], m["fiscal_year"], m["section"]) for m in metas)
print("\nChunks per company and section (sum over 8 years):")
print(f"{'':<7}" + "".join(f"{s:>10}" for s in SECTION_NAMES) + f"{'TOTAL':>10}")
for t in settings.TICKERS:
    row = [pair[(t, s)] for s in SECTION_NAMES]
    print(f"{t:<7}" + "".join(f"{x:>10,}" for x in row) + f"{sum(row):>10,}")

print("\n10x rule (a company with a count 10x lower than the median of the others is a bug):")
for s in SECTION_NAMES:
    for t in settings.TICKERS:
        mine = pair[(t, s)]
        others = [pair[(o, s)] for o in settings.TICKERS if o != t]
        med = statistics.median(others)
        if mine * 10 < med:
            check(f"{t} {s}", False, f"({mine} vs median {med:.0f}: 10x lower)")
        elif mine * 3 < med:
            print(f"[WARN] {t} {s}: {mine} chunks vs median {med:.0f} (3x lower, look at it)")
check("no company/section is 10x lower than the others", ok_all)

# ---- all 168 filing/section combinations
missing = [(t, y, s) for t in settings.TICKERS for y in settings.FISCAL_YEARS
           for s in SECTION_NAMES if per_filing[(t, y, s)] == 0]
check("all 168 filing x section combinations have chunks", not missing,
      f"missing: {missing}" if missing else "")
few = [(t, y, s, per_filing[(t, y, s)]) for t in settings.TICKERS
       for y in settings.FISCAL_YEARS for s in SECTION_NAMES
       if 0 < per_filing[(t, y, s)] < 5]
if few:
    print("[WARN] fewer than 5 chunks:", few)

# ---- section stats (from build_vectors)
stats_path = settings.ROOT / "data" / "section_stats.csv"
if stats_path.exists():
    stats = list(csv.DictReader(open(stats_path, encoding="utf-8", newline="")))
    check("section_stats.csv has 168 rows", len(stats) == 168, f"(found {len(stats)})")
    short = [s for s in stats if int(s["chars"]) < 8000]
    print(f"\nSections shorter than 8000 chars: {len(short)}")
    for s in short:
        print(f"   {s['ticker']} FY{s['fiscal_year']} {s['section']}: {int(s['chars']):,} chars")
    print("\nSection size (thousand chars) per company, FY2018..FY2025:")
    for sec in SECTION_NAMES:
        print(f"  {sec}")
        for t in settings.TICKERS:
            vals = {int(s["fiscal_year"]): int(s["chars"]) for s in stats
                    if s["ticker"] == t and s["section"] == sec}
            print(f"    {t:<6}" + "".join(f"{vals.get(y, 0) / 1000:>8,.0f}"
                                          for y in settings.FISCAL_YEARS))
else:
    print("[WARN] data/section_stats.csv not found")

# ---- boundary spot-check: first and last chunk of 3 sections
print("\nBoundary spot-check (read these: do they start/end like a real section?)")
for t, y, s in [("MSFT", 2023, "item_1a"), ("AAPL", 2022, "item_7"), ("NVDA", 2025, "item_1")]:
    idx = [(m["chunk_index"], _id) for _id, m in zip(ids, metas)
           if m["ticker"] == t and m["fiscal_year"] == y and m["section"] == s]
    if not idx:
        print(f"  {t} FY{y} {s}: no chunks")
        continue
    first_id = min(idx)[1]
    last_id = max(idx)[1]
    docs = col.get(ids=[first_id, last_id], include=["documents"])
    d = dict(zip(docs["ids"], docs["documents"]))
    print(f"\n  {t} FY{y} {s}  ({len(idx)} chunks)")
    print("  FIRST chunk starts: " + d[first_id][:260].replace("\n", " | "))
    print("  LAST  chunk ends:   " + d[last_id][-260:].replace("\n", " | "))

# ---- search tests
print("\nSearch tests:")
tests = [
    ("What are the main supply chain risks?", dict(ticker="NVDA", fiscal_year=2024)),
    ("How did revenue and operating income change?",
     dict(ticker="MSFT", fiscal_year=2023, section="item_7")),
    ("competition in cloud computing", dict()),
]
for q, flt in tests:
    hits = search(q, n_results=5, **flt)
    right = all((flt.get("ticker") in (None, h["ticker"]))
                and (flt.get("fiscal_year") in (None, h["fiscal_year"]))
                and (flt.get("section") in (None, h["section"])) for h in hits)
    check(f"search {flt or 'no filter'}", len(hits) == 5 and right,
          f"({len(hits)} results, filters respected: {right})")
    for h in hits[:3]:
        print(f"     {h['ticker']} FY{h['fiscal_year']} {h['section']} "
              f"#{h['chunk_index']} score={h['score']}: "
              + h["text"][:110].replace("\n", " "))

print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")