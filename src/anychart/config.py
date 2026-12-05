"""Settings, read from the same environment variables the clair-anybot plugin exports.

==========================  =============================================  ====================
Variable                    Meaning                                        Default
==========================  =============================================  ====================
``ANYTYPE_API_KEY``         API key (never printed)                        required for API use
``ANYTYPE_API_BASE_URL``    Local API address (``ANYTYPE_API_URL`` alias)  ``http://127.0.0.1:31009``
``ANYTYPE_API_VERSION``     Value of the ``Anytype-Version`` header        ``2025-11-08``
``ANYTYPE_WRITE_SPACE_ID``  The only space anychart may write to           unset
``ANYCHART_RECORD_DIR``     Save API responses here, for test fixtures     unset
==========================  =============================================  ====================

The desktop app serves the API on port 31009; anytype-cli (``anytype serve``)
serves it on 31012. A key belongs to one of them: a bot key gets HTTP 401 from
the desktop app.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from anychart.errors import ConfigError

DEFAULT_BASE_URL = "http://127.0.0.1:31009"
DEFAULT_API_VERSION = "2025-11-08"

ENV_API_KEY = "ANYTYPE_API_KEY"
ENV_BASE_URL = "ANYTYPE_API_BASE_URL"
ENV_BASE_URL_ALIAS = "ANYTYPE_API_URL"
ENV_API_VERSION = "ANYTYPE_API_VERSION"
ENV_WRITE_SPACE = "ANYTYPE_WRITE_SPACE_ID"
ENV_RECORD_DIR = "ANYCHART_RECORD_DIR"
# The plugin's own option names, used when its SessionStart hook has not run.
ENV_PLUGIN_API_KEY = "CLAUDE_PLUGIN_OPTION_API_KEY"
ENV_PLUGIN_BASE_URL = "CLAUDE_PLUGIN_OPTION_API_BASE_URL"
ENV_PLUGIN_WRITE_SPACE = "CLAUDE_PLUGIN_OPTION_WRITE_SPACE_ID"


def _first(env: Mapping[str, str], *names: str) -> str | None:
    for name in names:
        value = (env.get(name) or "").strip()
        if value:
            return value
    return None


@dataclass(frozen=True)
class Settings:
    """Connection settings. The key is excluded from ``repr`` so it never reaches logs."""

    api_key: str | None = field(repr=False)
    base_url: str = DEFAULT_BASE_URL
    api_version: str = DEFAULT_API_VERSION
    write_space_id: str | None = None
    record_dir: Path | None = None

    @classmethod
    def from_env(
        cls, env: Mapping[str, str] | None = None, *, base_url: str | None = None
    ) -> Settings:
        """Build settings from the environment; ``base_url`` overrides the variable."""
        env = os.environ if env is None else env
        url = (
            base_url
            or _first(env, ENV_BASE_URL, ENV_BASE_URL_ALIAS, ENV_PLUGIN_BASE_URL)
            or DEFAULT_BASE_URL
        )
        if not url.startswith(("http://", "https://")):
            raise ConfigError(
                f"The API address {url!r} must start with http:// or https://.",
                hint="Desktop app: http://127.0.0.1:31009. anytype-cli: http://127.0.0.1:31012.",
            )
        record_dir = _first(env, ENV_RECORD_DIR)
        return cls(
            api_key=_first(env, ENV_API_KEY, ENV_PLUGIN_API_KEY),
            base_url=url.rstrip("/"),
            api_version=_first(env, ENV_API_VERSION) or DEFAULT_API_VERSION,
            write_space_id=_first(env, ENV_WRITE_SPACE, ENV_PLUGIN_WRITE_SPACE),
            record_dir=Path(record_dir).expanduser() if record_dir else None,
        )

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    def require_key(self) -> str:
        if not self.api_key:
            raise ConfigError(
                f"No API key: set {ENV_API_KEY}.",
                hint=(
                    "Create one in the desktop app (App Settings > API Keys) or, for the "
                    "anytype-cli bot, with `anytype auth apikey create`."
                ),
            )
        return self.api_key


def _space_tail(space_id: str) -> str:
    return space_id.split(".", 1)[0][-6:]


def same_space(a: str, b: str) -> bool:
    """Whether two space ids name the same space.

    The API spells a space either in full (``<cid>.<replicationKey>``) or as a
    compact reference, the last six characters of the cid. Either spelling is
    accepted on every route, so ``lr5sfu`` and ``bafy...lr5sfu.17lnep...`` match.
    Two different full ids never match.
    """
    if a == b:
        return True
    if "." in a and "." in b:
        return False
    return _space_tail(a) == _space_tail(b)
