"""Unit tests for shared signals.runtime_io boundary helpers."""
import os
from pathlib import Path
import pytest

from mission_agent.signals.runtime_io import (
    parse_unique_json,
    read_confined_file_bytes,
    read_regular_file_bytes,
    valid_epoch_seconds,
)


def test_read_regular_file_bytes_rejects_fifo_symlink_and_oversize(tmp_path):
    target = tmp_path / "data.json"
    target.write_bytes(b'{"ok":1}')
    assert read_regular_file_bytes(target, max_bytes=16) == b'{"ok":1}'

    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(OSError):
        read_regular_file_bytes(link, max_bytes=16, nofollow=True)

    fifo = tmp_path / "pipe.json"
    os.mkfifo(fifo)
    with pytest.raises(ValueError, match="FILE_REQUIRED"):
        read_regular_file_bytes(fifo, max_bytes=16, file_error=(ValueError, "FILE_REQUIRED"))

    big = tmp_path / "big.json"
    big.write_bytes(b"x" * 17)
    with pytest.raises(ValueError, match="TOO_BIG"):
        read_regular_file_bytes(big, max_bytes=16, size_error=(ValueError, "TOO_BIG"))


def test_read_confined_file_bytes_rejects_symlinked_dir_and_reads_regular(tmp_path):
    notes = tmp_path / "notes" / "job1"
    notes.mkdir(parents=True)
    (notes / "narrative.json").write_bytes(b'{"a":1}')
    assert read_confined_file_bytes(tmp_path, ("notes", "job1"), "narrative.json", max_bytes=64) == b'{"a":1}'

    moved = tmp_path / "moved"
    moved.mkdir()
    (moved / "narrative.json").write_bytes(b'{"a":2}')
    (tmp_path / "notes" / "job_link").symlink_to(moved, target_is_directory=True)
    with pytest.raises(OSError):
        read_confined_file_bytes(tmp_path, ("notes", "job_link"), "narrative.json", max_bytes=64)


def test_parse_unique_json_enforces_unique_keys_utf8_and_finiteness():
    assert parse_unique_json(b'{"a": 1, "b": 2}') == {"a": 1, "b": 2}
    with pytest.raises(ValueError, match="DUP"):
        parse_unique_json('{"a":1,"a":2}', duplicate_error=(ValueError, "DUP"))
    with pytest.raises(ValueError, match="BAD_JSON"):
        parse_unique_json(b"\xff", invalid_error=(ValueError, "BAD_JSON"))
    with pytest.raises(ValueError, match="NONFINITE_JSON_CONSTANT"):
        parse_unique_json('{"x": NaN}', reject_nonfinite=True)
    with pytest.raises(ValueError, match="BAD_JSON"):
        parse_unique_json("[1,2]", require_dict=True, invalid_error=(ValueError, "BAD_JSON"))


def test_valid_epoch_seconds_rejects_bool_zero_nan_and_overflow():
    assert valid_epoch_seconds(1_790_000_000) is True
    assert valid_epoch_seconds(True) is False
    assert valid_epoch_seconds(0) is False
    assert valid_epoch_seconds(float("nan")) is False
    assert valid_epoch_seconds(5_000_000_000) is False
