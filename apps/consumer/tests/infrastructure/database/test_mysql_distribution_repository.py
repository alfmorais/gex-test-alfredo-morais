from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from src.domain.entities.distribution_status import (
    DistributionStatusModel,
)
from src.infrastructure.database.mysql_distribution_repository import (
    MySQLDistributionRepository,
)

CHANNELS = ["SMS", "EMAIL", "CALL_CENTER", "WHATSAPP"]


class TestMySQLDistributionRepository:
    def setup_method(self) -> None:
        self.session = MagicMock()
        self.session.execute = AsyncMock()
        self.session.flush = AsyncMock()
        self.session.commit = AsyncMock()
        self.session.rollback = AsyncMock()

        self.repository = MySQLDistributionRepository(
            session=self.session,
        )

    def _mock_existing_channels(self, channels: list[str]) -> MagicMock:
        result = MagicMock()
        result.scalars.return_value.all.return_value = channels
        self.session.execute.return_value = result
        return result

    @pytest.mark.asyncio
    async def test_should_create_all_missing_distributions(self) -> None:
        self._mock_existing_channels([])

        result = await self.repository.create_missing(
            order_id=10,
            channels=CHANNELS,
            status="PENDING",
        )

        assert result == CHANNELS
        assert self.session.add.call_count == len(CHANNELS)

        distributions = [
            call.args[0] for call in self.session.add.call_args_list
        ]

        assert all(
            isinstance(distribution, DistributionStatusModel)
            for distribution in distributions
        )
        assert [distribution.order_id for distribution in distributions] == [
            10,
            10,
            10,
            10,
        ]
        assert [distribution.channel for distribution in distributions] == [
            "SMS",
            "EMAIL",
            "CALL_CENTER",
            "WHATSAPP",
        ]
        assert all(
            distribution.status == "PENDING" for distribution in distributions
        )
        assert all(
            distribution.lag_seconds == 0 for distribution in distributions
        )

        self.session.flush.assert_awaited_once()
        self.session.commit.assert_awaited_once()
        self.session.rollback.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_should_create_only_channels_that_do_not_exist(self) -> None:
        existing_channels = ["SMS", "EMAIL"]
        self._mock_existing_channels(existing_channels)

        result = await self.repository.create_missing(
            order_id=10,
            channels=CHANNELS,
            status="PENDING",
        )

        missing_channels = ["CALL_CENTER", "WHATSAPP"]

        assert result == missing_channels
        assert self.session.add.call_count == len(missing_channels)

        created_channels = [
            call.args[0].channel for call in self.session.add.call_args_list
        ]

        assert created_channels == missing_channels
        self.session.flush.assert_awaited_once()
        self.session.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_should_return_empty_when_all_channels_exist(self) -> None:
        self._mock_existing_channels(CHANNELS)

        result = await self.repository.create_missing(
            order_id=10,
            channels=CHANNELS,
            status="PENDING",
        )

        assert result == []
        self.session.add.assert_not_called()
        self.session.flush.assert_awaited_once()
        self.session.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_should_rollback_and_return_empty_on_duplicate(
        self,
    ) -> None:
        self._mock_existing_channels([])
        self.session.flush.side_effect = IntegrityError(
            "INSERT INTO distribution_status",
            {},
            Exception("1062 Duplicate entry"),
        )

        result = await self.repository.create_missing(
            order_id=10,
            channels=CHANNELS,
            status="PENDING",
        )

        assert result == []
        self.session.rollback.assert_awaited_once()
        self.session.commit.assert_not_awaited()
