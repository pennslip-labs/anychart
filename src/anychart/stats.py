"""Group flat rows and aggregate them: the ``anychart.stats/1`` standard.

This module makes no API calls. It takes an ``anychart.rows/1`` document,
from :func:`anychart.extract.extract` or a saved file, and turns it into
labels and values ready to chart. Keeping it pure means every count and total
can be checked by unit tests, and Claude (through clair-anybot) can rely on it
instead of counting search results by hand.

Grouping rules:

* A missing or empty value goes into the fallback group (``Uncategorized``).
* A list value (multi_select, objects) adds the row to **each** of its groups,
  so group counts can add up to more than the number of rows.
* Dates are grouped by day unless ``bucket`` says week (ISO week), month or year.
* Checkboxes are grouped as ``Yes`` and ``No``.

Aggregates other than ``count`` read a number property (``value``). Rows where
it is empty are left out of that aggregate and counted in ``meta.skipped``.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Any

from anychart.errors import ConfigError

AGGREGATES = ("count", "sum", "avg", "min", "max")
BUCKETS = ("day", "week", "month", "year")
SORTS = ("desc", "asc", "label")
DEFAULT_FALLBACK = "Uncategorized"
MAX_SKIPPED_LISTED = 100
# Row members that can be grouped on although they are not property columns.
ROW_COLUMNS = {
    "type": {"key": "type", "name": "Type", "format": "text"},
    "name": {"key": "name", "name": "Name", "format": "text"},
}


@dataclass
class _Group:
    label: str
    sort_key: Any
    count: int = 0
    value: float = 0
    numbers: list[float] = field(default_factory=list)


def find_column(rows_doc: dict[str, Any], term: str) -> dict[str, Any]:
    """The column a key or display name names (case ignored for names)."""
    columns = [c for c in rows_doc.get("columns") or [] if isinstance(c, dict)]
    for column in columns:
        if column.get("key") == term:
            return column
    folded = term.strip().casefold()
    named = [c for c in columns if str(c.get("name") or "").strip().casefold() == folded]
    if len(named) == 1:
        return named[0]
    if term in ROW_COLUMNS:
        return ROW_COLUMNS[term]
    choices = ", ".join(f"{c.get('key')} ({c.get('name')})" for c in columns) or "none"
    raise ConfigError(
        f"No column {term!r} in the rows." if not named else f"{len(named)} columns are named {term!r}; give the key.",
        hint=f"Columns: {choices}",
    )


def check_options(
    *, agg: str, value: str | None, bucket: str | None, sort: str | None, top: int | None
) -> None:
    """Refuse option combinations that can't work, before any data is read."""
    if agg not in AGGREGATES:
        raise ConfigError(f"Unknown aggregate {agg!r}; choose one of {', '.join(AGGREGATES)}.")
    if agg == "count" and value:
        raise ConfigError("--value only applies to sum, avg, min and max; count counts objects.")
    if agg != "count" and not value:
        raise ConfigError(f"--agg {agg} needs --value, the number property to {agg}.")
    if bucket is not None and bucket not in BUCKETS:
        raise ConfigError(f"Unknown bucket {bucket!r}; choose one of {', '.join(BUCKETS)}.")
    if sort is not None and sort not in SORTS:
        raise ConfigError(f"Unknown sort {sort!r}; choose one of {', '.join(SORTS)}.")
    if top is not None and top < 1:
        raise ConfigError("--top must be 1 or more.")


