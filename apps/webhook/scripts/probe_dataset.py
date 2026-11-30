import asyncio
import collections
import json
import sys
from pathlib import Path
from typing import Any, cast

from email_validator import EmailNotValidError, validate_email

from src.controllers.services.event_sales.grummer_service import (
    GrummerEventSalesService,
)
from src.controllers.services.event_sales.lous_service import (
    LousEventSalesService,
)
from src.views.schemas.sales_event_context import SalesEventContext


async def run(path: Path) -> None:
    stats: collections.Counter[str] = collections.Counter()
    approved_keys: set[str] = set()
    invalid_emails = 0

    for item in json.loads(path.read_text(encoding="utf-8")):
        gateway = item["gateway"]
        service_cls = (
            GrummerEventSalesService
            if gateway == "grummer"
            else LousEventSalesService
        )
        service = service_cls(
            repository=cast(Any, None),
            publisher=cast(Any, None),
        )
        headers = {k.lower(): v for k, v in item["headers"].items()}
        context = SalesEventContext(
            correlation_id="probe",
            gateway=gateway,
            headers=headers,
            original_body=item["body"],
        )
        context = await service.decrypt_event(context)
        if context.decrypt_failed:
            stats[f"{gateway}:decrypt_failed"] += 1
            continue

        context = await service.validate_event(context)
        if not context.schema_valid:
            stats[f"{gateway}:schema_failed"] += 1
            continue

        assert context.validated_body is not None
        body = context.validated_body.body
        stats[f"event={body.event}"] += 1

        try:
            validate_email(
                body.customer.email,
                check_deliverability=False,
            )
        except EmailNotValidError:
            invalid_emails += 1

        if (
            body.event == "order.approved"
            and body.payment.status == "approved"
        ):
            approved_keys.add(body.idempotency_key)

    print(dict(stats))
    print("approved unique keys:", len(approved_keys))
    print("schema-valid invalid emails:", invalid_emails)


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
