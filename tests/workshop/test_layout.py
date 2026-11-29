"""Webcam over gameplay only when a corner person box is a PiP, not the whole frame."""

from workshop.layout import layout_from_person_boxes, stack_filter


def test_a_corner_person_becomes_webcam_over_gameplay() -> None:
    layout = layout_from_person_boxes(1920, 1080, ((1600, 780, 1904, 1060),))
    assert layout is not None
    assert layout.webcam.w * layout.webcam.h < layout.gameplay.w * layout.gameplay.h
    graph = stack_filter(layout)
    assert graph.index("[cam]") < graph.index("[game]")
    assert "vstack=inputs=2" in graph
    assert f"crop={layout.webcam.w}:{layout.webcam.h}:{layout.webcam.x}:{layout.webcam.y}" in graph
    assert f"crop={layout.gameplay.w}:{layout.gameplay.h}:{layout.gameplay.x}:{layout.gameplay.y}" in graph


def test_a_full_frame_person_is_not_stacked() -> None:
    assert layout_from_person_boxes(1920, 1080, ((0, 0, 1920, 1080),)) is None


def test_no_person_is_not_stacked() -> None:
    assert layout_from_person_boxes(1920, 1080, ()) is None
