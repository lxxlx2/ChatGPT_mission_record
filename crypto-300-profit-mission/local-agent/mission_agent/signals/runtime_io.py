"""Small durable runtime metadata and strict boundary I/O helpers."""
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import stat
import tempfile


def utc():
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    """Atomically persist a canonical JSON object with owner-only permissions."""
    atomic_bytes(path, json.dumps(value, sort_keys=True, ensure_ascii=False).encode())


def atomic_bytes(path, data):
    """Publish complete raw receipts with the same protection as JSON."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def open_regular_file(
    path,
    flags=os.O_RDONLY,
    *,
    nofollow=True,
    dir_fd=None,
    error_cls=OSError,
    error_code="REGULAR_FILE_REQUIRED",
):
    """Open without blocking on special files. New files are owner-only."""
    open_flags = flags | os.O_NONBLOCK | (os.O_NOFOLLOW if nofollow else 0)
    fd = os.open(path, open_flags, 0o600, dir_fd=dir_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise error_cls(error_code)
    except Exception:
        os.close(fd)
        raise
    return fd


def _read_fd_bounded(fd, max_bytes, *, size_error=(ValueError, "FILE_TOO_LARGE"),
                     stat_limit_error=None):
    if stat_limit_error is not None:
        info = os.fstat(fd)
        if info.st_size > max_bytes:
            raise stat_limit_error[0](stat_limit_error[1])
    raw = bytearray()
    while len(raw) <= max_bytes:
        chunk = os.read(fd, max_bytes + 1 - len(raw))
        if not chunk:
            break
        raw.extend(chunk)
    if len(raw) > max_bytes:
        raise size_error[0](size_error[1])
    return bytes(raw)


def read_regular_file_bytes(
    path,
    *,
    max_bytes,
    nofollow=True,
    file_error=(OSError, "REGULAR_FILE_REQUIRED"),
    size_error=(ValueError, "FILE_TOO_LARGE"),
):
    """Read raw bytes from a bounded local regular file."""
    fd = open_regular_file(
        path,
        os.O_RDONLY,
        nofollow=nofollow,
        error_cls=file_error[0],
        error_code=file_error[1],
    )
    try:
        return _read_fd_bounded(fd, max_bytes, size_error=size_error)
    finally:
        os.close(fd)


def read_confined_file_bytes(
    root: Path,
    directory_parts,
    filename: str,
    *,
    max_bytes: int,
    file_error=(ValueError, "FILE_INVALID"),
    size_error=(ValueError, "FILE_LIMIT"),
):
    """Traverse confined directories with O_NOFOLLOW and read a regular file."""
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        folder = os.open(root, directory_flags)
        stack.callback(os.close, folder)
        for part in directory_parts:
            folder = os.open(part, directory_flags, dir_fd=folder)
            stack.callback(os.close, folder)
        source = open_regular_file(filename, dir_fd=folder, error_cls=file_error[0], error_code=file_error[1])
        stack.callback(os.close, source)
        return _read_fd_bounded(
            source,
            max_bytes,
            size_error=size_error,
            stat_limit_error=file_error,
        )


def unique_pairs_hook(error_cls=ValueError, error_code="DUPLICATE_JSON_KEY", *, normalize_key=None):
    """Return an object_pairs_hook that rejects duplicate JSON object keys."""
    def _hook(pairs):
        out = {}
        for key, value in pairs:
            if normalize_key is not None:
                key = normalize_key(key)
            if key in out:
                raise error_cls(error_code)
            out[key] = value
        return out

    return _hook


def loads_unique_json(raw, *, duplicate_error=(ValueError, "duplicate JSON key"),
                      normalize_key=None, parse_float=None, nonfinite_error=None):
    """Preserve json.loads byte detection and root types for existing protocols."""
    def reject(token):
        raise ValueError(nonfinite_error.format(token=token))

    return json.loads(raw, object_pairs_hook=unique_pairs_hook(*duplicate_error, normalize_key=normalize_key),
                      parse_float=parse_float, parse_constant=reject if nonfinite_error is not None else None)


def parse_unique_json(
    raw,
    *,
    parse_float=None,
    reject_nonfinite=False,
    require_dict=True,
    duplicate_error=(ValueError, "DUPLICATE_JSON_KEY"),
    invalid_error=(ValueError, "INVALID_JSON"),
):
    """Decode UTF-8 JSON while rejecting duplicate keys and optional non-dict roots."""
    if isinstance(raw, (bytes, bytearray)):
        try:
            text = bytes(raw).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise invalid_error[0](invalid_error[1]) from exc
    elif isinstance(raw, str):
        text = raw
    else:
        raise invalid_error[0](invalid_error[1])
    try:
        parsed = loads_unique_json(text, duplicate_error=duplicate_error, parse_float=parse_float,
                                   nonfinite_error="NONFINITE_JSON_CONSTANT:{token}" if reject_nonfinite else None)
    except RecursionError as exc:
        raise invalid_error[0](invalid_error[1]) from exc
    if require_dict and not isinstance(parsed, dict):
        raise invalid_error[0](invalid_error[1])
    return parsed


def valid_epoch_seconds(value, *, max_epoch=4_102_444_800):
    """Check finite positive Unix epoch bounds without implicit bool conversion."""
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and 0 < value < max_epoch
    )
