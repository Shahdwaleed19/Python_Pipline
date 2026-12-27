import json
from pathlib import Path

import pandas as pd
import pytest

from pipeline.transform import SilverTransformer


@pytest.fixture
def transformer(tmp_path):
    """Create a transformer with isolated Bronze, Silver, and state paths."""
    return SilverTransformer(
        input_dir=tmp_path / "bronze",
        output_dir=tmp_path / "silver",
        state_file=tmp_path / "state.json",
        ingested_at="2026-12-27T10:30:00Z",
    )


def make_feature(
    event_id="us_test_001",
    *,
    magnitude=4.5,
    place="Test location",
    event_time=1_700_000_000_000,
    updated=1_700_000_100_000,
    mag_type="ml",
    tsunami=0,
    status="reviewed",
    significance=100,
    event_type="earthquake",
    coordinates=(30.0, 31.0, 12.5),
):
    """Build one USGS-style GeoJSON feature."""
    return {
        "type": "Feature",
        "id": event_id,
        "properties": {
            "mag": magnitude,
            "place": place,
            "time": event_time,
            "updated": updated,
            "magType": mag_type,
            "tsunami": tsunami,
            "status": status,
            "sig": significance,
            "type": event_type,
        },
        "geometry": {"type": "Point", "coordinates": list(coordinates)},
    }


def write_bronze_file(path, features):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"features": features}), encoding="utf-8")
    return path


def test_transform_file_flattens_json_and_splits_coordinates(transformer, tmp_path):
    bronze_file = write_bronze_file(
        tmp_path / "bronze" / "earthquakes.json",
        [make_feature(coordinates=(29.9, 31.2, 8.4))],
    )

    result = transformer.transform_file(bronze_file)

    assert result.loc[0, "earthquake_id"] == "us_test_001"
    assert result.loc[0, "magnitude"] == 4.5
    assert result.loc[0, "longitude"] == 29.9
    assert result.loc[0, "latitude"] == 31.2
    assert result.loc[0, "depth_km"] == 8.4
    assert "coordinates" not in result.columns
    assert "event_type" in result.columns


def test_transform_file_handles_empty_features(transformer, tmp_path):
    bronze_file = write_bronze_file(tmp_path / "bronze" / "quiet.json", [])

    result = transformer.transform_file(bronze_file)

    expected_columns = (
        set(transformer.SOURCE_COLUMNS.values()) - {"coordinates"}
    ) | set(transformer.COORDINATE_COLUMNS)

    assert result.empty
    assert set(result.columns) == expected_columns


def test_convert_types_converts_timestamps_numbers_and_tsunami(transformer):
    raw = pd.DataFrame(
        {
            "event_time": [1_700_000_000_000],
            "updated_at": [1_700_000_100_000],
            "significance": [100],
            "magnitude": [4.5],
            "longitude": [30],
            "latitude": [31],
            "depth_km": [12.5],
            "tsunami": [1],
        }
    )

    result = transformer.convert_types(raw)

    # Check the values, not only the type: a wrong unit (seconds instead of
    # milliseconds) still gives a UTC datetime column, just with wrong dates.
    assert pd.api.types.is_datetime64_any_dtype(result["event_time"])
    assert str(result["event_time"].dt.tz) == "UTC"
    assert result.loc[0, "event_time"] == pd.Timestamp("2023-11-14 22:13:20", tz="UTC")
    assert result.loc[0, "updated_at"] == pd.Timestamp("2023-11-14 22:15:00", tz="UTC")
    assert result.loc[0, "significance"] == 100
    assert str(result["significance"].dtype) == "Int64"
    assert result.loc[0, "magnitude"] == 4.5
    assert result.loc[0, "tsunami"]
    assert result["tsunami"].dtype == bool


@pytest.mark.parametrize("bad_tsunami", [2, -1, "yes"])
def test_convert_types_rejects_tsunami_values_other_than_zero_or_one(
    transformer, bad_tsunami
):
    raw = pd.DataFrame(
        {
            "event_time": [1_700_000_000_000],
            "updated_at": [1_700_000_100_000],
            "significance": [100],
            "magnitude": [4.5],
            "longitude": [30],
            "latitude": [31],
            "depth_km": [12.5],
            "tsunami": [bad_tsunami],
        }
    )

    with pytest.raises(ValueError, match="values other than 0 and 1"):
        transformer.convert_types(raw)


def test_convert_types_rejects_missing_tsunami(transformer):
    raw = pd.DataFrame(
        {
            "event_time": [1_700_000_000_000],
            "updated_at": [1_700_000_100_000],
            "significance": [100],
            "magnitude": [4.5],
            "longitude": [30],
            "latitude": [31],
            "depth_km": [12.5],
            "tsunami": [None],
        }
    )

    with pytest.raises(ValueError, match="tsunami column contains missing values"):
        transformer.convert_types(raw)


