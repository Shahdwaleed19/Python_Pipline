-- =====================================================================
-- fct_earthquakes                                  (incremental)
-- Grain: one row per earthquake_id
-- Input: int_earthquakes_latest
--
-- Incremental rule: only rows with ingested_at newer than the newest
-- ingested_at already in this table; merged on earthquake_id, so an
-- updated earthquake replaces its old row.
-- Dates are taken in UTC (timezone('UTC', event_time)).
-- =====================================================================

{{ config(
    materialized='incremental',
    unique_key='earthquake_id'
) }}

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
    status,
    place,
    mag_type,
    ingested_at,
    source_file,

    -- Date dimensions
    CAST(timezone('UTC', event_time) AS DATE) AS event_date,
    YEAR(timezone('UTC', event_time)) AS event_year,

    -- Magnitude classification
    CASE
        WHEN magnitude < 4 THEN 'minor'
        WHEN magnitude < 5 THEN 'light'
        WHEN magnitude < 6 THEN 'moderate'
        WHEN magnitude < 7 THEN 'strong'
        WHEN magnitude >= 7 THEN 'major'
    END AS magnitude_class,

    -- Depth classification
    CASE
        WHEN depth_km IS NULL THEN 'unknown'
        WHEN depth_km < 70 THEN 'shallow'
        WHEN depth_km <= 300 THEN 'intermediate'
        WHEN depth_km > 300 THEN 'deep'
    END AS depth_class,

    -- Significant earthquake flag
    COALESCE(significance >= 600, FALSE) AS is_significant,

    -- Geographic grid
    CAST(FLOOR(latitude) AS INTEGER) AS cell_lat,
    CAST(FLOOR(longitude) AS INTEGER) AS cell_lon,

    -- Region extraction
    CASE
        WHEN place IS NULL THEN NULL
        WHEN STRPOS(place, ', ') > 0
            THEN STRING_SPLIT(place, ', ')[-1]
        ELSE place
    END AS region

FROM {{ ref('int_earthquakes_latest') }}

{% if is_incremental() %}
  where ingested_at > (select max(ingested_at) from {{ this }})
{% endif %}