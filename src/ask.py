"""Phase 5: the chatbot logic (RAG).
question -> detect company/year -> numbers from PostgreSQL + passages from Chroma
         -> one strict prompt -> Ollama -> answer + data + sources.
The LLM never touches a database: this program fetches everything.

CLI:  python src\\ask.py "What was Apple's revenue in fiscal 2022?"
      python src\\ask.py            (interactive: type questions, empty line to quit)"""
import itertools
import re
import sys
from pathlib import Path

import psycopg
import requests
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings
from search import search

REFUSAL = "The provided data does not say."
MAX_PASSAGES = 6
MAX_PASSAGES_NUMERIC = 2   # numeric questions need almost no text

ALIASES = {
    "AAPL": ["apple", "aapl"],
    "MSFT": ["microsoft", "msft"],
    "GOOGL": ["alphabet", "google", "googl"],
    "AMZN": ["amazon", "amzn"],
    "META": ["meta", "facebook"],
    "NVDA": ["nvidia", "nvda"],
    "TSLA": ["tesla", "tsla"],
}
ALIAS_RES = {t: re.compile(r"\b(?:" + "|".join(a) + r")\b", re.IGNORECASE)
             for t, a in ALIASES.items()}
# words used in the answer to mention a company (for the coverage check)
MENTION_RES = {
    "AAPL": re.compile(r"apple|aapl", re.I),
    "MSFT": re.compile(r"microsoft|msft", re.I),
    "GOOGL": re.compile(r"alphabet|google|googl", re.I),
    "AMZN": re.compile(r"amazon|amzn", re.I),
    "META": re.compile(r"meta|facebook", re.I),
    "NVDA": re.compile(r"nvidia|nvda", re.I),
    "TSLA": re.compile(r"tesla|tsla", re.I),
}
RANGE_RE = re.compile(
    r"\b(20\d\d)\s*(?:to|through|until|-|\u2013)\s*(?:fy\s*|fiscal\s*(?:year\s*)?)?(20\d\d)\b",
    re.IGNORECASE)
YEAR_RE = re.compile(r"\b(20\d\d)\b")

# A question is "numeric" if it asks about a number we keep in PostgreSQL.
NUMERIC_RE = re.compile(
    r"\b(revenue|sales|net income|profit|earnings|income|eps|per share|assets|"
    r"liabilities|equity|cash|shares outstanding|growth|grow|change[d]?|increase[d]?|"
    r"decrease[d]?|compare|how much|how many)\b", re.IGNORECASE)
# ... but if it also asks WHY/risks/strategy, passages are needed.
TEXT_RE = re.compile(
    r"\b(risk|why|strategy|competition|compete|describe|explain|business|segment|"
    r"product|supply chain|regulation|legal|opportunit|challenge|driver|reason)\w*",
    re.IGNORECASE)

MONEY_COLS = ["revenue", "net_income", "operating_income", "total_assets",
              "total_liabilities", "stockholders_equity", "cash"]
ALL_COLS = MONEY_COLS + ["eps_basic", "eps_diluted", "shares_outstanding"]


class OllamaError(Exception):
    pass


# ------------------------------------------------------------ detection
def detect_companies(question):
    return [t for t in settings.TICKERS if ALIAS_RES[t].search(question)]


def detect_years(question):
    """Return (valid_years, unsupported_years). Ranges like '2020 to 2023' are expanded."""
    years = set()
    for a, b in RANGE_RE.findall(question):
        a, b = int(a), int(b)
        if a <= b and b - a <= 10:
            years.update(range(a, b + 1))
    years.update(int(y) for y in YEAR_RE.findall(question))
    ok = sorted(y for y in years if y in settings.FISCAL_YEARS)
    bad = sorted(y for y in years if y not in settings.FISCAL_YEARS)
    return ok, bad


def question_kind(question):
    """'numeric' = answer lives in the PostgreSQL table; 'text' = needs 10-K passages."""
    if NUMERIC_RE.search(question) and not TEXT_RE.search(question):
        return "numeric"
    return "text"


