-- =====================================================================
-- Singular test: agg_grid_activity has one row per (cell_lat, cell_lon).
-- dbt's built-in `unique` test only checks ONE column, so the grain of a
-- two-column key is tested here. Returns the duplicated cells (0 rows = pass).
-- =====================================================================

select
    cell_lat,
    cell_lon,
    count(*) as n_rows
from {{ ref('agg_grid_activity') }}
group by cell_lat, cell_lon
having count(*) > 1
