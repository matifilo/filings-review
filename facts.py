"""Phase 4: build the facts pack - the only numbers the AI is allowed to use.

Every fact gets an id (e.g. cur.revenue), its value rounded the way the report will show it,
and a display text. In Phase 5 the AI must cite the id behind every number it writes;
in Phase 6 a checker compares each number with the fact it cites.
"""
import json
import sqlite3
import statistics
from pathlib import Path

import config
from units import UNITS, cycle, margin_change, other_costs, shown

# The KPIs we report for the latest quarter and the same quarter last year:
# (column in kpi_quarterly, name, unit)
KPIS = [
    ("revenue",                    "Revenue",                                      "usd_m"),
    ("revenue_yoy",                "Revenue growth, year on year",                 "pct"),
    ("gross_margin",               "Gross margin",                                 "pct"),
    ("rnd_pct",                    "R&D expense / revenue",                        "pct"),
    ("selling_pct",                "Selling and marketing expense / revenue",      "pct"),
    ("admin_pct",                  "General and admin expense / revenue",          "pct"),
    ("operating_margin",           "Operating margin",                             "pct"),
    ("net_income",                 "Net income",                                   "usd_m"),
    ("net_income_yoy",             "Net income growth, year on year",              "pct"),
    ("net_margin",                 "Net margin",                                   "pct"),
    ("operating_cash_flow",        "Operating cash flow",                          "usd_m"),
    ("free_cash_flow",             "Free cash flow (operating cash flow - capex)", "usd_m"),
    ("buybacks",                   "Share buybacks",                               "usd_m"),
    ("cash",                       "Cash and cash equivalents",                    "usd_m"),
    ("dso_days",                   "Days sales outstanding (TTM)",                 "days"),
    ("dio_days",                   "Days inventory outstanding (TTM)",             "days"),
    ("dpo_days",                   "Days payables outstanding (TTM)",              "days"),
    ("cash_conversion_cycle_days", "Cash conversion cycle (TTM)",                  "days"),
    ("cash_conversion_ttm",        "Operating cash flow / net income (TTM)",       "x"),
    ("inventory",                  "Inventory",                                    "usd_m"),
    ("inventory_yoy",              "Inventory growth, year on year",               "pct"),
]
# How a data flag names a line item whose quarter had to be calculated from figures as first reported
LINE_NAMES = {"revenue": "Revenue", "gross_profit": "Gross profit", "rnd_expense": "R&D expense",
              "selling_expense": "Selling and marketing expense", "admin_expense": "General and admin expense",
              "operating_income": "Operating income", "net_income": "Net income",
              "operating_cash_flow": "Operating cash flow", "capex": "Capital spending",
              "buybacks": "Share buybacks"}
NOT_MEANINGFUL = "not meaningful: the year-earlier figure is zero or negative"

facts = []    # the numbers the AI may use
missing = []  # numbers we wanted but the data does not have


def add(fact_id, name, period, unit, raw, why=None):
    """Turn one raw number into a fact. A missing number is recorded as missing, never invented."""
    if raw is None:
        missing.append({"id": fact_id, "label": name, "period": period,
                        "reason": why or "not in the filings data"})
        return
    value = shown(raw, unit)
    facts.append({"id": fact_id, "label": name, "period": period, "unit": unit,
                  "value": value, "display": UNITS[unit][2].format(value)})


def label(row):
    """A quarter's name, e.g. 'Q2 FY2027' (Logitech's fiscal year ends in March)."""
    return f"Q{row['fiscal_quarter']} FY{row['fiscal_year']}"


# 1) Read the KPI view
con = sqlite3.connect("data/filings.db")
con.row_factory = sqlite3.Row  # read columns by name, e.g. row["revenue"]
rows = [dict(r) for r in con.execute("SELECT * FROM kpi_quarterly ORDER BY period_end")]
by_quarter = {(r["fiscal_year"], r["fiscal_quarter"]): r for r in rows}


def year_before(row):
    """The same quarter one fiscal year earlier, or None if the data does not have it."""
    return by_quarter.get((row["fiscal_year"] - 1, row["fiscal_quarter"]))


