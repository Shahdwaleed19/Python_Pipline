-- =====================================================================
-- LAB 4 - agg_daily_summary                       (materialized: table)
-- Grain: ONE row per calendar day (UTC), INCLUDING days with 0 quakes
-- Feeds: the Daily Brief and the time-series chart on the dashboard
--
-- Input:  {{ ref('fct_earthquakes') }}
--
-- Steps
--   1. CTE `days`: a calendar spine, one row per date from the first
--      to the last event_date.
--      Why: a day with no earthquakes must show 0, not be missing.
--      Hint: DuckDB  generate_series(start, end, interval 1 day)
--            or      range(...)  -> then unnest / cast to date.
--   2. CTE `daily`: group fct_earthquakes by event_date:
--        event_count
--        max_magnitude
--        max_magnitude_place   -> the place of the biggest quake that day
--                                Hint: arg_max(place, magnitude)
--        significant_count     -> count where is_significant
--        m45_count             -> count where magnitude >= 4.5
--        tsunami_flag_count    -> remember: a flag != a tsunami happened
--        avg_depth_km
--   3. LEFT JOIN days -> daily, and coalesce the counts to 0.
--      (Should max_magnitude be 0 or null on an empty day? Think about
--      what the chart should show.)
--
-- Stretch (KPI 13 - data coverage):
--   A day with 0 quakes and a day we never fetched both look like 0.
--   source_file names contain the window (earthquake_<start>_<end>).
--   Add `is_covered`: true when some file's window includes that day.
--
-- Done when: sum(event_count) here = count(*) in fct_earthquakes
--            (Lab 8 turns this into a test).
-- =====================================================================

WITH days AS (

    SELECT
        unnest(
            generate_series(
                (SELECT MIN(event_date) FROM {{ ref('fct_earthquakes') }}),
                (SELECT MAX(event_date) FROM {{ ref('fct_earthquakes') }}),
                INTERVAL 1 DAY
            )
        )::DATE AS event_date

),daily AS (

    SELECT
        event_date,
        COUNT(*) AS event_count,
        MAX(magnitude) AS max_magnitude,
        ARG_MAX(place, magnitude) AS max_magnitude_place,
        COUNT(*) FILTER (
            WHERE is_significant
        ) AS significant_count,
        COUNT(*) FILTER (
            WHERE magnitude >= 4.5
        ) AS m45_count,
        COUNT(*) FILTER (
            WHERE tsunami
        ) AS tsunami_flag_count,
        AVG(depth_km) AS avg_depth_km
    FROM {{ ref('fct_earthquakes') }}
    GROUP BY event_date
),file_windows AS (

    SELECT DISTINCT
        TRY_CAST(
            REGEXP_EXTRACT(
                source_file,
                'earthquake_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})',
                1
            ) AS DATE
        ) AS window_start,

        TRY_CAST(
            REGEXP_EXTRACT(
                source_file,
                'earthquake_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})',
                2
            ) AS DATE
        ) AS window_end

    FROM {{ ref('fct_earthquakes') }}

),coverage AS (

    SELECT
        d.event_date,

        EXISTS (
            SELECT 1
            FROM file_windows fw
            WHERE d.event_date >= fw.window_start
                                 AND d.event_date < fw.window_end
        ) AS is_covered

    FROM days d

)

SELECT
    days.event_date,

    -- Daily counts (0 when no earthquakes)
    COALESCE(daily.event_count, 0) AS event_count,
    COALESCE(daily.significant_count, 0) AS significant_count,
    COALESCE(daily.m45_count, 0) AS m45_count,
    COALESCE(daily.tsunami_flag_count, 0) AS tsunami_flag_count,

    -- Metrics (NULL when no earthquakes)
    daily.max_magnitude,
    daily.max_magnitude_place,
    daily.avg_depth_km,

    -- Data coverage
    coverage.is_covered

FROM days

LEFT JOIN daily
    ON days.event_date = daily.event_date

LEFT JOIN coverage
    ON days.event_date = coverage.event_date
