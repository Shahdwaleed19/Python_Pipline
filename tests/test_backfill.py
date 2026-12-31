from datetime import date

import pytest
import requests

from pipeline.backfill import Backfiller, date_windows, is_search_limit_error


# ---------- date_windows ----------

def test_windows_touch_with_no_gap_and_cover_the_whole_period():
    windows = date_windows(date(2026, 1, 1), date(2026, 1, 20), days=7)

    assert windows == [
        (date(2026, 1, 1), date(2026, 1, 8)),
        (date(2026, 1, 8), date(2026, 1, 15)),
        (date(2026, 1, 15), date(2026, 1, 20)),  # last window is shorter
    ]
    for (_, previous_end), (next_start, _) in zip(windows, windows[1:]):
        assert next_start == previous_end


def test_period_shorter_than_one_chunk_is_one_window():
    assert date_windows(date(2026, 1, 1), date(2026, 1, 3), days=7) == [
        (date(2026, 1, 1), date(2026, 1, 3))
    ]


@pytest.mark.parametrize(
    "start, end, days",
    [
        (date(2026, 1, 2), date(2026, 1, 1), 7),  # end before start
        (date(2026, 1, 1), date(2026, 1, 1), 7),  # empty period
        (date(2026, 1, 1), date(2026, 2, 1), 0),  # zero-day chunks
    ],
)
def test_invalid_windows_raise(start, end, days):
    with pytest.raises(ValueError):
        date_windows(start, end, days)


# ---------- helpers ----------

def http_error(status_code, text=""):
    response = requests.Response()
    response.status_code = status_code
    response._content = text.encode()
    return requests.HTTPError(response=response)


LIMIT_ERROR_TEXT = "23399 matching events exceeds search limit of 20000."


class FakeClient:
    """Answers like USGS: refuses windows longer than `max_days` with the limit error."""

    def __init__(self, max_days=100, errors=None):
        self.max_days = max_days
        self.errors = list(errors or [])  # raised first, one per call
        self.calls = []

    def fetch_data(self, start, end):
        self.calls.append((start, end))
        if self.errors:
            raise self.errors.pop(0)
        days = (date.fromisoformat(end) - date.fromisoformat(start)).days
        if days > self.max_days:
            raise http_error(400, LIMIT_ERROR_TEXT)
        return {"features": [{"id": start}]}

    def bronze_data(self, data, start, end, output_dir):
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / f"earthquake_{start}_{end}.json"
        path.write_text("{}")
        return path


def make_backfiller(tmp_path, client, **kwargs):
    return Backfiller(client=client, output_dir=tmp_path / "bronze", pause_seconds=0, **kwargs)


# ---------- search limit ----------

def test_search_limit_error_is_recognised_but_other_400s_are_not():
    assert is_search_limit_error(http_error(400, LIMIT_ERROR_TEXT))
    assert not is_search_limit_error(http_error(400, "Bad starttime"))
    assert not is_search_limit_error(http_error(500, LIMIT_ERROR_TEXT))


def test_window_over_the_limit_is_split_until_it_fits(tmp_path):
    client = FakeClient(max_days=2)
    backfiller = make_backfiller(tmp_path, client)

    written = backfiller.fetch_window(date(2026, 1, 1), date(2026, 1, 9))

    assert [p.name for p in written] == [
        "earthquake_2026-01-01_2026-01-03.json",
        "earthquake_2026-01-03_2026-01-05.json",
        "earthquake_2026-01-05_2026-01-07.json",
        "earthquake_2026-01-07_2026-01-09.json",
    ]


def test_other_bad_request_is_not_split_but_raised(tmp_path):
    client = FakeClient(errors=[http_error(400, "Bad starttime")])

    with pytest.raises(requests.HTTPError):
        make_backfiller(tmp_path, client).fetch_window(date(2026, 1, 1), date(2026, 1, 8))
    assert len(client.calls) == 1


def test_one_day_still_over_the_limit_raises_a_clear_error(tmp_path):
    client = FakeClient(max_days=0)

    with pytest.raises(RuntimeError, match="even as one day"):
        make_backfiller(tmp_path, client).fetch_window(date(2026, 1, 1), date(2026, 1, 2))


# ---------- retries ----------

def test_timeout_is_retried_then_succeeds(tmp_path):
    client = FakeClient(errors=[requests.Timeout(), http_error(503)])

    written = make_backfiller(tmp_path, client).fetch_window(date(2026, 1, 1), date(2026, 1, 8))

    assert len(written) == 1
    assert len(client.calls) == 3


def test_gives_up_after_max_attempts(tmp_path):
    client = FakeClient(errors=[requests.Timeout()] * 3)

    with pytest.raises(requests.Timeout):
        make_backfiller(tmp_path, client, max_attempts=3).fetch_window(date(2026, 1, 1), date(2026, 1, 8))
    assert len(client.calls) == 3


# ---------- re-running ----------

def test_existing_bronze_file_is_skipped(tmp_path):
    client = FakeClient()
    backfiller = make_backfiller(tmp_path, client)
    backfiller.run(date(2026, 1, 1), date(2026, 1, 15))
    client.calls.clear()

    written = backfiller.run(date(2026, 1, 1), date(2026, 1, 15))

    assert written == []
    assert client.calls == []


def test_overwrite_fetches_existing_windows_again(tmp_path):
    client = FakeClient()
    make_backfiller(tmp_path, client).run(date(2026, 1, 1), date(2026, 1, 15))
    client.calls.clear()

    written = make_backfiller(tmp_path, client, overwrite=True).run(date(2026, 1, 1), date(2026, 1, 15))

    assert len(written) == 2
    assert len(client.calls) == 2


def test_run_fetches_every_window_once(tmp_path):
    client = FakeClient()

    written = make_backfiller(tmp_path, client).run(date(2026, 1, 1), date(2026, 1, 20))

    assert client.calls == [
        ("2026-01-01", "2026-01-08"),
        ("2026-01-08", "2026-01-15"),
        ("2026-01-15", "2026-01-20"),
    ]
    assert len(written) == 3
