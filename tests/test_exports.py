from __future__ import annotations

import pytest

from app.main import _csv_safe


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=cmd", "'=cmd"),
        ("+cmd", "'+cmd"),
        ("-cmd", "'-cmd"),
        ("@cmd", "'@cmd"),
        ("  =cmd", "'  =cmd"),
        ("safe", "safe"),
        ("An Binh", "An Binh"),
        (12, 12),
    ],
)
def test_csv_formula_injection_is_neutralised(value: object, expected: object) -> None:
    assert _csv_safe(value) == expected
