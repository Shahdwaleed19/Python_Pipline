
-- =====================================================================
-- LAB 8b - singular test: daily summary adds up to the fact table
-- Return a row ONLY when sum(event_count) in {{ ref('agg_daily_summary') }}
-- is different from count(*) in {{ ref('fct_earthquakes') }}.
--
-- Hint: two one-row CTEs, then  select ... where daily_total <> fact_total
-- Why: if the calendar spine join duplicates or drops days, this catches it.
-- =====================================================================

WITH daily_total AS (
    SELECT
        COALESCE(SUM(event_count), 0) AS total
    FROM {{ ref('agg_daily_summary') }}
),

fact_total AS (
    SELECT
        COUNT(*) AS total
    FROM {{ ref('fct_earthquakes') }}
)

SELECT
    daily_total.total AS daily_total,
    fact_total.total AS fact_total
FROM daily_total
CROSS JOIN fact_total
WHERE daily_total.total <> fact_total.total