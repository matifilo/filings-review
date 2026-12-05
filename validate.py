"""Phase 6: the checker. It reads a draft and lists every broken rule - it never fixes anything itself.

Run it alone to check output/draft.md (costs nothing, no AI involved):
    .venv\\Scripts\\python validate.py
"""
import json
import re
import sys
from pathlib import Path

SECTIONS = ["Headline", "Growth and profitability", "Working capital and cash",
            "What to watch next quarter", "Data caveats"]
MIN_WORDS, MAX_WORDS = 450, 650
MIN_CITED = 12  # a draft that avoids numbers would pass every other test

CITATION = re.compile(r"\[F:([^\]]*)\]")                 # [F:cur.revenue] -> cur.revenue
# Q2 FY2027, 6M FY2027, FY2026, Q4. Not a bare '50M': in 'USD 50M' that is a number like any other
PERIOD = re.compile(r"\b(?:Q[1-4](?: FY\d{4})?|\d{1,2}M FY\d{4}|FY\d{4})\b")
LIST_NUMBER = re.compile(r"^\s*\d+\.\s", re.MULTILINE)   # "1. " at the start of a list line
NUMBER = re.compile(r"\d[\d,.]*")
# A quantity in words is a number too ('inventory doubled'), and no fact stands behind it
QUANTITY_WORDS = re.compile(r"\b(?:doubled|doubling|tripled|tripling|halved|halving|twice|thrice|"
                            r"(?:two|three|four|five|ten)fold|(?:one|two)[- ]thirds?|a third of)\b", re.I)
PERIOD_NAME = r"(?:Q[1-4]|\d{1,2}M) FY\d{4}"            # a full period name, as the pack writes it
HTML_TAG = re.compile(r"<[A-Za-z/!?][^>\n]{0,60}>?")    # <b>, </p>, <img ...>, <!-- ...
TREND_ID = re.compile(r"q[1-4]_fy\d{4}\.\w+")            # q1_fy2027.gross_margin: one of the last eight quarters
SENTENCE_END = re.compile(r"(?<!\bvs)(?<!\be\.g)(?<!\bi\.e)[.!?](?=\s)|\n")  # 'vs.' and 'e.g.' end no sentence
MINUS_SIGNS = "-−–"                            # hyphen, minus sign, en dash

# Words that say which way a number moved. Not 'improved' or 'weakened': they say better or worse,
# and a cash conversion cycle that "improved to 44 days from 46 days" went down.
UP = {"rose", "risen", "rise", "rises", "rising", "up", "grew", "grown", "increased", "increase", "increases",
      "higher", "gain", "gained", "gains", "climbed", "jumped", "jump", "lengthened", "widened", "expanded",
      "accelerated"}
DOWN = {"fell", "fallen", "fall", "falls", "falling", "down", "declined", "decline", "declines", "decreased",
        "decrease", "decreases", "lower", "dropped", "drop", "shrank", "contracted", "eased", "slowed",
        "shortened", "narrowed", "slipped", "loss"}
NOUNS = {"rise", "increase", "gain", "jump", "decline", "decrease", "fall", "drop", "loss"}  # 'a 0.5% decline'
NEGATIVE = re.compile(r"\b(?:negative|outflows?|loss(?:es)?|deficit|shortfall|minus)\b", re.I)  # 'an outflow of USD 40.9m'
# One of those words (any case), longest first so 'rises' is not read as 'rise'
DIRECTION = r"\b(?i:(" + "|".join(sorted(UP | DOWN, key=len, reverse=True)) + r"))\b"
COMPARING = re.compile(r"\b(?:than|below|above|against|from|with|versus|vs|since|over)\b")
COMPARATIVE = {"above": 1, "more": 1, "below": -1, "less": -1}  # 'X above Y' needs X > Y, like 'X higher than Y'
# 'lower' or 'higher' right after a change: '5.5% [F:..] lower than a year earlier'. Not when 'than' and
# another figure follow: '2.8% lower than the 6.9% of Q1' compares two rates, it does not say growth fell.
AFTER_DIRECTION = re.compile(r"\s*(higher|lower)\b(?!\s+than\s+(?:the\s+)?(?:USD\s+)?[+-]?\d)", re.I)

# Words that place a figure in time without naming its period
YEAR_AGO = re.compile(r"\b(?:a year (?:ago|earlier|before)|(?:last|prior|previous) year|year[- ](?:ago|earlier)|"
                      r"the year before)\b", re.I)
