import pytest

import api
from api import METRICS, caption_problem, claim_problem, fallback_caption
from ask import detect_companies, detect_years, numbers_in, question_kind, ungrounded_numbers
from chart_intent import detect_chart, find_metrics


# ---------------------------------------------------------------- companies and years
def test_detect_companies():
    assert detect_companies("What was Apple's revenue?") == ["AAPL"]
    assert detect_companies("Compare Microsoft and Amazon") == ["MSFT", "AMZN"]
    assert detect_companies("Google ads") == ["GOOGL"]
    assert detect_companies("Facebook users") == ["META"]


def test_company_names_match_whole_words_only():
    assert detect_companies("What is the metadata?") == []


def test_detect_years():
    assert detect_years("from 2020 to 2023") == ([2020, 2021, 2022, 2023], [])
    assert detect_years("2020-2022") == ([2020, 2021, 2022], [])
    assert detect_years("fiscal year 2022") == ([2022], [])
    assert detect_years("in 2026") == ([], [2026])
    assert detect_years("2017 and 2019") == ([2019], [2017])


def test_question_kind():
    assert question_kind("What was Apple's revenue in 2022?") == "numeric"
    assert question_kind("How did NVIDIA's revenue change from 2023 to 2024?") == "numeric"
    assert question_kind("What supply chain risks did Tesla describe?") == "text"
    assert question_kind("Why did Apple's revenue grow?") == "text"


# ---------------------------------------------------------------- number check
def test_numbers_in():
    assert numbers_in("Revenue was 1,234.5 and 7") == {1234.5, 7.0}


def test_ungrounded_numbers():
    ctx = "AAPL FY2022: revenue=394,328; net_income=99,803"
    assert ungrounded_numbers("Revenue was $394,328 million.", ctx) == []
    assert ungrounded_numbers("Revenue was 394.3 billion.", ctx) == []     # billions form
    assert ungrounded_numbers("Revenue was $999,999 million.", ctx) == [999999.0]


# ---------------------------------------------------------------- chart intent
def test_find_metrics_order_and_phrases():
    assert find_metrics("net margin and revenue growth") == ["net_margin", "revenue_growth"]
    assert find_metrics("operating profit and profit margin") == ["operating_income", "net_margin"]
    assert find_metrics("cash and total liabilities") == ["cash", "total_liabilities"]
    assert find_metrics("stockholders' equity") == ["stockholders_equity"]
    assert find_metrics("eps and cash") == ["eps_diluted", "cash"]


def test_detect_chart_modes():
    d = detect_chart("Plot Apple and Microsoft revenue from 2020 to 2024")
    assert (d["tickers"], d["metrics"], d["y0"], d["y1"], d["mode"]) == \
           (["AAPL", "MSFT"], ["revenue"], 2020, 2024, "line")
    d = detect_chart("Bar chart of total assets for all companies in 2024")
    assert d["mode"] == "bar_companies" and len(d["tickers"]) == 7 and d["y0"] == 2024
    d = detect_chart("Chart of Apple revenue in 2022")
    assert d["mode"] == "line" and (d["y0"], d["y1"]) == (2018, 2025) and d["notes"]


def test_detect_chart_not_a_chart_or_unsupported():
    assert detect_chart("What was Apple's revenue in 2022?") is None
    assert detect_chart("Plot Tesla's supply chain risks") == {"unsupported": True}


# ---------------------------------------------------------------- chart caption quality
def test_caption_rejects_lists_colons_and_wrong_feature_words():
    bad = "Revenue Growth: Apple (274.5-391.0) and Microsoft (143.0-245.1) USD billions, 2020-2024"
    assert caption_problem(bad, ["revenue"]) is not None
    assert caption_problem("Revenue growth was strong for Apple and Microsoft.", ["revenue"]) is not None
    assert caption_problem("Too short.", ["revenue"]) is not None
    assert caption_problem("Apple revenue rose between 2020 and 2024", ["revenue"]) is not None  # no period


def test_caption_accepts_a_clean_sentence():
    assert caption_problem("Apple and Microsoft revenue rose between 2020 and 2024.", ["revenue"]) is None
    assert caption_problem("Net margin was highest for NVIDIA at 48.85.", ["net_margin"]) is None
    assert caption_problem("Revenue growth was strong for Apple and Microsoft.", ["revenue_growth"]) is None


