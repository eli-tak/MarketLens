"""Phase 7 gate: /compare, /rankings, validation, static files, offline-safe page,
and charts inside the AI Assistant."""
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from config import settings
import api
from chart_intent import detect_chart

ok_all = True


def check(name, ok, detail=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")


def close(a, b, tol=0.011):
    return a is not None and b is not None and abs(a - b) <= tol


# ---------------------------------------------------------------- chart detection (no server needed)
print("Chart detection (pure functions):")
d = detect_chart("Plot Apple and Microsoft revenue from 2020 to 2024")
check("plot + 2 companies + range -> line chart",
      d and d["tickers"] == ["AAPL", "MSFT"] and d["metrics"] == ["revenue"]
      and (d["y0"], d["y1"], d["mode"]) == (2020, 2024, "line"), f"({d})")
d = detect_chart("Chart net margin and revenue growth for Tesla")
check("two features found in order",
      d and d["metrics"] == ["net_margin", "revenue_growth"] and d["tickers"] == ["TSLA"]
      and d["mode"] == "line", f"({d and d['metrics']})")
d = detect_chart("Show a bar chart of total assets for all companies in 2024")
check("no company + one year -> bar chart of all 7 companies",
      d and d["mode"] == "bar_companies" and len(d["tickers"]) == 7
      and d["metrics"] == ["total_assets"] and d["y0"] == d["y1"] == 2024, f"({d})")
d = detect_chart("Draw a chart for Apple")
check("no feature named -> revenue and net income, with a note",
      d and d["metrics"] == ["revenue", "net_income"]
      and any("revenue and net income" in n for n in d["notes"]))
d = detect_chart("Plot EPS of Nvidia")
check("EPS -> eps_diluted", d and d["metrics"] == ["eps_diluted"], f"({d and d['metrics']})")
d = detect_chart("Graph the operating profit and profit margin of Meta from 2019 to 2022")
check("operating profit vs profit margin are different features",
      d and d["metrics"] == ["operating_income", "net_margin"]
      and (d["y0"], d["y1"]) == (2019, 2022), f"({d and d['metrics']})")
check("question without chart words -> not a chart",
      detect_chart("What was Apple's revenue in fiscal year 2022?") is None)
check("chart of a text topic -> unsupported",
      detect_chart("Plot Tesla's supply chain risks") == {"unsupported": True})

with TestClient(api.app) as c:
    fin = {}
    for t in settings.TICKERS:
        fin[t] = {r["fiscal_year"]: r for r in c.get(f"/financials/{t}").json()["rows"]}

    # ---- /compare
    p = {"tickers": "AAPL,MSFT", "from": 2020, "to": 2024,
         "metrics": "revenue,net_margin,revenue_growth,liabilities_to_assets,eps_diluted"}
    r = c.get("/compare", params=p)
    check("/compare returns 200", r.status_code == 200, f"({r.status_code})")
    j = r.json()
    check("years are 2020..2024", j["years"] == list(range(2020, 2025)))
    check("every series has 5 values",
          all(len(v) == 5 for m in j["series"].values() for v in m.values()))
    a22 = fin["AAPL"][2022]
    check("AAPL revenue FY2022 = database / 1e9",
          close(j["series"]["revenue"]["AAPL"][2], a22["revenue"] / 1e9, 0.001),
          f"({j['series']['revenue']['AAPL'][2]})")
    exp = a22["net_income"] / a22["revenue"] * 100
    check("AAPL net margin FY2022 = net_income / revenue",
          close(j["series"]["net_margin"]["AAPL"][2], exp),
          f"(got {j['series']['net_margin']['AAPL'][2]}, expected {exp:.2f})")
    exp = (fin["AAPL"][2020]["revenue"] / fin["AAPL"][2019]["revenue"] - 1) * 100
    check("AAPL revenue growth FY2020 uses FY2019 (outside the range)",
          close(j["series"]["revenue_growth"]["AAPL"][0], exp),
          f"(got {j['series']['revenue_growth']['AAPL'][0]}, expected {exp:.2f})")
    m23 = fin["MSFT"][2023]
    exp = m23["total_liabilities"] / m23["total_assets"] * 100
    check("MSFT liabilities to assets FY2023",
          close(j["series"]["liabilities_to_assets"]["MSFT"][3], exp))
    check("EPS metric carries the split warning",
          any(m["key"] == "eps_diluted" and m.get("warning") for m in j["metrics"]))

    r = c.get("/compare", params={"tickers": "AAPL", "from": 2018, "to": 2018,
                                  "metrics": "revenue_growth"})
    check("growth for FY2018 is null (no FY2017 data)",
          r.status_code == 200 and r.json()["series"]["revenue_growth"]["AAPL"] == [None])

    # ---- validation
    bad = [("unknown ticker", {"tickers": "XXXX", "metrics": "revenue"}),
           ("unknown metric", {"tickers": "AAPL", "metrics": "profit_magic"}),
           ("from > to", {"tickers": "AAPL", "metrics": "revenue", "from": 2024, "to": 2020}),
           ("year 2026", {"tickers": "AAPL", "metrics": "revenue", "to": 2026})]
    for name, params in bad:
        r = c.get("/compare", params=params)
        check(f"/compare {name} -> 422", r.status_code == 422, f"({r.status_code})")
    r = c.get("/rankings", params={"year": 2017, "metric": "revenue"})
    check("/rankings year 2017 -> 422", r.status_code == 422)
    r = c.get("/rankings", params={"year": 2024, "metric": "nope"})
    check("/rankings unknown metric -> 422", r.status_code == 422)

    # ---- /rankings
    r = c.get("/rankings", params={"year": 2024, "metric": "revenue"})
    j = r.json()
    check("/rankings returns 7 companies", r.status_code == 200 and len(j["ranking"]) == 7)
    vals = [x["value"] for x in j["ranking"]]
    check("revenue ranking is sorted high to low", vals == sorted(vals, reverse=True))
    top_db = max(settings.TICKERS, key=lambda t: fin[t][2024]["revenue"])
    check("rank 1 matches the largest revenue in the database",
          j["ranking"][0]["ticker"] == top_db, f"({j['ranking'][0]['ticker']} vs {top_db})")
    check("ranking values equal the table values",
          all(row["values"]["revenue"]["value"] == next(x["value"] for x in j["ranking"]
                                                        if x["ticker"] == row["ticker"])
              for row in j["table"]))

    r = c.get("/rankings", params={"year": 2024, "metric": "liabilities_to_assets"})
    j = r.json()
    lt = {t: fin[t][2024]["total_liabilities"] / fin[t][2024]["total_assets"]
          for t in settings.TICKERS}
    check("liabilities to assets: rank 1 = LOWEST ratio",
          j["ranking"][0]["ticker"] == min(lt, key=lt.get),
          f"({j['ranking'][0]['ticker']} vs {min(lt, key=lt.get)})")

    # ---- frontend files
    r = c.get("/")
    html = r.text
    check("GET / returns the HTML page", r.status_code == 200 and "MarketLens" in html)
    for pid in ("dashboard", "assistant", "compare", "rankings"):
        check(f'page section id="{pid}" exists', f'id="{pid}"' in html)
    ext = re.findall(r'(?:src|href)=["\']https?://', html)
    check("page loads nothing from the internet (works offline)", not ext, f"({ext})")
    r = c.get("/static/plotly.min.js")
    check("/static/plotly.min.js is served and is big (>1 MB)",
          r.status_code == 200 and len(r.content) > 1_000_000, f"({len(r.content):,} bytes)")

    # ---- charts in the AI Assistant (real Ollama calls)
    print("\nCharts in /ask (these call Ollama and take a while):")
    q = "Plot Apple and Microsoft revenue from 2020 to 2024"
    r = c.post("/ask", json={"question": q})
    j = r.json()
    check("chart question: HTTP 200 with a chart",
          r.status_code == 200 and j.get("chart") is not None, f"({r.status_code})")
    ch = j.get("chart") or {}
    check("chart is a line chart for 2020..2024",
          ch.get("mode") == "line" and ch.get("years") == list(range(2020, 2025)))
    ok_vals = all(close(ch["series"]["revenue"]["AAPL"][i], fin["AAPL"][y]["revenue"] / 1e9, 0.001)
                  and close(ch["series"]["revenue"]["MSFT"][i], fin["MSFT"][y]["revenue"] / 1e9, 0.001)
                  for i, y in enumerate(range(2020, 2025))) if ch else False
    check("every chart value equals the database value", ok_vals)
    print(f"   caption ({j.get('caption_source')}): {j.get('answer')}")
    check("caption is not empty and has no source tags",
          bool(j.get("answer")) and "[" not in j["answer"])
    check("chart answer lists sources", len(j.get("sources", [])) > 0)

    r = c.post("/ask", json={"question": "Chart net margin of all companies in 2024"})
    j = r.json()
    ch = j.get("chart") or {}
    check("bar chart of 7 companies for one year",
          ch.get("mode") == "bar_companies" and len(ch.get("companies", {})) == 7
          and ch.get("years") == [2024])
    nv = fin["NVDA"][2024]
    exp = nv["net_income"] / nv["revenue"] * 100
    check("NVDA net margin FY2024 in the chart = net_income / revenue",
          ch and close(ch["series"]["net_margin"]["NVDA"][0], exp),
          f"(got {ch['series']['net_margin']['NVDA'][0] if ch else None}, expected {exp:.2f})")
    print(f"   caption ({j.get('caption_source')}): {j.get('answer')}")

    r = c.post("/ask", json={"question": "Draw a chart for Tesla"})
    j = r.json()
    ch = j.get("chart") or {}
    check("no feature named -> revenue and net income, note shown",
          [m["key"] for m in ch.get("metrics", [])] == ["revenue", "net_income"]
          and any("revenue and net income" in n for n in j.get("notes", [])))

    r = c.post("/ask", json={"question": "What was Apple's revenue in fiscal year 2022?"})
    j = r.json()
    check("normal question has NO chart", r.status_code == 200 and j.get("chart") is None)
    check("normal question still answers with 394,328", "394,328" in j.get("answer", ""))

    r = c.post("/ask", json={"question": "Draw a chart of Tesla's supply chain risks"})
    j = r.json()
    check("chart of a text topic: no chart, clear message",
          r.status_code == 200 and j.get("chart") is None
          and "only" in j.get("answer", "").lower(), f"({j.get('answer', '')[:60]!r})")

    saved = settings.OLLAMA_URL
    settings.OLLAMA_URL = "http://127.0.0.1:9"
    r = c.post("/ask", json={"question": "Plot Apple revenue from 2020 to 2024"})
    settings.OLLAMA_URL = saved
    j = r.json()
    check("Ollama off: chart still returned, caption written by the program",
          r.status_code == 200 and j.get("chart") is not None
          and j.get("caption_source") == "program", f"({r.status_code} {j.get('caption_source')})")

print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")