LAST_QUARTER = re.compile(r"\b(?:(?:last|previous|prior|preceding) quarter|a quarter (?:ago|earlier)|"
                          r"the quarter before|sequential(?:ly)?)\b", re.I)
YEAR_TO_DATE = re.compile(r"\b(?:year[- ]to[- ]date|ytd|(?:first |the )half|half[- ]year|"
                          r"(?:first )?(?:three|six|nine|twelve) months|full[- ]year)\b", re.I)
SAME_PERIOD = re.compile(r"\b(?:the same|that) (?:period|half|half-year|six months|quarter|year)\b", re.I)
# ...or say, right before it, that it is not the current figure: 'recent levels such as 65 days'
RECENT_PAST = re.compile(r"\b(?:recent|earlier|previous|prior|past|preceding)\s+(?:quarters?|levels?|periods?|"
                         r"figures?|readings?)\s+(?:such as|like|including|of|at)\s+(?:the\s+)?$", re.I)
# Two figures with nothing but small words between them are about the same measure, in the same or another
# period: 'USD 1,218.8m [F:..] in Q2 FY2027, up 2.8%', 'X, up from Y', 'X compares with Y', '6.9% in Q1 FY2027
# and 6.3% in Q2 FY2026'. (Not 'and' within one period: 'DSO, DIO and DPO were 55, 75 and 87 days'.)
TIME_PHRASE = (r"(?:(?:in|for|during|of)\s+" + PERIOD_NAME + r"|a year (?:ago|earlier|before)|last quarter|"
               r"in the quarter)")
JOINED = re.compile(r",?\s+(?:" + TIME_PHRASE + r"\s*,?\s+)?(?:(?:of|to|on)\s+(?:net\s+)?(?:revenue|sales)\s*,?\s+)?"
                    r"(?:(?:and|up|down|to|by|of|on|a|an|the|is|was|were|are|still|also|well|far|slightly|just|only|"
                    r"rise|gain|fall|decline|increase|decrease|rising|falling|growing|grew|rose|fell|which|from|"
                    r"against|compare[sd]?\s+(?:with|to)|versus|vs\.?|matching|the same as|above|below|"
                    r"(?:higher|lower|more|less) than)\s+)+", re.I)
# A figure brought in as the one compared against: 'from 16.8%', 'against 14.4%', 'slightly below 1.29x'
INTRODUCED = re.compile(r"\b(?:from|against|compared (?:with|to)|versus|vs\.?|than|matching|the same as|"
                        r"level with|unchanged from|above|below|over|under|ahead of|behind|beyond)\s+"
                        r"(?:(?:the|a|an|its|only|just|about|low|high|peak|of)\s+)*$", re.I)
# A measure named as the thing compared against is not what the next number is about:
# 'exceeded free cash flow ... well above the USD 106.6m [F:ly.buybacks]', 'faster than revenue growth'
COMPARED_NAME = re.compile(r"\b(?:than|above|below|against|exceed(?:s|ed|ing)?|over|versus|vs\.?|with|ahead of|"
                           r"behind|outpac(?:es|ed|ing)|beyond|relative to)\s+(?:(?:the|its|their|a|an)\s+)?$", re.I)

# What each measure is called. A clause may name more than one measure ('inventory grew faster than
# revenue, up 7.6%'), so a number fails only when the words before it name measures and none is its own.
METRIC_NAMES = {
    "revenue": ["revenue", "revenues", "net sales", "sales", "top line", "top-line"],
    "gross_margin": ["gross margin", "gross margins", "gross profit"],
    "operating_margin": ["operating margin", "operating margins", "operating income", "operating profit"],
    "net_margin": ["net margin", "net income", "net profit", "earnings"],
    "rnd_pct": ["r&d", "research and development"],
    "selling_pct": ["selling and marketing", "sales and marketing", "selling", "marketing"],
    "admin_pct": ["general and admin", "general and administrative", "g&a", "admin", "administrative"],
    "net_income": ["net income", "net profit", "net loss", "earnings", "profit"],
    "operating_cash_flow": ["operating cash flow", "cash from operations", "operating cash", "cash flow",
                            "cash generation"],
    "free_cash_flow": ["free cash flow", "fcf", "cash flow", "cash generation"],
    "buybacks": ["buybacks", "buyback", "share repurchases", "repurchases", "cash returns", "cash returned",
                 "returned to shareholders"],
    "cash": ["cash and cash equivalents", "cash balance", "cash"],
    "dso_days": ["days sales outstanding", "dso", "receivable days", "receivables days", "receivables"],
    "dio_days": ["days inventory outstanding", "dio", "inventory days", "inventory"],
    "dpo_days": ["days payables outstanding", "dpo", "payable days", "payables days", "payables"],
    "cash_conversion_cycle_days": ["cash conversion cycle", "cash cycle", "cash conversion"],
    "cash_conversion_ttm": ["cash conversion", "operating cash flow", "cash flow", "net income", "earnings"],
    "inventory": ["inventory", "inventories"],
    "other_costs_pct": ["other operating costs", "other operating expenses", "other costs", "other expenses"],
}
NAME_TO_MEASURES = {}
for _measure, _names in METRIC_NAMES.items():
    for _name in _names:
        NAME_TO_MEASURES.setdefault(_name, set()).add(_measure)
