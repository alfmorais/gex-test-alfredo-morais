import json

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse

from src.controllers.event_sales_controller import EventSalesController
from src.controllers.services.event_sales.grummer_service import (
    GrummerEventSalesService,
)
from src.controllers.services.event_sales.lous_service import (
    LousEventSalesService,
)
from src.models.database.config import get_session
from src.models.queue.publisher_event import RabbitPublisher
from src.models.repositories.raw_payload_repository import RawPayloadRepository
from src.settings import get_settings
from src.views.enum.gateways import Gateway
from src.views.schemas.sales_event_context import SalesEventContext
from src.views.security.headers import filter_persisted_headers

webhook_router = APIRouter(prefix="/webhook", tags=["Webhook"])


async def _read_limited_body(request: Request, max_bytes: int) -> bytes | None:
    """Read the raw body, returning None when it exceeds max_bytes.

    The Content-Length header is checked first to reject oversized requests
    without buffering them; the stream is also bounded in case the header is
    missing or does not match the actual body.
    """
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > max_bytes:
                return None
        except ValueError:
            pass

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > max_bytes:
            return None

    return bytes(body)


@webhook_router.post("/{gateway}")
async def receive_webhook(request: Request, gateway: Gateway) -> Response:
    raw = await _read_limited_body(request, get_settings().MAX_BODY_BYTES)
    if raw is None:
        return JSONResponse(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            content={"status": "payload_too_large"},
        )

    parse_error: str | None = None
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        parse_error = "invalid_json"
        body = {}
    else:
        if not isinstance(body, dict):
            parse_error = "invalid_json"
            body = {}

    context = SalesEventContext(
        correlation_id=request.state.correlation_id,
        gateway=gateway.value,
        headers=filter_persisted_headers(request.headers),
        original_body=body,
        raw_text=(
            raw.decode("utf-8", errors="replace") if parse_error else None
        ),
        parse_error=parse_error,
    )
    async with get_session(request.app.state.engine) as session:
        repository = RawPayloadRepository(session=session)
        publisher = RabbitPublisher()
        gateway_strategy_services = {
            Gateway.GRUMMER.value: GrummerEventSalesService,
            Gateway.LOUS.value: LousEventSalesService,
        }
        gateway_service = gateway_strategy_services[gateway.value](
            repository=repository,
            publisher=publisher,
        )
        controller = EventSalesController(service=gateway_service)
        return await controller.execute(context=context)
