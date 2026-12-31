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
"""

import subprocess
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "gold" / "earthquakes.duckdb"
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
            max(magnitude)                                   as max_magnitude,
            arg_max(place, magnitude)                        as max_magnitude_place,
            arg_max(event_date, magnitude)                   as max_magnitude_date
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
            tsunami as tsunami_flag
        from fct_earthquakes
        order by magnitude desc, event_time
        limit ?
        """,
        [limit],
        db_path=db_path,
    )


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
    """The compiled screening SQL; recompiled when the dbt analysis is newer."""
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
