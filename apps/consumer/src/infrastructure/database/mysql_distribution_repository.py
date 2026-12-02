from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.distribution_status import DistributionStatusModel


class MySQLDistributionRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def create_missing(
        self,
        order_id: int,
        channels: list[str],
        status: str,
    ) -> list[str]:
        existing_stmt = (
            select(DistributionStatusModel.channel)  # type: ignore[call-overload]
            .where(DistributionStatusModel.order_id == order_id)
            .with_for_update()
        )
        existing = set(
            (await self._session.execute(existing_stmt)).scalars().all()
        )

        created: list[str] = []
        for channel in channels:
            if channel in existing:
                continue

            self._session.add(
                DistributionStatusModel(
                    order_id=order_id,
                    channel=channel,
                    status=status,
                    lag_seconds=0,
                )
            )
            created.append(channel)

        try:
            await self._session.flush()
            await self._session.commit()
        except IntegrityError:
            # Outra instância criou as linhas entre o SELECT e o INSERT.
            await self._session.rollback()
            return []

        return created
