import asyncio
import json
from pathlib import Path

import httpx

BASE_URL = "http://localhost:9000/webhook"
PAYLOADS = (
    Path(__file__).resolve().parent.parent
    / "tests"
    / "mock"
    / "webhook_payloads.json"
)


async def send_payload(client: httpx.AsyncClient, envelope: dict) -> None:
    gateway = envelope["gateway"]
    response = await client.post(
        f"{BASE_URL}/{gateway}",
        json=envelope["body"],
        headers=envelope.get("headers", {}),
    )

    print(f"[{gateway}] status={response.status_code} body={response.text}")


async def main() -> None:
    with PAYLOADS.open("r", encoding="utf-8") as file:
        payloads = json.load(file)

    async with httpx.AsyncClient(timeout=10.0) as client:
        for payload in payloads:
            await send_payload(client, payload)


if __name__ == "__main__":
    asyncio.run(main())
