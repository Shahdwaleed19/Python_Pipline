# Gold layer labs

Work through the labs in order. Each later lab reads from the earlier ones.

Every lab file starts with `enabled=false` so `dbt build` keeps passing while
you work. **When you start a lab, delete `enabled=false` from that file.**

Run every command from inside `earthquake_dbt/`, always with `--profiles-dir .`.

```
silver parquet
   │
   ▼
stg_earthquakes          (view)         Lab 0–1   models/staging/
   │
   ▼
int_earthquakes_latest   (view)         Lab 2     models/intermediate/
   │
   ▼
fct_earthquakes          (incremental)  Lab 3     models/marts/
   │
   ├──► agg_daily_summary   (table)     Lab 4     models/marts/
   ├──► agg_grid_activity   (table)     Lab 5     models/marts/
   └──► risk_screening      (analysis)  Lab 6–7   macros/ + analyses/
                                        Lab 8     tests/
```

| Lab | File(s) | What you build | Done when |
|---|---|---|---|
| 0 | `models/staging/stg_earthquakes.sql` | explicit column list | `dbt show --select stg_earthquakes` shows 14 columns |
| 1 | `models/staging/_staging.yml` | docs and `not_null` tests | `dbt build --select stg_earthquakes` passes |
| 2 | `models/intermediate/int_earthquakes_latest.sql` + `_intermediate.yml` | one row per earthquake (the latest version) | `unique` test passes |
| 3 | `models/marts/fct_earthquakes.sql` + `_marts.yml` | incremental fact table and derived columns | running it twice keeps 352 rows |
| 4 | `models/marts/agg_daily_summary.sql` | one row per day | daily totals match the fact table |
| 5 | `models/marts/agg_grid_activity.sql` | one row per 1°×1° cell | `dbt show` lists the cells |
| 6 | `macros/haversine_km.sql` | distance between two points, in km | Cairo → Alexandria ≈ 180 km |
| 7 | `analyses/risk_screening.sql` | KPIs for one location | `dbt compile` prints runnable SQL |
| 8 | `tests/*.sql` | singular data tests | `dbt test` passes |

## Rules for every model
- Refer to tables only through `{{ ref('...') }}` or `{{ source('...') }}`. Never hard-code a table name.
- Use one CTE per step: `with source as (...), renamed as (...) select * from renamed`.
- Write down the **grain** (what one row means) at the top of every model.
