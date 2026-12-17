"""Read objects out of a space as flat rows: the ``anychart.rows/1`` standard.

A *source* is either every object of one type, or the rows of a query (set) or
collection, optionally through one of its stored views. Values are flattened
by :mod:`anychart.normalise`, using the property formats the space reports.

Notes from the clair-anybot probe round (``notes/2026-11-25-probe-round.md``):

* Property values only come back for the keys named in ``fields``. If the rows
  still come back without values (H3), each object is read on its own instead.
* Stored values are not type-checked; values that do not fit their format are
  counted in ``meta.skipped`` rather than kept.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from anychart.client import Client
from anychart.errors import AnychartError, ApiError, ConfigError
from anychart.normalise import REFERENCE_FORMATS, normalise

# Bookkeeping properties nobody charts, left out of the default columns.
# Name them with --props to get them anyway.
HIDDEN_BY_DEFAULT = frozenset(
    {
        "backlinks",
        "links",
        "mentions",
        "creator",
        "last_modified_by",
        "last_opened_date",
        "added_date",
        "featured_properties",
        "source_object",
    }
)
# Row members, so never property columns.
RESERVED = frozenset({"id", "name", "type"})
MAX_SKIPPED_LISTED = 100
MAX_NAME_LOOKUPS = 200
# What an API property key looks like (stored keys such as createdDate do not).
_API_KEY = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")
# A field the server refused, from an issue path such as "/fields/3".
_FIELD_ISSUE = re.compile(r"^/fields/(\d+)$")


# ----------------------------------------------------------------- catalogue


@dataclass
class Catalogue:
    """The space's properties, by API key, with a lookup by display name."""

    by_key: dict[str, dict[str, Any]]
    by_name: dict[str, str]

    @classmethod
    def load(cls, client: Client, space_id: str) -> Catalogue:
        by_key: dict[str, dict[str, Any]] = {}
        names: dict[str, list[str]] = {}
        for prop in client.list_properties(space_id):
            key = prop.get("key")
            if not isinstance(key, str) or not key:
                continue
            by_key[key] = {"key": key, "name": prop.get("name") or key, "format": prop.get("format")}
            names.setdefault((prop.get("name") or "").strip(), []).append(key)
        by_name = {name: keys[0] for name, keys in names.items() if name and len(keys) == 1}
        return cls(by_key, by_name)

    def key_for(self, term: str, legend: dict[str, str] | None = None) -> str | None:
        """The API key a key, display name or AnyBlock spelling names, if any."""
        if term in self.by_key:
            return term
        if legend and legend.get(term) in self.by_key:
            return legend[term]
        return self.by_name.get(term.strip())

    def column(self, key: str) -> dict[str, Any]:
        return dict(self.by_key.get(key) or {"key": key, "name": key, "format": None})

    def format_of(self, key: str) -> str | None:
        return (self.by_key.get(key) or {}).get("format")


# ------------------------------------------------------------------- sources


@dataclass
class Source:
    kind: str  # "type", "query" or "collection"
    space: str
    key: str | None = None  # the type key, for kind "type"
    id: str | None = None  # the query or collection id
    view: str | None = None
    name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"kind": self.kind, "space": self.space}
        if self.kind == "type":
            data["type"] = self.key
        else:
            data["id"] = self.id
            data["view"] = self.view
        data["name"] = self.name
        return data


def resolve_type(client: Client, space_id: str, term: str) -> dict[str, Any]:
    """Find a type by key, or by name (case ignored). Raises ConfigError naming the choices."""
    types = client.list_types(space_id)
    for row in types:
        if row.get("key") == term:
            return row
    folded = term.strip().casefold()
    matches = [row for row in types if (row.get("name") or "").strip().casefold() == folded]
    if len(matches) == 1:
        return matches[0]
    choices = ", ".join(f"{t.get('key')} ({t.get('name')})" for t in types[:40])
    raise ConfigError(
        f"No type {term!r} in this space."
        if not matches
        else f"{len(matches)} types are named {term!r}; give the key instead.",
        hint=f"Types: {choices}" if choices else "Run `anychart types` to list them.",
    )


