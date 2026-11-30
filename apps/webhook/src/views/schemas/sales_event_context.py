from dataclasses import dataclass, field
from typing import Any

from src.views.schemas.sales_event import SalesEvent


@dataclass
class SalesEventContext:
    correlation_id: str

    gateway: str
    headers: dict
    original_body: dict
    raw_text: str | None = None
    parse_error: str | None = None

    validated_body: SalesEvent | None = None

    decrypted_body: dict | None = None

    schema_valid: bool = False
    decrypt_failed: bool = False
    duplicate: bool = False

    validation_errors: list[Any] = field(default_factory=list)

    raw_payload_id: int | None = None
