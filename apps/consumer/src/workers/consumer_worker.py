import asyncio

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.application.messages.lead_received_message import LeadReceivedMessage
from src.application.use_cases.process_lead_received import (
    ProcessLeadReceivedUseCase,
)
from src.domain.enum.queue_name import QueueName
from src.domain.publishers.rabbitmq_consumer import RabbitMQConsumer
from src.domain.publishers.rabbitmq_publisher import RabbitMQPublisher
from src.infrastructure.database.mysql_distribution_repository import (
    MySQLDistributionRepository,
)
from src.infrastructure.database.mysql_lead_repository import (
    MySQLLeadRepository,
)


class LeadReceivedWorker:
    def __init__(
        self,
        consumer: RabbitMQConsumer,
        publisher: RabbitMQPublisher,
        session_factory: async_sessionmaker[AsyncSession],
    ):
        self.consumer = consumer
        self.publisher = publisher
        self.session_factory = session_factory

    async def start(self) -> None:
        await self.consumer.consume(
            queue_name=QueueName.LEAD_RECEIVED.value, callback=self.handle
        )

    async def _attempt(self, message: LeadReceivedMessage) -> None:
        async with self.session_factory() as session:
            use_case = ProcessLeadReceivedUseCase(
                lead_repository=MySQLLeadRepository(session),
                distribution_repository=MySQLDistributionRepository(session),
                publisher=self.publisher,
            )

            try:
                await use_case.execute(message)
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def handle(self, payload: dict) -> None:
        last_error = None

        try:
            message = LeadReceivedMessage.from_dict(payload)
        except Exception as exc:
            await self.publisher.publish(
                QueueName.LEAD_DEAD_CONSUMER_FAILED.value,
                {
                    "payload": payload,
                    "error": f"invalid message format: {str(exc)}",
                },
            )
            return

        for delay in [1, 4, 16]:
            try:
                await self._attempt(message)
                return

            except Exception as exc:
                last_error = exc

                await asyncio.sleep(delay)

        await self.publisher.publish(
            QueueName.LEAD_DEAD_CONSUMER_FAILED.value,
            {
                "payload": payload,
                "error": str(last_error),
            },
        )
