-- Phase 3A: turn the clean facts into one row per quarter.

-- 0) Each figure as first reported: the earliest filing that gave it (the preferred tag within that filing).
CREATE VIEW first_reported AS
SELECT line_item, period_end, months, value, filed
FROM (SELECT v.*,
             ROW_NUMBER() OVER (PARTITION BY line_item, period_end, months ORDER BY filed, priority) AS n
      FROM vintages AS v)
WHERE n = 1;

-- 1) Quarters the company did not report on their own (cash flow; and Q4, which is only in the annual
--    report): this year-to-date minus the previous year-to-date of the same fiscal year.
--    Both figures come from the newest filing that gave them, so restatements count. But a later filing
--    can restate one of the two and never repeat the other: in May 2016 the full year to March 2014 was
--    restated (revenue USD 2,128.7m -> 2,008.0m), its nine months never were, and the difference put the
--    whole restatement into Q4 FY2014 (USD 369.6m instead of 490.9m). So the quarter is also worked out
--    from the two figures as first reported, which come from that year's own filings and share one basis.
--    When the two answers differ and only one of the two figures was restated, the first-reported answer
--    is used. When both were restated (both on the later basis), the newest answer stands.
--    If the previous year-to-date is missing, there is no row: a gap, never a guess.
CREATE VIEW derived_quarters AS
WITH pairs AS (
    SELECT cur.line_item,
           cur.period_end,
           cur.months,
           cur.value  AS cur_value,
           prev.value AS prev_value,
           prev.period_end AS prev_end
    FROM facts AS cur
    JOIN facts AS prev
      ON prev.line_item    = cur.line_item
     AND prev.period_start = cur.period_start      -- same fiscal year (both start 1 April)
     AND prev.months       = cur.months - 3         -- the year-to-date one quarter earlier
    WHERE cur.statement IN ('income', 'cashflow')
      AND cur.months IN (6, 9, 12)
      AND NOT EXISTS (                              -- skip it if a reported 3-month number exists
          SELECT 1 FROM facts AS r
          WHERE r.line_item  = cur.line_item
            AND r.period_end = cur.period_end
            AND r.months     = 3)
),
first_cur AS (
    SELECT p.*, f.value AS cur_first, f.filed AS cur_first_filed
    FROM pairs AS p
    LEFT JOIN first_reported AS f
      ON f.line_item = p.line_item AND f.period_end = p.period_end AND f.months = p.months
),
same_basis AS (
    -- the previous year-to-date as it stood when this year-to-date was first reported
    SELECT c.*,
           (SELECT v.value FROM vintages AS v
            WHERE v.line_item = c.line_item AND v.period_end = c.prev_end AND v.months = c.months - 3
              AND v.filed <= c.cur_first_filed
            ORDER BY v.filed DESC, v.priority
            LIMIT 1) AS prev_then
    FROM first_cur AS c
),
judged AS (
    SELECT *,
           cur_value - prev_value AS newest,
           cur_first - prev_then  AS first,
           -- restated = moved by more than USD 0.5m and 0.5% since first reported
           ABS(cur_value - cur_first)  > MAX(500000, 0.005 * ABS(cur_first)) AS cur_restated,
           ABS(prev_value - prev_then) > MAX(500000, 0.005 * ABS(prev_then)) AS prev_restated
    FROM same_basis
),
chosen AS (
    SELECT *,
           (first IS NOT NULL
            AND ABS(newest - first) > MAX(500000, 0.005 * ABS(first))
            AND cur_restated <> prev_restated) AS use_first
    FROM judged
)
SELECT line_item,
       period_end,
       newest,
       first,
       CASE WHEN use_first THEN first ELSE newest END AS value,
       CASE WHEN use_first THEN 'derived, as first reported' ELSE 'derived' END AS source
FROM chosen;

-- 2) Every income and cash-flow number for ONE quarter (3 months).
--    Part A: the company reported the 3-month number itself -> take it as it is.
--    Part B: it only reported year-to-date -> the derived quarter above.
CREATE VIEW quarterly_flows AS
SELECT line_item,
       period_end,
       value,
       'reported' AS source
FROM facts
WHERE statement IN ('income', 'cashflow')
  AND months = 3

UNION ALL

SELECT line_item, period_end, value, source
FROM derived_quarters;

-- The quarters that had to be calculated from figures as first reported (export_tableau.py lists them,
-- facts.py flags any of the last eight quarters)
CREATE VIEW restated_quarters AS
SELECT line_item, period_end, newest, first
FROM derived_quarters
WHERE source = 'derived, as first reported';

