# MarketLens

A local web app that answers questions about 7 big tech companies
(AAPL, MSFT, GOOGL, AMZN, META, NVDA, TSLA), fiscal years 2018-2025,
using SEC EDGAR 10-K filings. Everything runs on your own computer:
no API keys, no paid services, no internet needed after setup.

**Pages:** Dashboard, AI Assistant (text answers and charts), Compare, Rankings.

**Live demo:** https://eli-tak.github.io/MarketLens/demo/

The demo runs in the browser with no server. Dashboard, Compare and Rankings use the real data.
The AI Assistant shows recorded answers; free questions work only in the full app (see Quick start).
You can also download this repository (Code, Download ZIP) and open `demo/index.html`.

## Quick start

Requirements: Windows, Python 3.12, PostgreSQL 18, [Ollama](https://ollama.com) with
`llama3.2` pulled (`ollama pull llama3.2`). Internet is needed only for steps 4, 5 and 8.

```powershell
# 1. virtual environment and libraries
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. settings: copy the example and write your real values (the password goes ONLY here)
copy .env.example .env

# 3. create an empty PostgreSQL database named in DATABASE_URL (e.g. marketlens_tak), then:
python src\check_setup.py

# 4. download from the SEC (about 5 minutes, safe to re-run)
python src\ingest_edgar.py
python src\download_10k_html.py
python src\verify_phase2.py

# 5. structured numbers -> PostgreSQL
python src\load_to_postgres.py
python src\verify_phase3.py

# 6. text -> Chroma (about 15 minutes on CPU; the first run downloads a 90 MB model)
python src\build_vectors.py
python src\verify_phase4.py

# 7. Plotly for offline charts
mkdir static
Invoke-WebRequest -Uri "https://cdn.plot.ly/plotly-2.35.2.min.js" -OutFile "static\plotly.min.js"

# 8. run the app, then open http://127.0.0.1:8000
uvicorn api:app --app-dir src --port 8000
```

`.env` keys: `SEC_USER_AGENT` (your name and a real email: the SEC requires it),
`DATABASE_URL`, `OLLAMA_URL` (default `http://localhost:11434`), `OLLAMA_MODEL` (default `llama3.2`).

## Architecture

```
 SEC EDGAR ──► PostgreSQL (wide table, 1 row per company per year) ──┐
 10-K .htm ──► Chroma "filings" (Items 1, 1A, 7 as chunks)       ────┤
                                                                     ▼
 Browser ◄──► FastAPI (api.py) ──► ask.py ──► ONE prompt ──► Ollama (llama3.2)
```

- The chatbot program sits in the middle. It fetches numbers from PostgreSQL and passages
  from Chroma, builds one prompt and sends it to Ollama. **The LLM never touches a database.**
- Percent changes, margins, growth and ratios are calculated by the program, not by the model.
- Numeric questions get the database table only. Text questions also get 10-K passages.
- If the answer is not in the data, the model must reply exactly:
  `The provided data does not say.`
- Chart questions (words like chart, plot, graph) are drawn from database values.
  The model writes only a one-sentence caption. The program rejects the sentence and writes its own
  if it is not a clean sentence, contains numbers that are not in the data, makes a false
  "highest" or "lowest" claim, or mentions a feature that is not in the chart.

### API

| Endpoint | Purpose |
|---|---|
| `GET /health` | status of PostgreSQL, Chroma, Ollama and the embedding model |
| `GET /companies` | the 7 companies and their years |
| `GET /financials/{ticker}` | all financial rows of one company |
| `GET /compare?tickers=..&metrics=..&from=..&to=..` | series for the Compare page |
| `GET /rankings?year=..&metric=..` | all 7 companies ranked in one year |
| `POST /ask` | question in, answer + data used + passages + sources (+ chart) out |

Errors: `503` with a clear message when Ollama, PostgreSQL or Chroma is not reachable,
`422` for invalid input, `500` for unexpected errors. Interactive docs: `/docs`.

## Data rules

These rules come from mistakes in an earlier attempt. Each one has a test in `tests/`.

1. **`fiscal_year` is the year of the period END date**, never the SEC `fy` field
   (one 10-K contains 3 years that all carry the same `fy`). NVIDIA FY2025 ended in January 2025.
2. **Income-statement items use annual periods only** (350-380 days).
3. **Revenue tag priority:** `RevenueFromContractWithCustomerExcludingAssessedTax`, then `Revenues`.
   (Some years of GOOGL, NVDA and TSLA only have the second tag. Both tags agreed within 0.5% in every year.)
4. **Section extraction:** a real heading has its title on the same line (`ITEM 1A. RISK FACTORS`),
   or the title is on the next line (older filings; the two lines are joined).
   Bare running headers such as `Item 1A` or `PART I Item 1A` never start or end a section.
   The last valid start is used because the table of contents also contains the headings.
   A section shorter than 8,000 characters gives a warning. A missing section is reported as `NOT FOUND`.
5. **Every phase has a data check**, not just "ran without errors" (`src/verify_phase*.py`).

Other data notes:

- Money columns are stored in US dollars. The chat and the pages show USD millions or billions.
- **Amazon** has no `Liabilities` tag: total liabilities = liabilities and equity - equity (calculated).
- **Meta** shares come from the 10-K cover page text (Class A + Class B).
- **Alphabet** shares come from the balance sheet date (sum of all classes), so they differ slightly
  from the cover page.
- **EPS and shares are as reported in each year's 10-K and are NOT adjusted for stock splits.**
  Do not compare them across years or companies (for example AAPL 4-for-1 in 2020,
  GOOGL and AMZN 20-for-1 in 2022, NVDA 10-for-1 in 2024).
- Chunks: about 1,000 characters, 200 overlap, split on paragraphs (`src/sections.py`).
  Chunk ids are `ticker_year_section_index`, so re-running never creates duplicates.
- Expected sizes: 56 filings, 56 rows in `financial_facts`, 13,888 chunks.

## Project layout

```
config/settings.py         settings read from .env
db/schema.sql              companies, filings, financial_facts
src/sec_client.py          SEC client: User-Agent, max 8 requests/s, retries
src/ingest_edgar.py        companyfacts, submissions, 10-K index
src/download_10k_html.py   the 56 10-K .htm files
src/load_to_postgres.py    numbers -> PostgreSQL (upsert, safe to re-run)
src/sections.py            HTML -> sections -> chunks
src/build_vectors.py       chunks -> embeddings -> Chroma
src/search.py              vector search (model and client loaded once)
src/ask.py                 the chatbot logic (RAG)
src/chart_intent.py        detects chart questions
src/api.py                 FastAPI backend, chart captions and their checks
static/index.html          the web app (4 pages), static/plotly.min.js
src/verify_phase*.py       data checks for each phase
src/show_section.py        prints the start and end of one extracted section
src/check_*.py, inspect_db.py, compare_with_10k.py, debug_headings.py   diagnostic tools
tests/                     pytest tests
```

## Testing

```powershell
python -m pytest -v              # unit tests + integration tests (need PostgreSQL)
python -m pytest -m "not integration"
python src\verify_phase6.py      # API with real Ollama (a few minutes)
python src\verify_phase7.py      # Compare, Rankings, charts
python src\verify_phase8.py      # error handling and caption quality
```

Integration tests are skipped automatically if PostgreSQL is not available.
Offline use was tested by disconnecting the internet: all pages, charts and AI answers worked.

## Limitations

- `llama3.2` is a small 3B model. Short numeric answers are reliable because the program
  supplies the numbers. Long text answers (for example a list of risks) can be incomplete,
  can include loosely related points, and its `[P1]` citations may not be exact.
  Read the passages shown under the answer.
- Chart captions: the chart and its table always come from the database. The one-sentence caption
  is written by the model, and the program rejects it (and writes its own) if it contains numbers
  that are not in the data, a false "highest" or "lowest" claim, a claim it cannot check, vague words
  such as "fluctuated", or a feature that is not in the chart. Other kinds of claims
  (for example "rose" or "fell") are not checked: use the table below the chart as the source of truth.
- Chart and company/year detection use keywords. An unusual phrasing is answered as a normal text question.
- Only Items 1, 1A and 7 are searched, not the notes to the financial statements.
- Section extraction: all 168 sections (56 filings x 3) were found and their sizes were checked.
  The start and end of only a few sections were read by eye (`python src\show_section.py TICKER YEAR item_1`
  prints them). A future 10-K with a new layout may give a `NOT FOUND` warning in `build_vectors.py`.
- The data stops at fiscal year 2025. This is a learning project, not investment advice.

## Troubleshooting

| Problem | What to do |
|---|---|
| `ExecutionPolicy` error when activating venv | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| SEC returns 403 or 429 | check `SEC_USER_AGENT` in `.env`; re-run, finished files are skipped |
| `Ollama ... not reachable` (503) | start Ollama; check `ollama list` shows `llama3.2` |
| `database_unavailable` (503) | start the PostgreSQL service; check `DATABASE_URL` |
| `Chroma collection 'filings' not found` | run `python src\build_vectors.py` |
| Embedding model not found while offline | run `python src\build_vectors.py` once with internet, or remove the two `*_OFFLINE` lines at the top of `src/api.py` for the first start |
| Charts do not appear | check `static\plotly.min.js` exists (about 4.5 MB) |
| Page shows "Server not reachable" | `uvicorn` is not running |