# longest first, so 'free cash flow' is read as itself and not as 'cash flow' or 'cash'
METRIC_NAME = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in sorted(NAME_TO_MEASURES, key=len, reverse=True))
                         + r")\b", re.I)
# A measure named right after its figure: '14.8% [F:..] net margin', 'USD 106.6m [F:..] of buybacks',
# 'USD 170.8m [F:..] spent on buybacks' (not after 'and' or 'while': that starts the next thing)
NAMED_AFTER = re.compile(r"(?:\s+(?!(?:and|or|but|while|whereas|with|as|than|against|from)\b)[\w&'-]+){0,2}?\s+"
                         r"(?:the\s+)?(" + METRIC_NAME.pattern + ")", re.I)
RATIO_OF = re.compile(r"\b(?:of|to|on|per)\s+(?:net\s+)?(?:revenue|sales)\b", re.I)  # '18.0% of revenue' names no measure
# 'the highest of the last eight quarters' (not 'second-highest', not '... except Q4 FY2025')
SUPERLATIVE = re.compile(r"(?<![\w-])(?<!second )(?<!third )(highest|lowest)\b(?:\s+[\w-]+){0,3}?\s+"
                         r"(?:of|in|over|across)\s+(?:the\s+)?(?:last|past|latest|recent)\s+eight\s+quarters\b"
                         r"(?!,?\s+(?:except|apart from|other than|bar|but for|excluding|after|behind|before))", re.I)


def way(word):
    """+1 for a word that says up, -1 for down, 0 for any other word."""
    word = word.lower()
    return 1 if word in UP else -1 if word in DOWN else 0


def measure_of(fact_id):
    """The measure a fact is about: 'cur.gross_margin_change_yoy' -> 'gross_margin', 'ly.revenue_yoy' -> 'revenue'."""
    return fact_id.partition(".")[2].removesuffix("_yoy").removesuffix("_change")


def previous_quarter(period):
    """'Q2 FY2027' -> 'Q1 FY2027', 'Q1 FY2027' -> 'Q4 FY2026'."""
    quarter, year = int(period[1]), int(period[-4:])
    return f"Q{quarter - 1} FY{year}" if quarter > 1 else f"Q4 FY{year - 1}"


def named_after(draft, end, fact):
    """Is the fact's own measure named right after it: '14.8% [F:..] net margin', 'USD 106.6m [F:..] of buybacks'?"""
    m = NAMED_AFTER.match(draft[end:end + 80])
    return bool(m) and measure_of(fact["id"]) in NAME_TO_MEASURES[m.group(1).lower()]


def sentence_bounds(draft, start, end):
    """Where the sentence around draft[start:end] begins and ends."""
    begin = max((m.end() for m in SENTENCE_END.finditer(draft, 0, start)), default=0)
    stop = SENTENCE_END.search(draft, end)
    return begin, stop.start() if stop else len(draft)


