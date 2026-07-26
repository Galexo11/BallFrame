import pytest

from app.services.video_metadata import _parse_frame_rate


def test_parse_frame_rate_fraction() -> None:
    assert _parse_frame_rate("30000/1001") == pytest.approx(29.97, rel=1e-3)


def test_parse_frame_rate_integer() -> None:
    assert _parse_frame_rate("30") == 30.0


def test_parse_frame_rate_invalid() -> None:
    assert _parse_frame_rate("0/0") == 0.0
    assert _parse_frame_rate(None) == 0.0
