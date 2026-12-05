"""Phase 4 helpers: 10-K HTML -> clean lines -> sections -> chunks.
No chunking library is used: chunk_text() is written here."""
import re
import warnings
from pathlib import Path

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

MIN_SECTION_CHARS = 8000      # shorter than this -> WARNING
MAX_SECTION_CHARS = 700_000   # longer than this -> WARNING
MAX_HEADING_CHARS = 250       # a real heading line is short

# ---------------------------------------------------------------- headings
# A REAL heading has its title on the SAME line as "Item X"
# (older filings put the title on the NEXT line: we join those two lines first).
_SEP = r"[\s.:\-\u2013\u2014]*"
_PREFIX = r"^(?:part\s+[ivx]+" + _SEP + r")?"
_TITLES = {
    "1":  r"item\s*1" + _SEP + r"business\b",
    "1a": r"item\s*1a" + _SEP + r"risk\s+factors\b",
    "1b": r"item\s*1b" + _SEP + r"unresolved\s+staff\s+comments",
    "1c": r"item\s*1c" + _SEP + r"cybersecurity",
    "2":  r"item\s*2" + _SEP + r"properties",
    "3":  r"item\s*3" + _SEP + r"legal\s+proceedings",
    "7":  r"item\s*7" + _SEP + r"management\W{0,2}s\s+discussion",
    "7a": r"item\s*7a" + _SEP + r"quantitative\s+and\s+qualitative",
    "8":  r"item\s*8" + _SEP + r"financial\s+statements",
}
HEAD_RES = {k: re.compile(_PREFIX + v, re.IGNORECASE) for k, v in _TITLES.items()}

# section name -> (start heading, set of headings that END it)
SECTIONS = {
    "item_1":  ("1",  {"1a", "1b", "1c", "2"}),
    "item_1a": ("1a", {"1b", "1c", "2", "3"}),
    "item_7":  ("7",  {"7a", "8"}),
}

# A line that is ONLY "Item 1A." / "PART I Item 1" (title missing on this line).
BARE_ITEM_RE = re.compile(
    r"^(?:part\s+[ivx]+[\s,.\-\u2013\u2014]*)?item\s*\d+[a-c]?[\s.:]*$", re.IGNORECASE)

# The title words that may follow a bare "Item N." on the NEXT line.
TITLE_START_RE = re.compile(
    r"^(business|risk\s+factors|unresolved\s+staff|cybersecurity|properties|"
    r"legal\s+proceedings|management\W{0,2}s\s+discussion|quantitative\s+and\s+qualitative|"
    r"financial\s+statements)", re.IGNORECASE)

# Lines that carry no content: page numbers, "Table of Contents", bare running
# headers, "Item 1B, 2, 3, 4" (Microsoft table row), "Apple Inc. | 2022 Form 10-K | 25".
NOISE_RE = re.compile(
    r"^(\d{1,3}"
    r"|page \d+( of \d+)?"
    r"|table of contents"
    r"|(part\s+[ivx]+[\s,.\-\u2013\u2014]*)?items?\s*\d+[a-c]?(\s*[,&]\s*(and\s+)?\d+[a-c]?)*\.?"
    r"|part\s+[ivx]+"
    r"|.{0,40}\|\s*\d{4}\s+form\s+10-k\s*\|\s*\d{1,3}"
    r")$",
    re.IGNORECASE)

_BLOCK_TAG_RE = re.compile(
    r"<\s*/?\s*(?:p|div|tr|li|ul|ol|table|section|h[1-6]|br)\b[^>]*>", re.IGNORECASE)
_CELL_END_RE = re.compile(r"</t[dh]\s*>", re.IGNORECASE)


def _raw_lines(path: Path):
    """HTML -> list of non-empty text lines (nothing removed yet)."""
    raw = path.read_bytes().decode("utf-8", errors="replace")
    raw = re.sub(r"[\r\n\t]+", " ", raw)               # source line breaks are not paragraphs
    raw = _BLOCK_TAG_RE.sub(lambda m: "\n" + m.group(0) + "\n", raw)
    raw = _CELL_END_RE.sub(lambda m: m.group(0) + " ", raw)
    soup = BeautifulSoup(raw, "lxml")
    for tag in soup.find_all(["ix:header", "script", "style"]):
        tag.decompose()
    text = soup.get_text().replace("\xa0", " ").replace("\u200b", "")
    lines = []
    for ln in text.split("\n"):
        ln = re.sub(r"\s+", " ", ln).strip()
        if ln:
            lines.append(ln)
    return lines


