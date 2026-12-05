"""Show the start and the end of one extracted section, to check its boundaries by eye.
Usage: python src\\show_section.py AAPL 2018 item_1"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from sections import classify, extract_sections


def main():
    if len(sys.argv) != 4:
        print("Usage: python src\\show_section.py TICKER YEAR item_1|item_1a|item_7")
        sys.exit(1)
    t, fy, sec = sys.argv[1].upper(), int(sys.argv[2]), sys.argv[3]
    path = settings.RAW_DIR / "10k_html" / f"{t}_{fy}.htm"
    info = extract_sections(path)[sec]
    text = info["text"]
    print(f"{t} FY{fy} {sec}: {len(text):,} chars")
    print(f"starts after: {info['start_heading']!r}")
    print(f"ends before:  {info['end_heading']!r}")
    for w in info["warnings"]:
        print("WARNING:", w)
    inside = [ln[:90] for ln in text.split("\n") if classify(ln)]
    print(f"\nheading-like lines INSIDE the section: {len(inside)}")
    for ln in inside[:10]:
        print("   ", ln)
    print("\n--- first 1200 characters ---")
    print(text[:1200])
    print("\n--- last 800 characters ---")
    print(text[-800:])


if __name__ == "__main__":
    main()