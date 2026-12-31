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
