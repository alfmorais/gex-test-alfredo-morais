from typing import Protocol


class DistributionRepository(Protocol):
    async def create_missing(
        self,
        order_id: int,
        channels: list[str],
        status: str,
    ) -> list[str]: ...
