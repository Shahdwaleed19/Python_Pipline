"""Read the gold layer for the dashboard.

Every query opens the DuckDB file READ-ONLY and closes it straight away.
DuckDB allows one writer at a time, and on Windows an open connection locks
the file: keeping one open for the life of the dashboard would make the next
`dbt build` fail. Results are cached by Streamlit, so the file is rarely opened.

Risk screening reuses the dbt analysis (earthquake_dbt/analyses/risk_screening.sql)
instead of a second copy of its SQL: it is compiled once with DuckDB variables
(getvariable('lat'), ...) in place of the numbers, and the dashboard sets those
variables before running it. One source of truth for the box, the 180-degree
rule and the covered-days rate.

Online (no data/ folder) the dashboard reads the committed snapshot in deploy/
instead: the gold tables and the screening SQL already compiled. Rebuild it
with dashboard/snapshot.py.
"""

import json
import subprocess
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
LOCAL_DB_PATH = ROOT / "data" / "gold" / "earthquakes.duckdb"
SNAPSHOT_DB_PATH = ROOT / "deploy" / "earthquakes.duckdb"
SNAPSHOT_SQL_PATH = ROOT / "deploy" / "risk_screening.sql"
# the live dbt build when it exists (local), else the committed snapshot (online)
USING_SNAPSHOT = not LOCAL_DB_PATH.exists()
DB_PATH = SNAPSHOT_DB_PATH if USING_SNAPSHOT else LOCAL_DB_PATH
DBT_DIR = ROOT / "earthquake_dbt"
SCREENING_SOURCE = DBT_DIR / "analyses" / "risk_screening.sql"
SCREENING_TARGET = "target_dashboard"
SCREENING_COMPILED = (
    DBT_DIR / SCREENING_TARGET / "compiled" / "earthquake_dbt" / "analyses" / "risk_screening.sql"
)

YEAR_START = "2026-01-01"
YEAR_END = "2026-12-31"
SCREENING_VARIABLES = ("lat", "lon", "radius_km", "min_mag")
MAGNITUDE_CLASSES = ["minor", "light", "moderate", "strong", "major"]


def query(sql: str, params: list | None = None, db_path: Path = DB_PATH) -> pd.DataFrame:
    """Run one query on a short-lived read-only connection."""
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(sql, params or []).df()


# ---------- overview ----------

def overview(db_path: Path = DB_PATH) -> dict:
    events = query(
        """
        select
            count(*)                                         as event_count,
            count(*) filter (where magnitude >= 4.5)         as m45_count,
            count(*) filter (where is_significant)           as significant_count,
            count(*) filter (where tsunami)                  as tsunami_flag_count,
            max(magnitude)                                   as max_magnitude
        from fct_earthquakes
        """,
        db_path=db_path,
    )
    days = query(
        """
        select
            min(event_date)                         as first_day,
            max(event_date)                         as last_day,
            count(*)                                as n_days,
            count(*) filter (where is_covered)      as covered_days
        from agg_daily_summary
        """,
        db_path=db_path,
    )
    return {**events.iloc[0].to_dict(), **days.iloc[0].to_dict()}


def largest_earthquakes_tied(db_path: Path = DB_PATH) -> pd.DataFrame:
    """Every earthquake at the year's top magnitude: there can be a tie
    (2026 has two M7.8), and picking one with arg_max would hide the other."""
    return query(
        """
        select earthquake_id as id, place, event_date
        from fct_earthquakes
        where magnitude = (select max(magnitude) from fct_earthquakes)
        order by event_time
        """,
        db_path=db_path,
    )


def grid_cells(db_path: Path = DB_PATH) -> pd.DataFrame:
    return query(
        """
        select
            cell_lat, cell_lon, center_lat, center_lon,
            event_count, count_m45, significant_count,
            round(max_magnitude, 1) as max_magnitude,
            activity_tier
        from agg_grid_activity
        """,
        db_path=db_path,
    )


