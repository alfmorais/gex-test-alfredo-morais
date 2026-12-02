from datetime import UTC, datetime, timedelta, timezone

import pytest

from src.domain.utils.time import to_utc_naive, utc_now


def test_offset_converted_to_utc() -> None:
    value = datetime(
        2026,
        5,
        4,
        19,
        30,
        37,
        tzinfo=timezone(timedelta(hours=-5)),
    )

    assert to_utc_naive(value) == datetime(2026, 5, 5, 0, 30, 37)


def test_naive_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        to_utc_naive(datetime(2026, 5, 5, 0, 30, 37))


def test_utc_now_is_aware_utc() -> None:
    now = utc_now()

    assert now.tzinfo is UTC
    assert now.utcoffset() == timedelta(0)
