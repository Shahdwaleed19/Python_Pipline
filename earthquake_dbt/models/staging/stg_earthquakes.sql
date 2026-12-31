-- =====================================================================
-- LAB 0 - stg_earthquakes                         (materialized: view)
-- Grain: one row per earthquake per silver file
--        (the same id CAN appear twice when two files overlap)
--
-- Goal: replace SELECT * with an explicit list of the 14 silver columns,
--       so this model is the contract between silver and gold.
--
-- Steps
--   1. Put the source in a CTE named `source`.
--   2. In a second CTE (`renamed`), list every column by name, in the
--      order of the silver contract:
--        earthquake_id, event_time, updated_at, magnitude, longitude,
--        latitude, depth_km, significance, tsunami, status, place,
--        mag_type, ingested_at, source_file
--   3. Only light cleanup belongs here (renames, casts, trimming text).
--      NO filtering, NO dedup, NO business logic: those come later.
--   4. End with: select * from renamed
--
-- Hint: run `dbt show --select stg_earthquakes --profiles-dir .` and
--       check the column types. Is event_time a timestamp with time zone?
-- Done when: the preview shows exactly 14 columns.
-- =====================================================================

with source as (
    SELECT * FROM {{ source('usgs', 'earthquakes') }}
),
renamed AS (
    SELECT
        earthquake_id,
        event_time,
        updated_at,
        magnitude,
        longitude,
        latitude,
        depth_km,
        significance,
        tsunami,
        TRIM(status) AS status,
        TRIM(place) AS place,
        TRIM(mag_type) AS mag_type,
        ingested_at,
        source_file
    FROM source
)

SELECT *
FROM renamed