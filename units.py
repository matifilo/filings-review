"""How each kind of number is rounded and written, in one place.

The facts pack and the dashboard export both round through here, so the report and the dashboard show
the same figures. A figure built from other figures (a margin change, the cash conversion cycle) is
calculated from the rounded figures the reader sees, so the text adds up: 16.5% against 16.1% is
+0.4 pp, although the unrounded margins (16.455% and 16.128%) are 0.33 pp apart.
"""
import math

# unit -> (multiply by, decimals, how it is displayed)
UNITS = {
    "usd_m": (1e-6, 1, "USD {:,.1f}m"),
    "pct":   (100,  1, "{:.1f}%"),
    "pp":    (100,  1, "{:+.1f} pp"),
    "days":  (1,    0, "{:.0f} days"),
    "x":     (1,    2, "{:.2f}x"),
}


def missing(raw):
    """True for no value: None from SQLite, NaN from pandas."""
    return raw is None or (isinstance(raw, float) and math.isnan(raw))


def shown(raw, unit):
    """The value as the report writes it, e.g. 0.16455 -> 16.5 for 'pct'. None if there is no value."""
    if missing(raw):
        return None
    scale, decimals, _ = UNITS[unit]
    return round(raw * scale, decimals)


def margin_change(now, before):
    """The change between two margins (fractions), from the margins as shown: 0.16455 and 0.16128
    show as 16.5% and 16.1%, so the change is 0.004 (+0.4 pp). None if either margin is missing."""
    if missing(now) or missing(before):
        return None
    return round(shown(now, "pct") - shown(before, "pct"), 1) / 100


def other_costs(gross, selling, rnd, admin, operating):
    """What the margins as shown leave for other operating costs, so the margin lines add up on the page:
    44.9% - 18.0% - 6.8% - 3.5% - 16.5% = 0.1% of revenue."""
    parts = (gross, selling, rnd, admin, operating)
    if any(missing(p) for p in parts):
        return None
    g, s, r, a, o = (shown(p, "pct") for p in parts)
    return round(g - s - r - a - o, 1) / 100


def cycle(dso, dio, dpo):
    """The cash conversion cycle in days, from the three day counts as shown: 55 + 75 - 87 = 43.
    None if any of them is missing."""
    if missing(dso) or missing(dio) or missing(dpo):
        return None
    return shown(dso, "days") + shown(dio, "days") - shown(dpo, "days")
