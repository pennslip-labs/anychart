"""Output conventions shared by every command.

* Results go to **stdout** as one JSON document, wrapped in a versioned
  envelope: ``{"schema": "anychart.<name>/1", ...}``. Callers (the clair-anybot
  plugin, scripts) parse that and branch on the process exit code.
* Progress and human-readable messages go to **stderr**, so stdout stays clean.
* ``--format table`` prints a plain-text view of the same result instead, and
  ``--format csv`` prints its main list (the rows, for ``anychart.rows/1``).
* Errors print ``anychart.error/1`` on stdout (in JSON mode) and a readable
  message on stderr.
"""

from __future__ import annotations

import csv
import io
import json
import sys
from typing import Any, TextIO

from anychart.errors import AnychartError

FORMATS = ("json", "table", "csv")


def schema_name(name: str, version: int = 1) -> str:
    return f"anychart.{name}/{version}"


def envelope(name: str, **data: Any) -> dict[str, Any]:
    return {"schema": schema_name(name), **data}


def emit(result: dict[str, Any], fmt: str = "json", stream: TextIO | None = None) -> None:
    stream = stream or sys.stdout
    if fmt == "table":
        stream.write(render_table(result))
    elif fmt == "csv":
        stream.write(render_csv(result))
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
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, list) and all(_is_flat(item) for item in value):
        return ", ".join(_scalar(item) for item in value) or "-"
    if isinstance(value, dict) and "id" in value and set(value) <= {"id", "name"}:
        return str(value.get("name") or value["id"])
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _is_flat(item: Any) -> bool:
    """A list item a table cell can show inline: a scalar or an object reference."""
    if isinstance(item, dict):
        return "id" in item and set(item) <= {"id", "name"}
    return not isinstance(item, list)


def _columns(rows: list[dict[str, Any]]) -> list[str]:
    keys: list[str] = []
    for row in rows:
        keys.extend(k for k in row if k not in keys)
    cells = [[_scalar(row.get(k)) for k in keys] for row in rows]
    widths = [max(len(k), *(len(c[i]) for c in cells)) for i, k in enumerate(keys)]
    header = "  ".join(k.ljust(w) for k, w in zip(keys, widths)).rstrip()
    body = ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in cells]
    return [header, *body]


def render_csv(result: dict[str, Any]) -> str:
    """The result's main list as CSV: its ``rows``, or else its first list of objects.

    Lists in a cell are joined with ``"; "``, and an object reference is written
    as its name (or its id when it has none). A result with no list (an error,
    say) is written as one ``key,value`` row per scalar.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    table = result.get("rows")
    if not isinstance(table, list):
        table = next(
            (v for k, v in result.items() if isinstance(v, list) and v and all(isinstance(i, dict) for i in v)),
            None,
        )
    if table is None:
        writer.writerow(["key", "value"])
        for key, value in result.items():
            writer.writerow([key, _csv_cell(value)])
        return buffer.getvalue()
    keys: list[str] = []
    if isinstance(result.get("columns"), list) and table is result.get("rows"):
        keys = ["id", "name", "type"] + [c["key"] for c in result["columns"] if isinstance(c, dict)]
    for row in table:
        keys.extend(k for k in row if k not in keys)
    writer.writerow(keys)
    for row in table:
        writer.writerow([_csv_cell(row.get(k)) for k in keys])
    return buffer.getvalue()


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, dict):
        if "id" in value and set(value) <= {"id", "name"}:
            return str(value.get("name") or value["id"])
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "; ".join(_csv_cell(item) for item in value)
    return str(value)
