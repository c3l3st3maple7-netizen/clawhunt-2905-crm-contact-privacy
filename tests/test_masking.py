"""Unit tests for the masking helpers, including their degenerate inputs."""

from __future__ import annotations

import pytest

from crm.permissions import mask_email, mask_mobile


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("13800001234", "138****1234"),
        ("138-0000-1234", "138****1234"),
        ("+86 138 0000 1234", "861****1234"),
        ("07551234", "075****1234"),
        ("1234567", "123****4567"),
        ("123456", "***"),
        ("", "***"),
        (None, "***"),
    ],
)
def test_mask_mobile(value: str | None, expected: str) -> None:
    assert mask_mobile(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("rui.chen@example.com", "r***@example.com"),
        ("a@b.co", "a***@b.co"),
        ("noatsign", "***"),
        ("@example.com", "***"),
        ("local@", "***"),
        ("", "***"),
        (None, "***"),
    ],
)
def test_mask_email(value: str | None, expected: str) -> None:
    assert mask_email(value) == expected


def test_masking_never_returns_the_input() -> None:
    for value in ("13800001234", "rui.chen@example.com"):
        masked = mask_mobile(value) if value.isdigit() else mask_email(value)
        assert value not in masked
