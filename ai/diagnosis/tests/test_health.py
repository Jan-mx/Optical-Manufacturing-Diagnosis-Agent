import asyncio

from httpx import ASGITransport, AsyncClient

from diagnosis_service.main import app


async def _health():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get("/health")


def test_health_returns_ok():
    response = asyncio.run(_health())
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
