"""Chart intent detection for the AI Assistant.
Pure functions: no database, no LLM. Decides IF a question asks for a chart,
and WHICH companies, years and features to draw."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from ask import detect_companies, detect_years, TEXT_RE

MAX_METRICS = 4

CHART_RE = re.compile(
    r"\b(charts?|plots?|graphs?|visuali[sz]e|visuali[sz]ation|trend)\b", re.IGNORECASE)

# (regex, metric key). ORDER MATTERS: longer phrases first, because every
# match is blanked out before the next pattern runs.
_PATTERNS = [
    (r"net\s+(?:income\s+|profit\s+)?margins?|profit\s+margins?", "net_margin"),
    (r"operating\s+margins?", "operating_margin"),
    (r"liabilities\s+(?:to|/|over)\s+assets|debt\s+ratio|leverage", "liabilities_to_assets"),
    (r"(?:revenue|sales)\s+growth|growth\s+(?:in|of)\s+(?:revenue|sales)|growth|growing",
     "revenue_growth"),
    (r"basic\s+(?:eps|earnings\s+per\s+share)", "eps_basic"),
    (r"eps|earnings\s+per\s+share", "eps_diluted"),
    (r"operating\s+income|operating\s+profit", "operating_income"),
    (r"net\s+income|net\s+profit|net\s+earnings|profits?|earnings", "net_income"),
    (r"total\s+assets|assets", "total_assets"),
    (r"total\s+liabilities|liabilities", "total_liabilities"),
    (r"(?:stockholders?|shareholders?)\W{0,2}\s+equity|equity", "stockholders_equity"),
    (r"cash", "cash"),
    (r"shares\s+outstanding|shares", "shares_outstanding"),
    (r"revenues?|sales", "revenue"),
]
PATTERNS = [(re.compile(r"\b(?:" + p + r")\b"), k) for p, k in _PATTERNS]


def find_metrics(question):
    """Metric keys in the order they appear in the question."""
    work = question.lower()
    found = []
    for pat, key in PATTERNS:
        for m in pat.finditer(work):
            found.append((m.start(), key))
        work = pat.sub(lambda m: " " * len(m.group(0)), work)   # blank what was used
    found.sort()
    out = []
    for _, key in found:
        if key not in out:
            out.append(key)
    return out


def detect_chart(question):
    """Return None (not a chart question), {"unsupported": True},
    or {"tickers","metrics","y0","y1","mode","notes"}."""
    if not CHART_RE.search(question):
        return None
    metrics = find_metrics(question)
    if not metrics and TEXT_RE.search(question):
        return {"unsupported": True}

    notes = []
    named = detect_companies(question)
    tickers = named or list(settings.TICKERS)
    years, bad = detect_years(question)
    lo, hi = min(settings.FISCAL_YEARS), max(settings.FISCAL_YEARS)
    if bad:
        notes.append(f"Years outside {lo}-{hi} are not in the data: {bad}.")

    if not metrics:
        metrics = ["revenue", "net_income"]
        notes.append("No feature was named: showing revenue and net income.")
    if len(metrics) > MAX_METRICS:
        notes.append(f"Showing the first {MAX_METRICS} features only.")
        metrics = metrics[:MAX_METRICS]
    if not named:
        notes.append("No company was named: showing all 7 companies.")

    if len(years) >= 2:
        mode, y0, y1 = "line", min(years), max(years)
    elif len(years) == 1 and len(tickers) >= 2:
        mode, y0, y1 = "bar_companies", years[0], years[0]
    elif len(years) == 1:
        mode, y0, y1 = "line", lo, hi
        notes.append("One company and one year cannot make a trend: showing all years.")
    elif not named:
        mode, y0, y1 = "bar_companies", hi, hi
        notes.append(f"No year was named: showing FY{hi}.")
    else:
        mode, y0, y1 = "line", lo, hi
    return {"tickers": tickers, "metrics": metrics, "y0": y0, "y1": y1,
            "mode": mode, "notes": notes}