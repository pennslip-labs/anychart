"""Turn stored property values into flat values, one rule per property format.

Anytype does not type-check stored values (the clair-anybot probe stored
``"abc"`` in a number and ``"tomorrow"`` in a date without complaint), so a
value that does not fit its format becomes ``None`` and is reported back as
*skipped* instead of raising or being counted as data.

=============  =====================================================
format         becomes
=============  =====================================================
select         the option name (a string)
multi_select   a list of option names
date           an ISO 8601 string (unix seconds are converted, UTC)
number         a float
checkbox       a boolean
objects/files  a list of ``{"id", "name"}`` (names filled in later)
text, url, …   a string
=============  =====================================================

Missing values are ``None``. This module makes no API calls.
"""

from __future__ import annotations

import datetime as _dt
import math
import re
from dataclasses import dataclass
from typing import Any

STRING_FORMATS = {"text", "url", "email", "phone"}
REFERENCE_FORMATS = {"objects", "files"}

_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EPOCH = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)


@dataclass
class Normalised:
    value: Any
    # Set when a value was present but did not fit the format.
    skipped: bool = False
    reason: str | None = None


def normalise(fmt: str | None, raw: Any) -> Normalised:
    """Normalise one stored value for a property of format ``fmt``."""
    if _is_missing(raw):
        return Normalised(None)
    handler = _HANDLERS.get(fmt or "")
    if handler is None:
        return Normalised(_passthrough(raw))
    try:
        return Normalised(handler(raw))
    except _Unfit as unfit:
        return Normalised(None, skipped=True, reason=str(unfit))


class _Unfit(ValueError):
    pass


def _is_missing(raw: Any) -> bool:
    return raw is None or raw == "" or raw == [] or raw == {}


def _name_of(item: Any) -> str:
    """An option name: options come back as names, or as ``{"name": ...}`` objects."""
    if isinstance(item, dict):
        name = item.get("name")
        if isinstance(name, str) and name:
            return name
        raise _Unfit(f"option without a name: {item!r}")
    if isinstance(item, str):
        return item
    raise _Unfit(f"not an option name: {item!r}")


def _select(raw: Any) -> str:
    # The AnyBlock spec stores a select as a one-item list of names; some
    # reads give the bare name. A list with several names keeps the first.
    items = raw if isinstance(raw, list) else [raw]
    names = [_name_of(item) for item in items if not _is_missing(item)]
    if not names:
        raise _Unfit("empty select")
    return names[0]


def _multi_select(raw: Any) -> list[str]:
    items = raw if isinstance(raw, list) else [raw]
    return [_name_of(item) for item in items if not _is_missing(item)]


def _number(raw: Any) -> float:
    if isinstance(raw, bool):
        raise _Unfit(f"a boolean in a number property: {raw!r}")
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        try:
            value = float(raw.strip())
        except ValueError:
            raise _Unfit(f"not a number: {raw!r}") from None
    else:
        raise _Unfit(f"not a number: {raw!r}")
    if math.isnan(value) or math.isinf(value):
        raise _Unfit(f"not a finite number: {raw!r}")
    return value


def _checkbox(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.lower() in ("true", "false"):
        return raw.lower() == "true"
    if raw in (0, 1):
        return bool(raw)
    raise _Unfit(f"not a checkbox value: {raw!r}")


def _date(raw: Any) -> str:
    if isinstance(raw, bool):
        raise _Unfit(f"not a date: {raw!r}")
    if isinstance(raw, (int, float)):
        # Unix seconds. A value outside the years ISO 8601 can spell is not a date.
        try:
            moment = _EPOCH + _dt.timedelta(seconds=float(raw))
        except OverflowError:
            raise _Unfit(f"a number outside the date range: {raw!r}") from None
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(raw, str):
        text = raw.strip()
        if _DATE_ONLY.match(text):
            try:
                _dt.date.fromisoformat(text)
            except ValueError:
                raise _Unfit(f"not a date: {raw!r}") from None
            return text
        try:
            moment = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise _Unfit(f"not a date: {raw!r}") from None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=_dt.timezone.utc)
        return moment.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    raise _Unfit(f"not a date: {raw!r}")


def _references(raw: Any) -> list[dict[str, Any]]:
    items = raw if isinstance(raw, list) else [raw]
    refs = []
    for item in items:
        if _is_missing(item):
            continue
        if isinstance(item, str):
            refs.append({"id": item, "name": None})
        elif isinstance(item, dict) and isinstance(item.get("id"), str):
            name = item.get("name")
            refs.append({"id": item["id"], "name": name if isinstance(name, str) else None})
        else:
            raise _Unfit(f"not an object reference: {item!r}")
    return refs


def _string(raw: Any) -> str:
    if isinstance(raw, list):
        return ", ".join(str(item) for item in raw if not _is_missing(item))
    if isinstance(raw, dict):
        raise _Unfit(f"not text: {raw!r}")
    return str(raw)


def _passthrough(raw: Any) -> Any:
    """An unknown format: keep scalars and lists of scalars, drop anything nested."""
    if isinstance(raw, (str, int, float, bool)):
        return raw
    if isinstance(raw, list) and all(isinstance(i, (str, int, float, bool)) for i in raw):
        return raw
    return None


_HANDLERS = {
    "select": _select,
    "multi_select": _multi_select,
    "number": _number,
    "checkbox": _checkbox,
    "date": _date,
    **{fmt: _references for fmt in REFERENCE_FORMATS},
    **{fmt: _string for fmt in STRING_FORMATS},
}