def type_property_keys(client: Client, space_id: str, type_key: str, catalogue: Catalogue) -> tuple[list[str], list[str]]:
    """The API keys a type declares, in its order, and any warnings."""
    try:
        document = client.get_type(space_id, type_key)
    except ApiError as error:
        return [], [f"could not read type {type_key!r}, so its declared properties are unknown: {error.message}"]
    settings = document.get("type_settings") or {}
    legend = document.get("property_internal_keys") or {}
    keys: list[str] = []
    unknown: list[str] = []
    for entry in settings.get("property_definitions") or []:
        if not isinstance(entry, dict):
            continue
        key = None
        for term in (entry.get("internal_key"), entry.get("property"), entry.get("name")):
            if isinstance(term, str) and term:
                key = catalogue.key_for(term, legend)
                if key:
                    break
        spelling = entry.get("property")
        if not key and isinstance(spelling, str) and _API_KEY.match(spelling):
            # Declared by the type but missing from the space's property list
            # (hidden properties such as file_mime_type): trust the definition.
            key = spelling
            catalogue.by_key[key] = {"key": key, "name": entry.get("name") or key, "format": entry.get("format")}
        if key and key not in keys:
            keys.append(key)
        elif not key:
            unknown.append(str(spelling or entry.get("name")))
    warnings = []
    if unknown:
        warnings.append(
            f"type {type_key!r} declares properties the property list does not name: {', '.join(unknown)}"
        )
    return keys, warnings


# --------------------------------------------------------------------- fetch


@dataclass
class Fetched:
    rows: list[dict[str, Any]]
    truncated: bool = False
    fallback: str | None = None
    warnings: list[str] = field(default_factory=list)


def fetch(
    client: Client, source: Source, fields: list[str], catalogue: Catalogue, *, limit: int | None
) -> Fetched:
    """Fetch raw object rows (``{id, name, type, properties}``) from a source."""
    result = Fetched([])
    try:
        _fetch_rows(client, source, fields, result, limit)
    except ApiError as error:
        refused = _refused_fields(error, fields)
        if not refused:
            raise
        # The server only accepts the keys the source's objects can have (for a
        # type search, the type's own properties). Drop the ones it named, once.
        fields = [f for f in fields if f not in refused]
        result = Fetched([], warnings=[f"left out properties this source does not have: {', '.join(refused)}"])
        _fetch_rows(client, source, fields, result, limit)

    if fields and result.rows and not any(row.get("properties") for row in result.rows):
        # H3: the list answered without values. Read each object instead.
        _fill_from_objects(client, source.space, result.rows, fields, catalogue)
        result.fallback = "get-object"
        result.warnings.append(
            f"the list returned no property values, so each object was read on its own "
            f"({len(result.rows)} requests)"
        )
    return result


def _fetch_rows(client: Client, source: Source, fields: list[str], result: Fetched, limit: int | None) -> None:
    if source.kind == "type":
        _collect(client.search_pages(source.space, {"type": source.key, "fields": fields}), result, limit)
    else:
        _fetch_list(client, source, fields, result, limit)


def _refused_fields(error: ApiError, fields: list[str]) -> list[str]:
    """The fields a 400 names as unknown property keys, if that is all it complains about."""
    if error.status != 400 or not error.issues:
        return []
    refused = []
    for issue in error.issues:
        match = _FIELD_ISSUE.match(str(issue.get("path") or ""))
        if not match or int(match.group(1)) >= len(fields):
            return []
        refused.append(fields[int(match.group(1))])
    return refused


def _fetch_list(client: Client, source: Source, fields: list[str], result: Fetched, limit: int | None) -> None:
    kinds = [source.kind] if source.kind in ("query", "collection") else ["query", "collection"]
    last_error: ApiError | None = None
    for kind in kinds:
        route = "queries" if kind == "query" else "collections"
        path = f"/v2/spaces/{quote(source.space, safe='')}/{route}/{quote(source.id or '', safe='')}/objects"
        try:
            pages = client.list_pages(path, fields=fields or None, view=source.view)
            _collect(pages, result, limit)
        except ApiError as error:
            if error.status in (400, 404) and kind != kinds[-1] and not result.rows:
                last_error = error
                continue
            raise
        source.kind = kind
        return
    if last_error:  # pragma: no cover - the loop re-raises on the last kind
        raise last_error