def html_to_lines(path: Path):
    """HTML -> clean lines. One line = one block (paragraph / table row)."""
    raw = _raw_lines(path)
    # Step 1: join "Item 1A." + "Risk Factors" (title on the next line).
    joined, i = [], 0
    while i < len(raw):
        ln = raw[i]
        if (BARE_ITEM_RE.match(ln) and i + 1 < len(raw)
                and TITLE_START_RE.match(raw[i + 1])):
            joined.append(f"{ln} {raw[i + 1]}")
            i += 2
        else:
            joined.append(ln)
            i += 1
    # Step 2: remove noise (page numbers, bare running headers, footers).
    return [ln for ln in joined if not NOISE_RE.match(ln)]


def classify(line):
    """Return the heading key ('1a', '7', ...) if this line is a real heading."""
    if len(line) > MAX_HEADING_CHARS:
        return None
    for key, pat in HEAD_RES.items():
        if pat.match(line):
            return key
    return None


def extract_sections(path: Path):
    """Return {section: {"text", "warnings", "start_heading", "end_heading"}}."""
    lines = html_to_lines(path)
    marks = [(i, k) for i, k in ((i, classify(l)) for i, l in enumerate(lines)) if k]
    out = {}
    for sec, (start_key, end_keys) in SECTIONS.items():
        starts = [i for i, k in marks if k == start_key]
        ends = [i for i, k in marks if k in end_keys]
        chosen = None
        for s in reversed(starts):                      # LAST valid start (TOC has an earlier one)
            e = next((x for x in ends if x > s), None)
            if e is not None:
                chosen = (s, e)
                break
        if chosen is None:
            out[sec] = {"text": "", "start_heading": "", "end_heading": "",
                        "warnings": [f"NOT FOUND: no valid start+end heading "
                                     f"({len(starts)} starts, {len(ends)} ends seen)"]}
            continue
        s, e = chosen
        # Same heading repeated inside the section (running header): go back to the first one,
        # but never across an END heading (that would be the table of contents).
        for s2 in reversed([x for x in starts if x < s]):
            if any(s2 < x < s for x in ends):
                break
            s = s2
        body = [l for l in lines[s + 1:e] if classify(l) != start_key]
        text = "\n".join(body)
        warns = []
        if len(text) < MIN_SECTION_CHARS:
            warns.append(f"short section: {len(text):,} chars (< {MIN_SECTION_CHARS:,})")
        if len(text) > MAX_SECTION_CHARS:
            warns.append(f"very long section: {len(text):,} chars")
        out[sec] = {"text": text, "warnings": warns,
                    "start_heading": lines[s][:80], "end_heading": lines[e][:80]}
    return out


# ---------------------------------------------------------------- chunking
def _split_long(p, size):
    """A paragraph longer than `size` is cut at a sentence end (or a space)."""
    pieces = []
    while len(p) > size:
        cut = p.rfind(". ", 0, size)
        if cut < size // 2:
            cut = p.rfind(" ", 0, size)
        cut = size if cut <= 0 else cut + 1
        pieces.append(p[:cut].strip())
        p = p[cut:].strip()
    if p:
        pieces.append(p)
    return pieces


def chunk_text(text, size=1000, overlap=200):
    """Split on paragraphs; each chunk ~`size` chars; the next chunk starts with the
    last ~`overlap` chars of the previous one."""
    paras = []
    for line in text.split("\n"):
        line = line.strip()
        if line:
            paras.extend(_split_long(line, size))

    chunks, cur, cur_len = [], [], 0
    for p in paras:
        add = len(p) + (1 if cur else 0)
        if cur and cur_len + add > size:
            chunks.append("\n".join(cur))
            tail, tl = [], 0
            for q in reversed(cur):                      # whole paragraphs that fit in `overlap`
                if tl + len(q) + 1 > overlap:
                    break
                tail.insert(0, q)
                tl += len(q) + 1
            if not tail:                                 # last paragraph is long: take its tail
                last = cur[-1]
                seg = last[-overlap:]
                sp = seg.find(" ")
                tail = [seg[sp + 1:] if 0 <= sp and len(last) > overlap else seg]
            cur = tail
            cur_len = sum(len(q) for q in cur) + max(len(cur) - 1, 0)
            add = len(p) + (1 if cur else 0)
            if cur and cur_len + add > size:             # no room for overlap: drop it
                cur, cur_len, add = [], 0, len(p)
        cur.append(p)
        cur_len += add
    if cur:
        chunks.append("\n".join(cur))
    return chunks