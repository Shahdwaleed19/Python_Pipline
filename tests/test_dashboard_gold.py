import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import gold  # noqa: E402


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "gold.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("""
            create table fct_earthquakes as
            select * from (values
                ('a', 'minor',    3.1),
                ('b', 'moderate', 5.2),
                ('c', 'minor',    2.0),
                ('d', 'major',    7.4)
            ) t(earthquake_id, magnitude_class, magnitude)
        """)
    return path


def test_query_opens_read_only_and_releases_the_file(db):
    assert gold.query("select count(*) n from fct_earthquakes", db_path=db)["n"][0] == 4

    with pytest.raises(duckdb.Error):
        gold.query("create table x (i int)", db_path=db)

    # the connection is closed, so a writer (like dbt build) can open the file
    with duckdb.connect(str(db)) as writer:
        writer.execute("create table y (i int)")


def test_magnitude_distribution_keeps_class_order_not_count_order(db):
    df = gold.magnitude_distribution(db_path=db)

    assert list(df["magnitude_class"]) == ["minor", "moderate", "major"]
    assert list(df["events"]) == [2, 1, 1]


def test_run_screening_sets_duckdb_variables_before_running(db):
    sql = """
        select count(*) filter (where magnitude >= getvariable('min_mag')) as event_count,
               getvariable('lat') as lat, getvariable('lon') as lon,
               getvariable('radius_km') as radius_km
        from fct_earthquakes
    """
    result = gold.run_screening(sql, lat=35.68, lon=139.69, radius_km=300, min_mag=5, db_path=db)

    assert result["event_count"] == 2
    assert (result["lat"], result["lon"], result["radius_km"]) == (35.68, 139.69, 300.0)


def test_run_screening_rejects_non_numbers(db):
    with pytest.raises(ValueError):
        gold.run_screening("select 1", lat="1; drop table fct_earthquakes", lon=0,
                           radius_km=1, min_mag=0, db_path=db)


# ---------- deploy snapshot ----------

needs_snapshot = pytest.mark.skipif(
    not gold.SNAPSHOT_DB_PATH.exists() or not gold.SNAPSHOT_SQL_PATH.exists(),
    reason="no deploy snapshot (run dashboard/snapshot.py)",
)


@needs_snapshot
def test_snapshot_has_the_gold_tables_and_no_views():
    tables = gold.query(
        "select table_name, table_type from information_schema.tables order by 1",
        db_path=gold.SNAPSHOT_DB_PATH,
    )
    assert list(tables["table_name"]) == ["agg_daily_summary", "agg_grid_activity", "fct_earthquakes"]
    assert set(tables["table_type"]) == {"BASE TABLE"}


@needs_snapshot
def test_snapshot_screening_runs_on_its_own_sql():
    sql = gold.SNAPSHOT_SQL_PATH.read_text(encoding="utf-8")
    row = gold.run_screening(sql, 35.68, 139.69, 300, 4.5, db_path=gold.SNAPSHOT_DB_PATH)
    assert row["event_count"] > 0
    assert row["covered_days"] > 0


@needs_snapshot
@pytest.mark.skipif(not gold.LOCAL_DB_PATH.exists(), reason="no local dbt build to compare with")
def test_snapshot_matches_the_local_build():
    count = "select count(*) n, max(ingested_at) latest from fct_earthquakes"
    local = gold.query(count, db_path=gold.LOCAL_DB_PATH).iloc[0]
    snap = gold.query(count, db_path=gold.SNAPSHOT_DB_PATH).iloc[0]
    assert (snap["n"], snap["latest"]) == (local["n"], local["latest"]), (
        "deploy snapshot is out of date: run dashboard/snapshot.py and commit deploy/"
    )


def test_largest_lists_every_tied_earthquake(tmp_path):
    path = tmp_path / "tie.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("""
            create table fct_earthquakes as
            select * from (values
                ('a', 7.8, 'Place A', date '2026-06-07', timestamp '2026-06-07 23:37:00'),
                ('b', 7.8, 'Place B', date '2026-08-14', timestamp '2026-08-14 21:58:00'),
                ('c', 7.7, 'Place C', date '2026-10-09', timestamp '2026-10-09 17:56:00')
            ) t(earthquake_id, magnitude, place, event_date, event_time)
        """)
    tied = gold.largest_earthquakes_tied(db_path=path)
    assert list(tied["id"]) == ["a", "b"]
