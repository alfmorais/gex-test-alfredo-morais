from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.errors import PermanentLeadError
from src.application.messages.lead_received_message import LeadReceivedMessage
from src.domain.utils.time import to_utc_naive


class MySQLLeadRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def insert_lead(
        self,
        message: LeadReceivedMessage,
        lag_seconds: int,
    ) -> tuple[int, int, bool]:
        customer = message.body.customer
        customer_name = f"{customer.first_name} {customer.last_name}".strip()

        product = message.body.product
        payment = message.body.payment

        transaction_time = to_utc_naive(message.body.transaction_time)

        # Telefone inválido é sinalizado em phone_valid; não gravamos o
        # valor bruto em leads.phone para não persistir dado inválido.
        phone = customer.normalized_phone if customer.phone_valid else None

        result = await self._session.execute(
            text("""
                CALL sp_insert_lead(
                    :name,
                    :email,
                    :phone,
                    :phone_valid,
                    :gateway,
                    :transaction_id,
                    :product_name,
                    :amount,
                    :event,
                    :correlation_id,
                    :transaction_time,
                    :lag_seconds
                )
                """),
            {
                "name": customer_name,
                "email": customer.email,
                "phone": phone,
                "phone_valid": customer.phone_valid,
                "gateway": message.gateway,
                "transaction_id": message.body.transaction_id,
                "product_name": product.name,
                "amount": payment.amount_usd,
                "event": message.body.event,
                "correlation_id": message.correlation_id,
                "transaction_time": transaction_time,
                "lag_seconds": lag_seconds,
            },
        )

        # A procedure abre e fecha a própria transação e devolve um result
        # set seguido do pacote OK final. Consumir e fechar o cursor antes de
        # qualquer outra instrução evita deixar resultados pendentes na
        # conexão (Commands out of sync).
        rows = result.fetchall()
        result.close()

        if not rows:
            raise PermanentLeadError(
                "Stored procedure sp_insert_lead did not return a result"
            )

        row = rows[0]
        return int(row.lead_id), int(row.order_id), bool(row.is_new_event)