-- 3) One row per quarter, one column per line item (a pivot), with the balance sheet next to it.
CREATE VIEW quarterly AS
WITH flows AS (
    SELECT period_end,
           MAX(CASE WHEN line_item = 'revenue'             THEN value END) AS revenue,
           MAX(CASE WHEN line_item = 'gross_profit'        THEN value END) AS gross_profit,
           MAX(CASE WHEN line_item = 'rnd_expense'         THEN value END) AS rnd_expense,
           MAX(CASE WHEN line_item = 'selling_expense'     THEN value END) AS selling_expense,
           MAX(CASE WHEN line_item = 'admin_expense'       THEN value END) AS admin_expense,
           MAX(CASE WHEN line_item = 'operating_income'    THEN value END) AS operating_income,
           MAX(CASE WHEN line_item = 'net_income'          THEN value END) AS net_income,
           MAX(CASE WHEN line_item = 'operating_cash_flow' THEN value END) AS operating_cash_flow,
           MAX(CASE WHEN line_item = 'capex'               THEN value END) AS capex,
           MAX(CASE WHEN line_item = 'buybacks'            THEN value END) AS buybacks
    FROM quarterly_flows
    GROUP BY period_end
),
balances AS (
    SELECT period_end,
           MAX(CASE WHEN line_item = 'cash'         THEN value END) AS cash,
           MAX(CASE WHEN line_item = 'receivables'  THEN value END) AS receivables,
           MAX(CASE WHEN line_item = 'inventory'    THEN value END) AS inventory,
           MAX(CASE WHEN line_item = 'payables'     THEN value END) AS payables,
           MAX(CASE WHEN line_item = 'total_assets' THEN value END) AS total_assets,
           MAX(CASE WHEN line_item = 'equity'       THEN value END) AS equity
    FROM facts
    WHERE months = 0
    GROUP BY period_end
)
SELECT f.period_end,
       -- Logitech's fiscal year ends 31 March: Apr-Jun 2026 is Q1 of fiscal 2027
       CASE WHEN CAST(strftime('%m', f.period_end) AS INTEGER) > 3
            THEN CAST(strftime('%Y', f.period_end) AS INTEGER) + 1
            ELSE CAST(strftime('%Y', f.period_end) AS INTEGER)
       END AS fiscal_year,
       CASE strftime('%m', f.period_end)
            WHEN '06' THEN 1 WHEN '09' THEN 2 WHEN '12' THEN 3 WHEN '03' THEN 4
       END AS fiscal_quarter,
       f.revenue,
       f.revenue - f.gross_profit AS cogs,      -- not tagged since 2017, so we derive it
       f.gross_profit,
       f.rnd_expense,
       f.selling_expense,
       f.admin_expense,
       f.operating_income,
       f.net_income,
       f.operating_cash_flow,
       f.capex,
       f.buybacks,
       b.cash,
       b.receivables,
       b.inventory,
       b.payables,
       b.total_assets,
       b.equity
FROM flows AS f
LEFT JOIN balances AS b USING (period_end)
WHERE f.revenue IS NOT NULL
ORDER BY f.period_end;


-- ===================== Phase 3B: KPIs =====================

