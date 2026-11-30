import binascii
import json
from base64 import b64decode
from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7

from src.controllers.services.event_sales.base_service import (
    EventSalesBaseService,
)
from src.settings import get_settings
from src.views.schemas.sales_event_context import SalesEventContext

IV_BYTES = 16
BLOCK_BYTES = 16


class DecryptFailure(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class GrummerEventSalesService(EventSalesBaseService):
    async def decrypt_event(
        self, context: SalesEventContext
    ) -> SalesEventContext:
        try:
            decoded = self._decrypt(context)
        except DecryptFailure as failure:
            return self._fail(context, failure.reason)

        context.decrypted_body = decoded
        return context

    @staticmethod
    def _decrypt(context: SalesEventContext) -> dict[str, Any]:
        headers = {
            str(key).lower(): value for key, value in context.headers.items()
        }
        encrypted_header = str(headers.get("x-gr-encrypted", ""))
        if encrypted_header.lower() != "true":
            raise DecryptFailure("missing_encryption_header")

        envelope = context.original_body
        if not isinstance(envelope, dict):
            raise DecryptFailure("invalid_envelope")

        iv_b64 = envelope.get("iv")
        ciphertext_b64 = envelope.get("ciphertext")
        if not isinstance(iv_b64, str) or not isinstance(ciphertext_b64, str):
            raise DecryptFailure("invalid_envelope")

        try:
            iv = b64decode(iv_b64, validate=True)
            ciphertext = b64decode(ciphertext_b64, validate=True)
        except (binascii.Error, ValueError) as error:
            raise DecryptFailure("invalid_base64") from error

        if (
            len(iv) != IV_BYTES
            or not ciphertext
            or len(ciphertext) % BLOCK_BYTES
        ):
            raise DecryptFailure("invalid_iv_or_ciphertext_length")

        # The key format is validated when the settings object is created.
        key = bytes.fromhex(get_settings().GRUMER_SECRET_KEY)

        try:
            decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
            padded = decryptor.update(ciphertext) + decryptor.finalize()
            unpadder = PKCS7(128).unpadder()
            plaintext = unpadder.update(padded) + unpadder.finalize()
            decoded = json.loads(plaintext.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as error:
            raise DecryptFailure("decrypt_failed") from error

        if not isinstance(decoded, dict):
            raise DecryptFailure("plaintext_not_object")

        return decoded

    @staticmethod
    def _fail(
        context: SalesEventContext,
        reason: str,
    ) -> SalesEventContext:
        context.decrypt_failed = True
        context.validation_errors.append({"reason": reason})
        return context
