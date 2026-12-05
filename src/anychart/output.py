"""Output conventions shared by every command.

* Results go to **stdout** as one JSON document, wrapped in a versioned
  envelope: ``{"schema": "anychart.<name>/1", ...}``. Callers (the clair-anybot
  plugin, scripts) parse that and branch on the process exit code.
* Progress and human-readable messages go to **stderr**, so stdout stays clean.
* ``--format table`` prints a plain-text view of the same result instead.
* Errors print ``anychart.error/1`` on stdout (in JSON mode) and a readable
  message on stderr.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from anychart.errors import AnychartError

FORMATS = ("json", "table")


def schema_name(name: str, version: int = 1) -> str:
    return f"anychart.{name}/{version}"


def envelope(name: str, **data: Any) -> dict[str, Any]:
    return {"schema": schema_name(name), **data}


def emit(result: dict[str, Any], fmt: str = "json", stream: TextIO | None = None) -> None:
    stream = stream or sys.stdout
    if fmt == "table":
        stream.write(render_table(result))
    else:
        stream.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    stream.flush()


def info(message: str, stream: TextIO | None = None) -> None:
    stream = stream or sys.stderr
    stream.write(message + "\n")
    stream.flush()


def emit_error(
    error: AnychartError, fmt: str, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> None:
    info(f"anychart: error: {error.message}", stderr)
    if error.hint:
        info(f"  hint: {error.hint}", stderr)
    for issue in getattr(error, "issues", None) or []:
        line = issue.get("message") or json.dumps(issue)
        if issue.get("path"):
            line = f"{issue['path']}: {line}"
        info(f"  issue: {line}", stderr)
    if fmt == "json":
        emit(envelope("error", error=error.to_dict()), "json", stdout)


def render_table(result: dict[str, Any]) -> str:
    """A plain-text rendering: scalars as ``key: value``, lists of dicts as columns."""
    lines: list[str] = []
    for key, value in result.items():
        if key == "schema":
            continue
        if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            lines.append(f"{key}:")
            lines.extend("  " + row for row in _columns(value))
        elif isinstance(value, dict):
            lines.append(f"{key}:")
            for sub_key, sub_value in value.items():
                lines.append(f"  {sub_key}: {_scalar(sub_value)}")
        else:
            lines.append(f"{key}: {_scalar(value)}")
    return "\n".join(lines) + "\n"


def _scalar(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _columns(rows: list[dict[str, Any]]) -> list[str]:
    keys: list[str] = []
    for row in rows:
        keys.extend(k for k in row if k not in keys)
    cells = [[_scalar(row.get(k)) for k in keys] for row in rows]
    widths = [max(len(k), *(len(c[i]) for c in cells)) for i, k in enumerate(keys)]
    header = "  ".join(k.ljust(w) for k, w in zip(keys, widths)).rstrip()
    body = ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in cells]
    return [header, *body]