def kpi(row, column):
    """One KPI for one quarter. The cash conversion cycle is rebuilt from the three day counts as shown,
    so the cycle the review writes is what its parts add up to (55 + 75 - 87 = 43 days, not 44)."""
    if column == "cash_conversion_cycle_days":
        return cycle(row["dso_days"], row["dio_days"], row["dpo_days"])
    return row[column]


def why_empty(row, column):
    """Why a growth figure is empty when the year-earlier figure is zero or a loss: from a loss of
    USD 37.4m to a profit of USD 19.5m is not 'down 152%'. None for any other reason."""
    if not column.endswith("_yoy") or column.endswith("_change_yoy"):
        return None
    before = year_before(row)
    base = before.get(column.removesuffix("_yoy")) if before else None
    return NOT_MEANINGFUL if base is not None and base <= 0 else None


latest = rows[-1]
last_year = year_before(latest)
if last_year is None:
    raise SystemExit(f"No figures for the quarter a year before {label(latest)}, so nothing can be compared.")

# 2) Latest quarter and the same quarter last year
for prefix, row in (("cur", latest), ("ly", last_year)):
    for column, name, unit in KPIS:
        add(f"{prefix}.{column}", name, label(row), unit, kpi(row, column), why_empty(row, column))
    # The rest of the bridge from gross to operating margin (amortisation, restructuring, ...). Without it a
    # review explained operating margin with the three expense lines alone, and they did not add up.
    add(f"{prefix}.other_costs_pct", "Other operating costs / revenue", label(row), "pct",
        other_costs(row["gross_margin"], row["selling_pct"], row["rnd_pct"], row["admin_pct"],
                    row["operating_margin"]))
# Margin changes come from the margins as shown, so '16.5%, up +0.4 pp from 16.1%' adds up
add("cur.gross_margin_change_yoy", "Gross margin change vs same quarter last year", label(latest), "pp",
    margin_change(latest["gross_margin"], last_year["gross_margin"]))
add("cur.operating_margin_change_yoy", "Operating margin change vs same quarter last year", label(latest), "pp",
    margin_change(latest["operating_margin"], last_year["operating_margin"]))

# 3) Fiscal year to date, straight from the reported year-to-date numbers
months = latest["fiscal_quarter"] * 3
ytd_label = f"{months}M FY{latest['fiscal_year']}"


def ytd(line_item, period_end):
    r = con.execute("SELECT value FROM facts WHERE line_item = ? AND period_end = ? AND months = ?",
                    (line_item, period_end, months)).fetchone()
    return r["value"] if r else None


for line_item, name in (("revenue", "Revenue"), ("net_income", "Net income")):
    now, before = ytd(line_item, latest["period_end"]), ytd(line_item, last_year["period_end"])
    add(f"ytd.{line_item}", f"{name}, fiscal year to date", ytd_label, "usd_m", now)
    growth = now / before - 1 if now is not None and before is not None and before > 0 else None
    add(f"ytd.{line_item}_yoy", f"{name} growth, fiscal year to date", ytd_label, "pct", growth,
        NOT_MEANINGFUL if before is not None and before <= 0 else None)

# 4) Trend: the last 8 quarters of the core series
recent = rows[-8:]
for r in recent:
    key = label(r).lower().replace(" ", "_")  # 'Q2 FY2027' -> 'q2_fy2027'
    add(f"{key}.revenue_yoy", "Revenue growth, year on year", label(r), "pct", r["revenue_yoy"],
        why_empty(r, "revenue_yoy"))
    add(f"{key}.gross_margin", "Gross margin", label(r), "pct", r["gross_margin"])
    add(f"{key}.operating_margin", "Operating margin", label(r), "pct", r["operating_margin"])
    add(f"{key}.dio_days", "Days inventory outstanding (TTM)", label(r), "days", r["dio_days"])

