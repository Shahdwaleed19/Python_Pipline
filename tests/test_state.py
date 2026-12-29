import json
import os

import pytest

from pipeline.state import FileState


@pytest.fixture
def input_file(tmp_path):
    path = tmp_path / "bronze" / "earthquake_2026-12-01_2026-12-02.json"
    path.parent.mkdir(parents=True)
    path.write_text("{}", encoding="utf-8")
    return path


def touch_later(path):
    """Move the file's modified time forward, as a re-extract would."""
    modified = path.stat().st_mtime
    os.utime(path, (modified + 10, modified + 10))


def test_load_without_state_file_starts_empty(tmp_path):
    state = FileState(tmp_path / "state.json").load()

    assert state.processed == {}


def test_new_file_needs_processing(tmp_path, input_file):
    state = FileState(tmp_path / "state.json").load()

    assert state.needs_processing(input_file)


def test_processed_file_does_not_need_processing(tmp_path, input_file):
    state = FileState(tmp_path / "state.json").load()

    state.mark_processed(input_file)

    assert not state.needs_processing(input_file)


def test_changed_file_needs_processing_again(tmp_path, input_file):
    state = FileState(tmp_path / "state.json").load()
    state.mark_processed(input_file)

    touch_later(input_file)

    assert state.needs_processing(input_file)


def test_state_survives_reload_from_disk(tmp_path, input_file):
    state_file = tmp_path / "state.json"
    FileState(state_file).load().mark_processed(input_file)

    reloaded = FileState(state_file).load()

    assert not reloaded.needs_processing(input_file)
    assert reloaded.processed == {input_file.name: input_file.stat().st_mtime}


def test_mark_processed_saves_immediately(tmp_path, input_file):
    state_file = tmp_path / "state.json"

    FileState(state_file).load().mark_processed(input_file)

    with open(state_file, encoding="utf-8") as f:
        assert input_file.name in json.load(f)


def test_save_leaves_no_temporary_file_behind(tmp_path, input_file):
    state_file = tmp_path / "state.json"

    FileState(state_file).load().mark_processed(input_file)

    assert state_file.exists()
    assert not state_file.with_suffix(".tmp").exists()


def test_save_creates_missing_state_folder(tmp_path, input_file):
    state_file = tmp_path / "nested" / "folder" / "state.json"

    FileState(state_file).load().mark_processed(input_file)

    assert state_file.exists()


def test_failed_write_keeps_previous_state_file(tmp_path, input_file, monkeypatch):
    state_file = tmp_path / "state.json"
    state = FileState(state_file).load()
    state.mark_processed(input_file)
    before = state_file.read_text(encoding="utf-8")

    def crash_while_writing(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("pipeline.state.json.dump", crash_while_writing)
    touch_later(input_file)

    with pytest.raises(OSError):
        state.mark_processed(input_file)

    assert state_file.read_text(encoding="utf-8") == before
