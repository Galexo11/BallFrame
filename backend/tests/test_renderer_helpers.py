from app.services.renderer import estimate_output_bytes


def test_estimate_1080_larger_than_720() -> None:
    low = estimate_output_bytes(60.0, "1280x720", "balanced")
    high = estimate_output_bytes(60.0, "1920x1080", "balanced")
    assert high > low


def test_higher_quality_larger_estimate() -> None:
    fast = estimate_output_bytes(60.0, "1920x1080", "fast")
    higher = estimate_output_bytes(60.0, "1920x1080", "higher")
    assert higher >= fast
