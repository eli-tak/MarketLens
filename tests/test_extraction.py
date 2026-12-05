"""Lessons: fiscal year = year of the period END (never SEC 'fy'), annual periods only
(350-380 days), tag priority, derived total liabilities."""
from datetime import date, timedelta

import pytest

from load_to_postgres import METRICS, derive_total_liabilities, pick


def entry(end, days, val, accn="A", filed="2022-10-01", **extra):
    start = (date.fromisoformat(end) - timedelta(days=days)).isoformat()
    return {"start": start, "end": end, "val": val, "accn": accn, "filed": filed, **extra}


def test_fy_field_is_ignored_the_period_end_decides():
    # One 10-K contains 3 years; all of them carry the SAME "fy". Only "end" may decide.
    entries = [
        {"start": "2020-09-27", "end": "2021-09-25", "val": 365, "accn": "A-21", "filed": "2021-10-29", "fy": 2022},
        {"start": "2021-09-26", "end": "2022-09-24", "val": 394, "accn": "A-22", "filed": "2022-10-28", "fy": 2022},
        {"start": "2022-09-25", "end": "2023-09-30", "val": 383, "accn": "A-23", "filed": "2023-11-03", "fy": 2022},
    ]
    assert pick(entries, "2022-09-24", "A-22", "flow") == (394, "own 10-K")
    assert pick(entries, "2021-09-25", "A-22", "flow")[0] == 365


@pytest.mark.parametrize("days", [350, 365, 380])
def test_annual_periods_are_accepted(days):
    assert pick([entry("2022-12-31", days, 1)], "2022-12-31", "A", "flow") is not None


@pytest.mark.parametrize("days", [90, 181, 349, 381])
def test_non_annual_periods_are_rejected(days):
    assert pick([entry("2022-12-31", days, 1)], "2022-12-31", "A", "flow") is None


def test_quarter_does_not_win_over_the_year():
    entries = [entry("2022-12-31", 90, 90), entry("2022-12-31", 364, 400)]
    assert pick(entries, "2022-12-31", "A", "flow")[0] == 400


def test_flow_without_start_is_skipped_but_instant_is_fine():
    e = {"end": "2022-12-31", "val": 7, "accn": "A", "filed": "2023-02-01"}
    assert pick([e], "2022-12-31", "A", "flow") is None
    assert pick([e], "2022-12-31", "A", "instant")[0] == 7


def test_own_10k_is_preferred_then_latest_filing():
    old = entry("2022-12-31", 364, 100, accn="OWN", filed="2023-02-01")
    new = entry("2022-12-31", 364, 111, accn="LATER", filed="2024-02-01")
    assert pick([old, new], "2022-12-31", "OWN", "flow") == (100, "own 10-K")
    assert pick([old, new], "2022-12-31", "OTHER", "flow") == (111, "later filing")


def test_revenue_tag_priority():
    tags = {m[0]: m[3] for m in METRICS}["revenue"]
    assert tags[0] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert tags[1] == "Revenues"


def _gaap(**tags):
    return {t: {"units": {"USD": [{"end": "2022-12-31", "val": v, "accn": "A", "filed": "2023-02-01"}]}}
            for t, v in tags.items()}


def test_derived_total_liabilities():
    g = _gaap(LiabilitiesAndStockholdersEquity=500, StockholdersEquity=200)
    assert derive_total_liabilities(g, "2022-12-31", "A") == 300


def test_derived_total_liabilities_prefers_equity_including_noncontrolling():
    g = _gaap(LiabilitiesAndStockholdersEquity=500, StockholdersEquity=200,
              StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest=210)
    assert derive_total_liabilities(g, "2022-12-31", "A") == 290


def test_derived_total_liabilities_missing_data_gives_none():
    assert derive_total_liabilities(_gaap(StockholdersEquity=200), "2022-12-31", "A") is None