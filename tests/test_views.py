"""Tests for the SQL KPI view: a trailing-twelve-month (TTM) figure must be built from four full quarters.

Run from the project folder:  .venv\\Scripts\\python -m pytest
Each test builds a small database in memory from sql/schema.sql and sql/views.sql,
with made-up numbers for four quarters, so it needs no SEC data and no saved database.
"""
import sqlite3
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent.parent
QUARTERS = ["2014-09-30", "2014-12-31", "2015-03-31", "2015-06-30"]  # four back-to-back quarters
LAST = QUARTERS[-1]
M = 1e6


def kpis(net_income=(50, 50, 50, 50), cash_flow=(60, 60, 60, 60), gross_profit=(400, 400, 400, 400)):
    """Build the views over four quarters of made-up numbers (USD m; None = not reported).
    Returns the kpi_quarterly row of the last quarter."""
    con = sqlite3.connect(":memory:")
    con.executescript((ROOT / "sql/schema.sql").read_text(encoding="utf-8"))
    con.executescript((ROOT / "sql/views.sql").read_text(encoding="utf-8"))
    rows = []
    for i, end in enumerate(QUARTERS):
        d = date.fromisoformat(end)
        start = date(d.year, d.month - 2, 1).isoformat()  # 2015-06-30 -> 2015-04-01
        values = {("income", "revenue"): 1000, ("income", "gross_profit"): gross_profit[i],
                  ("income", "net_income"): net_income[i], ("cashflow", "operating_cash_flow"): cash_flow[i]}
        for (statement, line_item), value in values.items():
            if value is not None:
                rows.append((statement, line_item, start, end, 3, value * M))
        rows.append(("balance", "inventory", None, end, 0, 300 * M))
    con.executemany("INSERT INTO facts VALUES (?, ?, ?, ?, ?, ?, 'test-tag', '10-Q', '2016-01-01')", rows)
    con.row_factory = sqlite3.Row
    return dict(con.execute("SELECT * FROM kpi_quarterly WHERE period_end = ?", (LAST,)).fetchone())


def test_cash_conversion_from_four_full_quarters():
    assert kpis()["cash_conversion_ttm"] == 240 / 200


def test_cash_conversion_is_empty_when_a_quarter_has_no_cash_flow():
    # The June 2015 bug: three quarters had no cash flow, and SUM added up the one that did,
    # so a single quarter of cash was divided by a full year of earnings (8.66x in the old export)
    assert kpis(cash_flow=(None, None, None, -25.6))["cash_conversion_ttm"] is None


def test_cash_conversion_is_empty_over_a_loss():
    # June 2015 after the cash-flow tag was fixed: four quarters of cash, but a net loss of USD 3m over the year
    row = kpis(net_income=(36.1, 62.8, -109.3, 7.4), cash_flow=(32.9, 76.4, 41.6, -25.6))
    assert row["cash_conversion_ttm"] is None


def test_inventory_days_are_empty_when_a_quarter_has_no_gross_profit():
    assert kpis()["dio_days"] is not None
    assert kpis(gross_profit=(400, None, 400, 400))["dio_days"] is None


def database():
    con = sqlite3.connect(":memory:")
    con.executescript((ROOT / "sql/schema.sql").read_text(encoding="utf-8"))
    con.executescript((ROOT / "sql/views.sql").read_text(encoding="utf-8"))
    return con


def net_income_growth(then, now):
    """Net income growth for April-June 2015 against April-June 2014 (USD m)."""
    con = database()
    for year, net_income in ((2014, then), (2015, now)):
        for line_item, value in (("revenue", 1000), ("net_income", net_income)):
            con.execute("INSERT INTO facts VALUES ('income', ?, ?, ?, 3, ?, 'test-tag', '10-Q', '2016-01-01')",
                        (line_item, f"{year}-04-01", f"{year}-06-30", value * M))
    return con.execute("SELECT net_income_yoy FROM kpi_quarterly WHERE period_end = '2015-06-30'").fetchone()[0]


def test_growth_is_empty_over_a_loss():
    assert net_income_growth(50, 60) == 60 / 50 - 1
    assert net_income_growth(-37.4, 19.5) is None   # from a loss to a profit is not "down 152%"
    assert net_income_growth(-29.6, -51.1) is None  # a loss that widened is not "up 73%"


def q4_revenue(newest, vintages):
    """Q4 revenue (USD m) of a year to March: the full year minus the nine months to December, with real
    Logitech figures. newest: {months: (value, filed)}, the figures kept in facts; vintages:
    [(months, value, filed)], every filing's figure."""
    con = database()
    ends = {9: "2014-12-31", 12: "2015-03-31"}
    for months, (value, filed) in newest.items():
        con.execute("INSERT INTO facts VALUES ('income', 'revenue', '2014-04-01', ?, ?, ?, 'test-tag', '10-K', ?)",
                    (ends[months], months, value * M, filed))
    for months, value, filed in vintages:
        con.execute("INSERT INTO vintages VALUES ('revenue', ?, ?, ?, 0, '10-K', ?, NULL)",
                    (ends[months], months, value * M, filed))
    value, source = con.execute("SELECT value, source FROM quarterly_flows "
                                "WHERE line_item = 'revenue' AND period_end = '2015-03-31'").fetchone()
    return round(value / M, 1), source


def test_a_restated_full_year_does_not_land_in_q4():
    # Q4 FY2014: in 2016 the full year was restated (2,128.7 -> 2,008.0) but the nine months never were,
    # so newest minus newest put the whole restatement into Q4 (369.6). Both as first reported: 490.9
    assert q4_revenue(newest={9: (1637.8, "2014-01-30"), 12: (2008.0, "2016-05-23")},
                      vintages=[(9, 1637.8, "2014-01-30"), (12, 2128.7, "2014-11-13"), (12, 2008.0, "2016-05-23")]) \
        == (490.9, "derived, as first reported")


def test_a_quarter_restated_on_both_sides_keeps_the_newest_figures():
    # Q4 FY2015: the full year and its nine months were both restated, so the newest pair shares one basis
    assert q4_revenue(newest={9: (1562.6, "2016-01-22"), 12: (2004.9, "2017-05-26")},
                      vintages=[(9, 1646.7, "2015-01-27"), (9, 1562.6, "2016-01-22"),
                                (12, 2113.9, "2015-06-05"), (12, 2004.9, "2016-05-23"), (12, 2004.9, "2017-05-26")]) \
        == (442.3, "derived")
