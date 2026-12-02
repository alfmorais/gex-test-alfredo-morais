import asyncio

import src.domain.entities  # noqa: F401
from src.infrastructure.database.engine import (
    create_engine,
    make_session_factory,
)
from src.infrastructure.messaging.rabbitmq_consumer import (
    RabbitMQConsumer,
)
from src.infrastructure.messaging.rabbitmq_publisher import (
    RabbitMQPublisher,
)
from src.workers.consumer_worker import (
    LeadReceivedWorker,
)


async def main() -> None:
    engine = create_engine()
    session_factory = make_session_factory(engine)

    consumer = RabbitMQConsumer()
    publisher = RabbitMQPublisher()

    worker = LeadReceivedWorker(
        consumer=consumer,
        publisher=publisher,
        session_factory=session_factory,
    )

    try:
        await worker.start()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
