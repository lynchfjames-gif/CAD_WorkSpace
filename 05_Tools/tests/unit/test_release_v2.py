"""Unit acceptance for the bounded v2 contract and filesystem guards."""

from pathlib import Path

import pytest

from cad_core.config import (exact_bytes, load_project_v2, record_for, safe_relative,
                             utc_value, v2_json, validate_v2)


ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("raw", [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e400}', b'[]'])
def test_rejects_ambiguous_or_nonfinite_json(raw):
    with pytest.raises(ValueError):
        v2_json(raw)


@pytest.mark.parametrize("changes", [{"schema_version": "1.0"}, {"trust_root": "attacker"},
                                     {"status": "MANUFACTURING_APPROVED"}])
def test_closed_project_contract(changes):
    config = v2_json((ROOT / "03_Templates/Project_Config.v2.json").read_bytes())
    validate_v2("project_v2.schema.json", config)
    with pytest.raises(ValueError, match="invalid v2 contract"):
        validate_v2("project_v2.schema.json", config | changes)


@pytest.mark.parametrize("name", ["../escape", "p/../escape", "C:/escape", "part.step:stream",
                                  "NUL.txt", "a/trailing.", "folder\\foreign"])
def test_unsafe_inventory_paths(tmp_path, name):
    with pytest.raises(ValueError):
        safe_relative(tmp_path, name)


def test_hash_and_byte_count_are_both_required(tmp_path):
    path = tmp_path / "member"
    path.write_bytes(b"abc")
    record = record_for(tmp_path, path.name)
    assert exact_bytes(tmp_path, record) == b"abc"
    with pytest.raises(ValueError, match="altered"):
        exact_bytes(tmp_path, record | {"bytes": 5})
    path.write_bytes(b"xyz")
    with pytest.raises(ValueError, match="altered"):
        exact_bytes(tmp_path, record)


def test_simulation_cannot_reuse_project_as_authority(tmp_path):
    with pytest.raises(ValueError, match="separate isolated temporary roots"):
        load_project_v2(tmp_path / "project.json", _test_authority=tmp_path)


@pytest.mark.parametrize("value", ["2026-12-05", "2026-12-05T20:00:00-04:00",
                                   "2026-12-05T20:00:00", "2026-02-31T00:00:00Z"])
def test_strict_approval_time(value):
    with pytest.raises(ValueError):
        utc_value(value)
