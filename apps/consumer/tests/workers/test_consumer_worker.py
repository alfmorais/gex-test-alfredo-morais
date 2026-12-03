from copy import deepcopy
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.domain.enum.queue_name import QueueName
from src.workers.consumer_worker import LeadReceivedWorker

MAX_ATTEMPTS = 3
ATTEMPTS_UNTIL_SUCCESS = 2


class _SessionContext:
    def __init__(self, session: AsyncMock) -> None:
        self._session = session

    async def __aenter__(self) -> AsyncMock:
        return self._session

    async def __aexit__(self, *args: object) -> bool:
        return False


class _WorkerTestBase:
    def setup_method(self) -> None:
        self.consumer = AsyncMock()
        self.publisher = AsyncMock()
        self.session = AsyncMock()
        self.session_factory = MagicMock(
            side_effect=lambda: _SessionContext(self.session)
        )
        self.use_case = AsyncMock()

        self._use_case_patcher = patch(
            "src.workers.consumer_worker.ProcessLeadReceivedUseCase",
            return_value=self.use_case,
        )
        self._use_case_patcher.start()

        self.worker = LeadReceivedWorker(
            consumer=self.consumer,
            publisher=self.publisher,
            session_factory=self.session_factory,
        )

        self.payload = {
            "gateway": "gateway",
            "headers": {},
            "correlation_id": "corr-123",
            "body": {
                "transaction_id": "tx-123",
                "transaction_time": "2026-06-10T12:30:00+00:00",
                "event": "order.approved",
                "idempotency_key": "idem-123",
                "customer": {
                    "first_name": "Alfredo",
                    "last_name": "Morais",
                    "email": "alfredo@email.com",
                    "phone": "5519999999999",
                    "country": "BR",
                    "phone_valid": True,
                    "normalized_phone": "5519999999999",
                    "email_valid": True,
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
            },
        }

    def teardown_method(self) -> None:
        self._use_case_patcher.stop()


class TestLeadReceivedWorker(_WorkerTestBase):
    @pytest.mark.asyncio
    async def test_should_start_consumer(
        self,
    ) -> None:
        await self.worker.start()

        self.consumer.consume.assert_awaited_once()

        kwargs = self.consumer.consume.await_args.kwargs

        assert kwargs["queue_name"] == QueueName.LEAD_RECEIVED.value

        assert kwargs["callback"] == self.worker.handle

    @pytest.mark.asyncio
    async def test_should_execute_use_case_successfully(
        self,
    ) -> None:
        with patch(
            "src.workers.consumer_worker.asyncio.sleep",
            AsyncMock(),
        ):
            await self.worker.handle(self.payload)

        self.use_case.execute.assert_awaited_once()
        self.session.commit.assert_awaited_once()
        self.session.rollback.assert_not_awaited()
        self.publisher.publish.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_should_retry_until_success(
        self,
    ) -> None:
        self.use_case.execute.side_effect = [
            RuntimeError("error 1"),
            RuntimeError("error 2"),
            None,
        ]

        sleep_mock = AsyncMock()

        with patch(
            "src.workers.consumer_worker.asyncio.sleep",
            sleep_mock,
        ):
            await self.worker.handle(self.payload)

        assert self.use_case.execute.await_count == MAX_ATTEMPTS
        assert self.session_factory.call_count == MAX_ATTEMPTS

        sleep_mock.assert_any_await(1)
        sleep_mock.assert_any_await(4)

        self.session.rollback.assert_awaited()
        self.session.commit.assert_awaited_once()
        self.publisher.publish.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_should_open_a_new_session_per_attempt(
        self,
    ) -> None:
        sessions: list[AsyncMock] = []

        def session_factory() -> _SessionContext:
            session = AsyncMock()
            sessions.append(session)
            return _SessionContext(session)

        worker = LeadReceivedWorker(
            consumer=self.consumer,
            publisher=self.publisher,
            session_factory=MagicMock(side_effect=session_factory),
        )
        self.use_case.execute.side_effect = [
            RuntimeError("transient"),
            None,
        ]

        with patch(
            "src.workers.consumer_worker.asyncio.sleep",
            AsyncMock(),
        ):
            await worker.handle(self.payload)

        assert len(sessions) == ATTEMPTS_UNTIL_SUCCESS
        assert sessions[0] is not sessions[1]

        sessions[0].rollback.assert_awaited_once()
        sessions[0].commit.assert_not_awaited()

        sessions[1].rollback.assert_not_awaited()
        sessions[1].commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_should_send_to_dead_letter_after_all_retries(
        self,
    ) -> None:
        self.use_case.execute.side_effect = RuntimeError(
            "processing error",
        )

        sleep_mock = AsyncMock()

        with patch(
            "src.workers.consumer_worker.asyncio.sleep",
            sleep_mock,
        ):
            await self.worker.handle(self.payload)

        assert self.use_case.execute.await_count == MAX_ATTEMPTS

        assert sleep_mock.await_count == MAX_ATTEMPTS

        self.session.rollback.assert_awaited()
        self.session.commit.assert_not_awaited()
        self.publisher.publish.assert_awaited_once_with(
            QueueName.LEAD_DEAD_CONSUMER_FAILED.value,
            {
                "payload": self.payload,
                "error": "processing error",
            },
        )

    @pytest.mark.asyncio
    async def test_should_wait_expected_retry_delays(
        self,
    ) -> None:
        self.use_case.execute.side_effect = RuntimeError(
            "error",
        )

        sleep_mock = AsyncMock()

        with patch(
            "src.workers.consumer_worker.asyncio.sleep",
            sleep_mock,
        ):
            await self.worker.handle(self.payload)

        delays = [call.args[0] for call in sleep_mock.await_args_list]

        assert delays == [1, 4, 16]


class TestLeadReceivedWorkerWithInvalidPayload(_WorkerTestBase):
    def setup_method(self) -> None:
        super().setup_method()

        self.valid_payload = deepcopy(self.payload)

    @pytest.mark.asyncio
    async def test_should_send_to_dlq_when_payload_is_invalid(self) -> None:
        payload = {
            "gateway": "test",
            "headers": {},
            "correlation_id": "corr-123",
            "body": {
                "transaction_id": "tx-1",
                "transaction_time": "",
                "event": "order.approved",
                "idempotency_key": "key-1",
                "customer": {},
                "product": {},
                "payment": {},
            },
        }

        await self.worker.handle(payload)

        self.use_case.execute.assert_not_awaited()
        self.session_factory.assert_not_called()
        self.publisher.publish.assert_awaited_once()

        args = self.publisher.publish.await_args.args
        assert args[0] == QueueName.LEAD_DEAD_CONSUMER_FAILED.value
        assert "invalid message format" in args[1]["error"]

    @pytest.mark.asyncio
    async def test_should_send_naive_transaction_time_to_dlq(self) -> None:
        payload = deepcopy(self.valid_payload)
        payload["body"]["transaction_time"] = "2026-06-11T10:00:00"

        await self.worker.handle(payload)

        self.use_case.execute.assert_not_awaited()
        self.session_factory.assert_not_called()
        self.publisher.publish.assert_awaited_once()

        args = self.publisher.publish.await_args.args
        assert args[0] == QueueName.LEAD_DEAD_CONSUMER_FAILED.value
        assert "timezone" in args[1]["error"]

    @pytest.mark.asyncio
    async def test_should_retry_and_send_to_dlq_after_failures(self) -> None:
        self.use_case.execute.side_effect = RuntimeError("boom")

        sleep_mock = AsyncMock()

        with patch(
            "src.workers.consumer_worker.asyncio.sleep",
            sleep_mock,
        ):
            await self.worker.handle(self.valid_payload)

        assert self.use_case.execute.await_count == MAX_ATTEMPTS

        sleep_mock.assert_any_await(1)
        sleep_mock.assert_any_await(4)
        sleep_mock.assert_any_await(16)

        self.publisher.publish.assert_awaited_once()

        args = self.publisher.publish.await_args.args
        assert args[0] == QueueName.LEAD_DEAD_CONSUMER_FAILED.value
        assert args[1]["payload"] == self.valid_payload
        assert args[1]["error"] == "boom"

    @pytest.mark.asyncio
    async def test_should_process_success_without_dlq(self) -> None:
        await self.worker.handle(self.valid_payload)

        self.use_case.execute.assert_awaited_once()
        self.publisher.publish.assert_not_awaited()
