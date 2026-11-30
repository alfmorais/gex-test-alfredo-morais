from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, Response, status
from httpx import ASGITransport, AsyncClient

from src.views.routers.webhook import webhook_router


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