# ------------------------------------------------------------ database
def fetch_rows(tickers, years):
    with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT f.*, c.name AS company, fi.url, fi.accession "
            "FROM financial_facts f "
            "JOIN companies c ON c.ticker = f.ticker "
            "JOIN filings fi ON fi.ticker = f.ticker AND fi.fiscal_year = f.fiscal_year "
            "WHERE f.ticker = ANY(%s) AND f.fiscal_year = ANY(%s) "
            "ORDER BY f.ticker, f.fiscal_year", (tickers, years)).fetchall()


def fmt(col, v):
    if v is None:
        return "N/A"
    if col.startswith("eps"):
        return f"{float(v):.2f}"
    return f"{int(v) / 1e6:,.0f}"          # USD millions / shares in millions


def row_line(r):
    vals = "; ".join(f"{c}={fmt(c, r[c])}" for c in ALL_COLS)
    return (f"{r['ticker']} FY{r['fiscal_year']} ({r['company']}, period end "
            f"{r['period_end']}): {vals}")


def change_lines(rows):
    """Year-over-year change, computed HERE (the small model must not do arithmetic)."""
    out = []
    by = {(r["ticker"], r["fiscal_year"]): r for r in rows}
    for (t, y), r in sorted(by.items()):
        p = by.get((t, y - 1))
        if not p:
            continue
        for col in ("revenue", "net_income"):
            a, b = p[col], r[col]
            if a and b is not None and a > 0:
                out.append(f"{t} {col} change FY{y - 1} -> FY{y}: {(b / a - 1) * 100:+.1f}% "
                           f"(from {fmt(col, a)} to {fmt(col, b)})")
    return out


# ------------------------------------------------------------ passages
def fetch_passages(question, tickers, years, limit):
    if tickers:
        combos = list(itertools.product(tickers, years or [None]))
        note = ""
        if len(combos) > limit:
            combos = sorted(combos, key=lambda c: (c[1] or 0))[-limit:]
            note = f"(searched only {limit} company/year combinations)"
        n = max(1, limit // len(combos))
        hits = []
        for t, y in combos:
            hits += search(question, n_results=n, ticker=t, fiscal_year=y)
        return hits, note
    flt = {"fiscal_year": years[0]} if len(years) == 1 else {}
    return search(question, n_results=min(5, limit), **flt), ""


# ------------------------------------------------------------ prompt + LLM
SYSTEM_NUMERIC = f"""You answer questions about SEC 10-K financial numbers.
Use ONLY the DATA lines and COMPUTED CHANGES in the user message.
RULES:
1. Write a short factual answer (1 to 3 sentences) that contains the actual numbers.
2. Name each company and fiscal year you talk about, and give the numbers for each.
3. Copy numbers exactly as written in DATA. Never calculate, round or convert. Values are USD millions, except eps (USD per share) and shares_outstanding (millions).
4. If the requested number is N/A or not in DATA, reply with exactly: {REFUSAL}
5. fiscal_year is the year of the period END date (NVIDIA FY2025 ended January 2025).
6. eps and shares_outstanding are as reported each year and NOT adjusted for stock splits; if you compare them across years, say so.
7. Do not write source tags, brackets, or the words DATA or PASSAGE in your answer.

EXAMPLE
DATA: ACME FY2020 (Acme Corp): revenue=1,000; net_income=100
QUESTION: What was Acme's revenue in fiscal 2020?
ANSWER: Acme Corp's revenue in fiscal year 2020 was $1,000 million."""

SYSTEM_TEXT = f"""You answer questions about SEC 10-K filings of seven companies.
Use ONLY the DATA lines and the PASSAGES in the user message.
RULES:
1. Write a complete answer in at most 5 sentences. List the concrete points that the PASSAGES make (for example every risk they mention), not just the first one.
2. After a statement, cite its source in square brackets, like [P2] or [DATA].
3. If the answer is not in DATA or PASSAGES, reply with exactly this sentence and nothing else: {REFUSAL}
4. Copy numbers exactly as written. Never calculate, round or convert units. DATA values are USD millions, except eps (USD per share) and shares_outstanding (millions).
5. fiscal_year is the year of the period END date (NVIDIA FY2025 ended January 2025).
6. Do not use outside knowledge. Do not guess."""


def build_user_prompt(question, rows, changes, passages):
    parts = ["DATA (from PostgreSQL, USD millions unless stated):"]
    parts += [row_line(r) for r in rows] or ["(no rows)"]
    if changes:
        parts += ["", "COMPUTED CHANGES:"] + changes
    if passages:
        parts += ["", "PASSAGES (from 10-K filings):"]
        for i, h in enumerate(passages, 1):
            parts.append(f"[P{i}] {h['ticker']} FY{h['fiscal_year']} {h['section']}:\n{h['text']}")
    parts += ["", f"QUESTION: {question}"]
    return "\n".join(parts)


def call_ollama(system, user):
    payload = {"model": settings.OLLAMA_MODEL, "stream": False,
               "options": {"temperature": 0, "num_ctx": 8192},
               "messages": [{"role": "system", "content": system},
                            {"role": "user", "content": user}]}
    try:
        r = requests.post(f"{settings.OLLAMA_URL}/api/chat", json=payload, timeout=600)
    except requests.RequestException as e:
        raise OllamaError(f"Cannot reach Ollama at {settings.OLLAMA_URL}: {e}") from e
    if r.status_code != 200:
        raise OllamaError(f"Ollama returned HTTP {r.status_code}: {r.text[:200]}")
    return r.json()["message"]["content"].strip()


def clean_answer(text):
    """If the model refuses in its own words, normalise to the exact sentence."""
    low = text.lower()
    if "does not say" in low and len(text) < 120:
        return REFUSAL
    return text


# ------------------------------------------------------------ number check
NUM_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?!-[KQ]\b)")


