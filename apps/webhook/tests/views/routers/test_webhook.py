from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, Response, status
from httpx import ASGITransport, AsyncClient

from src.views.enum.queues import Queues
from src.views.routers.webhook import _read_limited_body, webhook_router


class TestWebhookRouter:
    @pytest.fixture
    def app(self):
        app = FastAPI()

        @app.middleware("http")
        async def fake_middleware(request, call_next):
            request.state.correlation_id = "test-correlation-id"
            return await call_next(request)

        app.state.engine = MagicMock()
        app.include_router(webhook_router)

        return app

    @pytest.mark.asyncio
    @patch("src.views.routers.webhook.get_session")
    @patch("src.views.routers.webhook.EventSalesController")
    async def test_receive_webhook_grummer(
        self,
        controller_mock,
        get_session_mock,
        app,
    ):
        session = AsyncMock()

        context_manager = AsyncMock()
        context_manager.__aenter__.return_value = session
        context_manager.__aexit__.return_value = None

        get_session_mock.return_value = context_manager

        captured_context = {}

        async def execute(context):
            captured_context.update(context.__dict__)
            return Response(status_code=status.HTTP_200_OK)

        controller_instance = AsyncMock()
        controller_instance.execute.side_effect = execute

        controller_mock.return_value = controller_instance

        transport = ASGITransport(app=app)
        encrypted_body = {
            "iv": "AAAAAAAAAAAAAAAAAAAAAA==",
            "ciphertext": "AAAAAAAAAAAAAAAAAAAAAA==",
        }

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/webhook/grummer",
                json=encrypted_body,
                headers={"X-GR-Encrypted": "true"},
            )

        assert response.status_code == status.HTTP_200_OK
        assert captured_context["original_body"] == encrypted_body
        assert captured_context["headers"]["x-gr-encrypted"] == "true"

        controller_instance.execute.assert_awaited_once()

    @pytest.mark.asyncio
    @patch("src.views.routers.webhook.get_session")
    @patch("src.views.routers.webhook.EventSalesController")
    async def test_receive_webhook_lous(
        self,
        controller_mock,
        get_session_mock,
        app,
    ):
        session = AsyncMock()

        context_manager = AsyncMock()
        context_manager.__aenter__.return_value = session
        context_manager.__aexit__.return_value = None

        get_session_mock.return_value = context_manager

        captured_context = {}

        async def execute(context):
            captured_context.update(context.__dict__)
            return Response(status_code=status.HTTP_200_OK)

        controller_instance = AsyncMock()
        controller_instance.execute.side_effect = execute

        controller_mock.return_value = controller_instance

        transport = ASGITransport(app=app)
        event_body = {
            "transaction_id": "tx-123",
            "event": "order.approved",
        }

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/webhook/lous",
                json=event_body,
            )

        assert response.status_code == status.HTTP_200_OK
        assert captured_context["original_body"] == event_body

        controller_instance.execute.assert_awaited_once()

    @pytest.mark.asyncio
    @patch("src.views.routers.webhook.get_session")
    @patch("src.views.routers.webhook.EventSalesController")
    async def test_receive_webhook_filters_sensitive_headers(
        self,
        controller_mock,
        get_session_mock,
        app,
    ):
        session = AsyncMock()

        context_manager = AsyncMock()
        context_manager.__aenter__.return_value = session
        context_manager.__aexit__.return_value = None

        get_session_mock.return_value = context_manager

        captured_context = {}

        async def execute(context):
            captured_context.update(context.__dict__)
            return Response(status_code=status.HTTP_200_OK)

        controller_instance = AsyncMock()
        controller_instance.execute.side_effect = execute

        controller_mock.return_value = controller_instance

        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/webhook/grummer",
                json={"body": {}},
                headers={
                    "Authorization": "Bearer x",
                    "Cookie": "a=b",
                    "X-Api-Key": "secret",
                    "X-Correlation-ID": "abc",
                },
            )

        assert response.status_code == status.HTTP_200_OK

        headers = captured_context["headers"]
        assert "authorization" not in headers
        assert "cookie" not in headers
        assert "x-api-key" not in headers
        assert headers["content-type"] == "application/json"
        assert headers["x-correlation-id"] == "abc"

    @pytest.mark.asyncio
    async def test_invalid_gateway(
        self,
        app,
    ):
        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/webhook/invalid",
                json={"body": {}},
            )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    @pytest.mark.asyncio
    @patch("src.views.routers.webhook.RabbitPublisher")
    @patch("src.views.routers.webhook.get_session")
    async def test_non_json_body_is_persisted_as_schema_failure(
        self,
        get_session_mock,
        publisher_mock,
        app,
    ):
        session = MagicMock()
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.rollback = AsyncMock()

        context_manager = AsyncMock()
        context_manager.__aenter__.return_value = session
        context_manager.__aexit__.return_value = None
        get_session_mock.return_value = context_manager

        publisher_mock.return_value.publish = AsyncMock()

        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/webhook/lous",
                content=b"nao-json",
                headers={"Content-Type": "application/json"},
            )

        assert response.status_code == status.HTTP_200_OK

        session.add.assert_called_once()
        saved_payload = session.add.call_args.args[0]
        assert saved_payload.correlation_id == "test-correlation-id"
        assert saved_payload.body == {"_unparsed_text": "nao-json"}

        publisher = publisher_mock.return_value
        publisher.publish.assert_awaited_once()
        publish_kwargs = publisher.publish.await_args.kwargs
        assert publish_kwargs["queue_name"] == Queues.SCHEMA_FAILED.value
        assert publish_kwargs["payload"]["errors"] == [
            {"reason": "invalid_json"}
        ]

    @pytest.mark.asyncio
    @patch("src.views.routers.webhook.RabbitPublisher")
    @patch("src.views.routers.webhook.get_session")
    async def test_json_list_body_is_invalid_json(
        self,
        get_session_mock,
        publisher_mock,
        app,
    ):
        session = MagicMock()
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.rollback = AsyncMock()

        context_manager = AsyncMock()
        context_manager.__aenter__.return_value = session
        context_manager.__aexit__.return_value = None
        get_session_mock.return_value = context_manager

        publisher_mock.return_value.publish = AsyncMock()

        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/webhook/lous",
                content=b"[]",
                headers={"Content-Type": "application/json"},
            )

        assert response.status_code == status.HTTP_200_OK

        session.add.assert_called_once()
        saved_payload = session.add.call_args.args[0]
        assert saved_payload.body == {"_unparsed_text": "[]"}

        publisher = publisher_mock.return_value
        publish_kwargs = publisher.publish.await_args.kwargs
        assert publish_kwargs["queue_name"] == Queues.SCHEMA_FAILED.value
        assert publish_kwargs["payload"]["errors"] == [
            {"reason": "invalid_json"}
        ]

    @pytest.mark.asyncio
    @patch("src.views.routers.webhook.RabbitPublisher")
    @patch("src.views.routers.webhook.get_settings")
    @patch("src.views.routers.webhook.get_session")
    async def test_oversized_body_rejected(
        self,
        get_session_mock,
        get_settings_mock,
        publisher_mock,
        app,
    ):
        get_settings_mock.return_value = SimpleNamespace(MAX_BODY_BYTES=10)

        transport = ASGITransport(app=app)

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/webhook/lous",
                content=b"x" * 11,
            )

        assert response.status_code == status.HTTP_413_CONTENT_TOO_LARGE
        assert response.json() == {"status": "payload_too_large"}
        get_session_mock.assert_not_called()
        publisher_mock.assert_not_called()


@pytest.mark.asyncio
async def test_read_limited_body_rejects_stream_over_limit():
    async def stream():
        yield b"123456"
        yield b"789012"

    request = SimpleNamespace(headers={}, stream=stream)

    assert await _read_limited_body(request, 10) is None


@pytest.mark.asyncio
async def test_read_limited_body_ignores_invalid_content_length():
    async def stream():
        yield b"123"

    request = SimpleNamespace(
        headers={"content-length": "invalid"},
        stream=stream,
    )

    assert await _read_limited_body(request, 10) == b"123"
