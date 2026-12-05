"""Phase 2: take the line items we need from the snapshot, remove duplicates, load them into SQLite."""
import datetime as dt
import json
import sqlite3
from pathlib import Path

import pandas as pd

import config

# 1) Open the newest snapshot
snapshot = sorted(Path("data/raw").iterdir())[-1]
data = json.loads((snapshot / "companyfacts.json").read_text(encoding="utf-8"))
gaap = data["facts"]["us-gaap"]

# 2) Collect every value of every tag we listed in config.py
pieces = []
for line_item, (statement, tags) in config.LINE_ITEMS.items():
    for priority, tag in enumerate(tags):          # priority 0 = preferred tag
        if tag not in gaap:
            print(f"  note: {tag} not found, skipped")
            continue
        rows = pd.DataFrame(gaap[tag]["units"]["USD"])
        rows = rows.reindex(columns=["start", "end", "val", "form", "filed", "accn"])
        rows["line_item"] = line_item
        rows["statement"] = statement
        rows["tag"] = tag
        rows["priority"] = priority
        pieces.append(rows)

facts = pd.concat(pieces, ignore_index=True)       # stack all pieces into one table
facts = facts[facts["form"].isin(["10-Q", "10-K", "10-Q/A", "10-K/A"])]

# 3) How many months each number covers (0 = balance sheet)
days = (pd.to_datetime(facts["end"]) - pd.to_datetime(facts["start"])).dt.days
facts["months"] = (days / 30.44).round().fillna(0).astype(int)
every_filing = facts.copy()  # every figure as each filing gave it, kept for step 5 (table vintages)

# 4) Remove duplicates: same line item + same period end + same length = the same number.
#    Keep the most recent filing first (it includes any corrections), then the preferred tag.
rows_before = len(facts)
facts = facts.sort_values(["filed", "priority"], ascending=[False, True])
facts = facts.drop_duplicates(subset=["line_item", "end", "months"], keep="first")

# 4b) A payment cannot be negative. Logitech's amended 10-Q for April-June 2010 tagged capex as negative
#     for that quarter (-11.9m) and for the same quarter a year earlier (-7.7m, April-June 2009).
#     A newer filing corrected 2010 to +11.9m; 2009 was never corrected.
#     We do not guess the sign: the value is dropped, so the quarter shows as a gap, and we say so.
#     This runs after de-duplication on purpose: if the NEWEST filing has the wrong sign,
#     we do not fall back on an older figure that it may have restated.
PAYMENTS = ["capex", "buybacks"]
wrong_sign = facts["line_item"].isin(PAYMENTS) & (facts["val"] < 0)
for _, r in facts[wrong_sign].iterrows():
    print(f"  dropped: {r['line_item']} {r['start']} to {r['end']} = {r['val']:,.0f} "
          f"(a payment cannot be negative; {r['form']} filed {r['filed']})")
facts = facts[~wrong_sign]

# 4c) Every filing's figure, before duplicates were removed (payments with a minus sign left out here too).
#     A quarter worked out by subtraction needs two figures on the same basis; sql/views.sql uses this
#     table to see how each figure was first reported, before any later filing restated it.
vintages = every_filing[~(every_filing["line_item"].isin(PAYMENTS) & (every_filing["val"] < 0))]
vintages = vintages.rename(columns={"end": "period_end", "val": "value"})
vintages = vintages[["line_item", "period_end", "months", "value", "priority", "form", "filed", "accn"]]

# 5) Rebuild the database from scratch and load the clean table
facts = facts.rename(columns={"start": "period_start", "end": "period_end", "val": "value"})
columns = ["statement", "line_item", "period_start", "period_end", "months", "value", "tag", "form", "filed"]
facts = facts[columns].sort_values(["line_item", "period_end", "months"])

db = Path("data/filings.db")
db.unlink(missing_ok=True)
con = sqlite3.connect(db)
con.executescript(Path("sql/schema.sql").read_text(encoding="utf-8"))
facts.to_sql("facts", con, if_exists="append", index=False)
vintages.to_sql("vintages", con, if_exists="append", index=False)
con.executescript(Path("sql/views.sql").read_text(encoding="utf-8"))
con.execute("INSERT INTO load_log VALUES (?, ?, ?, ?)",
            (dt.datetime.now().isoformat(timespec="seconds"), snapshot.name, rows_before, len(facts)))
con.commit()
con.close()

print(f"Snapshot: {snapshot.name}")
print(f"Rows before removing duplicates: {rows_before}")
print(f"Rows loaded into {db}: {len(facts)}")
print(f"Every filing's figure kept for the same-basis check (table vintages): {len(vintages)}")