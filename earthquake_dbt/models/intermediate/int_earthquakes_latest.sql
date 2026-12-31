-- =====================================================================
-- LAB 2 - int_earthquakes_latest                  (materialized: view)
-- Grain: ONE row per earthquake_id (the latest version USGS sent us)
--
-- Why: the same earthquake can be in two silver files (overlapping
--      windows, re-fetches), and USGS updates events after they happen
--      (magnitude revised, status automatic -> reviewed).
--      This is the cross-file dedup we decided to do in gold.
--
-- Input:  {{ ref('stg_earthquakes') }}
--
-- Steps
--   1. CTE `earthquakes`: select from stg_earthquakes.
--   2. Rank the rows of each earthquake_id:
--        newest updated_at first;
--        if updated_at is equal, the newest ingested_at wins.
--   3. Keep only rank 1.
--
-- Hints
--   - Window function: row_number() over (partition by ... order by ...)
--   - DuckDB has QUALIFY, so you can filter on the window function
--     without an extra CTE.
--   - Write down why you chose the tie-break. Future you will ask.
--
-- Done when:
--   dbt build --select int_earthquakes_latest --profiles-dir .
--   passes WITH the `unique` test in _intermediate.yml.
--   Row count: today it is 352, because there is only one silver file.
--   To really test the dedup, extract an overlapping window
--   (e.g. 2026-12-01 -> 2026-12-03) and check the count does not double.
-- =====================================================================

with earthquakes as (
    select *
    from {{ ref('stg_earthquakes') }}
), ranked as (
    select *,
        row_number() over (
            partition by earthquake_id
            order by updated_at desc, ingested_at desc
        ) as ranking
    from earthquakes
)
select * 
       exclude ranking
from ranked
where ranking = 1
