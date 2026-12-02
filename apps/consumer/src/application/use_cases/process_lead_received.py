from src.application.messages.lead_received_message import (
    LeadReceivedMessage,
)
from src.domain.entities.distribution_status import (
    DistributionStatus,
)
from src.domain.enum.distribution_channel import (
    CHANNEL_QUEUES,
    DistributionChannel,
)
from src.domain.publishers.rabbitmq_publisher import RabbitMQPublisher
from src.domain.repositories.distribution_repository import (
    DistributionRepository,
)
from src.domain.repositories.lead_repository import LeadRepository
from src.domain.utils.time import utc_now
from src.infrastructure.log.logger import app_logger as logger


class ProcessLeadReceivedUseCase:
    def __init__(
        self,
        lead_repository: LeadRepository,
        distribution_repository: DistributionRepository,
        publisher: RabbitMQPublisher,
    ):
        self.lead_repository = lead_repository
        self.distribution_repository = distribution_repository
        self.publisher = publisher

    async def execute(self, message: LeadReceivedMessage) -> None:
        logger.info(f"[CorrelationID: {message.correlation_id}] Start Lead")

        lead_id, order_id, _ = await self.call_store_procedure(message)

        await self.create_distribution(message, order_id)

        await self.publish_event(message, order_id, lead_id)

    async def call_store_procedure(
        self, message: LeadReceivedMessage
    ) -> tuple[int, int, bool]:
        logger.info(f"[CorrelationID: {message.correlation_id}] Calling SP")

        lag = utc_now() - message.body.transaction_time
        lag_in_seconds = int(lag.total_seconds())

        (
            lead_id,
            order_id,
            is_new_event,
        ) = await self.lead_repository.insert_lead(
            message=message,
            lag_seconds=lag_in_seconds,
        )

        logger.info(
            f"[CorrelationID: {message.correlation_id}] "
            f"Returning lead ID: {lead_id} and order ID: {order_id}"
        )
        return lead_id, order_id, is_new_event

    async def create_distribution(
        self,
        message: LeadReceivedMessage,
        order_id: int,
    ) -> list[str]:
        correlation_id = message.correlation_id
        logger.info(f"[CorrelationID: {correlation_id}] Creating distribution")

        channels = [channel.value for channel in DistributionChannel]

        created = await self.distribution_repository.create_missing(
            order_id=order_id,
            channels=channels,
            status=DistributionStatus.PENDING.value,
        )

        logger.info(
            f"[CorrelationID: {correlation_id}] "
            f"Distribution created for channels: {created}"
        )

        return created

    async def publish_event(
        self,
        message: LeadReceivedMessage,
        order_id: int,
        lead_id: int,
    ) -> None:
        logger.info(f"[CorrelationID: {message.correlation_id}] Publishing")

        for channel, routing_key in CHANNEL_QUEUES.items():
            logger.info(
                f"[CorrelationID: {message.correlation_id}] "
                f"Publishing to {routing_key} channel"
            )

            payload = {
                "order_id": order_id,
                "lead_id": lead_id,
                "channel": channel.value,
                "phone": message.body.customer.normalized_phone,
                "phone_valid": message.body.customer.phone_valid,
                "correlation_id": message.correlation_id,
            }
            await self.publisher.publish(routing_key, payload)
