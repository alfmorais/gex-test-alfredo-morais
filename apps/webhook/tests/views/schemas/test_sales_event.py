from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.views.schemas.sales_event import (
    BaseHeaders,
    BaseSalesEvent,
    Body,
    Customer,
    Payment,
    Product,
    SalesEvent,
)


def make_customer(**overrides):
    data = {
        "first_name": "John",
        "last_name": "Doe",
        "email": "john@example.com",
        "phone": "+16248333008",
        "country": "US",
    }
    data.update(overrides)
    return data


def make_body(**overrides):
    data = {
        "transaction_id": "T1",
        "transaction_time": "2026-05-05T00:30:37.871050+00:00",
        "event": "order.approved",
        "customer": make_customer(),
        "product": {
            "id": "P",
            "name": "N",
            "niche": "x",
            "quantity": 1,
        },
        "payment": {
            "status": "approved",
            "amount_usd": 1.0,
            "method": "pix",
        },
    }
    data.update(overrides)
    return data


@pytest.fixture
def valid_sales_event_payload():
    return {
        "gateway": "grummer",
        "headers": {"content-type": "application/json"},
        "body": {
            "transaction_id": "TRANS-12345",
            "transaction_time": "2023-10-27T10:00:00Z",
            "event": "order.approved",
            "customer": {
                "first_name": "  John  ",
                "last_name": "Doe",
                "email": "  john.doe@example.com  ",
                "phone": "  +1 (555) 123-4567  ",
                "country": "us",
            },
            "product": {
                "id": "PROD-ABC",
                "name": "Awesome Product",
                "niche": "Electronics",
                "quantity": 2,
            },
            "payment": {
                "status": "approved",
                "amount_usd": 99.99,
                "method": "credit_card",
            },
        },
    }


