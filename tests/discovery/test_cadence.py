"""A look does not schedule the next look."""

from discovery.loop import run_discovery


def test_autonomous_off_does_not_look() -> None:
    def poll() -> None:
        raise AssertionError("must not look")

    run_discovery(autonomous=False, poll=poll)


def test_one_call_looks_once_and_does_not_look_again() -> None:
    looks = {"n": 0}

    def poll() -> None:
        looks["n"] += 1

    run_discovery(autonomous=True, poll=poll)
    run_discovery(autonomous=True, poll=poll)
    assert looks["n"] == 2
