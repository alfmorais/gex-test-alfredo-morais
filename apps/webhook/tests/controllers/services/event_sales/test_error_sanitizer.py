import json

import pytest
from pydantic import ValidationError

from src.controllers.services.event_sales.error_sanitizer import (
    sanitize_validation_error,
)
from src.views.schemas.sales_event import SalesEvent


class TestErrorSanitizer:
    def test_dlq_errors_have_no_pii(self):
        body = {
            "transaction_id": "T1",
            "transaction_time": "2026-01-01T00:00:00Z",
            "customer": {
                "email": "a@b.com",
                "first_name": "A",
                "last_name": "B",
                "phone": "+13205400259",
                "country": "US",
            },
            "product": {
                "id": "P",
                "name": "N",
                "niche": "x",
                "quantity": 1,
            },
            "payment": {
                "status": "approved",
                "amount_usd": 1,
                "method": "pix",
            },
        }

        with pytest.raises(ValidationError) as exc:
            SalesEvent.model_validate({
                "headers": {"content-type": "application/json"},
                "gateway": "lous",
                "body": body,
            })

        sanitized = sanitize_validation_error(exc.value)
        dumped = json.dumps(sanitized)

        assert "a@b.com" not in dumped
        assert "+1320" not in dumped
        assert sanitized == [
            {
                "loc": ["body", "event"],
                "type": "missing",
                "msg": "Field required",
            }
        ]
        assert set(sanitized[0]) == {"loc", "type", "msg"}

    def test_invalid_email_gets_reason_without_address(self):
        body = {
            "transaction_id": "T1",
            "event": "order.approved",
            "transaction_time": "2026-01-01T00:00:00Z",
            "customer": {
                "email": "not-an-email",
                "first_name": "A",
                "last_name": "B",
                "phone": "+13205400259",
                "country": "US",
            },
            "product": {
                "id": "P",
                "name": "N",
                "niche": "x",
                "quantity": 1,
            },
            "payment": {
                "status": "approved",
                "amount_usd": 1,
                "method": "pix",
            },
        }

        with pytest.raises(ValidationError) as exc:
            SalesEvent.model_validate({
                "headers": {"content-type": "application/json"},
                "gateway": "lous",
                "body": body,
            })

        sanitized = sanitize_validation_error(exc.value)
        dumped = json.dumps(sanitized)

        assert "not-an-email" not in dumped
        assert sanitized == [
            {
                "loc": ["body", "customer", "email"],
                "type": "value_error",
                "msg": "Value error, invalid_email",
                "reason": "invalid_email",
            }
        ]