def check_words(draft, matched, facts):
    """The number is right (step 3 checked it); do the words next to it say the same thing?

    a) Direction of a change: 'rose 5.5%' needs a positive fact, 'fell 5.5%' a negative one, and so does
       '5.5% lower than a year earlier'. Only for growth and change facts (ids ending in _yoy): '44.9%' has
       no direction of its own. A minus sign may only be dropped when the words say so ('fell 0.1%',
       'an outflow of USD 40.9m').
    b) Two figures of the same kind: 'fell to X from Y' needs X below Y ('rose to', ', up from',
       'fell from Y to X' alike). 'Buybacks rose to X' with no 'from' is read as against last year.
       For the same measure in two quarters, 'from' and 'against' must introduce the earlier quarter.
    c) Period: 'X in Q1 FY2027' needs X to be a Q1 FY2027 fact (also 'For 6M FY2027, revenue was X'
       and '- **Q1 FY2027 gross margin:** X'), and 'X a year ago' must not be the current quarter's figure.
    d) Measure: when the words before a number name measures, one of them must be the one it cites:
       'free cash flow was USD 163.6m' citing operating cash flow fails. A figure joined to the one before it
       by small words only ('USD 1,218.8m [F:cur.revenue], up 5.5%', 'X from Y') must be the same measure.
    e) A figure from another period (a year earlier, an earlier quarter, the year to date) must say so before
       it in its sentence or right after it, or be the figure compared against ('from 16.8%', 'against
       14.4%'). Without that it reads as this quarter's: 'net income rose 5.5% to USD 170.7m
       [F:ly.net_income]' fails.
    f) 'The highest (lowest) of the last eight quarters' must be true of the eight-quarter trend facts.
    """
    errors = []
    latest = next(f["period"] for f in facts.values() if f["id"].startswith("cur."))
    year_earlier = next((f["period"] for f in facts.values() if f["id"].startswith("ly.")), None)
    quarter_before = previous_quarter(latest)
    current = {f["period"] for f in facts.values() if f["id"].startswith(("cur.", "ytd."))}
    # For each cited number, the words before it: back to the previous number or the start of the sentence
    leads = [re.split(r"(?<!\bvs)(?<!\be\.g)(?<!\bi\.e)[.!?;:](?=[\s*])|\n|\]", draft[max(0, start - 300):start])[-1]
             for _, _, start, _ in matched]
    next_to = r"\s+(?:(?:by|of|only|just|about)\s+)*$"  # 'rose 5.5%', 'a gain of +1.5 pp', 'rose by only +0.3 pp'

    for i, ((fact, written, start, end), lead) in enumerate(zip(matched, leads)):
        cite = f"{written} [F:{fact['id']}]"
        after = draft[end:end + 60]
        word = re.search(DIRECTION + next_to, lead)
        if not word and re.search(r"\b(?i:a|an|the)\s+$", lead):  # 'the 0.5% [F:...] decline seen a year ago'
            word = re.match(r"\s+(" + "|".join(NOUNS) + r")\b", after)
        if not word:  # '5.5% [F:...] lower than a year earlier'
            word = AFTER_DIRECTION.match(after)
        said = way(word.group(1)) if word else 0
        # a) direction of a change
        if fact["id"].endswith("_yoy") and fact["value"] != 0 and said and said != (1 if fact["value"] > 0 else -1):
            errors.append(f"'{word.group(1)} {cite}': the word says it went {'up' if said > 0 else 'down'}, but "
                          f"the fact is {fact['display']} ({fact['label']}, {fact['period']}). Use a word that fits.")
        if "-" in fact["display"] and "-" not in written and said != -1 and not NEGATIVE.search(lead):
            errors.append(f"{cite} is {fact['display']}. Keep the minus sign, or say that it is a fall or "
                          f"negative (e.g. 'fell {written}', 'an outflow of {written}').")
        # c) period named right after the number, earlier in its clause, or in its bullet's label
        named = re.match(r"\s+(?:[a-z]+\s+)?(?:in|of|for|during)\s+(" + PERIOD_NAME + ")", after)
        if not named:  # earlier in the same clause: 'For 6M FY2027, revenue was X', 'grew Q2 FY2027 revenue to X'
            in_lead = list(re.finditer("(" + PERIOD_NAME + ")", lead))
            named = in_lead[0] if len(in_lead) == 1 and "," not in lead[in_lead[0].end():].removeprefix(",") \
                else None  # two periods ('Q1 and Q2 FY2027 margins were X and Y'): too ambiguous to check
            if named:
                word_before = (lead[:named.start()].split() or [""])[-1]
                if (COMPARING.search(lead[named.end():]) or COMPARING.fullmatch(word_before)
                        or re.match(r"\s+(?:[a-z]+\s+)?(?:in|of|for|during)\s+" + PERIOD_NAME, lead)):
                    # 'In Q2 FY2027, margin was below the 49.5% ...', 'since Q4 FY2025', or the period
                    # belongs to the number before ('66 days [F:..] in Q1 FY2027 and 70 days'): not about this one
                    named = None
        if not named:  # '- **Gross margin, Q1 FY2027:** reported at 49.5%': the first number of a labelled bullet
            line = draft[draft.rfind("\n", 0, start) + 1:start]
            label = re.match(r"\s*[-*]\s+\*\*([^*]+)\*\*", line)
            in_label = re.findall(PERIOD_NAME, label.group(1)) if label else []
            if len(in_label) == 1 and "[F:" not in line:
                named = re.search("(" + PERIOD_NAME + ")", label.group(1))
        if named and named.group(1) != fact["period"]:
            errors.append(f"{cite} is the {fact['period']} figure ({fact['label']}), but the text names "
                          f"{named.group(1)} for it.")
        if re.match(r"\s+a year (?:ago|earlier|before)\b", after) and fact["period"] in current:
            errors.append(f"{cite} is the {fact['period']} figure, but the text says it is from a year ago.")
        # d) the measure named before the number must be the one it cites. Not for a figure brought in as the
        #    one compared against ('buybacks were below the USD 212.3m of free cash flow'): its name may follow it
        words_before = RATIO_OF.sub(" ", lead)
        named_in_lead = list(METRIC_NAME.finditer(words_before))
        names = [m.group().lower() for m in named_in_lead if not COMPARED_NAME.search(words_before[:m.start()])]
        from_label = False
        if not named_in_lead and lead.lstrip().startswith("**"):  # '- **Gross margin:** whether it holds near X'
            label = re.match(r"\s*[-*]?\s*\*\*([^*]+)\*\*", draft[draft.rfind("\n", 0, start) + 1:start])
            names = [m.group().lower() for m in METRIC_NAME.finditer(label.group(1))] if label else []
            from_label = bool(names) and not named_after(draft, end, fact)  # the bullet's topic, compared or not
        if (names and (from_label or not INTRODUCED.search(lead))
                and not any(measure_of(fact["id"]) in NAME_TO_MEASURES[n] for n in names)):
            errors.append(f"{cite} is {fact['label']} ({fact['period']}), but the words before it name "
                          f"{' and '.join(dict.fromkeys(names))}. Cite the fact for the measure you name, "
                          f"or name the measure you cite.")
        # e) a figure from another period must say so; without that it reads as the current quarter's
        if fact["period"] != latest:
            # the words that can place it: before it in its sentence, or after it up to the next cited figure
            # of another period ('X compares with Y a year ago' places Y, not X; 'buybacks of X were below the
            # Y of free cash flow in Q2 FY2026' places both when X and Y are both Q2 FY2026 facts)
            begin, stop = sentence_bounds(draft, start, end)
            following = next((s for f, _, s, _ in matched[i + 1:] if s < stop
                              and (f["period"] != fact["period"] or f["id"] == fact["id"])), stop)
            near = CITATION.sub(" ", draft[begin:start] + " " + draft[end:following])  # 'ytd' in an id says nothing
            if SAME_PERIOD.search(near):  # 'Net income for the same period was X': the sentence before names it
                before_begin, _ = sentence_bounds(draft, max(begin - 1, 0), max(begin - 1, 0))
                near += " " + CITATION.sub(" ", draft[before_begin:begin])
            placed = (fact["period"] in near
                      or (fact["period"] == year_earlier and YEAR_AGO.search(near))
                      or (fact["period"] == quarter_before and LAST_QUARTER.search(near))
                      or (fact["id"].startswith("ytd.") and YEAR_TO_DATE.search(near))
                      or (not fact["id"].startswith("ytd.") and RECENT_PAST.search(lead))
                      or INTRODUCED.search(lead))
            if not placed:
                errors.append(f"{cite} is the {fact['period']} figure ({fact['label']}), but its sentence does "
                              f"not say so, so it reads as {latest}. Name its period (e.g. 'in {fact['period']}') "
                              f"or bring it in as the figure compared against ('from', 'against').")

    # b) two figures of the same kind, compared with a direction word
    def against(word, new, old):
        if (way(word) or COMPARATIVE.get(word.lower(), 0)) * (new["value"] - old["value"]) < 0:
            errors.append(f"'{word}' does not fit the numbers: {new['display']} [F:{new['id']}] is "
                          f"{'lower' if new['value'] < old['value'] else 'higher'} than {old['display']} "
                          f"[F:{old['id']}]. Check which figure is the current one and which way it moved.")

    def when(f):
        """(fiscal year, quarter) of a quarterly fact, for putting two of them in order; None otherwise."""
        m = re.fullmatch(r"Q([1-4]) FY(\d{4})", f["period"])
        return (int(m.group(2)), int(m.group(1))) if m else None

    paired = set()  # numbers already compared with the figure next to them
    for i, ((f1, w1, s1, e1), (f2, w2, s2, e2), lead) in enumerate(zip(matched, matched[1:], leads)):
        gap = draft[e1:s2]
        # 'fell to USD 148.8m [F:cur.free_cash_flow] from USD 228.8m [F:ly.operating_cash_flow]',
        # 'USD 1,218.8m [F:cur.revenue], up 5.5% [F:cur.net_income_yoy]': no measure named between them,
        # so the second must be the first one's measure (unless its own name follows it)
        joined = "\n" not in gap and JOINED.fullmatch(gap)
        a_list = (f1["period"] == f2["period"]  # 'DSO, DIO and DPO were 55 days, 75 days and 87 days'
                  and re.sub(TIME_PHRASE, " ", gap, flags=re.I).replace(",", " ").split() == ["and"])
        if (joined and not a_list and measure_of(f1["id"]) != measure_of(f2["id"])
                and not named_after(draft, e2, f2)):
            errors.append(f"{w2} [F:{f2['id']}] is {f2['label']}, but no measure is named between it and "
                          f"{w1} [F:{f1['id']}] ({f1['label']}), so it reads as the same measure. Cite the fact "
                          f"for that measure, or name the one you cite.")
            paired.update((i, i + 1))
            continue
        if f1["unit"] != f2["unit"]:
            continue
        # b1) the same measure for two quarters: 'from' and 'against' introduce the EARLIER one
        if f1["id"].partition(".")[2] == f2["id"].partition(".")[2] and when(f1) and when(f2):
            sentence = re.split(r"[.!?](?=\s)|\n", draft[max(0, s1 - 300):s1])[-1]
            about_last_year = re.search(r"year (?:ago|earlier|before)|(?:last|prior|previous) year", sentence, re.I)
            if re.fullmatch(r",?\s+(?:[a-z&]+\s+){0,4}?from\s+", gap):
                first_is_later, connector = True, "from"
            elif re.fullmatch(r"\s+to\s+", gap) and re.search(r"\bfrom\s+$", lead):
                first_is_later, connector = False, "from"
            elif re.fullmatch(r",?\s+(?:[a-z]+\s+){0,2}?(?:against|compared with|versus|vs)\s+", gap) \
                    and not about_last_year:
                first_is_later, connector = True, "against"
            else:
                first_is_later = None
            if first_is_later is not None and (when(f1) > when(f2)) != first_is_later:
                errors.append(f"{w1} [F:{f1['id']}] ({f1['period']}) and {w2} [F:{f2['id']}] ({f2['period']}) "
                              f"are the wrong way round: '{connector}' must introduce the earlier figure.")
                paired.update((i, i + 1))
                continue
        word, new, old = None, (i, f1), (i + 1, f2)
        m = re.search(DIRECTION + r"\s+(?:[a-z]+\s+)?to\s+$", lead)
        if m and re.fullmatch(r"\s+(?:[a-z&]+\s+){0,3}?from\s+", gap):     # 'rose to X of revenue from Y'
            word = m.group(1)
        elif m := re.fullmatch(r",?\s+(?:[a-z]+\s+){0,2}?" + DIRECTION + r"\s+from\s+", gap):  # 'X, up from Y'
            word = m.group(1)
        elif re.fullmatch(r"\s+to\s+", gap):                                 # 'fell from Y to X'
            m = re.search(DIRECTION + r"\s+(?:[a-z]+\s+)?from\s+$", lead)
            word, new, old = (m.group(1) if m else None), (i + 1, f2), (i, f1)
        elif m := re.fullmatch(r",?\s+(?:[a-z]+\s+){0,2}?(higher|lower|above|below|more|less)\s+(?:than\s+)?"
                               r"(?:the\s+)?", gap):                         # 'X was higher than Y', 'X, below the Y'
            word = m.group(1)
        if word:
            paired.add(new[0])
            against(word, new[1], old[1])

    # b2) 'buybacks rose to USD 170.8m [F:cur.buybacks].' with no 'from': the only other figure the pack has
    #     for buybacks is last year's, so that is what it rose from. (Not for measures that also have
    #     trend quarters: 'gross margin fell to 44.9%' may mean from Q1 FY2027's 49.5%.)
    for i, ((fact, written, start, end), lead) in enumerate(zip(matched, leads)):
        prefix, _, measure = fact["id"].partition(".")
        m = re.search(DIRECTION + r"\s+(?:[a-z]+\s+)?to\s+$", lead)
        same_measure = {f for f in facts if f.partition(".")[2] == measure}
        if prefix == "cur" and m and i not in paired and same_measure == {fact["id"], "ly." + measure}:
            against(m.group(1), fact, facts["ly." + measure])

    # f) the highest or lowest of the last eight quarters
    errors += check_superlatives(draft, matched, facts)
    return errors


