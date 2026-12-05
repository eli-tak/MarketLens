"""MarketLens backend (FastAPI).
Run:  uvicorn api:app --app-dir src --port 8000
Docs: http://127.0.0.1:8000/docs     App: http://127.0.0.1:8000/
The embedding model is loaded ONCE, at startup (see lifespan)."""
import os
os.environ.setdefault("HF_HUB_OFFLINE", "1")        # no internet needed at runtime
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import re
import sys
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
import search as search_mod
from ask import ask, call_ollama, ungrounded_numbers, detect_years, OllamaError
from chart_intent import detect_chart

STATIC_DIR = settings.ROOT / "static"

FIN_COLS = ["revenue", "net_income", "operating_income", "total_assets",
            "total_liabilities", "stockholders_equity", "cash",
            "eps_basic", "eps_diluted", "shares_outstanding"]
UNITS = {
    "money columns": "US dollars (not millions)",
    "eps_basic / eps_diluted": "US dollars per share",
    "shares_outstanding": "number of shares",
    "fiscal_year": "year of the period END date",
    "warning": "EPS and shares are as reported in each year's 10-K "
               "(NOT adjusted for stock splits)",
}

# ------------------------------------------------------------ metrics (Compare / Rankings / charts)
SPLIT_WARN = ("As reported in each year's 10-K, NOT adjusted for stock splits: "
              "do not compare across years or companies.")
BASE = {"revenue": "Revenue", "net_income": "Net income",
        "operating_income": "Operating income", "total_assets": "Total assets",
        "total_liabilities": "Total liabilities",
        "stockholders_equity": "Stockholders' equity", "cash": "Cash"}
METRICS = {k: {"key": k, "label": v, "unit": "USD billions"} for k, v in BASE.items()}
METRICS["eps_basic"] = {"key": "eps_basic", "label": "EPS (basic)",
                        "unit": "USD per share", "warning": SPLIT_WARN}
METRICS["eps_diluted"] = {"key": "eps_diluted", "label": "EPS (diluted)",
                          "unit": "USD per share", "warning": SPLIT_WARN}
METRICS["shares_outstanding"] = {"key": "shares_outstanding", "label": "Shares outstanding",
                                 "unit": "millions of shares", "warning": SPLIT_WARN}
METRICS["net_margin"] = {"key": "net_margin", "label": "Net margin", "unit": "%"}
METRICS["operating_margin"] = {"key": "operating_margin", "label": "Operating margin", "unit": "%"}
METRICS["revenue_growth"] = {"key": "revenue_growth", "label": "Revenue growth (year over year)",
                             "unit": "%"}
METRICS["liabilities_to_assets"] = {"key": "liabilities_to_assets",
                                    "label": "Liabilities to assets", "unit": "%",
                                    "lower_is_better": True}


def _ratio(a, b):
    if a is None or not b:
        return None
    return round(float(a) / float(b) * 100, 2)


def metric_value(key, r, prev):
    """One metric for one (company, year) row. Calculated HERE, never by the LLM."""
    if r is None:
        return None
    if key in BASE:
        return None if r[key] is None else round(float(r[key]) / 1e9, 3)
    if key in ("eps_basic", "eps_diluted"):
        return None if r[key] is None else round(float(r[key]), 2)
    if key == "shares_outstanding":
        return None if r[key] is None else round(float(r[key]) / 1e6, 1)
    if key == "net_margin":
        return _ratio(r["net_income"], r["revenue"])
    if key == "operating_margin":
        return _ratio(r["operating_income"], r["revenue"])
    if key == "liabilities_to_assets":
        return _ratio(r["total_liabilities"], r["total_assets"])
    if key == "revenue_growth":
        if prev and prev["revenue"] and r["revenue"] is not None:
            return round((float(r["revenue"]) / float(prev["revenue"]) - 1) * 100, 2)
        return None
    return None


