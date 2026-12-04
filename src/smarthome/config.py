"""Environment configuration. Values are never written to logs here."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_STATE_DIR = "/var/lib/smart-home"
DEFAULT_REDIRECT_URI = "https://mico.api.mijia.tech/login_redirect"
ALLOWED_REDIRECT_URIS = frozenset(
    {
        DEFAULT_REDIRECT_URI,
        "https://127.0.0.1",
    }
)
REQUIRED_BIND = "127.0.0.1"
REQUIRED_PORT = 8300


@dataclass(frozen=True)
class Settings:
    token: str = ""
    home_id: str = ""
    state_dir: str = DEFAULT_STATE_DIR
    deny_models: tuple[str, ...] = ()
    redirect_uri: str = DEFAULT_REDIRECT_URI
    bind: str = REQUIRED_BIND
    port: int = REQUIRED_PORT

    def redirect_allowed(self) -> bool:
        return self.redirect_uri in ALLOWED_REDIRECT_URIS


def parse_deny_models(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    prefixes: list[str] = []
    for piece in raw.split(","):
        item = piece.strip()
        if item:
            prefixes.append(item)
    return tuple(prefixes)


def _env(name: str) -> str | None:
    if name not in os.environ:
        return None
    return os.environ[name]


def load_settings(
    *,
    bind_override: str | None = None,
    port_override: str | None = None,
) -> Settings:
    """Read process environment. Overrides win when the caller passes them."""
    state_dir = _env("SMART_HOME_STATE_DIR")
    if state_dir is None or state_dir == "":
        state_dir = DEFAULT_STATE_DIR
    redirect_env = _env("SMART_HOME_REDIRECT_URI")
    redirect = DEFAULT_REDIRECT_URI if redirect_env is None else redirect_env
    token = _env("SMART_HOME_TOKEN") or ""
    home_id = _env("SMART_HOME_HOME_ID") or ""
    if bind_override is not None:
        bind = bind_override
    else:
        bind_env = _env("SMART_HOME_BIND")
        bind = REQUIRED_BIND if bind_env is None else bind_env
    if port_override is not None:
        port = _parse_port(port_override)
    else:
        port_env = _env("SMART_HOME_PORT")
        port = REQUIRED_PORT if port_env is None else _parse_port(port_env)
    return Settings(
        token=token,
        home_id=home_id,
        state_dir=state_dir,
        deny_models=parse_deny_models(_env("SMART_HOME_DENY_MODELS")),
        redirect_uri=redirect,
        bind=bind,
        port=port,
    )


def _parse_port(raw: str) -> int:
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    return -1


def effective_home_id(settings: Settings) -> str:
    """Env home id wins. `pending` means the web login has not chosen one yet."""
    raw = settings.home_id.strip()
    if raw and raw != "pending":
        return raw
    path = Path(settings.state_dir) / "home-id"
    try:
        stored = path.read_text(encoding="utf-8").strip()
    except OSError:
        stored = ""
    if stored:
        return stored
    return raw


def serve_config_errors(settings: Settings) -> list[str]:
    """Variable names that block `serve`. Empty means the listener may start."""
    errors: list[str] = []
    if settings.token.strip() == "":
        errors.append("SMART_HOME_TOKEN")
    if settings.home_id.strip() == "":
        errors.append("SMART_HOME_HOME_ID")
    if settings.bind != REQUIRED_BIND:
        errors.append("SMART_HOME_BIND")
    if settings.port != REQUIRED_PORT:
        errors.append("SMART_HOME_PORT")
    return errors
