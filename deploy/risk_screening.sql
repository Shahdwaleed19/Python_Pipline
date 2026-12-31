-- =====================================================================
-- risk_screening                                   (analysis)
-- "How active is the area around this point?" One row of MVP KPIs.
--
-- An analysis is not built into the database: dbt compiles it to plain SQL
-- in target/compiled/.../analyses/risk_screening.sql, which you run, e.g.
--   dbt compile --profiles-dir . -s risk_screening --vars "{lat: 35.68, lon: 139.69}"
--   duckdb -readonly ../data/gold/earthquakes.duckdb < target/compiled/earthquake_dbt/analyses/risk_screening.sql
--
-- How the search works
--   1. Bounding box (cheap prefilter). 1 degree of latitude is ~111 km
--      everywhere, but 1 degree of LONGITUDE is 111 * cos(latitude) km
--      (111 at the equator, 90 at Tokyo, 53 at Anchorage). So the box must
--      get WIDER in degrees away from the equator: +/- radius / (111 * cos(lat)).
--      A box that uses radius / 111 for longitude too is too narrow and drops
--      real events (25% lost at Anchorage, 300 km).
--   2. If the box would cross the 180 degree line or reach a pole, the
--      longitude prefilter is skipped (only latitude + exact distance are
--      used). Otherwise events just across the line (stored as -179...)
--      would be lost, e.g. in the Aleutians.
--   3. Exact distance with the haversine_km macro.
--
-- annual_rate uses the COVERED days (agg_daily_summary.is_covered) in the
-- period, not the calendar days: with 8 days of data, dividing by a whole
-- year would understate the rate ~45x. covered_days is returned next to it
-- so the reader sees how much data the rate is based on.
-- =====================================================================








WITH params AS (
    SELECT
        getvariable('radius_km') / 111.0 AS lat_delta,
        getvariable('radius_km') / (111.0 * cos(radians(getvariable('lat')))) AS lon_delta
),

box_rule AS (
    SELECT
        lat_delta,
        lon_delta,
        -- skip the longitude prefilter when the box crosses +/-180 or a pole
        (
            abs(getvariable('lat')) + lat_delta >= 90
            OR getvariable('lon') - lon_delta < -180
            OR getvariable('lon') + lon_delta > 180
        ) AS skip_lon_filter
    FROM params
),

box AS (
    SELECT
        e.*
    FROM "earthquakes"."main"."fct_earthquakes" AS e
    CROSS JOIN box_rule AS r
    WHERE
        e.latitude BETWEEN
            (getvariable('lat') - r.lat_delta)
            AND
            (getvariable('lat') + r.lat_delta)

        AND (
            r.skip_lon_filter
            OR e.longitude BETWEEN
                (getvariable('lon') - r.lon_delta)
                AND
                (getvariable('lon') + r.lon_delta)
        )
),

distances AS (
    SELECT
        b.*,
        

    2 * 6371 * asin(
        sqrt(
            pow(sin(radians((getvariable('lat')) - (b.latitude)) / 2), 2)
            +
            cos(radians((b.latitude)))
            *
            cos(radians((getvariable('lat'))))
            *
            pow(sin(radians((getvariable('lon')) - (b.longitude)) / 2), 2)
        )
    )

 AS distance_km
    FROM box AS b
),

nearby AS (
    SELECT *
    FROM distances
    WHERE
        distance_km <= getvariable('radius_km')
        AND magnitude >= getvariable('min_mag')
        AND event_date BETWEEN
            DATE '2026-01-01'
            AND DATE '2026-12-31'
),

period AS (
    SELECT
        date_diff(
            'day',
            DATE '2026-01-01',
            DATE '2026-12-31'
        ) + 1 AS period_days,

        (
            SELECT COUNT(*)
            FROM "earthquakes"."main"."agg_daily_summary"
            WHERE is_covered
              AND event_date BETWEEN DATE '2026-01-01' AND DATE '2026-12-31'
        ) AS covered_days
),

kpis AS (
    SELECT
        COUNT(*) AS event_count,

        MAX(n.magnitude) AS max_magnitude,

        COUNT(*) FILTER (
            WHERE n.is_significant
        ) AS significant_count,

        date_diff(
            'day',
            MAX(n.event_date),
            CURRENT_DATE
        ) AS days_since_last_event,

        COUNT(*) FILTER (
            WHERE n.magnitude_class = 'minor'
        ) AS minor_count,

        COUNT(*) FILTER (
            WHERE n.magnitude_class = 'light'
        ) AS light_count,

        COUNT(*) FILTER (
            WHERE n.magnitude_class = 'moderate'
        ) AS moderate_count,

        COUNT(*) FILTER (
            WHERE n.magnitude_class = 'strong'
        ) AS strong_count,

        COUNT(*) FILTER (
            WHERE n.magnitude_class = 'major'
        ) AS major_count

    FROM nearby AS n
)

SELECT
    k.event_count,

    ROUND(
        k.event_count / NULLIF(p.covered_days / 365.25, 0),
        2
    ) AS annual_rate,

    p.covered_days,
    p.period_days,

    k.max_magnitude,
    k.significant_count,
    k.days_since_last_event,

    k.minor_count,
    k.light_count,
    k.moderate_count,
    k.strong_count,
    k.major_count

FROM kpis AS k
CROSS JOIN period AS p