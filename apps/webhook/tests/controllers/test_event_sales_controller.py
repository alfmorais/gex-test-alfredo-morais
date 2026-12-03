import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import status
from fastapi.responses import JSONResponse
from starlette.responses import Response

from src.controllers.event_sales_controller import (
    EventSalesController,
)
from src.controllers.services.event_sales.grummer_service import (
    GrummerEventSalesService,
)
from src.controllers.services.event_sales.lous_service import (
    LousEventSalesService,
)
from src.views.enum.queues import Queues
from src.views.schemas.sales_event_context import (
    SalesEventContext,
)


class TestEventSalesController:
    @pytest.fixture
    def service(self):
        service = AsyncMock()

        service.decrypt_event = AsyncMock()
        service.validate_event = AsyncMock()
        service.check_idempotency = AsyncMock()
        service.save_event = AsyncMock()
        service.publish_event = AsyncMock()

        return service

    @pytest.fixture
    def controller(self, service):
        return EventSalesController(service)

    @pytest.fixture
    def context(self):
        return SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={},
            original_body={},
        )

    @pytest.mark.asyncio
    async def test_execute_decrypt_failed(
        self,
        controller,
        service,
        context,
    ):
        context.decrypt_failed = True
        context.validation_errors = [
            {"type": "InvalidTag", "reason": "decrypt_failed"}
        ]

        service.decrypt_event.return_value = context

        async def save_event(saved_context):
            saved_context.raw_payload_id = 7
            return True

        service.save_event.side_effect = save_event

        response = await controller.execute(context)

        assert isinstance(response, Response)
        assert response.status_code == status.HTTP_200_OK

        service.save_event.assert_awaited_once()
        service.publish_event.assert_awaited_once()

        publish_kwargs = service.publish_event.await_args.kwargs

        assert publish_kwargs["queue_name"] == Queues.DECRYPT_FAILED.value
        assert publish_kwargs["payload"]["raw_payload_id"] == 7
        assert publish_kwargs["payload"]["errors"] == [
            {"type": "InvalidTag", "reason": "decrypt_failed"}
        ]

    @pytest.mark.asyncio
    async def test_execute_schema_validation_failed(
        self,
        controller,
        service,
        context,
    ):
        decrypt_context = context

        validated_context = context
        validated_context.schema_valid = False

        service.decrypt_event.return_value = decrypt_context
        service.validate_event.return_value = validated_context
        service.save_event.return_value = True

        response = await controller.execute(context)

        assert response.status_code == status.HTTP_200_OK

        service.save_event.assert_awaited_once()
        service.publish_event.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_execute_schema_validation_failed_dlq_has_no_pii(
        self,
    ):
        repository = AsyncMock()

        async def save(raw_payload):
            raw_payload.id = 42
            return True

        repository.save.side_effect = save

        publisher = AsyncMock()
        service = LousEventSalesService(
            repository=repository,
            publisher=publisher,
        )
        controller = EventSalesController(service)
        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="lous",
            headers={"content-type": "application/json"},
            original_body={
                "transaction_id": "ORD-2026-010140",
                "transaction_time": "2026-01-01T00:00:00Z",
                "customer": {
                    "email": "sarah.rodriguez3629@aol.com",
                    "first_name": "Sarah",
                    "last_name": "Rodriguez",
                    "phone": "+13205400259",
                    "country": "US",
                },
                "product": {
                    "id": "PROD-001",
                    "name": "Product",
                    "niche": "x",
                    "quantity": 1,
                },
                "payment": {
                    "status": "approved",
                    "amount_usd": 1,
                    "method": "pix",
                },
            },
        )

        response = await controller.execute(context)

        assert response.status_code == status.HTTP_200_OK

        publish_kwargs = publisher.publish.await_args.kwargs
        payload = publish_kwargs["payload"]
        dumped = json.dumps(payload)

        assert publish_kwargs["queue_name"] == Queues.SCHEMA_FAILED.value
        assert "@" not in dumped
        assert "+1" not in dumped
        assert payload["errors"][0]["loc"] == ["body", "event"]
        assert payload["errors"][0]["type"] == "missing"
        assert set(payload["errors"][0]) == {"loc", "type", "msg"}
        assert payload["raw_payload_id"] == 42

    @pytest.mark.asyncio
    async def test_lous_envelope_body_fails_schema(self):
        repository = AsyncMock()
        repository.save.return_value = True

        publisher = AsyncMock()
        service = LousEventSalesService(
            repository=repository,
            publisher=publisher,
        )
        controller = EventSalesController(service)

        envelope = {
            "gateway": "lous",
            "headers": {"Content-Type": "application/json"},
            "body": {
                "transaction_id": "ORD-2026-010140",
                "transaction_time": "2026-01-01T00:00:00Z",
                "event": "order.approved",
                "customer": {
                    "email": "sarah.rodriguez3629@example.com",
                    "first_name": "Sarah",
                    "last_name": "Rodriguez",
                    "phone": "+13205400259",
                    "country": "US",
                },
                "product": {
                    "id": "PROD-001",
                    "name": "Product",
                    "niche": "x",
                    "quantity": 1,
                },
                "payment": {
                    "status": "approved",
                    "amount_usd": 1,
                    "method": "pix",
                },
            },
        }

        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="lous",
            headers={"content-type": "application/json"},
            original_body=envelope,
        )

        response = await controller.execute(context)

        assert response.status_code == status.HTTP_200_OK
        assert context.decrypt_failed is False
        assert context.decrypted_body == envelope
        assert context.schema_valid is False

        publish_kwargs = publisher.publish.await_args.kwargs
        assert publish_kwargs["queue_name"] == Queues.SCHEMA_FAILED.value

    @pytest.mark.asyncio
    async def test_missing_grummer_header_is_persisted_as_decrypt_failure(
        self,
    ):
        repository = AsyncMock()

        async def save(raw_payload):
            raw_payload.id = 44
            return True

        repository.save.side_effect = save

        publisher = AsyncMock()
        service = GrummerEventSalesService(
            repository=repository,
            publisher=publisher,
        )
        controller = EventSalesController(service)

        original_body = {
            "iv": "AAAAAAAAAAAAAAAAAAAAAA==",
            "ciphertext": "AAAAAAAAAAAAAAAAAAAAAA==",
        }
        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={"content-type": "application/json"},
            original_body=original_body,
        )

        response = await controller.execute(context)

        assert response.status_code == status.HTTP_200_OK
        assert context.decrypt_failed is True
        assert context.validation_errors == [
            {"reason": "missing_encryption_header"}
        ]

        repository.save.assert_awaited_once()
        saved_payload = repository.save.await_args.args[0]
        assert saved_payload.body == original_body
        assert saved_payload.headers == {"content-type": "application/json"}
        assert saved_payload.decrypted_body is None

        publish_kwargs = publisher.publish.await_args.kwargs
        assert publish_kwargs["queue_name"] == Queues.DECRYPT_FAILED.value
        assert publish_kwargs["payload"]["errors"] == [
            {"reason": "missing_encryption_header"}
        ]
        assert publish_kwargs["payload"]["raw_payload_id"] == 44

    @pytest.mark.asyncio
    async def test_execute_parse_error_skips_decrypt_and_validation(
        self,
        controller,
        service,
        context,
    ):
        context.parse_error = "invalid_json"
        context.raw_text = "nao-json"

        async def save_event(saved_context):
            saved_context.raw_payload_id = 7
            return True

        service.save_event.side_effect = save_event

        response = await controller.execute(context)

        assert response.status_code == status.HTTP_200_OK
        service.decrypt_event.assert_not_called()
        service.validate_event.assert_not_called()
        service.check_idempotency.assert_not_called()
        service.save_event.assert_awaited_once()

        publish_kwargs = service.publish_event.await_args.kwargs
        assert publish_kwargs["queue_name"] == Queues.SCHEMA_FAILED.value
        assert publish_kwargs["payload"]["errors"] == [
            {"reason": "invalid_json"}
        ]
        assert publish_kwargs["payload"]["raw_payload_id"] == 7

    @pytest.mark.asyncio
    async def test_execute_duplicate_event(
        self,
        controller,
        service,
        context,
    ):
        context.schema_valid = True
        context.duplicate = True

        service.decrypt_event.return_value = context
        service.validate_event.return_value = context
        service.check_idempotency.return_value = context

        response = await controller.execute(context)

        assert isinstance(response, JSONResponse)
        assert response.status_code == status.HTTP_200_OK

        service.publish_event.assert_not_called()

    @pytest.mark.asyncio
    async def test_does_not_publish_when_claim_lost(
        self,
        controller,
        service,
        context,
    ):
        payload = MagicMock()
        payload.body.event = "order.approved"
        payload.body.payment.status = "approved"

        context.schema_valid = True
        context.duplicate = False
        context.validated_body = payload

        service.decrypt_event.return_value = context
        service.validate_event.return_value = context
        service.check_idempotency.return_value = context
        service.save_event.return_value = False

        response = await controller.execute(context)

        assert isinstance(response, JSONResponse)
        assert response.status_code == status.HTTP_200_OK
        assert response.body == b'{"status":"duplicate"}'

        service.save_event.assert_awaited_once()
        service.publish_event.assert_not_called()

    @pytest.mark.asyncio
    async def test_execute_lead_received(
        self,
        controller,
        service,
        context,
    ):
        payload = MagicMock()

        payload.body.event = "order.approved"
        payload.body.payment.status = "approved"

        payload.model_dump.return_value = {"transaction_id": "123"}

        context.schema_valid = True
        context.duplicate = False
        context.validated_body = payload

        service.decrypt_event.return_value = context
        service.validate_event.return_value = context
        service.check_idempotency.return_value = context
        service.save_event.return_value = True

        response = await controller.execute(context)

        assert response.status_code == status.HTTP_200_OK

        service.save_event.assert_awaited_once()
        service.publish_event.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_execute_event_not_approved(
        self,
        controller,
        service,
        context,
    ):
        payload = MagicMock()

        payload.body.event = "order.pending"
        payload.body.payment.status = "pending"

        context.schema_valid = True
        context.duplicate = False
        context.validated_body = payload

        service.decrypt_event.return_value = context
        service.validate_event.return_value = context
        service.check_idempotency.return_value = context
        service.save_event.return_value = True

        response = await controller.execute(context)

        assert response.status_code == status.HTTP_200_OK

        service.save_event.assert_awaited_once()

        service.publish_event.assert_not_called()

    @pytest.mark.asyncio
    async def test_handle_lead_received_without_payload(
        self,
        controller,
    ):
        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={},
            original_body={},
        )

        context.validated_body = None

        response = await controller._handle_lead_received(context)

        assert response.status_code == status.HTTP_200_OK