def daily(db_path: Path = DB_PATH) -> pd.DataFrame:
    return query(
        """
        select event_date, event_count, m45_count, significant_count,
               round(max_magnitude, 1) as max_magnitude, max_magnitude_place, is_covered
        from agg_daily_summary
        order by event_date
        """,
        db_path=db_path,
    )


def magnitude_distribution(db_path: Path = DB_PATH) -> pd.DataFrame:
    df = query(
        "select magnitude_class, count(*) as events from fct_earthquakes group by 1",
        db_path=db_path,
    )
    df["magnitude_class"] = pd.Categorical(df["magnitude_class"], MAGNITUDE_CLASSES, ordered=True)
    return df.sort_values("magnitude_class").reset_index(drop=True)


def largest_earthquakes(limit: int = 10, db_path: Path = DB_PATH) -> pd.DataFrame:
    return query(
        """
        select
            strftime(timezone('UTC', event_time), '%Y-%m-%d %H:%M') as time_utc,
            round(magnitude, 1) as magnitude,
            mag_type,
            place,
            round(depth_km) as depth_km,
            is_significant,
            tsunami as tsunami_flag,
            round(latitude, 2) as latitude,
            round(longitude, 2) as longitude
        from fct_earthquakes
        order by magnitude desc, event_time
        limit ?
        """,
        [limit],
        db_path=db_path,
    )


def top_regions(limit: int = 8, db_path: Path = DB_PATH) -> pd.DataFrame:
    """Regions ranked by M4.5+ events (region is the text after the last comma of place)."""
    return query(
        """
        select
            region,
            count(*) filter (where magnitude >= 4.5) as m45_count,
            count(*)                                 as event_count,
            round(max(magnitude), 1)                 as max_magnitude
        from fct_earthquakes
        where region is not null
        group by region
        order by m45_count desc, event_count desc
        limit ?
        """,
        [limit],
        db_path=db_path,
    )


def monthly(db_path: Path = DB_PATH) -> pd.DataFrame:
    return query(
        """
        select
            strftime(date_trunc('month', event_date), '%Y-%m') as month,
            sum(m45_count)    as m45_count,
            sum(event_count)  as event_count,
            round(max(max_magnitude), 1) as max_magnitude
        from agg_daily_summary
        group by 1
        order by 1
        """,
        db_path=db_path,
    )


def reviewed_share(db_path: Path = DB_PATH) -> float:
    """Share of earthquakes a seismologist reviewed (status = 'reviewed')."""
    df = query(
        "select avg(case when status = 'reviewed' then 1.0 else 0.0 end) as share from fct_earthquakes",
        db_path=db_path,
    )
    return float(df["share"][0])


def events(min_magnitude: float = 4.5, db_path: Path = DB_PATH) -> pd.DataFrame:
    """Individual earthquakes for the globe (M4.5+ by default: comparable worldwide)."""
    return query(
        """
        select
            earthquake_id                                           as id,
            strftime(timezone('UTC', event_time), '%Y-%m-%d %H:%M') as t,
            month(timezone('UTC', event_time))                      as m,
            round(magnitude, 1)                                     as mag,
            mag_type                                                as mt,
            round(latitude, 3)                                      as lat,
            round(longitude, 3)                                     as lon,
            round(depth_km, 1)                                      as depth,
            place,
            significance                                            as sig,
            tsunami                                                 as tsu,
            status
        from fct_earthquakes
        where magnitude >= ?
        order by magnitude
        """,
        [min_magnitude],
        db_path=db_path,
    )


def region_centers(db_path: Path = DB_PATH) -> pd.DataFrame:
    """One point per region for search. Longitude is a circular mean, so regions that
    straddle the 180 degree line (Fiji, the Aleutians) do not land on the other side."""
    return query(
        """
        select
            region,
            count(*)                                         as event_count,
            count(*) filter (where magnitude >= 4.5)         as m45_count,
            round(avg(latitude), 2)                          as lat,
            round(degrees(atan2(avg(sin(radians(longitude))),
                                avg(cos(radians(longitude))))), 2) as lon
        from fct_earthquakes
        where region is not null
        group by region
        order by m45_count desc, event_count desc
        """,
        db_path=db_path,
    )


