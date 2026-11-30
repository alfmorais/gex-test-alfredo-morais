from enum import Enum


class Gateway(str, Enum):
    """Gateways accepted by the webhook route.

    Used as a path parameter: any other value is rejected by FastAPI with
    HTTP 422 before the request body is parsed or persisted.
    """

    GRUMMER = "grummer"
    LOUS = "lous"
