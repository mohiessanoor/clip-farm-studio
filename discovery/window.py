"""How far back a search may look. The shelf keeps its own, separate clock."""

from datetime import datetime, timedelta, timezone

# The search horizon: the oldest video a look may pick up, and how long a show it
# already filed still blocks a second URL of the same broadcast. The shelf's two
# nights (a clip waits one night, then goes or is removed) are a different clock
# that happens to span the same two days. Changing one does not change the other.
SEARCH_HORIZON_HOURS = 48


def since_last_batch(now: datetime, last_batch: datetime | None) -> datetime:
    """Start at the previous look. Never search further back than the horizon.

    The first look has no previous batch, so it uses the whole horizon.
    """
    moment = now.astimezone(timezone.utc)
    floor = moment - timedelta(hours=SEARCH_HORIZON_HOURS)
    if last_batch is None:
        return floor
    batch = last_batch if last_batch.tzinfo is not None else last_batch.replace(tzinfo=timezone.utc)
    batch = batch.astimezone(timezone.utc)
    if batch > moment:
        return floor
    return batch if batch > floor else floor