def test_deduplicate_keeps_latest_version_of_each_event(transformer):
    df = pd.DataFrame(
        {
            "earthquake_id": ["event_1", "event_1", "event_2"],
            "updated_at": pd.to_datetime(
                ["2026-01-01", "2026-01-03", "2026-01-02"], utc=True
            ),
            "magnitude": [3.0, 4.0, 5.0],
        }
    )

    result = transformer.deduplicate(df)

    assert len(result) == 2
    event_1 = result.loc[result["earthquake_id"] == "event_1"].iloc[0]
    assert event_1["magnitude"] == 4.0
    assert event_1["updated_at"] == pd.Timestamp("2026-01-03", tz="UTC")


def test_filter_earthquakes_removes_other_event_types_and_drops_column(transformer):
    df = pd.DataFrame(
        {
            "earthquake_id": ["quake", "volcano"],
            "event_type": ["earthquake", "volcano"],
        }
    )

    result = transformer.filter_earthquakes(df)

    assert result["earthquake_id"].tolist() == ["quake"]
    assert "event_type" not in result.columns


def test_drop_missing_info_removes_rows_missing_required_values(transformer):
    df = pd.DataFrame(
        {
            "earthquake_id": ["complete", "missing_magnitude"],
            "magnitude": [4.5, None],
            "event_time": [pd.Timestamp("2026-01-01", tz="UTC")] * 2,
            "updated_at": [pd.Timestamp("2026-01-02", tz="UTC")] * 2,
            "tsunami": [False, False],
            "status": ["reviewed", "reviewed"],
            "longitude": [30.0, 30.0],
            "latitude": [31.0, 31.0],
        }
    )

    result = transformer.drop_missing_info(df)

    assert result["earthquake_id"].tolist() == ["complete"]


def test_tidy_up_adds_metadata_and_orders_silver_columns(transformer):
    # Every silver column except the two that tidy_up adds itself, in a
    # shuffled order and with a non-zero index, so ordering and reset_index
    # are really tested.
    input_columns = [
        column
        for column in transformer.SILVER_COLUMNS
        if column not in ("ingested_at", "source_file")
    ]
    df = pd.DataFrame(
        {column: ["value"] for column in reversed(input_columns)},
        index=[7],
    )

    result = transformer.tidy_up(df, Path("bronze/earthquakes.json"))

    assert result.columns.tolist() == transformer.SILVER_COLUMNS
    assert result.loc[0, "ingested_at"] == transformer.ingested_at
    assert result.loc[0, "source_file"] == "earthquakes.json"
    assert result.index.tolist() == [0]


def test_write_silver_creates_output_directory_and_parquet_path(
    transformer, tmp_path, monkeypatch
):
    bronze_file = tmp_path / "bronze" / "earthquakes.json"
    captured = {}

    def fake_to_parquet(self, path, index=False):
        captured["path"] = Path(path)
        captured["index"] = index

    monkeypatch.setattr(pd.DataFrame, "to_parquet", fake_to_parquet)

    output_path = transformer.write_silver(pd.DataFrame({"id": [1]}), bronze_file)

    assert output_path == transformer.output_dir / "earthquakes.parquet"
    assert transformer.output_dir.exists()
    assert captured["path"] == output_path
    assert captured["index"] is False


def test_transform_bronze_file_returns_correct_processing_summary(
    transformer, tmp_path, monkeypatch
):
    bronze_file = write_bronze_file(
        tmp_path / "bronze" / "batch.json",
        [
            make_feature("event_1", magnitude=3.0, updated=1_700_000_100_000),
            make_feature("event_1", magnitude=4.0, updated=1_700_000_200_000),
            make_feature("event_2", event_type="quarry blast"),
            make_feature("event_3", magnitude=None),
        ],
    )
    captured = {}

    def fake_write_silver(df, source_file):
        captured["df"] = df.copy()
        return transformer.output_dir / "batch.parquet"

    monkeypatch.setattr(transformer, "write_silver", fake_write_silver)

    summary = transformer.transform_bronze_file(bronze_file)

    assert summary["source_file"] == "batch.json"
    assert summary["rows_read"] == 4
    assert summary["duplicates_removed"] == 1
    assert summary["non_earthquakes_removed"] == 1
    assert summary["missing_required_removed"] == 1
    assert summary["rows_written"] == 1
    assert captured["df"]["earthquake_id"].tolist() == ["event_1"]
    assert captured["df"].loc[0, "magnitude"] == 4.0


