"""Print the next CalVer version of the container images, worked out from the repo's git tags.

Stable: YYYY.MM.MICRO (no zero-padding), MICRO counting from 0 each month, tagged `v2026.12.0`.
Beta: a preview of the next stable release, tagged `v2026.12.0-beta.1`.
Used by .github/workflows/release-images.yml; standard library only, so it runs without a venv.

    python3 tools/release/next_version.py beta
"""
import re
import subprocess
import sys
from collections.abc import Iterable
from datetime import UTC, date, datetime

CHANNELS = ("stable", "beta")
_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?")


def next_version(channel: str, tags: Iterable[str], today: date) -> str:
    if channel not in CHANNELS:
        raise ValueError(f"Unknown release channel {channel!r}, expected one of {CHANNELS}")
    stable_micros, betas = [], []
    for match in filter(None, map(_TAG.fullmatch, tags)):
        year, month, micro = (int(part) for part in match.group(1, 2, 3))
        if (year, month) != (today.year, today.month):
            continue
        if match[4] is None:
            stable_micros.append(micro)
        else:
            betas.append((micro, int(match[4])))

    micro = max(stable_micros, default=-1) + 1
    stable = f"{today.year}.{today.month}.{micro}"
    if channel == "stable":
        return stable
    number = max((beta for beta_micro, beta in betas if beta_micro == micro), default=0) + 1
    return f"{stable}-beta.{number}"


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in CHANNELS:
        sys.exit(f"usage: next_version.py {{{'|'.join(CHANNELS)}}}")
    git_tags = subprocess.run(["git", "tag", "--list"], capture_output=True, text=True, check=True).stdout.split()
    print(next_version(sys.argv[1], git_tags, datetime.now(UTC).date()))
