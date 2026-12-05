"""Tests for the checker: it must pass a correct review and catch every kind of mistake.

Run from the project folder:  .venv\\Scripts\\python -m pytest
The fixtures are frozen copies of a real facts pack and of the four reviews Claude wrote from it,
so these tests do not change when new quarterly data arrives.
"""
import json
from pathlib import Path

import pytest

import eval_checker
import validate

FIXTURES = Path(__file__).parent / "fixtures"
PACK = json.loads((FIXTURES / "facts_pack.json").read_text(encoding="utf-8"))
GOOD = (FIXTURES / "review.md").read_text(encoding="utf-8")
SENTENCE = "The pack does not show why growth slowed."  # a sentence with no numbers, used for edits


def errors_after(old, new):
    """Make one change to the approved review and return what the checker says about it."""
    assert old in GOOD, f"the fixture no longer contains {old!r}"
    return validate.check(GOOD.replace(old, new, 1), PACK)


def test_approved_review_passes():
    assert validate.check(GOOD, PACK) == []


def test_wrong_number_is_caught():
    errors = errors_after("44.9% [F:cur.gross_margin]", "45.9% [F:cur.gross_margin]")
    assert any("[F:cur.gross_margin] must come right after its value 44.9%" in e for e in errors)


def test_number_that_only_ends_the_same_is_caught():
    # "15.5%" ends with "5.5%", but it is a different number
    errors = errors_after("rose 5.5% [F:cur.net_income_yoy]", "rose 15.5% [F:cur.net_income_yoy]")
    assert any("[F:cur.net_income_yoy] must come right after" in e for e in errors)


def test_unknown_fact_id_is_caught():
    errors = errors_after("[F:ly.cash]", "[F:ly.cash_balance]")
    assert any("[F:ly.cash_balance] does not exist" in e for e in errors)


def test_number_without_a_source_is_caught():
    errors = errors_after(SENTENCE, "Growth slowed for 3 quarters.")
    assert any("The number '3' has no [F:id] source" in e for e in errors)


def test_period_names_are_not_numbers():
    # Q4, 6M FY2027 and FY2026 contain digits but are names of periods (a false alarm fixed in Phase 6)
    assert errors_after(SENTENCE, "Q4 and 6M FY2027 differ from FY2026.") == []


def test_sign_may_be_dropped_when_the_words_say_it_fell():
    # the fact is -0.5%: "fallen 0.5%" and "-0.5%" are both accepted
    assert "fallen 0.5% [F:ly.inventory_yoy]" in GOOD
    assert errors_after("fallen 0.5%", "fallen -0.5%") == []


@pytest.mark.parametrize("placeholder", ["{{revenue}}", "TBD", "TODO"])
def test_placeholders_are_caught(placeholder):
    errors = errors_after(SENTENCE, f"Growth was {placeholder}.")
    assert any("placeholder" in e for e in errors)


def test_sections_must_be_complete_and_in_order():
    errors = errors_after("## What to watch next quarter", "## Outlook")
    assert any("The sections must be exactly" in e for e in errors)


def test_flagged_figure_must_be_reported():
    caveats = GOOD.split("## Data caveats", 1)[1]
    errors = validate.check(GOOD.replace(caveats, "\n\n- None.\n"), PACK)
    assert any("Data caveats must report the flagged figure" in e for e in errors)


def test_year_to_date_figures_must_say_they_include_a_flagged_quarter():
    # 6M FY2027 net income grew 31.3%, nine-tenths of it from the flagged Q1 FY2027 (Q2 alone grew 5.5%)
    pack = json.loads(json.dumps(PACK))
    for flag in pack["data_flags"]:
        flag["inside"] = "6M FY2027"  # facts.py adds this to a flag on a quarter of the current fiscal year
    assert validate.check(GOOD, pack) == []  # 'both flagged figures feed into the 6M FY2027 results'
    bullet = ("- **Effect on the half-year:** both flagged figures feed into the 6M FY2027 results, including "
              "net income growth of 31.3% [F:ytd.net_income_yoy].\n")
    assert bullet in GOOD
    errors = validate.check(GOOD.replace(bullet, ""), pack)
    assert any("The 6M FY2027 figures include Q1 FY2027, which is flagged" in e for e in errors)


def test_too_short_a_review_is_caught():
    headline_only = GOOD.split("## Growth and profitability")[0]
    errors = validate.check(headline_only, PACK)
    assert any("words; it must have 450 to 650" in e for e in errors)
    assert any("cited numbers; use at least 12" in e for e in errors)


# ---------- the words next to a correct number (direction, comparisons, periods) and HTML ----------

@pytest.mark.parametrize("name", ["draft_phase5.md", "review_phase6.md", "review.md", "review_published.md"])
def test_every_real_review_passes(name):
    # the four reviews Claude actually wrote: a new rule that rejects one of them is a false alarm
    assert validate.check((FIXTURES / name).read_text(encoding="utf-8"), PACK) == []


