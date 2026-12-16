"""One clip per stream may upload. Ten highest stay. Five go up. Held misses leave."""

from domain.shelf import ScoredClip, arrange_shelf


def _clip(
    name: str,
    score: float,
    *,
    held: bool = False,
    stream: str = "",
) -> ScoredClip:
    return ScoredClip(path=name, score=score, held=held, stream=stream or name)


def test_the_top_five_go_up_and_today_fills_the_rest_of_the_ten() -> None:
    fresh = [_clip(f"new-{index}", float(index)) for index in range(12)]
    held = [_clip(f"old-{index}", 100 + float(index), held=True) for index in range(5)]
    shelf = arrange_shelf([*fresh, *held])
    assert [item.path for item in shelf.publish] == ["old-4", "old-3", "old-2", "old-1", "old-0"]
    assert [item.path for item in shelf.carry] == ["new-11", "new-10", "new-9", "new-8", "new-7"]
    assert "old-4" not in {item.path for item in shelf.remove}
    assert "new-6" in {item.path for item in shelf.remove}


def test_a_held_clip_that_misses_the_five_is_removed() -> None:
    fresh = [_clip(f"new-{index}", 10 + float(index)) for index in range(6)]
    held = [_clip("yesterday", 1.0, held=True)]
    shelf = arrange_shelf([*fresh, *held])
    assert [item.path for item in shelf.publish] == ["new-5", "new-4", "new-3", "new-2", "new-1"]
    assert [item.path for item in shelf.carry] == ["new-0"]
    assert [item.path for item in shelf.remove] == ["yesterday"]


def test_only_the_best_clip_per_stream_may_go_up() -> None:
    clips = [
        _clip("rage-a", 0.95, stream="yourrage"),
        _clip("rage-b", 0.90, stream="yourrage"),
        _clip("rage-c", 0.88, stream="yourrage"),
        _clip("ball-a", 0.92, stream="ball_rush"),
        _clip("ball-b", 0.91, stream="ball_rush"),
        _clip("kick-a", 0.85, stream="paymoneywubby"),
    ]
    shelf = arrange_shelf(clips)
    assert [item.path for item in shelf.publish] == ["rage-a", "ball-a", "kick-a"]
    assert shelf.carry == ()
    assert {item.path for item in shelf.remove} == {"rage-b", "rage-c", "ball-b"}
