"""BugTrail configuration — bugtrail.toml + privacy model.

The AI API key is never stored in the config file. It is read from an
environment variable (BUGTRAIL_API_KEY by default) so secrets stay out
of the repository.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, Field

CONFIG_NAME = "bugtrail.toml"
DEFAULT_API_KEY_ENV = "BUGTRAIL_API_KEY"

PRIVACY_SCOPES = ("local", "scoped", "full")


class AIConfig(BaseModel):
    """OpenAI-compatible endpoint. Works with OpenAI, Groq, Ollama, etc."""

    provider: str = "openai-compatible"
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    api_key_env: str = DEFAULT_API_KEY_ENV
    temperature: float = 0.2
    timeout_seconds: float = 60.0


class PrivacyConfig(BaseModel):
    # local = no AI calls at all; scoped = frames + snippets only;
    # full = full files may be shared (opt-in).
    scope: str = "scoped"

    def model_post_init(self, __context) -> None:
        if self.scope not in PRIVACY_SCOPES:
            raise ValueError(f"privacy.scope must be one of {PRIVACY_SCOPES}")


class BugTrailConfig(BaseModel):
    ai: AIConfig = Field(default_factory=AIConfig)
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)

    def is_local_endpoint(self) -> bool:
        """A local model server needs no key, so it is ready without one."""
        host = (self.ai.base_url or "").lower()
        return self.ai.provider in ("ollama", "local", "bugtrail-ai") or any(
            marker in host for marker in ("localhost", "127.0.0.1", "0.0.0.0", "[::1]")
        )

    @property
    def ai_enabled(self) -> bool:
        """True only when the AI step can actually run: allowed, and either keyed or local."""
        return self.ai_state() == "ready"

    def ai_state(self) -> str:
        """One of: disabled, no_key, ready.

        "disabled" means the user turned the AI step off. "no_key" means it is allowed, the
        endpoint is remote, and there is no key on this machine - a supported mode, not a
        misconfiguration. A local endpoint is ready without a key.
        """
        if self.privacy.scope == "local":
            return "disabled"
        if self.api_key() is not None or self.is_local_endpoint():
            return "ready"
        return "no_key"

    def api_key(self) -> str | None:
        """The key for the AI step: environment first, then the local credentials file.

        Nothing here is written into the repository config or into a session.
        """
        from bugtrail.credentials import resolve_key

        value, _source = resolve_key(self.ai.api_key_env, self.ai.provider)
        return value


def default_config() -> BugTrailConfig:
    return BugTrailConfig()


def load_config(repo_root: Path) -> BugTrailConfig:
    path = repo_root / CONFIG_NAME
    if not path.exists():
        return default_config()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    try:
        ai = AIConfig.model_validate(data.get("ai") or {})
        privacy = PrivacyConfig.model_validate(data.get("privacy") or {})
        return BugTrailConfig(ai=ai, privacy=privacy)
    except Exception as exc:  # pragma: no cover - defensive
        raise ValueError(f"Invalid {CONFIG_NAME}: {exc}") from exc


CONFIG_TEMPLATE = """\
# BugTrail configuration.
# The API key is never stored here — set {api_key_env} in your environment.
# Providers are OpenAI-compatible: OpenAI, Groq (free tier), Ollama (local, $0),
# or the bundled bugtrail-ai microservice (local, $0, no key):
#   base_url = "http://127.0.0.1:8000/v1"

[bugtrail]

[ai]
provider = "openai-compatible"
base_url = "https://api.openai.com/v1"
model = "gpt-4o-mini"
api_key_env = "{api_key_env}"

[privacy]
# local  = no AI calls at all (deterministic only)
# scoped = only stack frames + small snippets leave your machine (default)
# full   = full files may be sent to the provider (opt-in)
scope = "scoped"
"""


def write_default_config(repo_root: Path) -> Path:
    path = repo_root / CONFIG_NAME
    if path.exists():
        return path
    path.write_text(
        CONFIG_TEMPLATE.format(api_key_env=DEFAULT_API_KEY_ENV), encoding="utf-8"
    )
    return path
