"""Error types and the exit codes the command line maps them to.

The exit codes are part of anychart's contract with callers such as the
clair-anybot plugin, which branch on them. Do not renumber them.

====  ========================================================
Code  Meaning
====  ========================================================
0     Success
1     Unexpected error
2     Usage or configuration error (missing key, bad option)
3     The Anytype API could not be reached or returned an error
4     A write was refused by the write-space guard
5     Anytype accepted a change, but reading it back did not show it
6     The chart renderer failed
====  ========================================================
"""

from __future__ import annotations

from typing import Any


class AnychartError(Exception):
    """Base class for every error anychart reports on purpose."""

    exit_code = 1
    kind = "error"

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "kind": self.kind,
            "message": self.message,
            "exit_code": self.exit_code,
        }
        if self.hint:
            data["hint"] = self.hint
        return data


class ConfigError(AnychartError):
    """Missing or invalid settings, or an invalid command-line option."""

    exit_code = 2
    kind = "config"


class ApiError(AnychartError):
    """The Anytype API could not be reached or answered with an error."""

    exit_code = 3
    kind = "api"

    def __init__(
        self,
        message: str,
        *,
        method: str | None = None,
        path: str | None = None,
        status: int | None = None,
        code: str | None = None,
        issues: list[dict[str, Any]] | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message, hint=hint)
        self.method = method
        self.path = path
        self.status = status
        self.code = code
        self.issues = issues or []

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        for key in ("method", "path", "status", "code"):
            value = getattr(self, key)
            if value is not None:
                data[key] = value
        if self.issues:
            data["issues"] = self.issues
        return data


class WriteRefused(AnychartError):
    """A write targeted a space other than the configured write space."""

    exit_code = 4
    kind = "write_refused"


class VerifyError(AnychartError):
    """Anytype accepted a change, but reading it back did not show it."""

    exit_code = 5
    kind = "verify"


class RenderError(AnychartError):
    """The chart renderer failed or returned something that is not a PNG."""

    exit_code = 6
    kind = "render"
