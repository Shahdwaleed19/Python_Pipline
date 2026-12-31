-- =====================================================================
-- Singular test: every earthquake lands in exactly one grid cell, so the
-- grid adds up to the fact table. Returns a row only when the totals differ.
-- =====================================================================

with grid_total as (
    select coalesce(sum(event_count), 0) as total
    from {{ ref('agg_grid_activity') }}
),

fact_total as (
    select count(*) as total
    from {{ ref('fct_earthquakes') }}
)

select
    grid_total.total as grid_total,
    fact_total.total as fact_total
from grid_total
cross join fact_total
where grid_total.total <> fact_total.total
