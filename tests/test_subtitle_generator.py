from apps.rendering.subtitle_generator import generate_srt


def test_srt_uses_scene_timing_and_custom_subtitle_text():
    srt = generate_srt(
        [
            {
                "duration_seconds": 2.5,
                "subtitle_text": "The signal appeared.",
                "narration_text": "Narration is not used when subtitle exists.",
            },
            {
                "duration_seconds": 3,
                "subtitle_text": "",
                "narration_text": "Then the lights went out.",
            },
        ]
    )
    assert "00:00:00,000 --> 00:00:02,500" in srt
    assert "00:00:02,500 --> 00:00:05,500" in srt
    assert "The signal appeared." in srt
    assert "Then the lights went out." in srt
