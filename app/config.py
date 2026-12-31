"""Centralized configuration via pydantic-settings.

All env vars are loaded here. Required vars raise on missing; optional
vars (per-provider keys) only fail when their associated provider is
actually requested via the LLM factory.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # --- Required infrastructure ---
    DATABASE_URL: str = ""
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    INTERNAL_AGENT_SECRET: str = ""
    # Execution mode for /agent/{research,refine,trending-refresh}:
    #   "auto"       — run inline (200) when called by Cloud Tasks
    #                  (X-CloudTasks-TaskName header present), BackgroundTasks (202) otherwise.
    #   "sync"       — always run inline and return 200.
    #   "background" — always use FastAPI BackgroundTasks and return 202.
    AGENT_EXECUTION_MODE: str = "auto"

    # --- Cache (Milestone C) ---
    # Redis connection. Empty → caching is DISABLED and the pipeline runs cold
    # (every request re-researches). Never a hard dependency.
    REDIS_URL: str = ""
    # Bump to invalidate all cached research at once (e.g. after a schema/agent
    # change). Part of every cache key.
    CACHE_VERSION: str = "v2"
    # Destination research is reusable but ages — bound staleness.
    RESEARCH_CACHE_TTL_DAYS: int = 45

    # --- Tool API keys ---
    YOUTUBE_API_KEY: str = ""  # required for YT agent
    TAVILY_API_KEY: str = ""  # required for Google blog agent

    # --- Place imagery (hero + per-city photos, resolved at build time) ---
    # Optional long-tail stock-photo search; empty → Wikipedia-only resolution.
    PEXELS_API_KEY: str = ""
    # Public Supabase Storage bucket the agent uploads self-hosted photos into.
    # Must exist + be public for self-hosting; if upload fails the build phase
    # falls back to writing the upstream URL (still works, just not self-hosted).
    SUPABASE_IMAGE_BUCKET: str = "place-images"

    # --- Per-role LLM provider/model selection ---
    # Gemini API is the sole provider (gemini-3.5-flash-lite for fast
    # extraction/classification & fallback; gemini-helium for synthesis,
    # refine, geo planning, and trending).
    LLM_YOUTUBE_PROVIDER: str = "google"
    LLM_YOUTUBE_MODEL: str = "gemini-3.5-flash-lite"
    # Long-form YouTube agent: same defaults as Shorts; override per-env if a
    # bigger model is justified for the longer transcript context.
    LLM_YOUTUBE_LONGFORM_PROVIDER: str = "google"
    LLM_YOUTUBE_LONGFORM_MODEL: str = "gemini-3.5-flash-lite"
    LLM_REDDIT_PROVIDER: str = "google"
    LLM_REDDIT_MODEL: str = "gemini-3.5-flash-lite"
    LLM_GOOGLE_PROVIDER: str = "google"
    LLM_GOOGLE_MODEL: str = "gemini-3.5-flash-lite"
    # Synthesizer & Refiner: quality-critical structured itinerary generation.
    LLM_SYNTH_PROVIDER: str = "google"
    LLM_SYNTH_MODEL: str = "gemini-helium"
    LLM_SYNTH_FALLBACK_PROVIDER: str = "google"
    LLM_SYNTH_FALLBACK_MODEL: str = "gemini-3.5-flash-lite"
    # Gemini runtime tuning (timeout, retries, and thinking levels).
    LLM_GOOGLE_TIMEOUT_SECONDS: float = 60.0
    LLM_GOOGLE_MAX_RETRIES: int = 2
    LLM_GOOGLE_SYNTH_THINKING_LEVEL: str = "low"
    LLM_GOOGLE_FAST_THINKING_LEVEL: str = "minimal"
    # Tiny LLM call used only when the keyword-based region map misses; one
    # cached call per destination, ~50 tokens out. Cheap model is fine.
    LLM_SIGNALS_CLASSIFIER_PROVIDER: str = "google"
    LLM_SIGNALS_CLASSIFIER_MODEL: str = "gemini-3.5-flash-lite"
    # Geo city-circuit picker (Milestone D) — small output (ordered city list).
    LLM_GEO_PLANNER_PROVIDER: str = "google"
    LLM_GEO_PLANNER_MODEL: str = "gemini-helium"
    # SA-8 trending agent — single seasonal call producing 10 India + 10
    # international destinations with blurbs.
    LLM_TRENDING_PROVIDER: str = "google"
    LLM_TRENDING_MODEL: str = "gemini-helium"

    # --- Provider API key ---
    GEMINI_API_KEY: str = ""

    # Optional: observability. Set LANGSMITH_TRACING=true + LANGSMITH_API_KEY to
    # get full per-call traces (incl. token counts + latency) in LangSmith.
    LANGSMITH_API_KEY: str = ""
    LANGSMITH_TRACING: str = ""
    LANGSMITH_PROJECT: str = "nomad-agent"


settings = Settings()