-- 4) Ratios, growth and trailing-twelve-month (TTM) metrics, one row per quarter.
CREATE VIEW kpi_quarterly AS
WITH ttm AS (
    -- Rolling sums of the last 4 quarters (like =SUM(B2:B5) dragged down in Excel).
    -- SUM skips empty values without saying so: one quarter of cash flow would pass as a year.
    -- So we also count how many of the 4 quarters really have a value (COUNT(x) skips empties too).
    SELECT q.*,
           SUM(revenue)               OVER last4 AS revenue_ttm,
           SUM(cogs)                  OVER last4 AS cogs_ttm,
           SUM(net_income)            OVER last4 AS net_income_ttm,
           SUM(operating_cash_flow)   OVER last4 AS ocf_ttm,
           COUNT(*)                   OVER last4 AS n_quarters,
           COUNT(cogs)                OVER last4 AS n_cogs,
           COUNT(net_income)          OVER last4 AS n_net_income,
           COUNT(operating_cash_flow) OVER last4 AS n_ocf,
           MIN(period_end)            OVER last4 AS window_start
    FROM quarterly AS q
    WINDOW last4 AS (ORDER BY period_end ROWS BETWEEN 3 PRECEDING AND CURRENT ROW)
),
checked AS (
    -- A TTM figure only counts if the 4 rows really are 4 back-to-back quarters
    -- (e.g. for 2026-09-30 the window must start at 2025-12-31). Otherwise it is left empty.
    -- (revenue is never empty here: the quarterly view keeps only quarters that have it)
    SELECT *,
           (n_quarters = 4
            AND window_start = date(period_end, 'start of month', '-8 months', '-1 day')) AS ttm_ok
    FROM ttm
),
gated AS (
    -- ...and only if every one of the 4 quarters has the values it adds up.
    -- Cash conversion also needs positive earnings: cash flow over a loss has no meaning
    -- (June 2015: USD 125m of cash over a net loss of USD 3m would show as -42x).
    SELECT *,
           (ttm_ok AND n_cogs = 4) AS cogs_ok,
           (ttm_ok AND n_ocf = 4 AND n_net_income = 4 AND net_income_ttm > 0) AS cash_ok
    FROM checked
)
SELECT c.period_end,
       c.fiscal_year,
       c.fiscal_quarter,

       -- Growth: this quarter vs the same quarter one year earlier (ly = "last year").
       -- Only over a positive base: from a loss of USD 37.4m to a profit of USD 19.5m is not "down 152%",
       -- and a loss that widened from USD 29.6m to 51.1m is not "up 73%". Otherwise it is left empty.
       c.revenue,
       CASE WHEN ly.revenue > 0 THEN c.revenue / ly.revenue - 1 END       AS revenue_yoy,

       -- Margins: each line as a share of revenue
       c.gross_profit / c.revenue                                         AS gross_margin,
       c.gross_profit / c.revenue - ly.gross_profit / ly.revenue          AS gross_margin_change_yoy,
       c.rnd_expense / c.revenue                                          AS rnd_pct,
       c.selling_expense / c.revenue                                      AS selling_pct,
       c.admin_expense / c.revenue                                        AS admin_pct,
       c.operating_income / c.revenue                                     AS operating_margin,
       c.operating_income / c.revenue - ly.operating_income / ly.revenue  AS operating_margin_change_yoy,
       c.net_income,
       CASE WHEN ly.net_income > 0 THEN c.net_income / ly.net_income - 1 END AS net_income_yoy,
       c.net_income / c.revenue                                           AS net_margin,

       -- Cash
       c.operating_cash_flow,
       c.operating_cash_flow - c.capex                                    AS free_cash_flow,
       c.buybacks,
       c.cash,

       -- Working capital, in days (balance at quarter end vs the last 12 months of flows)
       CASE WHEN c.ttm_ok  THEN c.revenue_ttm END                         AS revenue_ttm,
       CASE WHEN c.ttm_ok  THEN c.receivables / c.revenue_ttm * 365 END   AS dso_days,
       CASE WHEN c.cogs_ok THEN c.inventory   / c.cogs_ttm    * 365 END   AS dio_days,
       CASE WHEN c.cogs_ok THEN c.payables    / c.cogs_ttm    * 365 END   AS dpo_days,
       CASE WHEN c.cogs_ok THEN (c.receivables / c.revenue_ttm
                                 + (c.inventory - c.payables) / c.cogs_ttm) * 365 END
                                                                          AS cash_conversion_cycle_days,
       CASE WHEN c.cash_ok THEN c.ocf_ttm / c.net_income_ttm END          AS cash_conversion_ttm,
       c.inventory,
       CASE WHEN ly.inventory > 0 THEN c.inventory / ly.inventory - 1 END AS inventory_yoy
FROM gated AS c
LEFT JOIN quarterly AS ly ON ly.period_end = date(c.period_end, '-1 year')
ORDER BY c.period_end;


-- 5) Do the four quarters add up to the full year the company reported? A Q4 worked out as "full year
--    minus nine months" always does, so this catches the years whose quarters mix bases: some restated
--    by a later filing, some never filed again. export_tableau.py prints the years that do not add up.
CREATE VIEW annual_check AS
SELECT fy.line_item,
       fy.period_end AS year_end,
       fy.value      AS full_year,
       (SELECT f.value FROM first_reported AS f
        WHERE f.line_item = fy.line_item AND f.period_end = fy.period_end AND f.months = 12) AS full_year_first,
       SUM(q.value)   AS quarters,
       COUNT(q.value) AS n_quarters
FROM facts AS fy
JOIN quarterly_flows AS q
  ON q.line_item   = fy.line_item
 AND q.period_end  > date(fy.period_end, '-1 year')
 AND q.period_end <= fy.period_end
WHERE fy.months = 12
  AND fy.statement IN ('income', 'cashflow')
GROUP BY fy.line_item, fy.period_end;