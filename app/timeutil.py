
"""Timestamp utilities for the Night Watch service."""

from datetime import datetime, timedelta, timezone


DHAKA_TZ = timezone(timedelta(hours=6))


def parse_timestamp(value: str) -> datetime:
    """Parse an ISO 8601 timestamp and require the Dhaka UTC+06:00 offset."""
    if not isinstance(value, str):
        raise ValueError("Timestamp must be a string")

    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Invalid ISO 8601 timestamp") from exc

    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(hours=6):
        raise ValueError("Timestamp must include the +06:00 offset")

    return parsed


def to_dhaka(value: datetime) -> datetime:
    """Convert an aware datetime to Dhaka time."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware")

    return value.astimezone(DHAKA_TZ)


def dhaka_hour(value: datetime) -> tuple[str, int]:
    """Return the Dhaka calendar date and hour."""
    local = to_dhaka(value)
    return local.date().isoformat(), local.hour


def epoch_seconds(value: datetime) -> int:
    """Return Unix epoch seconds."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware")

    return int(value.timestamp())