def compute(
    rows_doc: dict[str, Any],
    *,
    group_by: str,
    agg: str = "count",
    value: str | None = None,
    bucket: str | None = None,
    top: int | None = None,
    sort: str | None = None,
    fallback: str = DEFAULT_FALLBACK,
) -> dict[str, Any]:
    """The ``anychart.stats/1`` result for an ``anychart.rows/1`` document."""
    if rows_doc.get("schema") != "anychart.rows/1":
        raise ConfigError(
            f"Expected anychart.rows/1 input, got {rows_doc.get('schema')!r}.",
            hint="Make it with `anychart extract`.",
        )
    check_options(agg=agg, value=value, bucket=bucket, sort=sort, top=top)

    group_column = find_column(rows_doc, group_by)
    group_format = group_column.get("format")
    if bucket and group_format != "date":
        raise ConfigError(
            f"--bucket only applies to date properties; {group_column['key']!r} is {group_format or 'unknown'}."
        )
    if group_format == "date" and bucket is None:
        bucket = "day"
    value_column = find_column(rows_doc, value) if value else None
    if value_column is not None and value_column.get("format") != "number":
        raise ConfigError(
            f"--value must be a number property; {value_column['key']!r} is {value_column.get('format') or 'unknown'}."
        )
    if sort is None:
        sort = "label" if group_format == "date" else "desc"

    rows = [r for r in rows_doc.get("rows") or [] if isinstance(r, dict)]
    groups: dict[str, _Group] = {}
    skipped_ids: list[Any] = []
    for row in rows:
        number = None
        if value_column is not None:
            number = row.get(value_column["key"])
            if not isinstance(number, (int, float)) or isinstance(number, bool):
                skipped_ids.append(row.get("id"))
                continue
        for label, sort_key in _labels(row.get(group_column["key"]), group_format, bucket, fallback):
            group = groups.setdefault(label, _Group(label, sort_key))
            group.count += 1
            if number is not None:
                group.numbers.append(float(number))

    ordered = list(groups.values())
    for group in ordered:
        group.value = _aggregate(agg, group)
    dropped: list[_Group] = []
    if top is not None and len(ordered) > top:
        by_size = sorted(ordered, key=lambda g: (-g.value, _label_order(g)))
        ordered, dropped = by_size[:top], by_size[top:]
    if sort == "label":
        ordered.sort(key=_label_order)
    else:
        sign = -1 if sort == "desc" else 1
        ordered.sort(key=lambda g: (sign * g.value, _label_order(g)))

    source_meta = rows_doc.get("meta") or {}
    warnings = []
    if source_meta.get("truncated"):
        warnings.append(
            f"the rows stopped at a limit of {source_meta.get('limit')}, so these stats cover only part of the source"
        )
    if group_format in ("multi_select", "objects", "files"):
        warnings.append(f"{group_column['key']!r} holds lists: an object with several values counts in each group")
    return {
        "schema": "anychart.stats/1",
        "labels": [g.label for g in ordered],
        "values": [g.value for g in ordered],
        "groups": [{"label": g.label, "value": g.value, "objects": g.count} for g in ordered],
        "meta": {
            "agg": agg,
            "group_by": dict(group_column),
            "value": dict(value_column) if value_column else None,
            "bucket": bucket,
            "sort": sort,
            "top": top,
            "fallback": fallback,
            "total_objects": len(rows),
            "skipped": len(skipped_ids),
            "skipped_ids": skipped_ids[:MAX_SKIPPED_LISTED],
            "dropped_groups": len(dropped),
            "dropped_objects": sum(g.count for g in dropped),
            "source": rows_doc.get("source"),
            "fetched_at": rows_doc.get("fetched_at"),
            "warnings": warnings,
        },
    }


# ------------------------------------------------------------------ labels


def _labels(cell: Any, fmt: str | None, bucket: str | None, fallback: str) -> list[tuple[str, Any]]:
    """The (label, sort key) pairs a cell counts toward; the fallback when empty."""
    items = cell if isinstance(cell, list) else [cell]
    labels: list[tuple[str, Any]] = []
    for item in items:
        pair = _label(item, fmt, bucket)
        if pair is not None and pair not in labels:
            labels.append(pair)
    return labels or [(fallback, None)]


def _label(item: Any, fmt: str | None, bucket: str | None) -> tuple[str, Any] | None:
    if item is None:
        return None
    if isinstance(item, bool):
        return ("Yes", 0) if item else ("No", 1)
    if isinstance(item, (int, float)):
        return (str(int(item)) if float(item).is_integer() else str(item)), float(item)
    if isinstance(item, dict):
        name = item.get("name") or item.get("key") or item.get("id")
        return (str(name), str(name).casefold()) if name else None
    text = str(item).strip()
    if not text:
        return None
    if fmt == "date" and bucket:
        return _bucket(text, bucket)
    return text, text.casefold()


def _bucket(text: str, bucket: str) -> tuple[str, Any]:
    try:
        moment = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text, (10**9, text)  # not a date: after every real bucket
    if moment.tzinfo is not None:
        moment = moment.astimezone(_dt.timezone.utc)
    day = moment.date()
    if bucket == "year":
        return f"{day.year:04d}", (day.year,)
    if bucket == "month":
        return f"{day.year:04d}-{day.month:02d}", (day.year, day.month)
    if bucket == "week":
        year, week, _ = day.isocalendar()
        return f"{year:04d}-W{week:02d}", (year, week)
    return day.isoformat(), (day.year, day.month, day.day)


def _label_order(group: _Group) -> tuple:
    """Labels in natural order; the fallback group last."""
    if group.sort_key is None:
        return (2, "", group.label)
    if isinstance(group.sort_key, (int, float)):
        return (0, group.sort_key, group.label)
    return (1, group.sort_key, group.label)


# --------------------------------------------------------------- aggregate


def _aggregate(agg: str, group: _Group) -> float:
    if agg == "count":
        return group.count
    numbers = group.numbers
    if agg == "sum":
        result = sum(numbers)
    elif agg == "avg":
        result = sum(numbers) / len(numbers)
    elif agg == "min":
        result = min(numbers)
    else:
        result = max(numbers)
    return round(result, 6)
