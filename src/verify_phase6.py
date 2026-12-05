"""Phase 6 gate: endpoints, startup model loading, and error handling."""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from config import settings
import api
import search

ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")


with TestClient(api.app) as client:
    model0 = search._model
    check("embedding model is loaded at STARTUP (before any request)", model0 is not None)

    # ---- /health
    r = client.get("/health")
    h = r.json()
    check("/health returns 200", r.status_code == 200)
    for name, c in h["checks"].items():
        check(f"/health {name}", c["ok"], f"({c['detail']})")
    check("/health overall status ok", h["status"] == "ok", f"(status={h['status']})")

    # ---- /companies
    r = client.get("/companies")
    cs = r.json()["companies"]
    check("/companies returns 7 companies", r.status_code == 200 and len(cs) == 7, f"(got {len(cs)})")
    check("every company has 8 years (2018-2025)",
          all(c["years"] == 8 and c["first_year"] == 2018 and c["last_year"] == 2025 for c in cs))

    # ---- /financials
    r = client.get("/financials/aapl")
    j = r.json()
    check("/financials/aapl returns 8 rows", r.status_code == 200 and len(j["rows"]) == 8)
    by = {x["fiscal_year"]: x for x in j["rows"]}
    check("AAPL revenue FY2022 = 394,328,000,000", by[2022]["revenue"] == 394_328_000_000)
    check("AAPL revenue FY2024 = 391,035,000,000", by[2024]["revenue"] == 391_035_000_000)
    r = client.get("/financials/XXXX")
    check("/financials/XXXX returns 404", r.status_code == 404)

    # ---- /ask validation
    r = client.post("/ask", json={"question": ""})
    check("/ask with empty question returns 422", r.status_code == 422)

    # ---- /ask real questions
    r = client.post("/ask", json={"question": "What was Apple's revenue in fiscal year 2022?"})
    a = r.json()
    check("/ask numeric: HTTP 200", r.status_code == 200, f"({r.status_code})")
    if r.status_code == 200:
        print("   answer:", a["answer"])
        row = next((x for x in a["rows"] if x["fiscal_year"] == 2022), None)
        check("/ask numeric: database row AAPL FY2022 returned",
              row is not None and row["revenue"] == 394_328_000_000)
        check("/ask numeric: answer contains 394,328", "394,328" in a["answer"])
        check("/ask numeric: sources list is not empty", len(a["sources"]) > 0)

    r = client.post("/ask", json={"question": "What is Tesla CEO's favorite color?"})
    a = r.json()
    check("/ask refusal: exact sentence",
          r.status_code == 200 and a["answer"] == "The provided data does not say.",
          f"(answer: {a.get('answer')!r})")

    r = client.post("/ask", json={"question": "What supply chain risks did Tesla describe in its 2024 10-K?"})
    a = r.json()
    check("/ask text: passages returned", r.status_code == 200 and len(a["passages"]) > 0)

    check("model object is the SAME after requests (not reloaded)", search._model is model0)

    # ---- error handling: break Ollama, then the database, then restore
    saved = settings.OLLAMA_URL
    settings.OLLAMA_URL = "http://127.0.0.1:9"
    r = client.post("/ask", json={"question": "What was Apple's revenue in fiscal year 2022?"})
    settings.OLLAMA_URL = saved
    check("Ollama off -> 503 with clear message",
          r.status_code == 503 and r.json().get("error") == "llm_unavailable",
          f"({r.status_code} {r.json()})")

    saved = settings.DATABASE_URL
    settings.DATABASE_URL = "postgresql://postgres:x@127.0.0.1:1/none"
    r1 = client.get("/financials/AAPL")
    r2 = client.get("/health")
    settings.DATABASE_URL = saved
    check("database off -> /financials returns 503",
          r1.status_code == 503 and r1.json().get("error") == "database_unavailable",
          f"({r1.status_code})")
    check("database off -> /health still answers 200 with status degraded",
          r2.status_code == 200 and r2.json()["status"] == "degraded")

print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")