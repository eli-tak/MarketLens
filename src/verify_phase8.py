"""Phase 8 gate: error handling and caption quality with the REAL Ollama, README check."""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from config import settings
import api

ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")


with TestClient(api.app) as c:
    # ---- year outside the data: clear message, no LLM, no rows
    r = c.post("/ask", json={"question": "What was Apple's revenue in 2026?"})
    j = r.json()
    print("   answer:", j.get("answer"))
    check("year 2026 -> clear message, no rows",
          r.status_code == 200 and j.get("kind") == "out_of_range" and not j.get("rows")
          and "2018" in j.get("answer", "") and "2025" in j.get("answer", ""))

    # ---- chart captions with the real model (each one is checked, not just printed)
    cases = [("Plot Apple and Microsoft revenue from 2020 to 2024", ["revenue"]),
             ("Chart the net margin of all companies in 2024", ["net_margin"]),
             ("Show revenue growth for Tesla as a chart", ["revenue_growth"]),
             ("Plot net income and cash of Amazon", ["net_income", "cash"]),
             ("Chart the net margin of all companies in 2023", ["net_margin"])]
    for q, keys in cases:
        r = c.post("/ask", json={"question": q})
        j = r.json()
        print(f"   caption ({j.get('caption_source')}): {j.get('answer')}")
        for n in j.get("notes", []):
            print("   note:", n)
        ch = j.get("chart")
        check(f"caption is a clean, true sentence about the right feature: {q[:40]!r}",
              r.status_code == 200 and ch is not None
              and api.caption_problem(j["answer"], keys) is None
              and api.claim_problem(j["answer"], ch) is None)

    # ---- a FALSE 'highest' claim from the model must be rejected (model is faked here)
    real = api.call_ollama
    try:
        api.call_ollama = lambda s, u: "Microsoft had the highest revenue at $245.1 billion in FY2024."
        r = c.post("/ask", json={"question": "Plot Apple and Microsoft revenue from 2020 to 2024"})
        j = r.json()
        check("false 'highest' claim -> rejected, caption written by the program",
              r.status_code == 200 and j.get("caption_source") == "program"
              and "highest" not in j.get("answer", "").lower()
              and any("wrong" in n for n in j.get("notes", [])), f"({j.get('notes')})")
        api.call_ollama = lambda s, u: "Apple had the highest revenue at $394.3 billion in FY2022."
        r = c.post("/ask", json={"question": "Plot Apple and Microsoft revenue from 2020 to 2024"})
        j = r.json()
        check("true 'highest' claim -> accepted as written by the model",
              r.status_code == 200 and j.get("caption_source") == "model")
    finally:
        api.call_ollama = real

    # ---- Ollama off
    saved = settings.OLLAMA_URL
    settings.OLLAMA_URL = "http://127.0.0.1:9"
    r_out = c.post("/ask", json={"question": "What was Apple's revenue in 2026?"})
    r_chart = c.post("/ask", json={"question": "Plot Apple revenue from 2020 to 2024"})
    r_text = c.post("/ask", json={"question": "What was Apple's revenue in fiscal year 2022?"})
    settings.OLLAMA_URL = saved
    check("Ollama off: out-of-range question still answered", r_out.status_code == 200)
    check("Ollama off: chart still returned (caption by the program)",
          r_chart.status_code == 200 and r_chart.json().get("caption_source") == "program")
    check("Ollama off: text question -> 503 llm_unavailable",
          r_text.status_code == 503 and r_text.json().get("error") == "llm_unavailable")

    # ---- database off
    saved = settings.DATABASE_URL
    settings.DATABASE_URL = "postgresql://postgres:x@127.0.0.1:1/none"
    r1 = c.post("/ask", json={"question": "Plot Apple revenue from 2020 to 2024"})
    r2 = c.get("/compare", params={"tickers": "AAPL", "metrics": "revenue"})
    r3 = c.get("/rankings", params={"year": 2024})
    settings.DATABASE_URL = saved
    check("database off: chart question -> 503", r1.status_code == 503
          and r1.json().get("error") == "database_unavailable")
    check("database off: /compare and /rankings -> 503",
          r2.status_code == 503 and r3.status_code == 503)

    # ---- back to normal
    r = c.post("/ask", json={"question": "What was Apple's revenue in fiscal year 2022?"})
    check("everything works again after the failures",
          r.status_code == 200 and "394,328" in r.json().get("answer", ""))

# ---- frontend message and README
html = (settings.ROOT / "static" / "index.html").read_text(encoding="utf-8")
check("page shows a clear message when the server is down",
      "Cannot reach the MarketLens server" in html)
readme = settings.ROOT / "README.md"
check("README.md exists", readme.exists())
if readme.exists():
    text = readme.read_text(encoding="utf-8")
    for h in ("## Quick start", "## Architecture", "## Data rules", "## Testing",
              "## Limitations", "## Troubleshooting"):
        check(f"README has '{h}'", h in text)
    check("README no longer claims all 56 filings were checked by eye",
          "checked on all 56 filings" not in text)

print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")