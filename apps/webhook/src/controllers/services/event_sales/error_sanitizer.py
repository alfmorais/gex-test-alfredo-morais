from typing import Any

from pydantic import ValidationError


def sanitize_validation_error(
    error: ValidationError,
) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for item in error.errors():
        entry: dict[str, Any] = {
            "loc": list(item["loc"]),
            "type": item["type"],
            "msg": item["msg"],
        }
        if item["type"] == "value_error" and "invalid_email" in item["msg"]:
            entry["reason"] = "invalid_email"
        sanitized.append(entry)
    return sanitized
