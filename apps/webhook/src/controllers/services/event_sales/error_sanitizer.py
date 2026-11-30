from typing import Any

from pydantic import ValidationError


def sanitize_validation_error(
    error: ValidationError,
) -> list[dict[str, Any]]:
    return [
        {
            "loc": list(item["loc"]),
            "type": item["type"],
            "msg": item["msg"],
        }
        for item in error.errors()
    ]
