from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from src.application.errors import PermanentLeadError
from src.domain.utils.time import to_utc_naive


@dataclass(frozen=True)
class LeadCustomer:
    first_name: str
    last_name: str
    email: str
    phone: str | None
    country: str | None

    phone_valid: bool
    normalized_phone: str | None
    email_valid: bool | None = None


@dataclass(frozen=True)
class LeadProduct:
    id: str
    name: str
    niche: str | None
    quantity: int


@dataclass(frozen=True)
class LeadPayment:
    status: str
    amount_usd: Decimal
    method: str

    @staticmethod
    def parse_amount(value: object) -> Decimal:
        return Decimal(str(value)).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class LeadBody:
    transaction_id: str
    transaction_time: datetime
    event: str

    customer: LeadCustomer
    product: LeadProduct
    payment: LeadPayment

    idempotency_key: str


@dataclass(frozen=True)
class LeadReceivedMessage:
    gateway: str
    headers: dict[str, Any]
    body: LeadBody
    correlation_id: str

    @staticmethod
    def from_dict(data: dict) -> "LeadReceivedMessage":
        body = data["body"]

        try:
            transaction_time = datetime.fromisoformat(body["transaction_time"])
        except (TypeError, ValueError) as exc:
            raise PermanentLeadError(
                "transaction_time must be a valid ISO 8601 datetime"
            ) from exc

        try:
            to_utc_naive(transaction_time)
        except ValueError as exc:
            raise PermanentLeadError(
                "transaction_time must include timezone"
            ) from exc

        customer = body["customer"]
        payment = body["payment"]

        return LeadReceivedMessage(
            gateway=data["gateway"],
            headers=data["headers"],
            correlation_id=data["correlation_id"],
            body=LeadBody(
                transaction_id=body["transaction_id"],
                transaction_time=transaction_time,
                event=body["event"],
                idempotency_key=body["idempotency_key"],
                customer=LeadCustomer(
                    first_name=customer["first_name"],
                    last_name=customer["last_name"],
                    email=customer["email"],
                    phone=customer.get("phone"),
                    country=customer.get("country"),
                    phone_valid=bool(customer.get("phone_valid", False)),
                    normalized_phone=customer.get("normalized_phone"),
                    email_valid=customer.get("email_valid"),
                ),
                product=LeadProduct(**body["product"]),
                payment=LeadPayment(
                    status=payment["status"],
                    amount_usd=LeadPayment.parse_amount(payment["amount_usd"]),
                    method=payment["method"],
                ),
            ),
        )
