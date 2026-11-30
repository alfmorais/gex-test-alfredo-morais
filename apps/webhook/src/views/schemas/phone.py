import re

E164_PATTERN = re.compile(r"^\+[1-9]\d{7,14}$")
EXTENSION_PATTERN = re.compile(r"(?i)\s*(?:ext\.?|x|#)\s*\d+\s*$")
DEFAULT_COUNTRY_CODE = "1"


def normalize_phone_e164(raw: str | None) -> tuple[str | None, bool]:
    if not raw:
        return None, False

    text = EXTENSION_PATTERN.sub("", raw.strip())
    has_plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)

    if has_plus:
        candidate = "+" + digits
    elif len(digits) == 10:
        candidate = f"+{DEFAULT_COUNTRY_CODE}{digits}"
    elif len(digits) == 11 and digits.startswith(DEFAULT_COUNTRY_CODE):
        candidate = f"+{digits}"
    else:
        return None, False

    if E164_PATTERN.fullmatch(candidate):
        return candidate, True
    return None, False
