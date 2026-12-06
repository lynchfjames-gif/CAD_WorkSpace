"""Assign profile markers consistently across test modules."""

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    for item in items:
        for category in ("integration", "regression"):
            if category in item.path.parts:
                item.add_marker(category)