def test_run_processes_new_files_and_marks_them_processed(
    transformer, tmp_path, monkeypatch
):
    first_file = write_bronze_file(tmp_path / "bronze" / "a.json", [])
    second_file = write_bronze_file(tmp_path / "bronze" / "b.json", [])
    processed = set()
    state_calls = {"loaded": False, "marked": []}

    class FakeFileState:
        def __init__(self, state_file):
            self.state_file = state_file

        def load(self):
            state_calls["loaded"] = True

        def needs_processing(self, file_path):
            return Path(file_path).name not in processed

        def mark_processed(self, file_path):
            name = Path(file_path).name
            processed.add(name)
            state_calls["marked"].append(name)

    transformer.state = FakeFileState(tmp_path / "state.json")
    monkeypatch.setattr(
        transformer,
        "transform_bronze_file",
        lambda path: {"source_file": Path(path).name},
    )

    summaries = transformer.run()

    assert state_calls["loaded"] is True
    assert [item["source_file"] for item in summaries] == ["a.json", "b.json"]
    assert state_calls["marked"] == ["a.json", "b.json"]


def test_run_returns_empty_list_when_there_are_no_new_files(transformer, tmp_path):
    class FakeFileState:
        def __init__(self, state_file):
            pass

        def load(self):
            pass

        def needs_processing(self, file_path):
            return False

    transformer.state = FakeFileState(tmp_path / "state.json")
    transformer.input_dir.mkdir(parents=True)
    write_bronze_file(transformer.input_dir / "already_done.json", [])

    assert transformer.run() == []


def test_deduplicate_runs_before_filter_so_reclassified_events_are_removed(
    transformer, tmp_path, monkeypatch
):
    # USGS first records the event as an earthquake, then updates the same id
    # to a quarry blast. The latest version must decide, so nothing survives.
    # If the filter ran first, the old "earthquake" version would be kept.
    bronze_file = write_bronze_file(
        tmp_path / "bronze" / "reclassified.json",
        [
            make_feature("event_1", event_type="earthquake", updated=1_700_000_100_000),
            make_feature("event_1", event_type="quarry blast", updated=1_700_000_200_000),
        ],
    )
    captured = {}

    def fake_write_silver(df, source_file):
        captured["df"] = df.copy()
        return transformer.output_dir / "reclassified.parquet"

    monkeypatch.setattr(transformer, "write_silver", fake_write_silver)

    summary = transformer.transform_bronze_file(bronze_file)

    assert summary["duplicates_removed"] == 1
    assert summary["non_earthquakes_removed"] == 1
    assert summary["rows_written"] == 0
    assert captured["df"].empty


def test_silver_parquet_round_trip_keeps_values_and_types(transformer, tmp_path):
    bronze_file = write_bronze_file(
        tmp_path / "bronze" / "earthquake_2026-12-01_2026-12-02.json",
        [
            make_feature("event_1", magnitude=4.5, tsunami=1, significance=312),
            make_feature("event_2", magnitude=2.1, tsunami=0, significance=None),
        ],
    )

    summary = transformer.transform_bronze_file(bronze_file)
    result = pd.read_parquet(summary["output_path"]).set_index("earthquake_id")

    assert summary["output_path"].name == "earthquake_2026-12-01_2026-12-02.parquet"
    assert len(result) == 2
    assert list(result.reset_index().columns) == transformer.SILVER_COLUMNS

    # Types survive the write: this is the reason silver is Parquet, not CSV.
    assert pd.api.types.is_datetime64_any_dtype(result["event_time"])
    assert str(result["event_time"].dt.tz) == "UTC"
    assert result["tsunami"].dtype == bool
    assert str(result["significance"].dtype) == "Int64"
    assert result["magnitude"].dtype == float

    # Values survive too, including a null in a nullable column.
    assert result.loc["event_1", "event_time"] == pd.Timestamp("2023-11-14 22:13:20", tz="UTC")
    assert result.loc["event_1", "tsunami"]
    assert not result.loc["event_2", "tsunami"]
    assert result.loc["event_1", "significance"] == 312
    assert pd.isna(result.loc["event_2", "significance"])
    assert result.loc["event_1", "source_file"] == bronze_file.name


def test_empty_bronze_file_writes_empty_silver_file_with_all_columns(transformer, tmp_path):
    bronze_file = write_bronze_file(tmp_path / "bronze" / "quiet.json", [])

    summary = transformer.transform_bronze_file(bronze_file)
    result = pd.read_parquet(summary["output_path"])

    assert summary["rows_written"] == 0
    assert result.empty
    assert result.columns.tolist() == transformer.SILVER_COLUMNS