def check_superlatives(draft, matched, facts):
    """'The highest (lowest) of the last eight quarters' must be true of the trend facts. It is about a
    figure cited before it in its sentence; if there is none, one in the sentence before or later in its
    own ('That is the highest of the last eight quarters' follows the figure it is about)."""
    errors = []
    for m in SUPERLATIVE.finditer(draft):
        highest = m.group(1).lower() == "highest"
        begin, stop = sentence_bounds(draft, m.start(), m.end())
        candidates = [f for f, _, start, _ in matched if begin <= start < m.start()]
        if not candidates:  # not a figure brought in after it as the one compared against ('up from a low of 60 days')
            before_begin, _ = sentence_bounds(draft, max(begin - 1, 0), max(begin - 1, 0))
            candidates = [f for f, _, start, _ in matched if before_begin <= start < begin
                          or (m.end() <= start < stop and not INTRODUCED.search(draft[m.end():start]))]
        if not candidates:
            continue  # nothing cited near it: what it is about cannot be told
        series = {}
        for f in candidates:
            trend = [t for t in facts.values()
                     if TREND_ID.fullmatch(t["id"]) and t["id"].partition(".")[2] == f["id"].partition(".")[2]]
            if trend:
                series[f["id"]] = (f, trend)
        if not series:
            errors.append(f"'{m.group()}' cannot be checked: the facts pack has no eight-quarter series for "
                          f"{candidates[0]['label']}. Remove it.")
            continue
        extreme = max if highest else min
        if not any(f["value"] == extreme([f["value"]] + [t["value"] for t in trend]) for f, trend in series.values()):
            f, trend = next(iter(series.values()))
            top = extreme(trend, key=lambda t: t["value"])
            errors.append(f"'{m.group()}' does not fit the numbers: the {m.group(1).lower()} {f['label']} of the "
                          f"last eight quarters is {top['display']} ({top['period']}), not {f['display']} "
                          f"[F:{f['id']}].")
    return errors


