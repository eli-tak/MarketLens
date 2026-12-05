"""Print the cover-page text about shares outstanding for selected 10-K files.
Used to verify database values and to design the META parser."""
import re
import sys
import warnings
from pathlib import Path

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings

# (ticker, fiscal_year) to inspect
TARGETS = ([("META", y) for y in settings.FISCAL_YEARS]
           + [("TSLA", 2025), ("TSLA", 2024), ("GOOGL", 2024), ("NVDA", 2025)])

COVER_CHARS = 20000   # the cover page is at the very start of the document
WINDOW = 260


def clean_text(path):
    soup = BeautifulSoup(path.read_bytes(), "lxml")
    for tag in soup.find_all(["ix:header", "script", "style"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" "))


def main():
    for t, fy in TARGETS:
        path = settings.RAW_DIR / "10k_html" / f"{t}_{fy}.htm"
        print("=" * 78)
        print(f"{t} FY{fy}  ({path.name})")
        if not path.exists():
            print("   file missing")
            continue
        cover = clean_text(path)[:COVER_CHARS]
        hits = [m for m in re.finditer(r"outstanding", cover, re.IGNORECASE)]
        if not hits:
            print("   no 'outstanding' found in the first 20000 characters")
            continue
        last_end = -1
        shown = 0
        for m in hits:
            if m.start() < last_end:
                continue   # skip overlapping snippets
            s, e = max(0, m.start() - WINDOW), m.end() + WINDOW
            print(f"   ...{cover[s:e]}...")
            last_end = e
            shown += 1
            if shown >= 3:
                break


if __name__ == "__main__":
    main()