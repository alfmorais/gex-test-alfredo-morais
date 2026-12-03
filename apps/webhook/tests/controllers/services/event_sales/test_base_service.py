from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from src.controllers.services.event_sales.base_service import (
    EventSalesBaseService,
)
from src.views.schemas.sales_event_context import SalesEventContext


class ConcreteService(EventSalesBaseService):
    async def decrypt_event(
        self,
        context: SalesEventContext,
    ) -> SalesEventContext:
        return context


class TestEventSalesBaseService:
    @pytest.fixture
    def repository(self):
        return AsyncMock()

    @pytest.fixture
    def publisher(self):
        return AsyncMock()

    @pytest.fixture
    def service(self, repository, publisher):
        return ConcreteService(
            repository=repository,
            publisher=publisher,
        )

    @staticmethod
    def make_validated_body(
        idempotency_key: str = "idem-123",
        event: str = "order.approved",
        transaction_id: str = "tx-123",
    ):
        return type(
            "ValidatedBody",
            (),
            {
                "body": type(
                    "Body",
                    (),
                    {
                        "idempotency_key": idempotency_key,
                        "event": event,
                        "transaction_id": transaction_id,
                    },
                )()
            },
        )()

    @pytest.mark.asyncio
    async def test_check_idempotency_duplicate(
        self,
        service,
        repository,
    ):
        repository.exists.return_value = True

        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={},
            original_body={},
            validated_body=self.make_validated_body(),
        )

        result = await service.check_idempotency(context)

        assert result.duplicate is True

        repository.exists.assert_awaited_once_with("idem-123")

    @pytest.mark.asyncio
    async def test_check_idempotency_not_duplicate(
        self,
        service,
        repository,
    ):
        repository.exists.return_value = False

        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={},
            original_body={},
            validated_body=self.make_validated_body(),
        )

        result = await service.check_idempotency(context)

        assert result.duplicate is False

        repository.exists.assert_awaited_once_with("idem-123")

    @pytest.mark.asyncio
    async def test_check_idempotency_without_validated_body(
        self,
        service,
        repository,
    ):
        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={},
            original_body={},
        )

        result = await service.check_idempotency(context)

        assert result.duplicate is False

        repository.exists.assert_not_called()

    @pytest.mark.asyncio
    async def test_save_event(
        self,
        service,
        repository,
    ):
        async def save(raw_payload):
            raw_payload.id = 42
            return True

        repository.save.side_effect = save

        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={"content-type": "application/json"},
            original_body={"foo": "bar"},
            decrypted_body={"foo": "bar"},
            validated_body=self.make_validated_body(),
        )

        result = await service.save_event(context)

        assert result is True
        assert context.raw_payload_id == 42

        repository.save.assert_awaited_once()
        saved_payload = repository.save.await_args.args[0]
        assert isinstance(saved_payload.body, dict)
        assert isinstance(saved_payload.headers, dict)
        assert isinstance(saved_payload.raw_payload, dict)
        assert isinstance(saved_payload.decrypted_body, dict)

    @pytest.mark.asyncio
    async def test_save_event_propagates_claim_loss(
        self,
        service,
        repository,
    ):
        repository.save.return_value = False

        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={"content-type": "application/json"},
            original_body={"foo": "bar"},
            decrypted_body={"foo": "bar"},
            validated_body=self.make_validated_body(),
        )

        result = await service.save_event(context)

        assert result is False
        assert context.raw_payload_id is None

    @pytest.mark.asyncio
    async def test_save_event_stores_objects_not_strings(
        self,
        service,
        repository,
    ):
        repository.save.return_value = True

        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={"content-type": "application/json"},
            original_body={"foo": "bar"},
            decrypted_body={"foo": "bar"},
            validated_body=self.make_validated_body(),
        )

        await service.save_event(context)

        raw = repository.save.await_args.args[0]
        assert isinstance(raw.body, dict)
        assert isinstance(raw.headers, dict)
        assert isinstance(raw.raw_payload, dict)
        assert isinstance(raw.decrypted_body, dict)
        assert raw.body == {"foo": "bar"}
        assert raw.raw_payload == {"foo": "bar"}

    @pytest.mark.asyncio
    async def test_save_event_stores_none_when_decrypt_failed(
        self,
        service,
        repository,
    ):
        repository.save.return_value = True

        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={"content-type": "application/json"},
            original_body={"iv": "x", "ciphertext": "y"},
            decrypt_failed=True,
        )

        await service.save_event(context)

        raw = repository.save.await_args.args[0]
        assert raw.idempotency_key is None
        assert raw.decrypted_body is None
        assert isinstance(raw.body, dict)
        assert isinstance(raw.headers, dict)
        assert isinstance(raw.raw_payload, dict)

    @pytest.mark.asyncio
    async def test_save_event_stores_unparsed_text_for_parse_error(
        self,
        service,
        repository,
    ):
        repository.save.return_value = True

        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="lous",
            headers={"content-type": "application/json"},
            original_body={},
            raw_text="nao-json",
            parse_error="invalid_json",
        )

        result = await service.save_event(context)

        assert result is True

        repository.save.assert_awaited_once()
        saved_payload = repository.save.await_args.args[0]
        assert saved_payload.idempotency_key is None
        assert saved_payload.body == {"_unparsed_text": "nao-json"}
        assert saved_payload.raw_payload == {"_unparsed_text": "nao-json"}

    @pytest.mark.asyncio
    async def test_publish_event(
        self,
        service,
        publisher,
    ):
        payload = {"transaction_id": "123"}

        result = await service.publish_event(
            queue_name="sales-events",
            payload=payload,
        )

        assert result is True

        publisher.publish.assert_awaited_once_with(
            queue_name="sales-events",
            payload=payload,
        )

    @pytest.mark.asyncio
    async def test_validate_event_success(
        self,
        service,
    ):
        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={"content-type": "application/json"},
            original_body={},
            decrypted_body={
                "transaction_id": "123",
            },
        )

        fake_model = object()
        path = (
            "src"
            ".controllers"
            ".services"
            ".event_sales"
            ".base_service"
            ".SalesEvent"
            ".model_validate"
        )

        with patch(path, return_value=fake_model):
            result = await service.validate_event(context)

        assert result.schema_valid is True
        assert result.validated_body is fake_model
        assert result.validation_errors == []

    @pytest.mark.asyncio
    async def test_validate_event_validation_error(
        self,
        service,
    ):
        context = SalesEventContext(
            correlation_id="corr-id",
            gateway="grummer",
            headers={"content-type": "application/json"},
            original_body={},
            decrypted_body={},
        )

        validation_error = ValidationError.from_exception_data(
            "SalesEvent",
            [
                {
                    "type": "missing",
                    "loc": ("body", "product"),
                    "msg": "Field required",
                    "input": {},
                }
            ],
        )
        path = (
            "src"
            ".controllers"
            ".services"
            ".event_sales"
            ".base_service"
            ".SalesEvent"
            ".model_validate"
        )

        with patch(path, side_effect=validation_error):
            result = await service.validate_event(context)

        assert result.schema_valid is False
        assert result.validation_errors == [
            {
                "loc": ["body", "product"],
                "type": "missing",
                "msg": "Field required",
            }
        ]
        assert "input" not in result.validation_errors[0]
