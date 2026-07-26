from pathlib import Path

import pytest

from app.services.storage import sanitize_filename


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("match.mp4", "match.mp4"),
        ("../../etc/passwd.mp4", "passwd.mp4"),
        ("weird name!!.MP4", "weird_name_.MP4"),
        ("noext", "noext"),
    ],
)
def test_sanitize_filename(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_sanitize_strips_path_components() -> None:
    result = sanitize_filename(str(Path("folder") / "clip.mp4"))
    assert result == "clip.mp4"
    assert "/" not in result
    assert "\\" not in result