class TestSalesEventSchemas:
    @pytest.mark.asyncio
    async def test_base_sales_event(self):
        event = BaseSalesEvent(gateway="grummer")

        assert event.gateway == "grummer"

        with pytest.raises(ValidationError):
            BaseSalesEvent(gateway=123)

    @pytest.mark.asyncio
    async def test_base_headers(self):
        headers = BaseHeaders(**{"content-type": "application/json"})

        assert headers.content_type == "application/json"

        with pytest.raises(ValidationError):
            BaseHeaders()

    @pytest.mark.asyncio
    async def test_customer_normalization(self):
        customer = Customer(
            first_name="  TEST  ",
            last_name="User",
            email="  TEST.USER@EXAMPLE.COM  ",
            phone="  (123) 456-7890  ",
            country="br",
        )

        assert customer.first_name == "TEST"
        assert customer.email == "test.user@example.com"
        assert customer.phone == "(123) 456-7890"
        assert customer.country == "BR"

        customer_empty_name = Customer(
            first_name="",
            last_name="User",
            email="test.user@example.com",
            phone="1234567890",
            country="BR",
        )

        assert customer_empty_name.first_name == "Customer"

        customer_phone_with_plus = Customer(
            first_name="Test",
            last_name="User",
            email="test.user@example.com",
            phone="+1 (555) 123-4567",
            country="BR",
        )

        assert customer_phone_with_plus.phone == "+1 (555) 123-4567"

    @pytest.mark.asyncio
    async def test_customer_phone_valid_property(self):
        customer_valid_phone = Customer(
            first_name="Test",
            last_name="User",
            email="a@b.com",
            phone="1234567890",
            country="BR",
        )
        assert customer_valid_phone.phone_valid is True

        customer_invalid_phone = Customer(
            first_name="Test",
            last_name="User",
            email="a@b.com",
            phone="123",
            country="BR",
        )
        assert customer_invalid_phone.phone_valid is False

        customer_with_extension = Customer(
            first_name="Test",
            last_name="User",
            email="a@b.com",
            phone="+1 (237) 459-4862 ext. 5",
            country="US",
        )
        assert customer_with_extension.phone_valid is True

    @pytest.mark.asyncio
    async def test_customer_normalized_phone_property(self):
        customer_normalized = Customer(
            first_name="Test",
            last_name="User",
            email="a@b.com",
            phone="1234567890",
            country="BR",
        )
        assert customer_normalized.normalized_phone == "+11234567890"

        customer_short_phone = Customer(
            first_name="Test",
            last_name="User",
            email="a@b.com",
            phone="123",
            country="BR",
        )
        assert customer_short_phone.normalized_phone is None

        customer_with_extension = Customer(
            first_name="Test",
            last_name="User",
            email="a@b.com",
            phone="+1 (237) 459-4862 ext. 5",
            country="US",
        )
        assert customer_with_extension.normalized_phone == "+12374594862"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "email",
        ["not-an-email", "missing@domain"],
    )
    async def test_customer_rejects_invalid_email(self, email):
        with pytest.raises(ValidationError, match="invalid_email"):
            Customer(**make_customer(email=email))

    @pytest.mark.asyncio
    async def test_customer_normalizes_and_accepts_email(self):
        customer = Customer(**make_customer(email="  John@Mail.COM "))

        assert customer.email == "john@mail.com"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("country", ["USA", "U1", "", "United States"])
    async def test_customer_rejects_invalid_country(self, country):
        with pytest.raises(
            ValidationError,
            match="country must be ISO 3166-1 alpha-2",
        ):
            Customer(**make_customer(country=country))

    @pytest.mark.asyncio
    async def test_customer_normalizes_country(self):
        customer = Customer(**make_customer(country="us"))

        assert customer.country == "US"

    @pytest.mark.asyncio
    async def test_product_model(self):
        product = Product(id="P1", name="Item", niche="General", quantity=1)

        assert product.id == "P1"
        assert product.quantity == 1

        with pytest.raises(ValidationError):
            Product(
                id="P1",
                name="Item",
                niche="General",
                quantity="abc",
            )

        with pytest.raises(ValidationError):
            Product(
                id="P1",
                name="Item",
                niche="General",
                quantity=0,
            )

    @pytest.mark.asyncio
    async def test_payment_model(self):
        payment = Payment(
            status="approved",
            amount_usd=100.50,
            method="card",
        )

        assert payment.status == "approved"
        assert payment.amount_usd == Decimal("100.50")

        payment_with_alias = Payment(
            status="refunded",
            amount_usd=200.00,
            method="pix",
        )
        assert payment_with_alias.amount_usd == Decimal("200.00")

        with pytest.raises(ValidationError):
            Payment(status="approved", amount_usd="invalid", method="card")

    @pytest.mark.asyncio
    async def test_amount_is_decimal_with_two_places(self):
        payment = Payment(
            status="approved",
            amount_usd=88.6,
            method="pix",
        )

        assert payment.amount_usd == Decimal("88.60")
        assert payment.model_dump(mode="json")["amount_usd"] == "88.60"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad", [0, -1])
    async def test_amount_must_be_positive(self, bad):
        with pytest.raises(ValidationError):
            Payment(status="approved", amount_usd=bad, method="pix")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "status",
        ["approved", "declined", "pending", "refunded"],
    )
    async def test_status_enum_accepts_known_values(self, status):
        payment = Payment(status=status, amount_usd=1, method="pix")

        assert payment.status == status

    @pytest.mark.asyncio
    async def test_status_enum_rejects_unknown_value(self):
        with pytest.raises(ValidationError):
            Payment(status="Approved", amount_usd=1, method="pix")

    @pytest.mark.asyncio
    async def test_body_model(self):
        body = Body(
            transaction_id="TXN-001",
            transaction_time="2023-10-27T11:00:00Z",
            event="order.approved",
            customer=make_customer(),
            product={
                "id": "P1",
                "name": "Item",
                "niche": "General",
                "quantity": 1,
            },
            payment={
                "status": "approved",
                "amount_usd": 100.00,
                "method": "card",
            },
        )

        assert body.idempotency_key == "TXN-001:order.approved"
        assert body.transaction_time == datetime(
            2023,
            10,
            27,
            11,
            0,
            tzinfo=UTC,
        )
        assert isinstance(body.customer, Customer)
        assert isinstance(body.product, Product)
        assert isinstance(body.payment, Payment)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "event",
        ["ORDER_CREATED", "order.approved ", "Order.Approved"],
    )
    async def test_body_rejects_unknown_event(self, event):
        with pytest.raises(ValidationError):
            Body(**make_body(event=event))

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "value",
        ["", "0000-00-00", "2026-13-45 99:99:99"],
    )
    async def test_invalid_transaction_time(self, value):
        with pytest.raises(ValidationError):
            Body(**make_body(transaction_time=value))

    @pytest.mark.asyncio
    async def test_transaction_time_requires_timezone(self):
        with pytest.raises(ValidationError, match="timezone"):
            Body(**make_body(transaction_time="2026-05-05T00:30:37"))

    @pytest.mark.asyncio
    async def test_non_utc_offset_converted_to_utc(self):
        body = Body(**make_body(transaction_time="2026-05-04T19:30:37-05:00"))

        assert body.transaction_time.isoformat() == (
            "2026-05-05T00:30:37+00:00"
        )
        assert body.model_dump(mode="json")["transaction_time"] == (
            "2026-05-05T00:30:37+00:00"
        )

    @pytest.mark.asyncio
    async def test_sales_event_model_full_payload(
        self,
        valid_sales_event_payload,
    ):
        sales_event = SalesEvent(**valid_sales_event_payload)

        assert sales_event.gateway == "grummer"
        assert sales_event.headers.content_type == "application/json"
        assert sales_event.body.transaction_id == "TRANS-12345"
        assert sales_event.body.customer.email == "john.doe@example.com"
        assert sales_event.body.customer.country == "US"
        assert sales_event.body.product.name == "Awesome Product"
        assert sales_event.body.payment.amount_usd == Decimal("99.99")
        assert sales_event.body.idempotency_key == (
            "TRANS-12345:order.approved"
        )

    @pytest.mark.asyncio
    async def test_model_dump_publishes_computed_fields(
        self,
        valid_sales_event_payload,
    ):
        sales_event = SalesEvent(**valid_sales_event_payload)
        dumped = sales_event.model_dump(mode="json")

        customer = dumped["body"]["customer"]
        assert customer["normalized_phone"] == "+15551234567"
        assert customer["phone_valid"] is True
        assert "email_valid" not in customer
        assert dumped["body"]["transaction_time"] == (
            "2023-10-27T10:00:00+00:00"
        )
        assert dumped["body"]["payment"]["amount_usd"] == "99.99"

    @pytest.mark.asyncio
    async def test_sales_event_model_invalid_payload(
        self,
        valid_sales_event_payload,
    ):
        invalid_payload = valid_sales_event_payload.copy()

        del invalid_payload["gateway"]

        with pytest.raises(ValidationError):
            SalesEvent(**invalid_payload)

        invalid_payload_nested = valid_sales_event_payload.copy()
        invalid_payload_nested["body"] = {
            **valid_sales_event_payload["body"],
            "customer": {
                **valid_sales_event_payload["body"]["customer"],
                "email": "invalid-email",
            },
        }

        with pytest.raises(ValidationError, match="invalid_email"):
            SalesEvent(**invalid_payload_nested)
