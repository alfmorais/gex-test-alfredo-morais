from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.entities.raw_payload import RawPayload

DUPLICATE_KEY_ERROR = 1062


def _is_duplicate_key(error: IntegrityError) -> bool:
    orig = error.orig
    return bool(orig and orig.args and orig.args[0] == DUPLICATE_KEY_ERROR)


class RawPayloadRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save(self, raw_payload: RawPayload) -> bool:
        try:
            self.session.add(raw_payload)
            await self.session.flush()
            await self.session.commit()
            return True

        except IntegrityError as error:
            await self.session.rollback()
            if _is_duplicate_key(error):
                return False
            raise

    async def exists(self, idempotency_key: str) -> bool:
        statement = (
            select(RawPayload)
            .where(RawPayload.idempotency_key == idempotency_key)  # type: ignore[arg-type]
            .limit(1)
        )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none() is not None