def clean(v):
    """Make a database value JSON-safe."""
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def clean_row(r):
    return {k: clean(v) for k, v in r.items()}


def load_rows(tickers, y0, y1):
    with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
        rows = conn.execute(
            "SELECT f.*, c.name AS company FROM financial_facts f "
            "JOIN companies c ON c.ticker = f.ticker "
            "WHERE f.ticker = ANY(%s) AND f.fiscal_year BETWEEN %s AND %s "
            "ORDER BY f.ticker, f.fiscal_year", (tickers, y0, y1)).fetchall()
    return {(r["ticker"], r["fiscal_year"]): r for r in rows}


def build_compare(ts, ms, y0, y1):
    """Series for the Compare page AND for charts in the AI Assistant."""
    by = load_rows(ts, y0 - 1, y1)                  # one extra year for growth
    years = list(range(y0, y1 + 1))
    series = {m: {t: [metric_value(m, by.get((t, y)), by.get((t, y - 1))) for y in years]
                  for t in ts} for m in ms}
    names = {t: next((r["company"] for (tt, _), r in by.items() if tt == t), t) for t in ts}
    return {"years": years, "companies": names,
            "metrics": [METRICS[m] for m in ms], "series": series}


def parse_tickers(text):
    ts = list(dict.fromkeys(t.strip().upper() for t in text.split(",") if t.strip()))
    bad = [t for t in ts if t not in settings.TICKERS]
    if not ts or bad:
        raise HTTPException(422, f"Unknown or missing ticker {bad or ''}. "
                                 f"Use: {settings.TICKERS}")
    return ts


def parse_metrics(text):
    ms = list(dict.fromkeys(m.strip() for m in text.split(",") if m.strip()))
    bad = [m for m in ms if m not in METRICS]
    if not ms or bad:
        raise HTTPException(422, f"Unknown or missing metric {bad or ''}. "
                                 f"Use: {list(METRICS)}")
    return ms


def check_years(y0, y1):
    lo, hi = min(settings.FISCAL_YEARS), max(settings.FISCAL_YEARS)
    if not (lo <= y0 <= hi and lo <= y1 <= hi) or y0 > y1:
        raise HTTPException(422, f"Years must satisfy {lo} <= from <= to <= {hi}.")


# ------------------------------------------------------------ chart answers (AI Assistant)
UNSUPPORTED_MSG = ("Charts are available only for financial numbers (revenue, net income, "
                   "assets, margins, growth, EPS and similar features). "
                   "Text topics such as risks have no chart. Ask without the word 'chart' "
                   "to get a text answer.")

CAPTION_SYSTEM = """You write ONE caption for a chart: a single complete sentence of at most 25 words, ending with a period.
Rules:
1. Use ONLY the numbers in the table and the years shown. Copy numbers exactly. Never calculate or round.
2. Mention only the features listed in FEATURES SHOWN, using those names. Do not mention any other feature (for example do not say growth or margin unless it is listed).
3. Name the companies. You may mention the highest or the lowest value.
4. If you use the word highest or lowest, give the exact number of that value, and make sure it really is the highest or lowest number in the whole table.
5. Never use words like fluctuated, volatile, steady or stable.
6. No colon, no bullet points, no brackets, no quotation marks."""

# words that point to a feature -> features for which the word is allowed in a caption
CAPTION_WORDS = [
    (r"growth|grew|growing", {"revenue_growth"}),
    (r"margins?", {"net_margin", "operating_margin"}),
    (r"eps|earnings per share", {"eps_basic", "eps_diluted"}),
    (r"assets?", {"total_assets", "liabilities_to_assets"}),
    (r"liabilit(?:y|ies)", {"total_liabilities", "liabilities_to_assets"}),
    (r"equity", {"stockholders_equity"}),
    (r"cash", {"cash"}),
    (r"shares?", {"shares_outstanding", "eps_basic", "eps_diluted"}),
    (r"net income|net profit|profit",
     {"net_income", "net_margin", "operating_income", "operating_margin"}),
    (r"operating", {"operating_income", "operating_margin"}),
    (r"revenues?|sales",
     {"revenue", "revenue_growth", "net_margin", "operating_margin"}),
]

