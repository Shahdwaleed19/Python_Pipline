"""Make the deploy snapshot the online dashboard reads.

The online app (Streamlit Community Cloud) has no pipeline and no data/ folder,
so it reads a small committed copy of the gold layer instead:

    deploy/earthquakes.duckdb   the three gold tables (no staging views: their
                                silver Parquet files are not online)
    deploy/risk_screening.sql   the dbt risk_screening analysis, compiled

Run it after a new `dbt build`, then commit both files:

    .venv/Scripts/python.exe dashboard/snapshot.py
"""

import shutil
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gold  # noqa: E402

GOLD_TABLES = ("fct_earthquakes", "agg_daily_summary", "agg_grid_activity")


def make_snapshot(
    source: Path = gold.LOCAL_DB_PATH,
    target: Path = gold.SNAPSHOT_DB_PATH,
    sql_target: Path = gold.SNAPSHOT_SQL_PATH,
) -> None:
    if not source.exists():
        raise SystemExit(f"No gold database at {source}: run `dbt build` in earthquake_dbt/ first.")
    target.parent.mkdir(parents=True, exist_ok=True)

    # build in a temp file, then swap: a failed run never leaves half a snapshot.
    # The file stem must stay "earthquakes": the compiled SQL names that catalog.
    tmp = target.parent / "tmp_build" / target.name
    tmp.parent.mkdir(exist_ok=True)
    tmp.unlink(missing_ok=True)
    with duckdb.connect(str(tmp), config={"storage_compatibility_version": "v1.5.0"}) as con:
        con.execute(f"attach '{source.as_posix()}' as src (read_only)")
        for table in GOLD_TABLES:
            con.execute(f"create table main.{table} as select * from src.main.{table}")
        con.execute("detach src")
        con.execute("checkpoint")
    shutil.move(str(tmp), str(target))
    shutil.rmtree(tmp.parent, ignore_errors=True)

    sql_target.write_text(gold.compile_screening().read_text(encoding="utf-8"), encoding="utf-8")

    with duckdb.connect(str(target), read_only=True) as con:
        for table in GOLD_TABLES:
            rows = con.execute(f"select count(*) from {table}").fetchone()[0]
            print(f"{table:20s} {rows:>8,} rows")
    print(f"{target}  {target.stat().st_size / 1e6:.1f} MB")
    print(f"{sql_target}")


if __name__ == "__main__":
    make_snapshot()
