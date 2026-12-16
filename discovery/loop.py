"""Look gate kept for a future scheduled discovery.

Today's look is ``python -m discovery once`` (operator). The studio is not on a
discovery cron. An eight-hour VOD is a loop refuse, not a look clock.

Keep ``run_discovery``: a later schedule (cron, exhaustion watcher, or similar)
can call it with ``autonomous=True`` and a poll. It does not sleep, and it does
not arrange the next look by itself.
"""

from collections.abc import Callable


def run_discovery(
    *,
    autonomous: bool,
    poll: Callable[[], None],
) -> None:
    """Look once when autonomous. Does not sleep, and does not look again.

    Not the current ops path. Reserved for a future scheduled look. Autonomous
    off does not look. A clock is not this door.
    """
    if not autonomous:
        return
    poll()
