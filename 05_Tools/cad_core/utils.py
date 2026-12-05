"""Exact-byte and project-relative file operations."""

from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re

from cad_validate import reject_json_constant, unique_keys


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def file_hash(path: Path) -> str:
    return digest(path.read_bytes())


def parse_json(data: bytes) -> dict:
    value = json.loads(data, object_pairs_hook=unique_keys, parse_constant=reject_json_constant)
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def token(value: str) -> str:
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", value)
            or PureWindowsPath(value).is_reserved()):
        raise ValueError(f"unsafe path identifier: {value!r}")
    return value


def relative_path(root: Path, value: str) -> Path:
    """Reject traversal, Windows-special names, symlinks and junctions."""
    if not isinstance(value, str):
        raise ValueError("path must be a string")
    parts = value.split("/")
    if any(not part or part in {".", ".."} or part.endswith((" ", "."))
           or PureWindowsPath(part).is_reserved()
           or re.search(r'[\\:<>"|?*\x00-\x1f]', part) for part in parts):
        raise ValueError(f"unsafe relative path: {value}")
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"linked paths are unsupported: {path}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"path escapes project: {value}")
    return path
