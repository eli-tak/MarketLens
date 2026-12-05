"""Export the demo data into demo/js/data.js and check the demo folder.
Needs: PostgreSQL, Chroma and Ollama running. Run:  python src\\export_demo_data.py"""
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from config import settings
import api

DEMO = settings.ROOT / "demo"
QUESTIONS = [
    "What was Apple's revenue and net income in fiscal year 2022?",
    "How did NVIDIA's revenue change from fiscal 2023 to fiscal 2024?",
    "Compare the total assets of Microsoft and Amazon in 2023.",
    "What supply chain risks did Tesla describe in its 2024 10-K?",
    "Plot Microsoft and Amazon revenue from 2020 to 2025",
    "Chart the net margin of all companies in 2024",
]
ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")


(DEMO / "js").mkdir(parents=True, exist_ok=True)
(DEMO / "css").mkdir(parents=True, exist_ok=True)
plotly_src = settings.ROOT / "static" / "plotly.min.js"
if not plotly_src.exists():
    print("static\\plotly.min.js not found. Download it first (see README, step 7).")
    sys.exit(1)
shutil.copyfile(plotly_src, DEMO / "js" / "plotly.min.js")

with TestClient(api.app) as c:
    financials = {t: c.get(f"/financials/{t}").json() for t in settings.TICKERS}
    compare = c.get("/compare", params={
        "tickers": ",".join(settings.TICKERS), "metrics": ",".join(api.METRICS),
        "from": 2018, "to": 2025}).json()
    rankings, metrics = {}, None
    for y in settings.FISCAL_YEARS:
        j = c.get("/rankings", params={"year": y, "metric": "revenue"}).json()
        rankings[str(y)], metrics = j["table"], j["metrics"]
    recorded = []
    for q in QUESTIONS:
        print(f"asking: {q}")
        r = c.post("/ask", json={"question": q})
        j = r.json()
        print(f"   -> ({r.status_code}) {str(j.get('answer'))[:150]}")
        recorded.append({"question": q, "status": r.status_code, "response": j})
    sliced = c.get("/compare", params={"tickers": "AAPL,MSFT", "metrics": "revenue,net_margin",
                                       "from": 2020, "to": 2024}).json()

data = {"generated": date.today().isoformat(), "model": settings.OLLAMA_MODEL,
        "financials": financials, "compare": compare, "metrics": metrics,
        "rankings": rankings, "recorded": recorded}
out = DEMO / "js" / "data.js"
out.write_text("window.DEMO = " + json.dumps(data, ensure_ascii=False) + ";\n", encoding="utf-8")
print(f"\nwritten: {out} ({out.stat().st_size / 1e3:,.0f} KB)\n")

# ---- checks: read the file back, like the browser will
text = out.read_text(encoding="utf-8")
d = json.loads(text[len("window.DEMO = "):].rstrip().rstrip(";"))
check("7 companies, 8 years each",
      len(d["financials"]) == 7 and all(len(v["rows"]) == 8 for v in d["financials"].values()))
aapl = {r["fiscal_year"]: r for r in d["financials"]["AAPL"]["rows"]}
check("AAPL revenue FY2022 = 394,328,000,000", aapl[2022]["revenue"] == 394_328_000_000)
check("compare: years 2018..2025 and every series has 8 values",
      d["compare"]["years"] == list(range(2018, 2026))
      and all(len(v) == 8 for m in d["compare"]["series"].values() for v in m.values()))
check("rankings: 8 years, 7 companies each",
      len(d["rankings"]) == 8 and all(len(t) == 7 for t in d["rankings"].values()))
i0, i1 = d["compare"]["years"].index(2020), d["compare"]["years"].index(2024)
same = all(d["compare"]["series"][m][t][i0:i1 + 1] == sliced["series"][m][t]
           for m in ("revenue", "net_margin") for t in ("AAPL", "MSFT"))
check("slicing the stored compare data equals a real /compare call", same)
check("6 recorded answers, all HTTP 200, none empty",
      len(d["recorded"]) == 6 and all(r["status"] == 200 and r["response"]["answer"] for r in d["recorded"]))
check("recorded answer 1 contains 394,328", "394,328" in d["recorded"][0]["response"]["answer"])
check("recorded answer 4 (text) has passages", len(d["recorded"][3]["response"]["passages"]) > 0)
check("recorded answers 5 and 6 have charts",
      all(d["recorded"][i]["response"]["chart"] for i in (4, 5)))
for r in d["recorded"]:
    if r["response"].get("quality_problems"):
        print("   WARNING quality problems:", r["question"], r["response"]["quality_problems"])

# ---- demo folder: files exist, nothing from the internet, no server calls
for f in ("index.html", "README.md", "css/style.css", "js/app.js", "js/data.js", "js/plotly.min.js"):
    check(f"demo/{f} exists", (DEMO / f).exists())
if (DEMO / "index.html").exists():
    html = (DEMO / "index.html").read_text(encoding="utf-8")
    check("index.html loads nothing from the internet", not re.findall(r'(?:src|href)=["\']https?://', html))
    check("index.html uses only relative paths", not re.findall(r'(?:src|href)=["\']/', html))
if (DEMO / "js" / "app.js").exists():
    app = (DEMO / "js" / "app.js").read_text(encoding="utf-8")
    check("app.js has no fetch() or http(s) calls", "fetch(" not in app and "http://" not in app and "https://" not in app)

print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")