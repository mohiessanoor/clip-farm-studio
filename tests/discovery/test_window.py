"""The search horizon is 48 hours. The shelf keeps its own two-night clock."""

from datetime import datetime, timezone

from discovery.window import SEARCH_HORIZON_HOURS, since_last_batch

_NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


def test_the_search_horizon_is_forty_eight_hours() -> None:
    assert SEARCH_HORIZON_HOURS == 48


def test_the_first_look_uses_the_last_two_days() -> None:
    assert since_last_batch(_NOW, None) == datetime(2026, 12, 3, 12, tzinfo=timezone.utc)


def test_a_recent_batch_is_the_start_of_the_search() -> None:
    batch = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)
    assert since_last_batch(_NOW, batch) == batch


def test_a_batch_inside_two_days_is_still_the_start() -> None:
    batch = datetime(2026, 12, 4, 6, tzinfo=timezone.utc)
    assert since_last_batch(_NOW, batch) == batch


def test_an_old_batch_does_not_open_more_than_two_days() -> None:
    batch = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert since_last_batch(_NOW, batch) == datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
