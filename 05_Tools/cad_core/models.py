"""Shared export inspection results."""

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Check:
    check_id: str
    status: str
    actual: Any
    message: str
    required: bool = True

    def record(self) -> dict:
        return asdict(self)


def overall(checks: list[Check]) -> str:
    statuses = {check.status for check in checks if check.required}
    return next((state for state in ("ERROR", "FAIL", "NOT_CHECKED") if state in statuses), "PASS")
