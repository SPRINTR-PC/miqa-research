"""CalVer numbering of the published container images (`tools/release/next_version.py`)."""
from datetime import date

import pytest

from tools.release.next_version import next_version

DEC = date(2026, 12, 16)


@pytest.mark.parametrize(("channel", "tags", "today", "expected"), [
    # Stable: YYYY.MM.MICRO, MICRO from 0 each month, no zero-padding
    ("stable", [], DEC, "2026.12.0"),
    ("stable", ["v2026.12.0"], DEC, "2026.12.1"),
    ("stable", ["v2026.12.9", "v2026.12.10"], DEC, "2026.12.11"),
    ("stable", ["v2026.12.3"], date(2027, 1, 2), "2027.1.0"),
    ("stable", ["v2026.1.4", "v2025.12.7"], DEC, "2026.12.0"),
    # Beta: numbered as a preview of the next stable release
    ("beta", [], DEC, "2026.12.0-beta.1"),
    ("beta", ["v2026.12.0", "v2026.12.1-beta.1"], DEC, "2026.12.1-beta.2"),
    ("beta", ["v2026.12.0-beta.9", "v2026.12.0-beta.10"], DEC, "2026.12.0-beta.11"),
    ("beta", ["v2026.12.0-beta.3", "v2026.12.0"], DEC, "2026.12.1-beta.1"),
    # Betas don't use up the stable number
    ("stable", ["v2026.12.0-beta.1", "v2026.12.0-beta.2"], DEC, "2026.12.0"),
    # Tags that aren't releases are ignored
    ("stable", ["2026.12.5", "v2026.12.7-rc.1", "v2026.12", "uploader-v1.2.3"], DEC, "2026.12.0"),
])
def test_next_version(channel, tags, today, expected):
    assert next_version(channel, tags, today) == expected


def test_an_unknown_channel_is_rejected():
    with pytest.raises(ValueError, match="nightly"):
        next_version("nightly", [], DEC)
