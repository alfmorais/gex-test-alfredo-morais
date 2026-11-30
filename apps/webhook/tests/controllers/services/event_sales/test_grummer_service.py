import json
from base64 import b64encode
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7

from src.controllers.services.event_sales.grummer_service import (
    GrummerEventSalesService,
)
from src.settings import get_settings
from src.views.schemas.sales_event_context import SalesEventContext

KEY_HEX = "00" * 32
IV = b"\x01" * 16
PAYLOADS_PATH = (
    Path(__file__).resolve().parents[3] / "mock" / "webhook_payloads.json"
)
DATASET_KEY_PATH = (
    Path(__file__).resolve().parents[6]
    / "docs"
    / "base"
    / "grummer_secret.txt"
)


def encrypt(
    payload: object,
    key_hex: str = KEY_HEX,
    iv: bytes = IV,
) -> dict:
    padder = PKCS7(128).padder()
    data = padder.update(json.dumps(payload).encode()) + padder.finalize()
    encryptor = Cipher(
        algorithms.AES(bytes.fromhex(key_hex)),
        modes.CBC(iv),
    ).encryptor()

    return {
        "iv": b64encode(iv).decode(),
        "ciphertext": b64encode(
            encryptor.update(data) + encryptor.finalize()
        ).decode(),
    }


def make_context(
    body: dict,
    headers: dict | None = None,
) -> SalesEventContext:
    return SalesEventContext(
        correlation_id="corr-id",
        gateway="grummer",
        headers=(
            headers
            if headers is not None
            else {
                "content-type": "application/json",
                "x-gr-encrypted": "true",
            }
        ),
        original_body=body,
    )


class TestGrummerEventSalesService:
    @pytest.fixture
    def service(self):
        return GrummerEventSalesService(
            repository=AsyncMock(),
            publisher=AsyncMock(),
        )

    @pytest.mark.asyncio
    async def test_decrypt_event_success(self, service):
        context = make_context(encrypt({"transaction_id": "123"}))

        result = await service.decrypt_event(context)

        assert result is context
        assert result.decrypt_failed is False
        assert result.decrypted_body == {"transaction_id": "123"}
        assert result.validation_errors == []

    @pytest.mark.asyncio
    async def test_header_lookup_is_case_insensitive(self, service):
        context = make_context(
            encrypt({"transaction_id": "123"}),
            headers={
                "Content-Type": "application/json",
                "X-GR-Encrypted": "true",
            },
        )

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is False
        assert result.decrypted_body == {"transaction_id": "123"}

    @pytest.mark.asyncio
    async def test_missing_encryption_header(self, service):
        context = make_context(
            encrypt({"transaction_id": "123"}),
            headers={"content-type": "application/json"},
        )

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.decrypted_body is None
        assert result.validation_errors == [
            {"reason": "missing_encryption_header"}
        ]

    @pytest.mark.asyncio
    async def test_header_must_be_true(self, service):
        context = make_context(
            encrypt({"transaction_id": "123"}),
            headers={"x-gr-encrypted": "false"},
        )

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.validation_errors == [
            {"reason": "missing_encryption_header"}
        ]

    @pytest.mark.asyncio
    async def test_body_without_iv_is_invalid_envelope(self, service):
        context = make_context({"ciphertext": "Y2lwaGVy"})

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.validation_errors == [{"reason": "invalid_envelope"}]

    @pytest.mark.asyncio
    async def test_non_object_body_is_invalid_envelope(self, service):
        context = make_context(["not", "an", "object"])

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.validation_errors == [{"reason": "invalid_envelope"}]

    @pytest.mark.asyncio
    async def test_invalid_base64(self, service):
        context = make_context({
            "iv": "not base64!",
            "ciphertext": "Y2lwaGVy",
        })

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.validation_errors == [{"reason": "invalid_base64"}]

    @pytest.mark.asyncio
    async def test_invalid_iv_length(self, service):
        context = make_context({
            "iv": b64encode(b"short-iv").decode(),
            "ciphertext": b64encode(b"\x00" * 16).decode(),
        })

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.validation_errors == [
            {"reason": "invalid_iv_or_ciphertext_length"}
        ]

    @pytest.mark.asyncio
    async def test_invalid_ciphertext_length(self, service):
        context = make_context({
            "iv": b64encode(IV).decode(),
            "ciphertext": b64encode(b"\x00" * 15).decode(),
        })

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.validation_errors == [
            {"reason": "invalid_iv_or_ciphertext_length"}
        ]

    @pytest.mark.asyncio
    async def test_corrupted_ciphertext_fails(self, service):
        body = encrypt({"transaction_id": "123"})
        body["ciphertext"] = b64encode(b"\x00" * 16).decode()
        context = make_context(body)

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.validation_errors == [{"reason": "decrypt_failed"}]

    @pytest.mark.asyncio
    async def test_plaintext_must_be_object(self, service):
        context = make_context(encrypt([1, 2, 3]))

        result = await service.decrypt_event(context)

        assert result.decrypt_failed is True
        assert result.validation_errors == [{"reason": "plaintext_not_object"}]

    @pytest.mark.asyncio
    @pytest.mark.skipif(
        not DATASET_KEY_PATH.exists(),
        reason="dataset key artifact is not available",
    )
    async def test_dataset_contract(self, service, monkeypatch):
        key_hex = DATASET_KEY_PATH.read_text(encoding="utf-8").strip()
        monkeypatch.setenv("GRUMER_SECRET_KEY", key_hex)
        monkeypatch.setenv("GRUMMER_SECRET_KEY", key_hex)
        get_settings.cache_clear()

        payloads = json.loads(PAYLOADS_PATH.read_text(encoding="utf-8"))
        grummer_payloads = [
            payload for payload in payloads if payload["gateway"] == "grummer"
        ]

        decrypted = 0
        failed = 0

        for payload in grummer_payloads:
            headers = {
                key.lower(): value for key, value in payload["headers"].items()
            }
            context = make_context(payload["body"], headers=headers)
            result = await service.decrypt_event(context)

            if result.decrypt_failed:
                failed += 1
                assert result.validation_errors == [
                    {"reason": "decrypt_failed"}
                ]
            else:
                decrypted += 1
                assert isinstance(result.decrypted_body, dict)

        assert decrypted == 96
        assert failed == 15
