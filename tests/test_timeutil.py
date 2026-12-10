
import pytest
from datetime import datetime, timedelta, timezone

from app.timeutil import (
    DHAKA_TZ,
    parse_timestamp,
    to_dhaka,
    dhaka_hour,
    epoch_seconds,
)


def test_parse_valid_dhaka_timestamp():
    result = parse_timestamp("2026-12-10T19:30:00+06:00")

    assert result.year == 2026
    assert result.hour == 19
    assert result.utcoffset() == timedelta(hours=6)


def test_parse_rejects_missing_timezone():
    with pytest.raises(ValueError):
        parse_timestamp("2026-12-10T19:30:00")


def test_parse_rejects_wrong_timezone():
    with pytest.raises(ValueError):
        parse_timestamp("2026-12-10T19:30:00+05:00")


def test_parse_rejects_invalid_timestamp():
    with pytest.raises(ValueError):
        parse_timestamp("not-a-timestamp")


def test_to_dhaka_converts_timezone():
    utc_time = datetime(2026, 12, 10, 13, 30, tzinfo=timezone.utc)

    result = to_dhaka(utc_time)

    assert result.hour == 19
    assert result.utcoffset() == timedelta(hours=6)


def test_to_dhaka_rejects_naive_datetime():
    with pytest.raises(ValueError):
        to_dhaka(datetime(2026, 12, 10, 19, 30))


def test_dhaka_hour():
    value = datetime(2026, 12, 10, 19, 30, tzinfo=DHAKA_TZ)

    assert dhaka_hour(value) == ("2026-12-10", 19)


def test_epoch_seconds():
    value = datetime(2026, 12, 10, 19, 30, tzinfo=DHAKA_TZ)

    assert epoch_seconds(value) == int(value.timestamp())