# claims the program can check against the data (highest / lowest) and words it cannot
SUPERLATIVE_RE = re.compile(
    r"\b(highest|largest|biggest|greatest|peak(?:ed)?|top|maximum|"
    r"lowest|smallest|least|minimum|bottom)\b", re.IGNORECASE)
LOW_WORDS = {"lowest", "smallest", "least", "minimum", "bottom"}
VAGUE_RE = re.compile(
    r"\b(fluctuat\w*|volatil\w*|steady|steadily|consistent(?:ly)?|erratic\w*|"
    r"stable|stabili[sz]\w*)\b", re.IGNORECASE)
NUM_TOKEN_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
UNIT_TOL = {"USD billions": 0.051, "%": 0.006, "USD per share": 0.006,
            "millions of shares": 0.51}      # = half of the last digit shown to the model


def caption_problem(text, metric_keys):
    """None if the caption is acceptable, else a short reason."""
    if not text:
        return "empty"
    if ":" in text or "[" in text or "\n" in text:
        return "not a plain sentence"
    if not text.endswith("."):
        return "does not end with a period"
    if not 6 <= len(text.split()) <= 45:
        return "wrong length"
    low, keys = text.lower(), set(metric_keys)
    for pat, allowed in CAPTION_WORDS:
        m = re.search(rf"\b(?:{pat})\b", low)
        if m and not (allowed & keys):
            return f"mentions '{m.group(0)}' but that feature is not in the chart"
    return None


def _is_year(token):
    return re.fullmatch(r"20(?:1[89]|2[0-5])", token) is not None


def claim_problem(text, spec):
    """None if every 'highest / lowest' claim is true for the chart data, else a reason.
    A claim without a number cannot be checked, so it is rejected too."""
    m = VAGUE_RE.search(text)
    if m:
        return f"uses the vague word '{m.group(0)}'"
    pools = {}
    for met in spec["metrics"]:
        vals = [v for series in spec["series"][met["key"]].values()
                for v in series if v is not None]
        pools[met["key"]] = (UNIT_TOL.get(met["unit"], 0.051), vals)
    for sm in SUPERLATIVE_RE.finditer(text):
        word = sm.group(1).lower()
        window = text[sm.end(): sm.end() + 90]
        x = None
        for tok in NUM_TOKEN_RE.findall(window):
            if _is_year(tok):
                continue
            x = float(tok.replace(",", ""))
            break
        if x is None:
            return f"says '{word}' without a number that can be checked"
        is_low = word in LOW_WORDS
        matched = False
        for tol, vals in pools.values():
            if not any(abs(x - v) <= tol for v in vals):
                continue
            matched = True
            extreme = min(vals) if is_low else max(vals)
            if abs(x - extreme) <= tol:
                break
        else:
            if not matched:
                return f"the number {x:g} after '{word}' is not a value in the chart"
            return (f"'{word}' is wrong: {x:g} is not the "
                    f"{'lowest' if is_low else 'highest'} value in the chart")
    return None


def fmt_num(v, unit):
    if v is None:
        return "N/A"
    if unit in ("%", "USD per share"):
        return f"{v:.2f}"
    if unit == "millions of shares":
        return f"{v:.0f}"
    return f"{v:.1f}"


def caption_prompt(question, spec):
    lines = ["FEATURES SHOWN: " + ", ".join(m["label"] for m in spec["metrics"]), "", "TABLE:"]
    for m in spec["metrics"]:
        lines.append(f"{m['label']} ({m['unit']}):")
        for t, vals in spec["series"][m["key"]].items():
            pairs = ", ".join(f"FY{y}={fmt_num(v, m['unit'])}"
                              for y, v in zip(spec["years"], vals))
            lines.append(f"  {t}: {pairs}")
    lines += ["", f"QUESTION: {question}"]
    return "\n".join(lines)


