-- =====================================================================
-- agg_grid_activity                                (table)
-- Grain: one row per 1 x 1 degree grid cell (cell_lat, cell_lon)
-- Input: fct_earthquakes
-- Feeds: the globe / map layer on the dashboard
--
-- activity_tier = RELATIVE activity in our data, NOT hazard.
--   It ranks cells on count_m45 (M >= 4.5) because small-magnitude counts
--   follow sensor density (dense networks in California and Alaska record
--   many tiny quakes that would go unrecorded elsewhere).
--   'none'      -> no M4.5+ event in the cell
--   the rest    -> percent_rank of count_m45 among cells with >= 1 event:
--                  low < 0.25 <= medium < 0.50 <= high < 0.75 <= very high
--   With only a few days of data most active cells tie at 1 event, so the
--   tiers stay coarse until more history is loaded.
-- =====================================================================

with earthquakes as (

    select * from {{ ref('fct_earthquakes') }}

),

cells as (

    select
        cell_lat,
        cell_lon,
        cell_lat + 0.5                                  as center_lat,
        cell_lon + 0.5                                  as center_lon,
        count(*)                                        as event_count,
        count(*) filter (where magnitude >= 2.5)        as count_m25,
        count(*) filter (where magnitude >= 4.5)        as count_m45,
        count(*) filter (where is_significant)          as significant_count,
        max(magnitude)                                  as max_magnitude,
        max(event_time)                                 as last_event_time
    from earthquakes
    group by cell_lat, cell_lon

),

ranked as (

    select
        *,
        -- rank only the active cells; cells with 0 M4.5+ get 'none' below
        case
            when count_m45 > 0
                then percent_rank() over (
                    partition by count_m45 > 0
                    order by count_m45
                )
        end as m45_percent_rank
    from cells

)

select
    cell_lat,
    cell_lon,
    center_lat,
    center_lon,
    event_count,
    count_m25,
    count_m45,
    significant_count,
    max_magnitude,
    last_event_time,
    case
        when count_m45 = 0          then 'none'
        when m45_percent_rank < 0.25 then 'low'
        when m45_percent_rank < 0.50 then 'medium'
        when m45_percent_rank < 0.75 then 'high'
        else 'very high'
    end as activity_tier
from ranked