def numbers_in(text):
    out = set()
    for m in NUM_RE.finditer(text):
        try:
            out.add(float(m.group(0).rstrip(",").replace(",", "")))
        except ValueError:
            pass
    return out


def is_grounded(x, ctx):
    if x == int(x) and (x < 10 or 2000 <= x <= 2030):
        return True                                   # list numbers, years
    for c in ctx:
        if abs(x - c) <= 1e-4 * max(1.0, abs(c)):
            return True
        if c and abs(x * 1000 - c) / abs(c) <= 0.006:  # "394.3 billion" vs 394,328 million
            return True
    return False


def ungrounded_numbers(answer, context_text):
    ctx = numbers_in(context_text)
    return sorted(x for x in numbers_in(answer) if not is_grounded(x, ctx))


# ------------------------------------------------------------ answer quality check
TAG_ONLY_RE = re.compile(r"[\[\]\s,;.:PDATApassage0-9]*", re.IGNORECASE)


def quality_problems(answer, kind, tickers, years, user_prompt):
    """Return a list of problems (empty list = the answer looks complete)."""
    if answer == REFUSAL:
        return []
    problems = []
    body = re.sub(r"\[[^\]]*\]", "", answer)
    body = re.sub(r"\b(DATA|PASSAGES?)\b", "", body, flags=re.IGNORECASE).strip()
    if len(body) < 40:
        problems.append("answer is only source tags or too short")
    if kind == "numeric":
        nums = [x for x in numbers_in(answer) if not (x == int(x) and 2000 <= x <= 2030)]
        if not nums:
            problems.append("numeric question but the answer contains no number")
        for t in tickers:
            if not MENTION_RES[t].search(answer):
                problems.append(f"company {t} is not mentioned in the answer")
        for y in years:
            if not re.search(rf"(?<!\d){y}(?!\d)", answer):
                problems.append(f"year {y} is not mentioned in the answer")
    bad = ungrounded_numbers(answer, user_prompt)
    if bad:
        problems.append(f"ungrounded numbers: {bad}")
    return problems