def fallback_caption(spec):
    labels = ", ".join(m["label"] for m in spec["metrics"])
    tickers = ", ".join(spec["companies"])
    y0, y1 = spec["years"][0], spec["years"][-1]
    period = f"FY{y0}" if y0 == y1 else f"FY{y0} to FY{y1}"
    return (f"{labels} for {tickers}, {period}. "
            "The chart and table below show the values from the database.")


def make_caption(question, spec):
    """Returns (caption, source, notes). The model writes the sentence; if it fails,
    invents numbers, makes a false highest/lowest claim, or writes something that is
    not a clean sentence, the program writes the caption instead."""
    user = caption_prompt(question, spec)
    try:
        text = call_ollama(CAPTION_SYSTEM, user)
    except OllamaError:
        return (fallback_caption(spec), "program",
                ["The language model is not reachable: the caption was written by the program."])
    text = " ".join(text.split()).strip("\"'\u201c\u201d")
    keys = [m["key"] for m in spec["metrics"]]
    reason = caption_problem(text, keys) or claim_problem(text, spec)
    if not reason:
        bad = ungrounded_numbers(text, user)
        if bad:
            reason = f"numbers not in the data: {bad}"
    if reason:
        return (fallback_caption(spec), "program",
                [f"The model's sentence was rejected ({reason}): "
                 "the caption was written by the program."])
    return text, "model", []


def filing_sources(tickers, y0, y1, limit=12):
    with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
        rows = conn.execute(
            "SELECT ticker, fiscal_year, url FROM filings "
            "WHERE ticker = ANY(%s) AND fiscal_year BETWEEN %s AND %s "
            "ORDER BY ticker, fiscal_year LIMIT %s", (tickers, y0, y1, limit)).fetchall()
    return [{"type": "data", "label": f"financial_facts {r['ticker']} FY{r['fiscal_year']}",
             "url": r["url"]} for r in rows]


def empty_answer(q, kind, answer, tickers=None, years=None, notes=None):
    return {"question": q, "answer": answer, "kind": kind, "chart": None,
            "detected": {"tickers": tickers or [], "years": years or []},
            "notes": notes or [], "quality_problems": [], "rows": [], "changes": [],
            "passages": [], "sources": []}


def out_of_range_answer(q, bad_years):
    lo, hi = min(settings.FISCAL_YEARS), max(settings.FISCAL_YEARS)
    ys = ", ".join(str(y) for y in bad_years)
    return empty_answer(
        q, "out_of_range",
        f"The data covers fiscal years {lo} to {hi} only, so {ys} is not available.",
        notes=[f"Years outside {lo}-{hi}: {bad_years}"])


def chart_answer(q, intent):
    if intent.get("unsupported"):
        return empty_answer(q, "chart_unsupported", UNSUPPORTED_MSG)
    spec = build_compare(intent["tickers"], intent["metrics"], intent["y0"], intent["y1"])
    spec["mode"] = intent["mode"]
    caption, source, extra = make_caption(q, spec)
    res = empty_answer(q, "chart", caption, intent["tickers"],
                       list(range(intent["y0"], intent["y1"] + 1)),
                       intent["notes"] + extra)
    res["chart"] = spec
    res["caption_source"] = source
    res["sources"] = filing_sources(intent["tickers"], intent["y0"], intent["y1"])
    return res


# ------------------------------------------------------------ startup
@asynccontextmanager
async def lifespan(app):
    print("Startup: loading embedding model (once) ...")
    search_mod.get_model()
    try:
        n = search_mod.get_collection().count()
        print(f"Startup: Chroma collection 'filings' has {n:,} chunks")
    except Exception as e:          # do not crash: /health will report it
        print(f"Startup WARNING: Chroma not ready: {e}")
    print("Startup: ready")
    yield