def spec_for(key, data, years=(2024,)):
    """data = {ticker: [value per year]}"""
    return {"metrics": [METRICS[key]], "companies": {t: t for t in data},
            "years": list(years), "series": {key: data}}


MARGINS_2024 = {"TSLA": [7.26], "META": [37.91], "MSFT": [35.96], "GOOGL": [28.60],
                "AAPL": [23.97], "AMZN": [9.29], "NVDA": [48.85]}


@pytest.mark.parametrize("key", list(METRICS))
def test_the_programs_own_caption_is_always_acceptable(key):
    spec = {"metrics": [METRICS[key]], "companies": {"AAPL": "Apple", "MSFT": "Microsoft"},
            "years": [2020, 2021],
            "series": {key: {"AAPL": [1.0, 2.0], "MSFT": [3.0, 4.0]}}}
    text = fallback_caption(spec)
    assert caption_problem(text, [key]) is None
    assert claim_problem(text, spec) is None


# ---------------------------------------------------------------- highest / lowest claims
def test_false_highest_claim_is_rejected():
    # the real sentence the model wrote: MSFT is NOT the highest (NVDA is, with 48.85)
    text = ("The net margin of the companies in 2024 ranges from 7.26% for TSLA to 48.85% "
            "for NVDA, with MSFT having the highest at 35.96%.")
    reason = claim_problem(text, spec_for("net_margin", MARGINS_2024))
    assert reason is not None and "highest" in reason


def test_true_highest_and_lowest_claims_are_accepted():
    spec = spec_for("net_margin", MARGINS_2024)
    assert claim_problem("NVDA had the highest net margin at 48.85% in FY2024.", spec) is None
    assert claim_problem("TSLA had the lowest net margin at 7.26%.", spec) is None


def test_false_lowest_claim_is_rejected():
    spec = spec_for("net_margin", MARGINS_2024)
    assert claim_problem("TSLA had the lowest net margin at 9.29%.", spec) is not None


def test_claim_without_a_number_cannot_be_checked_so_it_is_rejected():
    spec = spec_for("net_margin", MARGINS_2024)
    reason = claim_problem("NVDA has the highest net margin.", spec)
    assert reason is not None and "without a number" in reason


def test_claim_with_a_number_that_is_not_in_the_chart_is_rejected():
    spec = spec_for("net_margin", MARGINS_2024)
    assert claim_problem("NVDA had the highest net margin at 99.99%.", spec) is not None


def test_vague_words_are_rejected():
    spec = spec_for("net_income", {"AMZN": [30.4, 77.7]}, years=(2024, 2025))
    for w in ("fluctuated", "volatile", "steadily", "stable"):
        assert claim_problem(f"Amazon net income {w} between 2024 and 2025.", spec) is not None


def test_sentence_without_superlatives_is_accepted():
    spec = spec_for("net_margin", MARGINS_2024)
    assert claim_problem("Net margin ranges from 7.26% for TSLA to 48.85% for NVDA.", spec) is None


def test_year_after_the_word_is_not_taken_as_the_number():
    spec = spec_for("net_margin", MARGINS_2024)
    assert claim_problem("The highest net margin in FY2024 was 48.85% for NVDA.", spec) is None


def test_highest_claim_is_checked_per_metric():
    spec = {"metrics": [METRICS["net_income"], METRICS["cash"]], "companies": {"AMZN": "Amazon"},
            "years": [2024, 2025],
            "series": {"net_income": {"AMZN": [59.2, 77.7]}, "cash": {"AMZN": [78.8, 86.8]}}}
    ok = "Amazon had the highest net income at $77.7 billion and the highest cash at $86.8 billion."
    assert claim_problem(ok, spec) is None
    wrong = "Amazon had the highest net income at $59.2 billion."
    assert claim_problem(wrong, spec) is not None


def test_out_of_range_year_answer_needs_no_llm():
    a = api.out_of_range_answer("Apple revenue in 2026?", [2026])
    assert a["kind"] == "out_of_range" and a["rows"] == [] and a["chart"] is None
    assert "2018" in a["answer"] and "2025" in a["answer"] and "2026" in a["answer"]