"""Internal-secret auth and execution mode helper for the Node ↔ Python boundary."""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, status

from app.config import settings


def verify_internal_secret(
    x_internal_secret: str | None = Header(default=None, alias="X-Internal-Secret"),
    authorization: str | None = Header(default=None),
) -> None:
    """FastAPI dependency: validate the shared internal secret.

    Prefers `X-Internal-Secret` so private Cloud Run IAM can use
    `Authorization: Bearer <OIDC_TOKEN>` without colliding with the app secret.
    Falls back to `Authorization: Bearer <secret>` only when `X-Internal-Secret`
    is omitted (for local dev and scripts).
    """
    if not settings.INTERNAL_AGENT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="INTERNAL_AGENT_SECRET is not configured on the server.",
        )

    if x_internal_secret is not None:
        token = x_internal_secret.strip()
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Empty X-Internal-Secret header.",
            )
    elif authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or malformed internal secret header.",
        )

    if not hmac.compare_digest(token, settings.INTERNAL_AGENT_SECRET):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid internal secret.",
        )


def should_run_sync(cloud_tasks_task_name: str | None) -> bool:
    """Return True when the route should await work inline (returns 200).

    Cloud Run throttles CPU once an HTTP response is sent under request-based
    billing. Cloud Tasks invocations carry `X-CloudTasks-TaskName`, so running
    them inline keeps full CPU allocated until completion.
    """
    mode = settings.AGENT_EXECUTION_MODE.strip().lower()
    if mode == "sync":
        return True
    if mode == "background":
        return False
    return bool(cloud_tasks_task_name)