def test_reversed_direction_is_caught():
    # the outside review's example: net income grew 5.5%, the text says it fell
    errors = errors_after("net income rose 5.5% [F:cur.net_income_yoy]", "net income fell 5.5% [F:cur.net_income_yoy]")
    assert any("the word says it went down, but the fact is 5.5%" in e for e in errors)


def test_minus_sign_dropped_without_a_word_that_says_so_is_caught():
    errors = errors_after("at -0.1% [F:q4_fy2025.revenue_yoy]", "at 0.1% [F:q4_fy2025.revenue_yoy]")
    assert any("is -0.1%. Keep the minus sign" in e for e in errors)


def test_direction_against_last_year_is_caught():
    errors = errors_after("Selling and marketing rose to 18.0%", "Selling and marketing fell to 18.0%")
    assert any("'fell' does not fit the numbers: 18.0% [F:cur.selling_pct] is higher than 16.8%" in e for e in errors)


def test_current_and_earlier_figures_swapped_are_caught():
    errors = errors_after("fell to USD 163.6m [F:cur.operating_cash_flow] from USD 228.8m [F:ly.operating_cash_flow]",
                          "fell to USD 228.8m [F:ly.operating_cash_flow] from USD 163.6m [F:cur.operating_cash_flow]")
    assert any("are the wrong way round: 'from' must introduce the earlier figure" in e for e in errors)


def test_wrong_period_is_caught():
    # the outside review's other example: the current revenue figure said to be another quarter's
    errors = errors_after("[F:cur.revenue] in Q2 FY2027", "[F:cur.revenue] in Q1 FY2027")
    assert any("is the Q2 FY2027 figure (Revenue), but the text names Q1 FY2027" in e for e in errors)


def test_current_figure_called_a_year_ago_is_caught():
    errors = errors_after(SENTENCE, "Revenue was USD 1,218.8m [F:cur.revenue] a year ago.")
    assert any("but the text says it is from a year ago" in e for e in errors)


def test_html_is_caught():
    errors = errors_after(SENTENCE, "Growth <b>slowed</b>.")
    assert any("Remove the HTML '<b>'" in e for e in errors)


# ---------- the second outside review: a right number with a wrong claim around it ----------

def test_added_sign_is_caught():
    # net income grew 5.5%; a minus sign written before it says the opposite
    errors = errors_after(SENTENCE, "Net income growth was -5.5% [F:cur.net_income_yoy].")
    assert any("has the wrong sign: the fact is 5.5%" in e for e in errors)


def test_direction_word_after_the_number_is_caught():
    errors = errors_after(SENTENCE, "Net income was 5.5% [F:cur.net_income_yoy] lower than a year earlier.")
    assert any("the word says it went down, but the fact is 5.5%" in e for e in errors)


@pytest.mark.parametrize("sentence", [
    "Net income rose 5.5% [F:cur.net_income_yoy] to USD 170.7m [F:ly.net_income].",  # last year's, as this year's
    "Gross margin this quarter was 49.5% [F:q1_fy2027.gross_margin].",                # last quarter's, as this one's
])
def test_figure_from_another_period_must_say_so(sentence):
    errors = errors_after(SENTENCE, sentence)
    assert any("but its sentence does not say so" in e for e in errors)


@pytest.mark.parametrize("sentence, named", [
    ("Free cash flow was USD 163.6m [F:cur.operating_cash_flow].", "free cash flow"),
    ("Gross margin was 16.5% [F:cur.operating_margin].", "gross margin"),
    ("Inventory days were 55 days [F:cur.dso_days].", "inventory days"),
])
def test_figure_under_another_measures_name_is_caught(sentence, named):
    errors = errors_after(SENTENCE, sentence)
    assert any(f"but the words before it name {named}" in e for e in errors)


@pytest.mark.parametrize("sentence", [
    "Revenue was USD 1,218.8m [F:cur.revenue] in Q2 FY2027, up 5.5% [F:cur.net_income_yoy].",  # net income's growth
    "Cash stood at USD 1,507.6m [F:cur.cash], up from USD 517.7m [F:ly.inventory] a year earlier.",
])
def test_figure_joined_to_another_measure_is_caught(sentence):
    # nothing names the second figure, so it reads as more of the first one's measure
    assert any("so it reads as the same measure" in e for e in errors_after(SENTENCE, sentence))


def test_period_named_after_the_next_figure_does_not_place_this_one():
    # 'in Q1 FY2027' places the 49.5% after it, not the 43.4% (a Q2 FY2026 figure that reads as this quarter's)
    errors = errors_after(SENTENCE, "Gross margin of 43.4% [F:ly.gross_margin] compares with 49.5% "
                                    "[F:q1_fy2027.gross_margin] in Q1 FY2027.")
    assert any("43.4% [F:ly.gross_margin] is the Q2 FY2026 figure" in e for e in errors)


def test_false_highest_or_lowest_is_caught():
    # 75 days is the highest of the eight quarters in the pack, not the lowest
    errors = errors_after(SENTENCE, "Days inventory outstanding of 75 days [F:cur.dio_days] is the lowest of the "
                                    "last eight quarters.")
    assert any("'lowest of the last eight quarters' does not fit the numbers" in e for e in errors)


