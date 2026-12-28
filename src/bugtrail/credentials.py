"""Bring-your-own-key storage for the optional AI step.

The key lives on the machine that runs the tool: an environment variable, or a credentials file
outside the repository with 0600 permissions. It is never written into a session, a report, or the
repository's own config, and the deterministic path never reads it.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

PROVIDERS: dict[str, dict[str, str]] = {
    "groq": {
        "env": "GROQ_API_KEY",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.1-8b-instant",
        "docs": "https://console.groq.com/keys",
    },
    "gemini": {
        "env": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-2.0-flash",
        "docs": "https://aistudio.google.com/apikey",
    },
    "openrouter": {
        "env": "OPENROUTER_API_KEY",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "meta-llama/llama-3.1-8b-instruct",
        "docs": "https://openrouter.ai/keys",
    },
}

GENERIC_ENV = "BUGTRAIL_API_KEY"


def credentials_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "bugtrail" / "credentials"


def _read() -> dict[str, str]:
    path = credentials_path()
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip()
    return values


def _write(values: dict[str, str]) -> Path:
    path = credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "# BugTrail credentials. Never commit this file. One KEY=value per line.\n"
    body += "".join(f"{name}={value}\n" for name, value in sorted(values.items()))
    path.write_text(body, encoding="utf-8")
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return path


def set_key(provider: str, key: str) -> Path:
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}; choose one of {', '.join(sorted(PROVIDERS))}")
    key = key.strip()
    if not key:
        raise ValueError("empty key")
    values = _read()
    values[PROVIDERS[provider]["env"]] = key
    return _write(values)


def clear_key(provider: str) -> bool:
    values = _read()
    env = PROVIDERS.get(provider, {}).get("env", provider)
    if env not in values:
        return False
    del values[env]
    _write(values)
    return True


def stored_key(provider: str | None = None) -> str | None:
    values = _read()
    if provider:
        return values.get(PROVIDERS.get(provider, {}).get("env", ""))
    for name in (GENERIC_ENV, *(p["env"] for p in PROVIDERS.values())):
        if values.get(name):
            return values[name]
    return None


def resolve_key(api_key_env: str = GENERIC_ENV, provider: str | None = None) -> tuple[str | None, str]:
    """The key and where it came from: env, file, or nothing.

    The environment wins, because that is the path a CI runner takes and it should never be
    shadowed by a file on disk.
    """
    for name in (api_key_env, GENERIC_ENV):
        value = os.environ.get(name)
        if value:
            return value, f"environment ({name})"
    if provider:
        value = os.environ.get(PROVIDERS.get(provider, {}).get("env", ""))
        if value:
            return value, f"environment ({PROVIDERS[provider]['env']})"
    value = stored_key(provider)
    if value:
        return value, f"credentials file ({credentials_path()})"
    return None, "none"


def mask(key: str | None) -> str:
    if not key:
        return "(none)"
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}...{key[-4:]}"