# 5) Data flags: unusual quarters the AI must report as caveats, not explain away.
#    Both sides of each comparison are the margins as shown, so the flag's numbers agree with the report's.
UNUSUAL = "Unusual move. Report it as a caveat; the pack does not say why it happened, so do not explain it."
flags = []
for r in recent:
    # Gross margin is fairly stable through the year -> compare with the median of the other 7 quarters
    margin = shown(r["gross_margin"], "pct")
    others = [shown(o["gross_margin"], "pct") for o in recent if o is not r and o["gross_margin"] is not None]
    if margin is not None and others:
        norm = statistics.median(others)
        if abs(margin - norm) > 4:
            flags.append({"period": label(r), "metric": "Gross margin", "value": f"{margin:.1f}%",
                          "compared_with": f"median of the other recent quarters, {norm:.1f}%", "note": UNUSUAL})
    # Operating margin swings with the seasons -> compare with the same quarter last year
    before = year_before(r)
    change = margin_change(r["operating_margin"], before["operating_margin"]) if before else None
    if change is not None and abs(change) > 0.05:
        flags.append({"period": label(r), "metric": "Operating margin",
                      "value": f"{shown(r['operating_margin'], 'pct'):.1f}%",
                      "compared_with": f"same quarter last year, change {change * 100:+.1f} pp", "note": UNUSUAL})
# A recent quarter calculated from figures as first reported: a later filing restated part of its year only
# (see derived_quarters in sql/views.sql), so this quarter is not on the restated basis
recent_by_end = {r["period_end"]: r for r in recent}
for line_item, period_end in con.execute("SELECT line_item, period_end FROM restated_quarters"):
    if period_end in recent_by_end and line_item in LINE_NAMES:
        flags.append({"period": label(recent_by_end[period_end]), "metric": LINE_NAMES[line_item], "value": "",
                      "compared_with": "a later filing restated only part of its year, so this quarter is "
                                       "calculated from the figures as first reported",
                      "note": "Report it as a caveat: this quarter is on the basis first reported, not the restated one."})
# A flagged quarter inside this fiscal year is part of the year-to-date figures: 6M FY2027 net income growth
# of 31.3% comes mostly from the flagged Q1 (Q2 alone grew 5.5%), so the review must say the 6M figures include it
for flag in flags:
    year, quarter = int(flag["period"][-4:]), int(flag["period"][1])
    if year == latest["fiscal_year"] and quarter <= latest["fiscal_quarter"] and latest["fiscal_quarter"] > 1:
        flag["inside"] = ytd_label
        flag["note"] += (f" It is part of {ytd_label}: say that the {ytd_label} figures include it. It is also "
                         f"part of the trailing-twelve-month figures (working-capital days, cash conversion).")

# 6) Save the pack
snapshot = con.execute("SELECT snapshot FROM load_log ORDER BY loaded_at DESC LIMIT 1").fetchone()["snapshot"]
pack = {
    "company": config.COMPANY,
    "snapshot": snapshot,
    "latest_period": label(latest),
    "latest_period_end": latest["period_end"],
    "method_notes": [
        "All numbers come from the company's 10-Q and 10-K filings (SEC XBRL data).",
        "Q4 figures and most quarterly cash flows are derived: year to date minus the previous year to date.",
        "Cost of goods sold = revenue - gross profit.",
        "Working-capital days use quarter-end balances over trailing-twelve-month (TTM) flows.",
        "Margin changes and the cash conversion cycle are calculated from the rounded figures shown.",
        "Other operating costs = gross margin - the three expense lines - operating margin, as shown, "
        "so the margin lines add up.",
        "Growth is not shown when the year-earlier figure is zero or negative.",
    ],
    "facts": facts,
    "missing": missing,
    "data_flags": flags,
}
out = Path("output/facts_pack.json")
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(pack, indent=1), encoding="utf-8")

print(f"Latest quarter: {pack['latest_period']} (ends {pack['latest_period_end']})")
print(f"Facts: {len(facts)}, missing: {len(missing)}, data flags: {len(flags)}")
for f in flags:
    print(f"  flag: {f['period']} {f['metric']} {f['value']} ({f['compared_with']})")
print(f"Saved: {out}")