def _collect(pages: Any, result: Fetched, limit: int | None) -> None:
    for page in pages:
        for warning in page.get("warnings") or []:
            result.warnings.append(warning.get("message", str(warning)) if isinstance(warning, dict) else str(warning))
        for row in page.get("data") or []:
            if limit is not None and len(result.rows) >= limit:
                result.truncated = True
                return
            if isinstance(row, dict):
                result.rows.append(row)


def _fill_from_objects(
    client: Client, space_id: str, rows: list[dict[str, Any]], fields: list[str], catalogue: Catalogue
) -> None:
    wanted = set(fields)
    for row in rows:
        document = client.get_object(space_id, row["id"], include="properties").data or {}
        legend = document.get("property_internal_keys") or {}
        values = {}
        for term, value in (document.get("properties") or {}).items():
            key = catalogue.key_for(term, legend)
            if key in wanted:
                values[key] = value
        row["properties"] = values


# --------------------------------------------------------------------- rows


def choose_fields(
    client: Client,
    source: Source,
    catalogue: Catalogue,
    explicit: list[str] | None,
) -> tuple[list[str], list[str] | None, list[str]]:
    """Return (fields to request, fixed columns or None to use what comes back, warnings)."""
    if explicit:
        keys = []
        for term in explicit:
            key = catalogue.key_for(term)
            if not key:
                raise ConfigError(
                    f"No property {term!r} in this space.",
                    hint="Run `anychart props --type <key>` to list a type's properties.",
                )
            if key not in RESERVED and key not in keys:
                keys.append(key)
        return keys, keys, []
    if source.kind == "type":
        declared, warnings = type_property_keys(client, source.space, source.key or "", catalogue)
        columns = [k for k in declared if k not in RESERVED and k not in HIDDEN_BY_DEFAULT]
        if columns:
            return columns, columns, warnings
        return _all_keys(catalogue), None, warnings
    return _all_keys(catalogue), None, []


def _all_keys(catalogue: Catalogue) -> list[str]:
    return [k for k in catalogue.by_key if k not in RESERVED and k not in HIDDEN_BY_DEFAULT]


def seen_columns(rows: list[dict[str, Any]], catalogue: Catalogue) -> list[str]:
    seen = set()
    for row in rows:
        seen.update(k for k, v in (row.get("properties") or {}).items() if v not in (None, "", []))
    order = list(catalogue.by_key)
    return sorted(
        (k for k in seen if k not in RESERVED and k not in HIDDEN_BY_DEFAULT),
        key=lambda k: (order.index(k) if k in order else len(order), k),
    )


