"""Unit tests for app.llm.factory Gemini defaults, tuning, and fallback wiring."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from langchain_core.runnables.fallbacks import RunnableWithFallbacks
from pydantic import BaseModel

from app.config import Settings
from app.llm import factory


class _SampleSchema(BaseModel):
    title: str


def _set_google_defaults(monkeypatch) -> None:
    """Isolate tests from any local .env overrides."""
    defaults = Settings(_env_file=None)
    for field in (
        "LLM_YOUTUBE_PROVIDER",
        "LLM_YOUTUBE_MODEL",
        "LLM_YOUTUBE_LONGFORM_PROVIDER",
        "LLM_YOUTUBE_LONGFORM_MODEL",
        "LLM_REDDIT_PROVIDER",
        "LLM_REDDIT_MODEL",
        "LLM_GOOGLE_PROVIDER",
        "LLM_GOOGLE_MODEL",
        "LLM_SIGNALS_CLASSIFIER_PROVIDER",
        "LLM_SIGNALS_CLASSIFIER_MODEL",
        "LLM_SYNTH_PROVIDER",
        "LLM_SYNTH_MODEL",
        "LLM_SYNTH_FALLBACK_PROVIDER",
        "LLM_SYNTH_FALLBACK_MODEL",
        "LLM_GEO_PLANNER_PROVIDER",
        "LLM_GEO_PLANNER_MODEL",
        "LLM_TRENDING_PROVIDER",
        "LLM_TRENDING_MODEL",
    ):
        monkeypatch.setattr(factory.settings, field, getattr(defaults, field))


def test_default_role_mappings_use_gemini_models(monkeypatch) -> None:
    _set_google_defaults(monkeypatch)
    fast_roles = (
        "youtube_agent",
        "youtube_longform_agent",
        "reddit_agent",
        "google_agent",
        "signals_classifier",
    )
    quality_roles = ("synthesizer", "refiner", "geo_planner", "trending")

    for role in fast_roles:
        assert factory._resolve_role(role) == ("google", "gemini-3.5-flash-lite")
    for role in quality_roles:
        assert factory._resolve_role(role) == ("google", "gemini-helium")

    assert factory._resolve_fallback("synthesizer") == ("google", "gemini-3.5-flash-lite")
    assert factory._resolve_fallback("refiner") == ("google", "gemini-3.5-flash-lite")
    assert factory._resolve_fallback("geo_planner") == ("google", "gemini-3.5-flash-lite")
    assert factory._resolve_fallback("trending") == ("google", "gemini-3.5-flash-lite")
    assert factory._resolve_fallback("youtube_agent") is None


def test_get_llm_google_builds_with_timeout_retries_and_thinking_level(monkeypatch) -> None:
    _set_google_defaults(monkeypatch)
    monkeypatch.setattr(factory.settings, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(factory.settings, "LLM_GOOGLE_TIMEOUT_SECONDS", 60.0)
    monkeypatch.setattr(factory.settings, "LLM_GOOGLE_MAX_RETRIES", 2)
    monkeypatch.setattr(factory.settings, "LLM_GOOGLE_SYNTH_THINKING_LEVEL", "low")
    monkeypatch.setattr(factory.settings, "LLM_GOOGLE_FAST_THINKING_LEVEL", "minimal")

    synth_llm = factory.get_llm("synthesizer")
    assert synth_llm.model == "gemini-helium"
    assert synth_llm.timeout == 60.0
    assert synth_llm.max_retries == 2
    assert synth_llm.thinking_level == "low"

    yt_llm = factory.get_llm("youtube_agent")
    assert yt_llm.model == "gemini-3.5-flash-lite"
    assert yt_llm.timeout == 60.0
    assert yt_llm.max_retries == 2
    assert yt_llm.thinking_level == "minimal"


@pytest.mark.parametrize(
    "model",
    ["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"],
)
def test_google_thinking_level_coerces_minimal_to_low_for_gemini_4(
    monkeypatch, model: str
) -> None:
    monkeypatch.setattr(factory.settings, "LLM_GOOGLE_FAST_THINKING_LEVEL", "minimal")
    assert factory._google_thinking_level("youtube_agent", model) == "low"


def test_google_thinking_level_omitted_when_empty(monkeypatch) -> None:
    _set_google_defaults(monkeypatch)
    monkeypatch.setattr(factory.settings, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(factory.settings, "LLM_GOOGLE_FAST_THINKING_LEVEL", "")

    yt_llm = factory.get_llm("youtube_agent")
    assert yt_llm.thinking_level is None


def test_missing_gemini_api_key_raises(monkeypatch) -> None:
    _set_google_defaults(monkeypatch)
    monkeypatch.setattr(factory.settings, "GEMINI_API_KEY", "")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY is not set"):
        factory.get_llm("synthesizer")


def test_get_structured_llm_uses_json_schema_and_fallback_for_google(monkeypatch) -> None:
    _set_google_defaults(monkeypatch)
    monkeypatch.setattr(factory.settings, "GEMINI_API_KEY", "test-gemini-key")
    mock_primary = MagicMock()
    mock_fallback = MagicMock()
    mock_primary_structured = MagicMock()
    mock_primary_structured.with_fallbacks.return_value = MagicMock(spec=RunnableWithFallbacks)
    mock_primary.with_structured_output.return_value = mock_primary_structured
    mock_fallback.with_structured_output.return_value = MagicMock()

    with patch.object(factory, "_build_llm", side_effect=[mock_primary, mock_fallback]):
        runnable = factory.get_structured_llm("synthesizer", _SampleSchema, method="json_mode")

    mock_primary.with_structured_output.assert_called_once_with(
        _SampleSchema, method="json_schema"
    )
    mock_fallback.with_structured_output.assert_called_once_with(
        _SampleSchema, method="json_schema"
    )
    mock_primary_structured.with_fallbacks.assert_called_once()
    assert runnable is mock_primary_structured.with_fallbacks.return_value


def test_get_structured_llm_real_runnable_with_fallbacks(monkeypatch) -> None:
    _set_google_defaults(monkeypatch)
    monkeypatch.setattr(factory.settings, "GEMINI_API_KEY", "test-gemini-key")
    runnable = factory.get_structured_llm("synthesizer", _SampleSchema, method="json_mode")
    assert isinstance(runnable, RunnableWithFallbacks)


def test_unsupported_provider_raises_value_error(monkeypatch) -> None:
    monkeypatch.setattr(factory.settings, "LLM_YOUTUBE_PROVIDER", "groq")
    monkeypatch.setattr(factory.settings, "LLM_YOUTUBE_MODEL", "qwen/qwen3.8-27b")

    with pytest.raises(ValueError, match="Unsupported LLM provider.*'google'"):
        factory.get_llm("youtube_agent")
