import asyncio
import os
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from src.middlewares import correlation_id_middleware
from src.models.database.config import create_engine
from src.models.repositories.raw_payload_repository import (
    RawPayloadRepository,
)
from src.views.enum.queues import Queues
from src.views.routers.webhook import webhook_router

pytestmark = pytest.mark.integration

REQUIRED_ENV = (
    "DATABASE_HOST",
    "DATABASE_USER",
    "DATABASE_PASSWORD",
    "DATABASE_NAME",
    "DATABASE_PORT",
)

EXPECTED_REQUESTS = 2
EXPECTED_DLQ_PUBLICATIONS = 2


@pytest_asyncio.fixture
async def engine() -> AsyncGenerator[AsyncEngine, None]:
    if not all(os.getenv(name) for name in REQUIRED_ENV):
        pytest.skip("MySQL de integração não configurado")

    database_engine = create_engine()

    try:
        async with database_engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
            tables = await connection.execute(
                text("SHOW TABLES LIKE 'raw_payloads'")
            )
            if tables.first() is None:
                pytest.skip("tabela raw_payloads não existe")
    except SQLAlchemyError as exc:
        await database_engine.dispose()
        pytest.skip(f"MySQL de integração indisponível: {exc}")

    try:
        yield database_engine
    finally:
        await database_engine.dispose()


@pytest_asyncio.fixture
async def app(engine: AsyncEngine) -> FastAPI:
    fastapi_app = FastAPI()
    fastapi_app.middleware("http")(correlation_id_middleware)
    fastapi_app.include_router(webhook_router)
    fastapi_app.state.engine = engine
    return fastapi_app


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as http_client:
        yield http_client


@pytest_asyncio.fixture
async def lous_payload(
    engine: AsyncEngine,
) -> AsyncGenerator[tuple[dict, str], None]:
    transaction_id = f"race-{uuid4().hex}"
    idempotency_key = f"{transaction_id}:order.approved"

    payload = {
        "transaction_id": transaction_id,
        "transaction_time": "2026-01-01T00:00:00Z",
        "event": "order.approved",
        "customer": {
            "first_name": "Race",
            "last_name": "Test",
            "email": f"{uuid4().hex}@example.com",
            "phone": "+5511999999999",
            "country": "BR",
        },
        "product": {
            "id": "product-1",
            "name": "Curso Python",
            "niche": "education",
            "quantity": 1,
        },
        "payment": {
            "status": "approved",
            "amount_usd": 99.9,
            "method": "credit_card",
        },
    }

    try:
        yield payload, idempotency_key
    finally:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "DELETE FROM raw_payloads "
                    "WHERE idempotency_key = :idempotency_key"
                ),
                {"idempotency_key": idempotency_key},
            )


@pytest.mark.asyncio
async def test_concurrent_identical_webhooks_publish_once(
    client: AsyncClient,
    engine: AsyncEngine,
    lous_payload: tuple[dict, str],
) -> None:
    payload, idempotency_key = lous_payload
    publisher = AsyncMock()

    with (
        # Simula a corrida: as duas requisições passam pelo SELECT antes de
        # qualquer INSERT. A constraint única é quem decide quem publica.
        patch.object(
            RawPayloadRepository,
            "exists",
            new=AsyncMock(return_value=False),
        ),
        patch(
            "src.views.routers.webhook.RabbitPublisher",
            return_value=publisher,
        ),
    ):
        responses = await asyncio.gather(
            client.post("/webhook/lous", json=payload),
            client.post("/webhook/lous", json=payload),
        )

    assert len(responses) == EXPECTED_REQUESTS
    assert [response.status_code for response in responses] == [
        200,
        200,
    ]

    empty_bodies = [response for response in responses if not response.text]
    duplicate_bodies = [
        response
        for response in responses
        if response.text and response.json() == {"status": "duplicate"}
    ]

    assert len(empty_bodies) == 1
    assert len(duplicate_bodies) == 1

    published_queues = [
        call.kwargs["queue_name"] for call in publisher.publish.await_args_list
    ]
    assert published_queues.count(Queues.RECEIVED.value) == 1

    async with engine.connect() as connection:
        row_count = (
            await connection.execute(
                text(
                    "SELECT COUNT(*) FROM raw_payloads "
                    "WHERE idempotency_key = :idempotency_key"
                ),
                {"idempotency_key": idempotency_key},
            )
        ).scalar_one()

    assert row_count == 1


@pytest.mark.asyncio
async def test_dlq_without_idempotency_key_is_not_deduplicated(
    client: AsyncClient,
    engine: AsyncEngine,
) -> None:
    publisher = AsyncMock()
    correlation_ids = [
        f"dlq-race-{uuid4().hex}",
        f"dlq-race-{uuid4().hex}",
    ]
    headers = {"Content-Type": "application/json"}

    try:
        with patch(
            "src.views.routers.webhook.RabbitPublisher",
            return_value=publisher,
        ):
            responses = await asyncio.gather(
                client.post(
                    "/webhook/lous",
                    content=b"nao-json",
                    headers={
                        **headers,
                        "X-Correlation-ID": correlation_ids[0],
                    },
                ),
                client.post(
                    "/webhook/lous",
                    content=b"outro-nao-json",
                    headers={
                        **headers,
                        "X-Correlation-ID": correlation_ids[1],
                    },
                ),
            )

        assert [response.status_code for response in responses] == [
            200,
            200,
        ]

        schema_failed_calls = [
            call
            for call in publisher.publish.await_args_list
            if call.kwargs["queue_name"] == Queues.SCHEMA_FAILED.value
        ]
        assert len(schema_failed_calls) == EXPECTED_DLQ_PUBLICATIONS

        raw_payload_ids = [
            call.kwargs["payload"]["raw_payload_id"]
            for call in schema_failed_calls
        ]
        assert all(
            isinstance(raw_payload_id, int) and raw_payload_id > 0
            for raw_payload_id in raw_payload_ids
        )
        assert len(set(raw_payload_ids)) == EXPECTED_DLQ_PUBLICATIONS
    finally:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "DELETE FROM raw_payloads "
                    "WHERE correlation_id IN (:first, :second)"
                ),
                {
                    "first": correlation_ids[0],
                    "second": correlation_ids[1],
                },
            )