def check(draft, pack):
    """Return a list of problems. An empty list means the draft passed."""
    facts = {f["id"]: f for f in pack["facts"]}
    errors = []

    # 1) The five sections, in the right order
    headings = [line[3:].strip() for line in draft.splitlines() if line.startswith("## ")]
    if headings != SECTIONS:
        errors.append(f"The sections must be exactly {SECTIONS}, in that order. Found: {headings}.")

    # 2) No placeholders or template leftovers
    for bad in ("{", "}", "TBD", "TODO"):
        if bad in draft:
            errors.append(f"Remove the placeholder text '{bad}' and write a real sentence.")

    # 3) Every citation: the fact exists, and its exact value is written right before it
    cleared = []  # text spans that are correctly cited; step 4 ignores them
    matched = []  # (fact, the value as written, where it starts, where its [F:id] ends), for step 3b
    for m in CITATION.finditer(draft):
        fact_id = m.group(1)
        fact = facts.get(fact_id)
        if fact is None:
            errors.append(f"[F:{fact_id}] does not exist in the facts pack. Use only ids from the pack.")
            cleared.append((m.start(), m.end()))
            continue
        before = draft[:m.start()].rstrip()
        shown = fact["display"]
        # the value as displayed, or without its sign when the words say "fell" / "rose".
        # The exact display is tried first, so "-0.1%" is read with its minus, not as "0.1%".
        allowed = [shown, shown.replace("-", "", 1), shown.replace("+", "", 1)]
        found = None
        for value in allowed:
            # (?<![\d.,]) stops "15.5%" from counting as "5.5%"
            hit = re.search(r"(?<![\d.,])" + re.escape(value) + r"$", before)
            if hit:
                found = hit
                break
        if found:
            # A sign may be dropped, never added or flipped: '-5.5%' for +5.5%, '+0.1%' for -0.1%
            sign = before[found.start() - 1:found.start()]
            if (sign and sign in MINUS_SIGNS and fact["value"] > 0) or (sign == "+" and fact["value"] < 0):
                errors.append(f"{sign}{found.group()} [F:{fact_id}] has the wrong sign: the fact is {shown} "
                              f"({fact['label']}, {fact['period']}).")
                cleared.append((found.start() - 1, m.end()))
                continue
            cleared.append((found.start(), m.end()))
            matched.append((fact, found.group(), found.start(), m.end()))
        else:
            errors.append(f"[F:{fact_id}] must come right after its value {shown} "
                          f"({fact['label']}, {fact['period']}). The text before it is: '...{before[-30:]}'.")
            cleared.append((m.start(), m.end()))

    # 3b) The words around a correct number must agree with it: direction, period, measure, rankings
    errors += check_words(draft, matched, facts)

    # 3c) Plain Markdown only: the report turns the review into HTML, so no HTML may come in with it
    for m in HTML_TAG.finditer(draft):
        errors.append(f"Remove the HTML '{m.group()}'. Write plain Markdown only.")

    # 4) No number without a source: blank out cited values and period names, then look for digits
    #    and for quantities written in words
    rest = draft
    for start, end in cleared:
        rest = rest[:start] + " " * (end - start) + rest[end:]  # same length, so positions stay valid
    rest = PERIOD.sub(lambda m: " " * len(m.group()), rest)
    rest = LIST_NUMBER.sub(lambda m: " " * len(m.group()), rest)
    for m in NUMBER.finditer(rest):
        context = " ".join(draft[max(0, m.start() - 40):m.end() + 20].split())
        errors.append(f"The number '{m.group()}' has no [F:id] source: '...{context}...'. "
                      "Cite the fact it comes from, or remove it (write small counts in words).")
    for m in QUANTITY_WORDS.finditer(rest):
        context = " ".join(draft[max(0, m.start() - 40):m.end() + 20].split())
        errors.append(f"'{m.group()}' is a quantity in words with no [F:id] source: '...{context}...'. "
                      "Cite a fact instead, or remove it.")

    # 5) Every data flag is reported in the Data caveats section
    caveats = draft.split("## Data caveats", 1)[1] if "## Data caveats" in draft else ""
    for flag in pack["data_flags"]:
        if not (flag["period"] in caveats and flag["metric"].lower() in caveats.lower()
                and flag["value"] in caveats):
            errors.append(f"Data caveats must report the flagged figure: {flag['period']} "
                          f"{flag['metric']} {flag['value']} ({flag['compared_with']}).")
    # ...and a flagged quarter inside the year to date is in those figures too: 'both flagged figures feed
    # into the 6M FY2027 results', 'the year-to-date figures include the flagged Q1 FY2027'
    sentences = re.split(SENTENCE_END, CITATION.sub(" ", draft))
    for inside, period in dict.fromkeys((f["inside"], f["period"]) for f in pack["data_flags"] if f.get("inside")):
        if "[F:ytd." in draft and not any(
                (inside in s or YEAR_TO_DATE.search(s)) and (period in s or re.search(r"\bflag", s, re.I))
                for s in sentences):
            errors.append(f"The {inside} figures include {period}, which is flagged. Say so (e.g. 'the {inside} "
                          f"figures include the flagged {period}').")

    # 6) Every missing item is said to be missing
    for item in pack["missing"]:
        if item["label"].lower() not in draft.lower():
            errors.append(f"Say that '{item['label']}' for {item['period']} is not available.")

    # 7) Length (citations do not count as words) and enough real numbers
    words = len(CITATION.sub("", draft).split())
    if not MIN_WORDS <= words <= MAX_WORDS:
        errors.append(f"The review has {words} words; it must have {MIN_WORDS} to {MAX_WORDS}.")
    cited = len(CITATION.findall(draft))
    if cited < MIN_CITED:
        errors.append(f"Only {cited} cited numbers; use at least {MIN_CITED} facts from the pack.")

    return errors


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("output/draft.md")
    draft = path.read_text(encoding="utf-8")
    pack = json.loads(Path("output/facts_pack.json").read_text(encoding="utf-8"))
    problems = check(draft, pack)
    print(f"Checked {path}: {len(CITATION.findall(draft))} cited numbers, "
          f"{len(CITATION.sub('', draft).split())} words")
    if problems:
        print(f"FAIL - {len(problems)} problem(s):")
        for p in problems:
            print(" -", p)
        raise SystemExit(1)
    print("PASS - every number matches the fact it cites")
