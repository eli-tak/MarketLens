import pytest
from fastapi.testclient import TestClient

import api


@pytest.fixture
def plain():
    return TestClient(api.app)                  # no "with": startup (model load) is skipped


@pytest.fixture
def client(db_ok):
    return TestClient(api.app)


def test_ask_rejects_too_short_question(plain):
    assert plain.post("/ask", json={"question": "hi"}).status_code == 422


def test_ask_year_outside_the_data_gets_a_clear_message(plain):
    r = plain.post("/ask", json={"question": "What was Apple's revenue in 2026?"})
    j = r.json()
    assert r.status_code == 200
    assert j["kind"] == "out_of_range" and j["rows"] == []
    assert "2018" in j["answer"] and "2025" in j["answer"]


@pytest.mark.integration
def test_compare_equals_financials(client):
    fin = {r["fiscal_year"]: r for r in client.get("/financials/AAPL").json()["rows"]}
    j = client.get("/compare", params={"tickers": "AAPL", "metrics": "revenue",
                                       "from": 2018, "to": 2025}).json()
    for i, y in enumerate(j["years"]):
        assert j["series"]["revenue"]["AAPL"][i] == round(fin[y]["revenue"] / 1e9, 3)


@pytest.mark.integration
def test_aapl_revenue_values_from_the_lessons(client):
    fin = {r["fiscal_year"]: r for r in client.get("/financials/AAPL").json()["rows"]}
    assert fin[2022]["revenue"] == 394_328_000_000
    assert fin[2024]["revenue"] == 391_035_000_000


@pytest.mark.integration
def test_rankings_are_sorted(client):
    j = client.get("/rankings", params={"year": 2024, "metric": "revenue"}).json()
    vals = [x["value"] for x in j["ranking"]]
    assert len(vals) == 7 and vals == sorted(vals, reverse=True)


@pytest.mark.integration
@pytest.mark.parametrize("model_says, source", [
    ("Apple revenue rose between 2020 and 2024.", "model"),
    ('"Apple revenue rose between 2020 and 2024."', "model"),                 # quotes are stripped
    ("Revenue Growth: Apple (274.5-391.0).", "program"),                      # not a sentence
    ("Apple revenue growth was strong between 2020 and 2024.", "program"),    # wrong feature
    ("Apple revenue reached 999.9 billion dollars in 2024.", "program"),      # invented number
    ("Apple had the highest revenue at $394.3 billion in FY2022.", "model"),  # true claim
    ("Microsoft had the highest revenue at $245.1 billion in FY2024.", "program"),  # false claim
    ("Apple revenue fluctuated between 2020 and 2024.", "program"),           # vague word
    ("Apple had the highest revenue between 2020 and 2024.", "program"),      # claim without number
])
def test_chart_caption_quality_gate(client, monkeypatch, model_says, source):
    monkeypatch.setattr(api, "call_ollama", lambda system, user: model_says)
    j = client.post("/ask", json={"question": "Plot Apple and Microsoft revenue from 2020 to 2024"}).json()
    assert j["chart"] is not None
    assert j["caption_source"] == source
    assert api.caption_problem(j["answer"], ["revenue"]) is None
    assert api.claim_problem(j["answer"], j["chart"]) is None


@pytest.mark.integration
def test_chart_values_equal_the_database(client, monkeypatch):
    monkeypatch.setattr(api, "call_ollama", lambda system, user: "Apple revenue rose between 2020 and 2024.")
    j = client.post("/ask", json={"question": "Plot Apple revenue from 2020 to 2024"}).json()
    fin = {r["fiscal_year"]: r for r in client.get("/financials/AAPL").json()["rows"]}
    for i, y in enumerate(j["chart"]["years"]):
        assert j["chart"]["series"]["revenue"]["AAPL"][i] == round(fin[y]["revenue"] / 1e9, 3)