import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import (
    BaseModel,
    Field,
    computed_field,
    field_serializer,
    field_validator,
)

from src.views.schemas.phone import normalize_phone_e164

COUNTRY_PATTERN = re.compile(r"^[A-Z]{2}$")

PaymentStatus = Literal["approved", "declined", "pending", "refunded"]
SalesEventName = Literal[
    "order.approved",
    "order.refunded",
    "order.declined",
    "order.pending",
]


class BaseSalesEvent(BaseModel):
    gateway: str


class BaseHeaders(BaseModel):
    content_type: str = Field(..., alias="content-type")


class Customer(BaseModel):
    first_name: str = Field(alias="first_name")
    last_name: str = Field(alias="last_name")
    email: str
    phone: str
    country: str

    @field_validator("first_name", mode="before")
    @classmethod
    def normalize_first_name(cls, value: str) -> str:
        value = (value or "").strip()
        return value or "Customer"

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("email", mode="after")
    @classmethod
    def email_must_be_valid(cls, value: str) -> str:
        try:
            validate_email(value, check_deliverability=False)
        except EmailNotValidError as exc:
            # The address is not included in the message: validation errors
            # are published to the DLQ and must not carry PII.
            raise ValueError("invalid_email") from exc
        return value

    @field_validator("phone", mode="before")
    @classmethod
    def strip_phone(cls, value: str | None) -> str:
        return (value or "").strip()

    @field_validator("country", mode="before")
    @classmethod
    def normalize_country(cls, value: str) -> str:
        value = str(value or "").strip().upper()
        if not COUNTRY_PATTERN.fullmatch(value):
            raise ValueError("country must be ISO 3166-1 alpha-2")
        return value

    @computed_field  # type: ignore[prop-decorator]
    @property
    def normalized_phone(self) -> str | None:
        return normalize_phone_e164(self.phone)[0]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def phone_valid(self) -> bool:
        return normalize_phone_e164(self.phone)[1]


class Product(BaseModel):
    id: str
    name: str
    niche: str
    quantity: int = Field(ge=1)


class Payment(BaseModel):
    status: PaymentStatus
    amount_usd: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    method: str

    @field_validator("amount_usd", mode="before")
    @classmethod
    def to_decimal(cls, value: object) -> Decimal:
        try:
            amount = Decimal(str(value))
            return amount.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            )
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("amount_usd must be a valid decimal") from exc


class Body(BaseModel):
    transaction_id: str = Field(alias="transaction_id")
    transaction_time: datetime = Field(alias="transaction_time")
    event: SalesEventName

    customer: Customer
    product: Product
    payment: Payment

    @field_validator("transaction_time", mode="after")
    @classmethod
    def require_timezone_and_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(
                "transaction_time must include timezone (ISO 8601)"
            )
        return value.astimezone(UTC)

    @field_serializer("transaction_time", when_used="json")
    def serialize_transaction_time(self, value: datetime) -> str:
        return value.astimezone(UTC).isoformat()

    @computed_field  # type: ignore[prop-decorator]
    @property
    def idempotency_key(self) -> str:
        return f"{self.transaction_id}:{self.event}"


class SalesEvent(BaseSalesEvent):
    headers: BaseHeaders
    body: Body