app = FastAPI(title="MarketLens API", version="2.3", lifespan=lifespan)


# ------------------------------------------------------------ errors -> clear JSON
@app.exception_handler(OllamaError)
async def ollama_down(request, exc):
    return JSONResponse(status_code=503, content={
        "error": "llm_unavailable",
        "detail": "The language model (Ollama) is not reachable. "
                  "Start Ollama and check: ollama list"})


@app.exception_handler(psycopg.Error)
async def db_down(request, exc):
    return JSONResponse(status_code=503, content={
        "error": "database_unavailable",
        "detail": "PostgreSQL is not reachable or the query failed. "
                  "Check that the PostgreSQL service is running and DATABASE_URL in .env is right."})


@app.exception_handler(RuntimeError)
async def vectors_missing(request, exc):
    return JSONResponse(status_code=503, content={
        "error": "vector_store_unavailable", "detail": str(exc)})


@app.exception_handler(Exception)
async def unexpected(request, exc):
    print(f"Unexpected error on {request.url.path}: {type(exc).__name__}: {exc}")
    return JSONResponse(status_code=500, content={
        "error": "internal_error",
        "detail": "Unexpected server error. See the uvicorn terminal for details."})


# ------------------------------------------------------------ endpoints
@app.get("/health")
def health():
    checks = {}
    try:
        with psycopg.connect(settings.DATABASE_URL, connect_timeout=3) as conn:
            n = conn.execute("SELECT count(*) FROM financial_facts").fetchone()[0]
        checks["postgres"] = {"ok": n > 0, "detail": f"{n} rows in financial_facts"}
    except Exception as e:
        checks["postgres"] = {"ok": False, "detail": type(e).__name__}
    try:
        n = search_mod.get_collection().count()
        checks["chroma"] = {"ok": n > 0, "detail": f"{n} chunks"}
    except Exception as e:
        checks["chroma"] = {"ok": False, "detail": str(e)[:120]}
    try:
        r = requests.get(settings.OLLAMA_URL + "/api/tags", timeout=3)
        names = [m["name"] for m in r.json().get("models", [])]
        has = any(n.startswith(settings.OLLAMA_MODEL) for n in names)
        checks["ollama"] = {"ok": has, "detail": f"model {settings.OLLAMA_MODEL} "
                                                 + ("available" if has else "NOT pulled")}
    except Exception as e:
        checks["ollama"] = {"ok": False, "detail": type(e).__name__}
    checks["embedding_model"] = {"ok": search_mod._model is not None,
                                 "detail": search_mod.EMBED_MODEL}
    status = "ok" if all(c["ok"] for c in checks.values()) else "degraded"
    return {"status": status, "checks": checks}


@app.get("/companies")
def companies():
    with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
        rows = conn.execute(
            "SELECT c.ticker, c.name, c.cik, min(f.fiscal_year) AS first_year, "
            "max(f.fiscal_year) AS last_year, count(*) AS years "
            "FROM companies c JOIN financial_facts f ON f.ticker = c.ticker "
            "GROUP BY c.ticker, c.name, c.cik ORDER BY c.ticker").fetchall()
    return {"companies": [clean_row(r) for r in rows]}


@app.get("/financials/{ticker}")
def financials(ticker: str):
    t = ticker.upper()
    if t not in settings.TICKERS:
        raise HTTPException(status_code=404,
                            detail=f"Unknown ticker '{ticker}'. Use one of: {settings.TICKERS}")
    with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
        rows = conn.execute(
            "SELECT f.fiscal_year, f.period_end, " + ", ".join(f"f.{c}" for c in FIN_COLS)
            + ", c.name AS company FROM financial_facts f "
              "JOIN companies c ON c.ticker = f.ticker "
              "WHERE f.ticker = %s ORDER BY f.fiscal_year", (t,)).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail=f"No financial data for {t}")
    return {"ticker": t, "company": rows[0]["company"], "units": UNITS,
            "rows": [{k: clean(v) for k, v in r.items() if k != "company"} for r in rows]}


