"""Centralized application version metadata."""

from typing import Tuple


APP_NAME = "wmd-my-API-ks"
APP_TITLE = "What model does my API key support"
APP_VERSION = "3.0.0"


def get_version_tuple(version: str = APP_VERSION) -> Tuple[int, int, int, int]:
    """Convert a semver string into a 4-part Windows version tuple."""
    numeric = version.split("-")[0].split("+")[0]
    parts = [int(part) for part in numeric.split(".")[:4]]
    while len(parts) < 4:
        parts.append(0)
    return (parts[0], parts[1], parts[2], parts[3])


APP_VERSION_TUPLE = get_version_tuple(APP_VERSION)
