"""FastAPI entrypoint for nomad-agent."""

from __future__ import annotations

import logging

from fastapi import FastAPI

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  [%(name)s]  %(message)s",
    datefmt="%H:%M:%S",
)

# Import routers AFTER logging.basicConfig so logging is configured before any
# transitive module-level logger setup runs. (E402 is intentional here.)
from app import cache  # noqa: E402
from app.observability import configure_observability  # noqa: E402
from app.routes.refine import router as refine_router  # noqa: E402
from app.routes.research import router as research_router  # noqa: E402
from app.routes.trending import router as trending_router  # noqa: E402

# Enable LangSmith tracing if configured (bridges .env → os.environ).
configure_observability()

app = FastAPI(
    title="nomad-agent",
    description="Agentic AI service for the Nomad travel itinerary app.",
    version="0.1.0",
)

# Internal backend service behind nomad-api; direct browser requests are not accepted.

app.include_router(research_router)
app.include_router(refine_router)
app.include_router(trending_router)


@app.get("/agent/health")
async def health(redis: bool = False) -> dict[str, str]:
    payload: dict[str, str] = {"status": "ok", "service": "nomad-agent"}
    if redis:
        payload["redis"] = await cache.ping()
    return payload
