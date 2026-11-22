"""A missing aspect ratio means square pixels."""

from workshop.probe import probe_from_report


def test_a_picture_without_an_aspect_ratio_is_square() -> None:
    probe = probe_from_report(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1920,
                    "height": 1080,
                    "r_frame_rate": "24000/1001",
                    "time_base": "1/1000",
                }
            ],
            "format": {"duration": "60.0"},
        }
    )
    assert probe.sample_aspect_ratio == "1:1"
    assert probe.display_aspect_ratio == "16:9"
