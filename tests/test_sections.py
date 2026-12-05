"""Lessons: a real heading has its title on the SAME line; bare running headers
('Item 1A', 'PART I Item 1A') never start or end a section; the LAST valid start is used
(the table of contents also has the headings); short sections give a warning."""
from sections import extract_sections

LINES = [
    # ---- table of contents (must NOT be used)
    "Table of Contents",
    "Item 1. Business",
    "ZZTOCNOTE",
    "Item 1A. Risk Factors",
    "Item 1B. Unresolved Staff Comments",
    "Item 2. Properties",
    "Item 7. Management’s Discussion and Analysis of Financial Condition",
    "Item 7A. Quantitative and Qualitative Disclosures About Market Risk",
    "Item 8. Financial Statements and Supplementary Data",
    # ---- real body
    "Item 1. Business",
    "ZZBUS1 first business paragraph.",
    "Item 1A",                                  # bare running header: must not end Item 1
    "ZZBUS2 second business paragraph.",
    "Item 1A. Risk Factors",
    "ZZRISK1 first risk paragraph.",
    "PART I Item 1A",                           # bare running header (Microsoft style)
    "ZZRISK2 second risk paragraph.",
    "Item 1A",
    "ZZRISK3 third risk paragraph.",
    "Item 1B.",                                 # title on the NEXT line (older filings)
    "Unresolved Staff Comments",
    "Item 2. Properties",
    "ZZPROP properties text.",
    "Item 7. Management’s Discussion and Analysis of Financial Condition",
    "ZZMDNA discussion text.",
    "Item 7A. Quantitative and Qualitative Disclosures About Market Risk",
    "ZZMARKET market risk text.",
    "Item 8. Financial Statements and Supplementary Data",
    "ZZFIN statements.",
]


def make_doc(tmp_path, lines):
    html = "<html><body>" + "".join(f"<p>{ln}</p>" for ln in lines) + "</body></html>"
    p = tmp_path / "doc.htm"
    p.write_text(html, encoding="utf-8")
    return p


def test_sections_are_cut_at_real_headings(tmp_path):
    sec = extract_sections(make_doc(tmp_path, LINES))
    t1, t1a, t7 = (sec[k]["text"] for k in ("item_1", "item_1a", "item_7"))

    assert "ZZBUS1" in t1 and "ZZBUS2" in t1          # bare 'Item 1A' did not end Item 1
    assert "ZZRISK1" not in t1
    assert "ZZTOCNOTE" not in t1                      # last valid start, not the TOC

    for marker in ("ZZRISK1", "ZZRISK2", "ZZRISK3"):  # bare headers did not split Item 1A
        assert marker in t1a
    assert "ZZBUS2" not in t1a and "ZZPROP" not in t1a

    assert "ZZMDNA" in t7 and "ZZMARKET" not in t7 and "ZZFIN" not in t7


def test_two_line_heading_is_joined_and_ends_the_section(tmp_path):
    sec = extract_sections(make_doc(tmp_path, LINES))
    assert sec["item_1a"]["end_heading"].startswith("Item 1B")
    assert sec["item_1a"]["end_heading"].lower().startswith("item 1b. unresolved")


def test_bare_headers_alone_are_not_headings(tmp_path):
    lines = ["Item 1A", "Some text about risks.", "Item 1B", "More text."]
    sec = extract_sections(make_doc(tmp_path, lines))
    assert sec["item_1a"]["text"] == ""
    assert sec["item_1a"]["warnings"][0].startswith("NOT FOUND")


def test_short_section_gives_a_warning(tmp_path):
    sec = extract_sections(make_doc(tmp_path, LINES))
    assert any("short section" in w for w in sec["item_1"]["warnings"])