def build_rows(
    raw_rows: list[dict[str, Any]], columns: list[str], catalogue: Catalogue
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Flatten rows; returns (rows, skipped values)."""
    rows, skipped = [], []
    for raw in raw_rows:
        properties = raw.get("properties") or {}
        row: dict[str, Any] = {"id": raw.get("id"), "name": raw.get("name"), "type": raw.get("type")}
        for key in columns:
            result = normalise(catalogue.format_of(key), properties.get(key))
            row[key] = result.value
            if result.skipped:
                skipped.append({"id": raw.get("id"), "key": key, "value": properties.get(key), "reason": result.reason})
        rows.append(row)
    return rows, skipped


def resolve_names(
    client: Client, space_id: str, rows: list[dict[str, Any]], columns: list[str], catalogue: Catalogue
) -> int:
    """Fill in the names of referenced objects. Returns how many stayed unnamed."""
    ref_columns = [k for k in columns if catalogue.format_of(k) in REFERENCE_FORMATS]
    if not ref_columns:
        return 0
    known = {row["id"]: row.get("name") for row in rows if row.get("id")}
    refs = [ref for row in rows for k in ref_columns for ref in (row.get(k) or [])]
    missing = [r["id"] for r in refs if not r.get("name") and r["id"] not in known]
    for object_id in list(dict.fromkeys(missing))[:MAX_NAME_LOOKUPS]:
        try:
            document = client.get_object(space_id, object_id, include="properties").data or {}
        except AnychartError:
            known[object_id] = None
            continue
        known[object_id] = _document_name(document)
    unnamed = 0
    for ref in refs:
        if not ref.get("name"):
            ref["name"] = known.get(ref["id"])
        if not ref.get("name"):
            unnamed += 1
    return unnamed


def _document_name(document: dict[str, Any]) -> str | None:
    name = document.get("name")
    if not isinstance(name, str):
        name = (document.get("properties") or {}).get("Name")
    return name if isinstance(name, str) and name else None


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ commands


def extract(
    client: Client,
    source: Source,
    *,
    props: list[str] | None = None,
    limit: int | None = None,
    resolve: bool = True,
) -> dict[str, Any]:
    """The ``anychart.rows/1`` result for a source."""
    fetched_at = now_iso()
    catalogue = Catalogue.load(client, source.space)
    fields, columns, warnings = choose_fields(client, source, catalogue, props)
    fetched = fetch(client, source, fields, catalogue, limit=limit)
    if columns is None:
        columns = seen_columns(fetched.rows, catalogue)
    rows, skipped = build_rows(fetched.rows, columns, catalogue)
    unnamed = resolve_names(client, source.space, rows, columns, catalogue) if resolve else None
    return {
        "schema": "anychart.rows/1",
        "source": source.to_dict(),
        "fetched_at": fetched_at,
        "columns": [catalogue.column(k) for k in columns],
        "rows": rows,
        "meta": {
            "count": len(rows),
            "limit": limit,
            "truncated": fetched.truncated,
            "skipped": len(skipped),
            "skipped_values": skipped[:MAX_SKIPPED_LISTED],
            "unnamed_references": unnamed,
            "fallback": fetched.fallback,
            "warnings": warnings + fetched.warnings,
        },
    }


def describe_props(client: Client, space_id: str, type_row: dict[str, Any], *, sample: int) -> dict[str, Any]:
    """The ``anychart.props/1`` result: a type's properties, how often each is filled, and samples."""
    catalogue = Catalogue.load(client, space_id)
    type_key = type_row.get("key") or ""
    declared, warnings = type_property_keys(client, space_id, type_key, catalogue)
    source = Source("type", space_id, key=type_key, name=type_row.get("name"))
    # A type search only accepts the type's own keys as fields.
    fields = [k for k in declared if k not in RESERVED] or [k for k in catalogue.by_key if k not in RESERVED]
    fetched = fetch(client, source, fields, catalogue, limit=sample)
    keys = [k for k in declared if k not in RESERVED]
    keys += [k for k in seen_columns(fetched.rows, catalogue) if k not in keys]
    total = len(fetched.rows)
    properties = []
    for key in keys:
        fmt = catalogue.format_of(key)
        filled = skipped = 0
        samples: list[Any] = []
        for row in fetched.rows:
            result = normalise(fmt, (row.get("properties") or {}).get(key))
            skipped += result.skipped
            if result.value is None:
                continue
            filled += 1
            for value in result.value if isinstance(result.value, list) else [result.value]:
                shown = value.get("name") or value.get("id") if isinstance(value, dict) else value
                if shown not in samples and len(samples) < 5:
                    samples.append(shown)
        properties.append(
            {
                **catalogue.column(key),
                "declared": key in declared,
                "filled": filled,
                "fill_rate": round(filled / total, 3) if total else None,
                "skipped": skipped,
                "samples": samples,
            }
        )
    return {
        "schema": "anychart.props/1",
        "space": space_id,
        "type": {"key": type_key, "name": type_row.get("name")},
        "sampled": total,
        "truncated": fetched.truncated,
        "properties": properties,
        "warnings": warnings + fetched.warnings,
    }
