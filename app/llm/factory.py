"""LLM factory — single point of model selection per agent role.

Every agent obtains its LLM via `get_llm("<role>")`. Provider and model
are read from config (env vars) so swapping models is a one-line change.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable

from app.config import settings

logger = logging.getLogger(__name__)


def _resolve_role(role: str) -> tuple[str, str]:
    """Return (provider, model) for the given role."""
    mapping = {
        "youtube_agent": (settings.LLM_YOUTUBE_PROVIDER, settings.LLM_YOUTUBE_MODEL),
        "youtube_longform_agent": (
            settings.LLM_YOUTUBE_LONGFORM_PROVIDER,
            settings.LLM_YOUTUBE_LONGFORM_MODEL,
        ),
        "reddit_agent": (settings.LLM_REDDIT_PROVIDER, settings.LLM_REDDIT_MODEL),
        "google_agent": (settings.LLM_GOOGLE_PROVIDER, settings.LLM_GOOGLE_MODEL),
        "synthesizer": (settings.LLM_SYNTH_PROVIDER, settings.LLM_SYNTH_MODEL),
        "signals_classifier": (
            settings.LLM_SIGNALS_CLASSIFIER_PROVIDER,
            settings.LLM_SIGNALS_CLASSIFIER_MODEL,
        ),
        "geo_planner": (
            settings.LLM_GEO_PLANNER_PROVIDER,
            settings.LLM_GEO_PLANNER_MODEL,
        ),
        "trending": (
            settings.LLM_TRENDING_PROVIDER,
            settings.LLM_TRENDING_MODEL,
        ),
        # FI-1: same primary/fallback as synthesizer (structured itinerary JSON).
        "refiner": (settings.LLM_SYNTH_PROVIDER, settings.LLM_SYNTH_MODEL),
    }
    if role not in mapping:
        raise ValueError(f"Unknown LLM role: {role!r}. Expected one of {list(mapping)}.")
    return mapping[role]


_NO_MINIMAL_THINKING_PREFIXES = ("gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen")


def _google_thinking_level(role: str, model: str) -> str | None:
    """Resolve Gemini thinking_level for a role, coercing unsupported values."""
    is_synth_primary = role in ("synthesizer", "refiner")
    level = (
        settings.LLM_GOOGLE_SYNTH_THINKING_LEVEL
        if is_synth_primary
        else settings.LLM_GOOGLE_FAST_THINKING_LEVEL
    ).strip()
    if not level:
        return None
    if level == "minimal" and model.lower().startswith(_NO_MINIMAL_THINKING_PREFIXES):
        return "low"
    return level


def _resolve_fallback(role: str) -> tuple[str, str] | None:
    """Return (provider, model) for a role's fallback, or None if none configured.

    All gemini-helium roles (synthesizer, refiner, geo_planner, trending) fall
    back to gemini-3.5-flash-lite so a transient 503/timeout never fails a trip.
    Returns None when no fallback is set or when it duplicates the primary.
    """
    if role not in ("synthesizer", "refiner", "geo_planner", "trending"):
        return None
    provider = settings.LLM_SYNTH_FALLBACK_PROVIDER
    model = settings.LLM_SYNTH_FALLBACK_MODEL
    if not provider or not model:
        return None
    if (provider, model) == _resolve_role(role):
        return None  # fallback identical to primary — pointless
    return provider, model


def get_llm(role: str) -> BaseChatModel:
    """Return a configured LangChain chat model for the given agent role.

    role: one of "youtube_agent" | "youtube_longform_agent" | "reddit_agent"
          | "google_agent" | "synthesizer" | "signals_classifier".
    """
    provider, model = _resolve_role(role)
    return _build_llm(provider, model, role=role)


def _build_llm(provider: str, model: str, *, role: str = "?") -> BaseChatModel:
    """Instantiate a LangChain chat model for an explicit (provider, model)."""
    provider = provider.lower()
    logger.info("[LLM] role=%-28s  provider=%-10s  model=%s", role, provider, model)

    if provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        if not settings.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is not set but provider 'google' was requested.")
        kwargs: dict[str, Any] = {
            "model": model,
            "google_api_key": settings.GEMINI_API_KEY,
            "timeout": settings.LLM_GOOGLE_TIMEOUT_SECONDS,
            "max_retries": settings.LLM_GOOGLE_MAX_RETRIES,
        }
        thinking_level = _google_thinking_level(role, model)
        if thinking_level:
            kwargs["thinking_level"] = thinking_level
        return ChatGoogleGenerativeAI(**kwargs)

    raise ValueError(
        f"Unsupported LLM provider: {provider!r}. Nomad uses 'google' (Gemini API)."
    )


def _apply_structured(
    llm: BaseChatModel,
    schema: Any,
    method: str | None,
    *,
    provider: str | None = None,
) -> Runnable:
    """Apply structured output, selecting the best method per provider.

    Gemini (`google`) uses native constrained JSON schema decoding via
    `method="json_schema"` (avoiding the deprecated `"json_mode"` alias).
    Other providers try the caller's `method` first, then fall back to default.
    """
    effective_method = "json_schema" if (provider or "").lower() == "google" else method
    if effective_method is not None:
        try:
            return llm.with_structured_output(schema, method=effective_method)
        except Exception:  # noqa: BLE001
            pass
    return llm.with_structured_output(schema)


def get_structured_llm(role: str, schema: Any, *, method: str | None = None) -> Runnable:
    """Return a structured-output runnable for `role`, with provider fallback.

    Equivalent to ``get_llm(role).with_structured_output(schema, method=...)``
    but selects native `json_schema` for Gemini and, when the role defines a
    fallback (see ``_resolve_fallback``), transparently retries on the fallback
    model if the primary errors at invocation time. Callers still handle a final
    failure (the synthesizer degrades to its deterministic skeleton).
    """
    primary_provider, _primary_model = _resolve_role(role)
    primary = _apply_structured(get_llm(role), schema, method, provider=primary_provider)
    fallback = _resolve_fallback(role)
    if fallback is None:
        return primary
    fb_provider, fb_model = fallback
    try:
        fb_llm = _build_llm(fb_provider, fb_model, role=f"{role}:fallback")
    except Exception as e:  # noqa: BLE001
        # Fallback misconfigured (e.g. missing key) — run primary-only.
        logger.warning("get_structured_llm: fallback unavailable for role=%s: %s", role, e)
        return primary
    return primary.with_fallbacks(
        [_apply_structured(fb_llm, schema, method, provider=fb_provider)]
    )