# ------------------------------------------------------------ main function
def ask(question):
    tickers = detect_companies(question)
    years, bad_years = detect_years(question)
    kind = question_kind(question)
    notes = []
    if bad_years:
        notes.append(f"years outside 2018-2025 are not in the data: {bad_years}")
    if tickers:
        data_tickers, data_years = tickers, (years or settings.FISCAL_YEARS)
    else:
        data_tickers = settings.TICKERS
        data_years = years or [max(settings.FISCAL_YEARS)]
        notes.append("no company detected: using all companies, "
                     f"fiscal year(s) {data_years}")
    notes.append(f"question type: {kind}")
    rows = fetch_rows(data_tickers, data_years)
    changes = change_lines(rows)
    limit = MAX_PASSAGES_NUMERIC if kind == "numeric" else MAX_PASSAGES
    passages, pnote = ([], "") if (kind == "numeric" and tickers) \
        else fetch_passages(question, tickers, years, limit)
    if pnote:
        notes.append(pnote)
    system = SYSTEM_NUMERIC if kind == "numeric" else SYSTEM_TEXT
    user = build_user_prompt(question, rows, changes, passages)

    answer = clean_answer(call_ollama(system, user))
    problems = quality_problems(answer, kind, tickers, years, user)
    if problems and answer != REFUSAL:
        retry_user = (user + "\n\nYour previous answer was rejected because: "
                      + "; ".join(problems) + ".\nWrite the answer again. "
                      "Include the actual numbers and name every company and fiscal year asked about.")
        answer2 = clean_answer(call_ollama(system, retry_user))
        problems2 = quality_problems(answer2, kind, tickers, years, user)
        if len(problems2) <= len(problems):
            answer, problems = answer2, problems2
            notes.append("answer was regenerated once (first answer had problems)")
    return {"question": question, "kind": kind, "tickers": tickers, "years": years,
            "notes": notes, "rows": rows, "changes": changes, "passages": passages,
            "answer": answer, "problems": problems,
            "ungrounded": [p for p in problems if p.startswith("ungrounded")]}


def print_result(res):
    print("=" * 78)
    print("QUESTION:", res["question"])
    print(f"Detected company: {res['tickers'] or 'none'} | year: {res['years'] or 'none'}")
    for n in res["notes"]:
        print("NOTE:", n)

    print("\nDATABASE ROWS used (USD millions; EPS in USD; shares in millions):")
    cols = ["revenue", "net_income", "total_assets", "total_liabilities",
            "stockholders_equity", "operating_income", "eps_basic", "eps_diluted",
            "shares_outstanding", "cash"]
    short = ["revenue", "net_inc", "assets", "liabil", "equity", "op_inc",
             "eps_b", "eps_d", "shares", "cash"]
    print(f"{'row':<11}" + "".join(f"{s:>10}" for s in short))
    for r in res["rows"][:24]:
        print(f"{r['ticker'] + ' FY' + str(r['fiscal_year']):<11}"
              + "".join(f"{fmt(c, r[c]):>10}" for c in cols))
    if len(res["rows"]) > 24:
        print(f"... {len(res['rows']) - 24} more rows (all were sent to the model)")
    for c in res["changes"][:8]:
        print("  computed:", c)

    print("\nANSWER:")
    print(res["answer"])
    if res["answer"] == REFUSAL:
        print("\nQUALITY CHECK: refusal sentence (no numbers)")
    elif res["problems"]:
        print("\nQUALITY CHECK: PROBLEMS: " + "; ".join(res["problems"]))
    else:
        print("\nQUALITY CHECK: OK (numbers found in data, companies and years covered)")

    print("\nSOURCES:")
    seen = set()
    for r in res["rows"]:
        if r["url"] not in seen and len(seen) < 6:
            seen.add(r["url"])
            print(f"  [DATA] financial_facts {r['ticker']} FY{r['fiscal_year']} -> {r['url']}")
    for i, h in enumerate(res["passages"], 1):
        prev = h["text"][:90].replace("\n", " ")
        print(f"  [P{i}] {h['ticker']} FY{h['fiscal_year']} {h['section']} "
              f"chunk#{h['chunk_index']} score={h['score']}: {prev}...")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) > 1:
        questions = [" ".join(sys.argv[1:])]
    else:
        questions = iter(lambda: input("\nQuestion (empty = quit): ").strip(), "")
    for q in questions:
        try:
            print_result(ask(q))
        except OllamaError as e:
            print("ERROR:", e)
            print("Is Ollama running? Try:  ollama list")
            break


if __name__ == "__main__":
    main()