def _records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> JSON-ready records (NaN -> None, numpy -> Python types)."""
    return json.loads(df.to_json(orient="records"))


def globe_payload(db_path: Path = DB_PATH) -> dict:
    """Everything the globe component needs, JSON-serializable. Static for a given gold build."""
    ov = overview(db_path)
    cells = grid_cells(db_path)
    days = daily(db_path)
    return {
        "overview": {
            "event_count": int(ov["event_count"]),
            "m45_count": int(ov["m45_count"]),
            "significant_count": int(ov["significant_count"]),
            "tsunami_flag_count": int(ov["tsunami_flag_count"]),
            "max_magnitude": float(ov["max_magnitude"]),
            "max_magnitude_events": [
                {"id": r.id, "place": r.place, "date": f"{r.event_date:%d %b %Y}"}
                for r in largest_earthquakes_tied(db_path).itertuples()
            ],
            "first_day": f"{ov['first_day']:%d %b %Y}",
            "last_day": f"{ov['last_day']:%d %b %Y}",
            "n_days": int(ov["n_days"]),
            "covered_days": int(ov["covered_days"]),
            "reviewed_share": reviewed_share(db_path),
        },
        "cells": _records(cells[cells["count_m45"] > 0][
            ["center_lat", "center_lon", "cell_lat", "cell_lon", "count_m45",
             "event_count", "max_magnitude", "activity_tier"]]),
        "events": _records(events(4.5, db_path)),
        "regions": _records(region_centers(db_path)),
        "daily": [
            {"date": f"{d:%Y-%m-%d}", "m45": int(m), "all": int(a)}
            for d, m, a in zip(days["event_date"], days["m45_count"], days["event_count"])
        ],
        "monthly": _records(monthly(db_path)),
        "magnitudes": _records(magnitude_distribution(db_path).astype({"magnitude_class": str})),
    }


# ---------- risk screening ----------

def compile_screening(dbt_dir: Path = DBT_DIR) -> Path:
    """Compile the dbt risk_screening analysis with DuckDB variables as inputs."""
    dbt = Path(sys.executable).parent / "dbt"
    variables = {name: f"getvariable('{name}')" for name in SCREENING_VARIABLES}
    variables |= {"start_date": YEAR_START, "end_date": YEAR_END}
    vars_yaml = "{" + ", ".join(f'{k}: "{v}"' for k, v in variables.items()) + "}"
    subprocess.run(
        [str(dbt), "compile", "--profiles-dir", ".", "--select", "risk_screening",
         "--target-path", SCREENING_TARGET, "--vars", vars_yaml],
        cwd=dbt_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    return SCREENING_COMPILED


def screening_sql() -> str:
    """The compiled screening SQL; recompiled when the dbt analysis is newer.

    With the snapshot there is no dbt build to compile against, so the SQL
    compiled with it is used as is.
    """
    if USING_SNAPSHOT:
        return SNAPSHOT_SQL_PATH.read_text(encoding="utf-8")
    if (
        not SCREENING_COMPILED.exists()
        or SCREENING_COMPILED.stat().st_mtime < SCREENING_SOURCE.stat().st_mtime
    ):
        compile_screening()
    return SCREENING_COMPILED.read_text(encoding="utf-8")


def run_screening(
    sql: str, lat: float, lon: float, radius_km: float, min_mag: float, db_path: Path = DB_PATH
) -> dict:
    """Set the DuckDB variables, run the compiled screening, return its one row."""
    values = {"lat": lat, "lon": lon, "radius_km": radius_km, "min_mag": min_mag}
    with duckdb.connect(str(db_path), read_only=True) as con:
        for name, value in values.items():
            # float() guarantees a number, so formatting it into SQL is safe
            con.execute(f"SET VARIABLE {name} = {float(value)!r}")
        return con.execute(sql).df().iloc[0].to_dict()
