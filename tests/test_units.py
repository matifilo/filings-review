"""Tests for units.py: a figure built from other figures comes from the rounded figures the reader sees.

Run from the project folder:  .venv\\Scripts\\python -m pytest
The numbers are the real Q2 FY2027 ones, whose unrounded versions did not add up in the first report.
"""
from units import cycle, margin_change, other_costs, shown


def test_margin_change_is_the_difference_of_the_margins_as_shown():
    # operating margin 16.455% against 16.128%: shown as 16.5% and 16.1%, so +0.4 pp (unrounded, +0.3 pp)
    assert shown(margin_change(0.16455, 0.16128), "pp") == 0.4


def test_cash_conversion_cycle_is_the_sum_of_the_days_as_shown():
    # DSO 55.32, DIO 75.26 and DPO 86.51 show as 55, 75 and 87, so the cycle is 43 days (unrounded, 44.07)
    assert cycle(55.32, 75.26, 86.51) == 43


def test_other_operating_costs_close_the_margin_bridge_as_shown():
    # Q2 FY2026: 43.4% - 16.8% - 6.4% - 3.5% - 16.1% = 0.6%, so the lines add up on the page (unrounded, 0.53%)
    assert shown(other_costs(0.43375, 0.16778, 0.06417, 0.03524, 0.16128), "pct") == 0.6


def test_missing_values_stay_missing():
    assert margin_change(None, 0.16128) is None
    assert cycle(55.32, float("nan"), 86.51) is None  # pandas gives NaN where SQLite gives None