def test_reversed_comparison_of_two_figures_is_caught():
    errors = errors_after(SENTENCE, "Gross margin of 44.9% [F:cur.gross_margin] was higher than the 49.5% "
                                    "[F:q1_fy2027.gross_margin] of Q1 FY2027.")
    assert any("'higher' does not fit the numbers" in e for e in errors)


@pytest.mark.parametrize("sentence, problem", [
    ("Management plans buybacks of USD 50M next quarter.", "The number '50' has no [F:id] source"),  # not a '6M'
    ("Inventory nearly doubled.", "'doubled' is a quantity in words"),
])
def test_uncited_quantities_are_caught(sentence, problem):
    assert any(problem in e for e in errors_after(SENTENCE, sentence))


@pytest.mark.parametrize("sentence", [
    "The cash conversion cycle improved to 44 days [F:cur.cash_conversion_cycle_days] "
    "from 46 days [F:ly.cash_conversion_cycle_days].",                       # 'improved' is not 'up'
    "Operating cash flow fell from USD 228.8m [F:ly.operating_cash_flow] to USD 163.6m [F:cur.operating_cash_flow].",
    "A year earlier, net margin was 14.4% [F:ly.net_margin], against 14.8% [F:cur.net_margin] now.",
    "Gross margin fell back to 44.9% [F:cur.gross_margin] from 49.5% [F:q1_fy2027.gross_margin] in Q1 FY2027.",
    "Q4 FY2025 saw a decline of 0.1% [F:q4_fy2025.revenue_yoy].",  # names its quarter: after the 6M figures,
                                                                   # 'That was a decline' read as the half-year's
    "The 0.1% [F:q4_fy2025.revenue_yoy] fall in Q4 FY2025 was the only one.",
    "For 6M FY2027, net income rose 31.3% [F:ytd.net_income_yoy] to USD 415.7m [F:ytd.net_income].",
    "Compared with Q2 FY2026, revenue rose to USD 1,218.8m [F:cur.revenue].",
    "Q1 FY2027 and Q2 FY2027 gross margins were 49.5% [F:q1_fy2027.gross_margin] and 44.9% [F:cur.gross_margin].",
    # correct sentences the rules added after the second outside review must let through
    "Inventory grew faster than revenue, up 7.6% [F:cur.inventory_yoy].",            # two measures named
    "Revenue growth of 2.8% [F:cur.revenue_yoy] was lower than the 6.9% [F:q1_fy2027.revenue_yoy] of Q1 FY2027.",
    "Net income was 5.5% [F:cur.net_income_yoy] higher than a year earlier.",
    "Operating cash flow was 1.25x [F:cur.cash_conversion_ttm] net income over the last twelve months.",
    "The highest of the last eight quarters was 75 days [F:cur.dio_days] of inventory.",
    "Selling and marketing expense was 18.0% [F:cur.selling_pct] of revenue, against 16.8% [F:ly.selling_pct].",
    "Buybacks were below the USD 212.3m [F:ly.free_cash_flow] of free cash flow a year earlier.",
    "Days inventory outstanding could return to recent levels such as 65 days [F:q4_fy2026.dio_days].",
    "DSO, DIO and DPO were 55 days [F:cur.dso_days], 75 days [F:cur.dio_days] and 87 days [F:cur.dpo_days].",
    "Free cash flow of USD 148.8m [F:cur.free_cash_flow] was below the USD 170.8m [F:cur.buybacks] spent on buybacks.",
    "Buybacks of USD 106.6m [F:ly.buybacks] were below the USD 212.3m [F:ly.free_cash_flow] of free cash flow "
    "in Q2 FY2026.",                                                     # one period phrase for two figures
    "For 6M FY2027, revenue rose 4.8% [F:ytd.revenue_yoy]. Net income for the same period was USD 415.7m "
    "[F:ytd.net_income].",                                               # the period named one sentence before
])
def test_correct_wording_is_not_flagged(sentence):
    assert errors_after(SENTENCE, sentence) == []


def test_error_injection_catch_rates():
    # the table in the README: if a change to the checker makes it miss more, or flag correct text, this fails
    results, (edits, false_alarms), _, _ = eval_checker.run()
    rate = {label: caught / total for label, (total, caught) in results.items()}
    assert rate["Wrong number"] == 1
    assert rate["Current and earlier figure swapped"] == 1
    assert rate["Raw HTML"] == 1
    assert rate["Wrong direction (word or minus sign)"] >= 0.9
    assert rate["Wrong period named"] >= 0.95
    # the mistake types added after the second outside review (the checker before it caught 24%, 42%, 18% and 0%)
    assert rate["Minus sign added"] == 1
    assert rate["Another period's figure, period not named"] >= 0.95
    assert rate["Another measure's figure"] >= 0.9
    assert rate["Highest and lowest swapped"] == 1
    assert false_alarms == 0