@app.get("/compare")
def compare(tickers: str, metrics: str,
            from_year: int = Query(2018, alias="from"),
            to_year: int = Query(2025, alias="to")):
    """Example: /compare?tickers=AAPL,MSFT&metrics=revenue,net_margin&from=2020&to=2024"""
    ts, ms = parse_tickers(tickers), parse_metrics(metrics)
    check_years(from_year, to_year)
    return build_compare(ts, ms, from_year, to_year)


@app.get("/rankings")
def rankings(year: int, metric: str = "revenue"):
    """All 7 companies in one fiscal year. rank 1 = highest value
    (lowest for metrics where lower is better)."""
    check_years(year, year)
    if metric not in METRICS:
        raise HTTPException(422, f"Unknown metric '{metric}'. Use: {list(METRICS)}")
    by = load_rows(settings.TICKERS, year - 1, year)
    cols = {m: {t: metric_value(m, by.get((t, year)), by.get((t, year - 1)))
                for t in settings.TICKERS} for m in METRICS}
    ranks = {}
    for m, vals in cols.items():
        low = METRICS[m].get("lower_is_better", False)
        order = sorted((t for t, v in vals.items() if v is not None),
                       key=lambda t: vals[t], reverse=not low)
        ranks[m] = {t: i + 1 for i, t in enumerate(order)}
    names = {t: next((r["company"] for (tt, _), r in by.items() if tt == t), t)
             for t in settings.TICKERS}
    ranking = sorted(
        ({"ticker": t, "company": names[t], "value": cols[metric][t],
          "rank": ranks[metric].get(t)} for t in settings.TICKERS),
        key=lambda x: (x["rank"] is None, x["rank"] or 0))
    table = [{"ticker": t, "company": names[t],
              "values": {m: {"value": cols[m][t], "rank": ranks[m].get(t)} for m in METRICS}}
             for t in settings.TICKERS]
    return {"year": year, "metric": METRICS[metric], "ranking": ranking,
            "metrics": list(METRICS.values()), "table": table}


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@app.post("/ask")
def ask_endpoint(body: AskIn):
    # plain "def" (not async): FastAPI runs it in a worker thread, so the slow
    # Ollama call does not block other requests.
    q = body.question.strip()
    if len(q) < 3:
        raise HTTPException(status_code=422, detail="Question is too short.")

    years, bad_years = detect_years(q)
    if bad_years and not years:              # only years we do not have: no LLM call
        return out_of_range_answer(q, bad_years)

    intent = detect_chart(q)                 # chart question? (no database, no LLM)
    if intent is not None:
        return chart_answer(q, intent)

    res = ask(q)
    rows = [clean_row(r) for r in res["rows"]]
    seen, sources = set(), []
    for r in rows:
        if r["url"] not in seen:
            seen.add(r["url"])
            sources.append({"type": "data", "label": f"financial_facts {r['ticker']} FY{r['fiscal_year']}",
                            "url": r["url"]})
    passages = [{"ref": f"P{i}", **h} for i, h in enumerate(res["passages"], 1)]
    return {
        "question": res["question"], "answer": res["answer"], "kind": res["kind"],
        "chart": None,
        "detected": {"tickers": res["tickers"], "years": res["years"]},
        "notes": res["notes"], "quality_problems": res["problems"],
        "rows": rows, "changes": res["changes"],
        "passages": passages, "sources": sources,
    }


# ------------------------------------------------------------ frontend
@app.get("/", include_in_schema=False)
def home():
    index = STATIC_DIR / "index.html"
    if index.exists():
        return FileResponse(index)
    return {"message": "MarketLens API is running. static/index.html not found. See /docs"}


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")