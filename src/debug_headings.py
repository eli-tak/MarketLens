"""Debug: show the raw lines around 'Item 1A' / 'Risk Factors' BEFORE noise removal.
Usage: python src\\debug_headings.py            (default failing files)
       python src\\debug_headings.py TSLA 2019  (one file)"""
import re
import sys
import warnings
from pathlib import Path

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from sections import _BLOCK_TAG_RE, _CELL_END_RE

DEFAULT = [("AAPL", 2018), ("GOOGL", 2019), ("AMZN", 2018),
           ("META", 2018), ("TSLA", 2019), ("TSLA", 2020)]
PATTERN = re.compile(r"item\s*1a|risk\s+factors", re.IGNORECASE)


def raw_lines(path):
    raw = path.read_bytes().decode("utf-8", errors="replace")
    raw = re.sub(r"[\r\n\t]+", " ", raw)
    raw = _BLOCK_TAG_RE.sub(lambda m: "\n" + m.group(0) + "\n", raw)
    raw = _CELL_END_RE.sub(lambda m: m.group(0) + " ", raw)
    soup = BeautifulSoup(raw, "lxml")
    for tag in soup.find_all(["ix:header", "script", "style"]):
        tag.decompose()
    text = soup.get_text().replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.split("\n")]
    return [l for l in lines if l]


def main():
    targets = DEFAULT
    if len(sys.argv) == 3:
        targets = [(sys.argv[1].upper(), int(sys.argv[2]))]
    for t, fy in targets:
        path = settings.RAW_DIR / "10k_html" / f"{t}_{fy}.htm"
        lines = raw_lines(path)
        hits = [i for i, l in enumerate(lines) if len(l) < 200 and PATTERN.search(l)]
        print("=" * 78)
        print(f"{t} FY{fy}: {len(lines):,} lines, {len(hits)} short lines mention "
              f"'item 1a' or 'risk factors'")
        for i in hits[:5]:
            print(f"  --- line {i}")
            for j in range(max(0, i - 2), min(len(lines), i + 3)):
                mark = ">>" if j == i else "  "
                print(f"  {mark} {lines[j][:110]!r}")


if __name__ == "__main__":
    main()