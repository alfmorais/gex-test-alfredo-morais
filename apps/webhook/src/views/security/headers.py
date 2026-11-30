from collections.abc import Mapping
from typing import Any

PERSISTED_HEADERS: frozenset[str] = frozenset({
    "content-type",
    "content-length",
    "user-agent",
    "x-gr-encrypted",
    "x-correlation-id",
})


def filter_persisted_headers(headers: Mapping[str, Any]) -> dict[str, str]:
    return {
        key.lower(): str(value)
        for key, value in headers.items()
        if key.lower() in PERSISTED_HEADERS
    }
