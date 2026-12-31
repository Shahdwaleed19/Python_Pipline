# Seismic Activity Pipeline 2026

An end-to-end data pipeline for every earthquake the USGS recorded in 2026: it
pulls the raw feed, cleans it, models it with dbt, and serves it as an
interactive 3D globe.

**Live dashboard:** https://usgs-dashboard-2026.streamlit.app/

![The dashboard](docs/dashboard.png)

## What you can do with it

The main use case is **risk screening**: pick any place on Earth and see how
active it was in 2026.

- **Search** for a city, a region or a large earthquake, or type `lat, lon`, or
  just click the globe.
- **Screen** the place: set a radius (50 to 1,500 km) and a minimum magnitude, and
  get the number of earthquakes, the annual rate, the largest one, significant
  events, days since the last one and the magnitude mix.
- **Explore** hotspots (1°×1° grid cells) or single earthquakes, filtered by
  magnitude and month. Click any dot for its details and its USGS page.

## 2026 at a glance

Data from 1 Jan to 30 Dec 2026, checked against the USGS API directly. USGS
keeps adding late reports, so its live counts can be a few events higher.

| | |
|---|---|
| Earthquakes recorded | 137,290, of which 7,824 were M4.5+ |
| Largest | **M7.8, a tie**: 25 km SW of Kablalan, Philippines (7 Jun) and 66 km NNW of Ende, Indonesia (14 Aug) |
| M7 and above | 15 |
| Deepest | 683.6 km, 206 km ENE of Sola, Vanuatu (2 Apr, M4.0) |
| Smallest | M−1.9, 77 km W of Salamatof, Alaska (31 May); 5,646 events were below magnitude 0 |
| Busiest day | 10 May, with 844 earthquakes |
| Most active region (M4.5+) | Indonesia, with 1,060 |

## Architecture

```
USGS API ──► bronze (raw JSON) ──► silver (clean Parquet) ──► gold (dbt + DuckDB) ──► Streamlit globe
 extract.py     data/bronze/          transform.py              earthquake_dbt/           dashboard/
 backfill.py                          data/silver/              data/gold/*.duckdb
```

| Layer | What happens | Where |
|---|---|---|
| Extract | Fetch the USGS GeoJSON in 7-day windows (the API caps a request at 20,000 events; a window that is too big is split in half), with retries | `src/pipeline/extract.py`, `backfill.py` |
| Bronze | The raw responses, one JSON file per window | `data/bronze/` |
| Silver | Flatten, type and validate into Parquet; a state file skips files already processed | `src/pipeline/transform.py`, `validate.py`, `state.py` |
| Gold | dbt models on DuckDB: staging view → latest version of each event → incremental fact table → daily summary and grid activity | `earthquake_dbt/` |
| Serve | Streamlit app with a custom globe component (globe.gl); screening runs the dbt `risk_screening` analysis | `dashboard/` |

### dbt models

- `stg_earthquakes`: reads the silver Parquet and cleans column names and text.
- `int_earthquakes_latest`: keeps one row per earthquake (USGS revises events).
- `fct_earthquakes`: incremental fact table with UTC dates, magnitude and depth
  classes, significance and the 1°×1° grid cell.
- `agg_daily_summary`: one row per calendar day, including the days with no data.
- `agg_grid_activity`: M4.5+ activity per grid cell, with a relative tier.
- `analyses/risk_screening.sql`: the screening query (bounding box, then
  haversine distance, then KPIs), which the dashboard compiles and reuses.

Tests cover both sides: pytest for the Python pipeline and the dashboard queries,
and dbt generic and singular tests (uniqueness, nulls, accepted values, daily
totals that match the fact table, no future events).

## Run it locally

Requires Python 3.11.

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows (source .venv/bin/activate elsewhere)
pip install -r requirements.txt

# 1. bronze + silver for the whole year
PYTHONPATH=src python -m pipeline.backfill --start 2026-01-01 --end 2026-12-31

# 2. gold (run dbt from inside its folder)
cd earthquake_dbt
dbt build --profiles-dir .
cd ..

# 3. the dashboard
streamlit run dashboard/app.py
```

Run the tests with `pytest`, and the dbt tests with `dbt test --profiles-dir .`.

## Deploying the dashboard

The online app runs on Streamlit Community Cloud, which has no pipeline and no
`data/` folder. It reads a small committed snapshot of the gold layer instead:

- `deploy/earthquakes.duckdb` holds the three gold tables (about 8 MB).
- `deploy/risk_screening.sql` holds the screening analysis, already compiled.

When the local gold database exists, the dashboard uses it; otherwise it falls
back to the snapshot. To publish new data:

```bash
python dashboard/snapshot.py    # after a dbt build
git add deploy/ && git commit -m "Refresh dashboard snapshot"
```

A test fails if the snapshot is older than the local build, so it can't go
stale without anyone noticing.

To deploy, sign in at [share.streamlit.io](https://share.streamlit.io) with
GitHub and create an app from this repo: branch `main`, file
`dashboard/app.py`, Python 3.11 (under Advanced settings).

## Reading the numbers

- **Small earthquakes follow the sensors.** Regions with dense networks (California,
  Alaska, Japan) record far more small events. Compare places with M4.5+ only.
- **A tsunami flag is not a tsunami.** It means the USGS issued information,
  not that a wave happened.
- **Magnitude types differ** (mb, ml, mww, ...) and are not strictly comparable.
- **The activity tier is relative.** It ranks cells against each other within
  this data; it is not a hazard map.
- **One year is a short window.** An annual rate from 2026 alone is a
  description of 2026, not a forecast.

## Data

Earthquake data from the [USGS Earthquake Hazards Program](https://earthquake.usgs.gov/fdsnws/event/1/)
(public domain). Basemaps © Esri, HERE, Garmin, © OpenStreetMap contributors;
imagery © Esri, Maxar, Earthstar Geographics.
