"""The ``anychart`` command.

Phase 0 commands:

``anychart --version``
    Print the version.
``anychart doctor``
    Check settings, reach the API, list the key's spaces and the write space.
``anychart demo [--out PATH] [--push --page ID [--space ID] [--block ID]]``
    Render the sample chart and optionally put it on a page.

Phase 1 commands (extraction):

``anychart spaces`` / ``anychart types [--space ID]``
    List the spaces the key can see, and a space's types.
``anychart props --type KEY [--space ID] [--sample N]``
    A type's properties: format, how often each is filled, sample values.
``anychart extract (--type KEY | --list ID [--view ID]) [--props A,B] [--limit N]``
    Objects as flat rows (``anychart.rows/1``); ``--format csv`` for a spreadsheet.

Phase 2 commands (stats):

``anychart stats (--type KEY | --list ID [--view ID] | --rows FILE) --group-by PROP [--agg ...]``
    Group rows and count or aggregate them (``anychart.stats/1``).

See ``docs/CLI.md`` for the output envelopes and exit codes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO

from anychart import __version__
from anychart.client import Client
from anychart.config import ENV_WRITE_SPACE, Settings, same_space
from anychart.errors import AnychartError, ConfigError
from anychart.extract import Source, describe_props, extract, resolve_type
from anychart.http import Transport
from anychart.output import FORMATS, emit, emit_error, envelope, info
from anychart.push import push_image
from anychart.render import QuickChartRenderer, Renderer, sample_chart_config
from anychart.stats import AGGREGATES, BUCKETS, DEFAULT_FALLBACK, ROW_COLUMNS, SORTS, check_options, compute

DEMO_FILENAME = "anychart-demo.png"


def resolve_output_path(out: str | None, default_name: str = DEMO_FILENAME) -> Path:
    """Where to write a PNG: a file path, or ``default_name`` inside a folder (default: cwd)."""
    out = (out or "").strip()
    if not out:
        return (Path.cwd() / default_name).resolve()
    path = Path(out).expanduser()
    if out.endswith(("/", os.sep)) or path.is_dir():
        return (path / default_name).resolve()
    return path.resolve()


# ------------------------------------------------------------------ parser


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--format",
        choices=FORMATS,
        default=argparse.SUPPRESS,
        help="output format (default: json)",
    )
    common.add_argument(
        "--base-url",
        default=argparse.SUPPRESS,
        help="Anytype API address; overrides ANYTYPE_API_BASE_URL",
    )

    parser = argparse.ArgumentParser(
        prog="anychart",
        description="Render charts from Anytype data and update them in place on Anytype pages.",
        parents=[common],
    )
    parser.add_argument("--version", action="version", version=f"anychart {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    commands.add_parser(
        "doctor",
        parents=[common],
        help="check settings and the connection to Anytype",
        description="Check settings, reach the API, and list the spaces this key can see.",
    )

    demo = commands.add_parser(
        "demo",
        parents=[common],
        help="render the sample chart, and optionally put it on a page",
        description=(
            "Render the sample bar chart to a PNG. With --push, upload it and update an "
            "image block on a page. Rendering uses QuickChart, which receives the chart data."
        ),
    )
    demo.add_argument("--out", help=f"PNG file or folder (default: ./{DEMO_FILENAME})")
    demo.add_argument("--title", help="chart title")
    demo.add_argument("--push", action="store_true", help="put the chart on --page")
    demo.add_argument("--page", help="id of the page to update")
    demo.add_argument(
        "--space", help=f"id of the page's space (default: {ENV_WRITE_SPACE})"
    )
    demo.add_argument(
        "--block",
        help="id of the image block to update (default: the page's first image block, "
        "or a new one if it has none)",
    )

    commands.add_parser(
        "spaces",
        parents=[common],
        help="list the spaces this key can see",
        description="List the spaces this key can see, marking the write space.",
    )

    types = commands.add_parser(
        "types",
        parents=[common],
        help="list a space's object types",
        description="List the object types of a space, with the keys other commands take.",
    )
    _space_option(types)

    props = commands.add_parser(
        "props",
        parents=[common],
        help="list a type's properties, how often each is filled, and sample values",
        description=(
            "List the properties of a type: key, name and format, whether the type declares "
            "it, how often it is filled in a sample of objects, and up to five sample values."
        ),
    )
    props.add_argument("--type", required=True, help="type key or name (see `anychart types`)")
    props.add_argument(
        "--sample", type=_positive_int, default=200, help="objects to sample (default: 200)"
    )
    _space_option(props)
    _out_option(props)

    ext = commands.add_parser(
        "extract",
        parents=[common],
        help="read objects as flat rows (anychart.rows/1)",
        description=(
            "Read the objects of a type, or the rows of a query or collection, as flat rows. "
            "Each property value becomes a plain value by its format; values that do not fit "
            "their format become null and are counted in meta.skipped."
        ),
    )
    _source_options(ext)
    ext.add_argument(
        "--props",
        help="comma-separated property keys or names to include (default: the type's "
        "properties, or every property the rows have)",
    )
    ext.add_argument("--limit", type=_positive_int, help="at most this many rows")
    ext.add_argument(
        "--no-resolve",
        action="store_true",
        help="don't look up the names of objects that relation properties point to",
    )
    _space_option(ext)
    _out_option(ext)

    stats = commands.add_parser(
        "stats",
        parents=[common],
        help="group objects and count or aggregate them (anychart.stats/1)",
        description=(
            "Group objects by a property and count them, or sum, average, or take the minimum "
            "or maximum of a number property per group. Reads from Anytype like `extract`, or "
            "from saved anychart.rows/1 output with --rows. Empty values go into the fallback "
            "group; an object with several values (multi_select, objects) counts in each."
        ),
    )
    _source_options(stats, rows=True)
    stats.add_argument("--group-by", required=True, metavar="PROP", help="property key or name to group by")
    stats.add_argument("--agg", choices=AGGREGATES, default="count", help="aggregate (default: count)")
    stats.add_argument("--value", metavar="PROP", help="the number property for sum, avg, min and max")
    stats.add_argument("--bucket", choices=BUCKETS, help="group dates by this period (default for dates: day)")
    stats.add_argument("--top", type=_positive_int, metavar="N", help="keep only the N largest groups")
    stats.add_argument(
        "--sort",
        choices=SORTS,
        help="order of groups: by value (desc, asc) or by label (default: label for dates, else desc)",
    )
    stats.add_argument(
        "--fallback", default=DEFAULT_FALLBACK, help=f"label for empty values (default: {DEFAULT_FALLBACK})"
    )
    stats.add_argument("--limit", type=_positive_int, help="read at most this many objects")
    _space_option(stats)
    _out_option(stats)
    return parser


def _source_options(sub: argparse.ArgumentParser, *, rows: bool = False) -> None:
    source = sub.add_mutually_exclusive_group(required=True)
    source.add_argument("--type", help="every object of this type (key or name)")
    source.add_argument("--list", metavar="ID", help="the rows of this query (set) or collection")
    if rows:
        source.add_argument(
            "--rows", metavar="FILE", help="saved anychart.rows/1 JSON (from `anychart extract`); - reads stdin"
        )
    sub.add_argument("--view", help="with --list: a stored view id, whose filters and sorts apply")


def _space_option(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--space", help=f"space id to read (default: {ENV_WRITE_SPACE})")


def _out_option(sub: argparse.ArgumentParser) -> None:
    sub.add_argument(
        "--out",
        metavar="PATH",
        help="save the output to this file, or into this folder with a name from the source "
        "(such as task.csv), instead of printing it; relative paths start from the current folder",
    )


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


# ---------------------------------------------------------------- commands


def run_spaces(client: Client) -> dict[str, Any]:
    configured = client.settings.write_space_id
    spaces = client.list_spaces()

    def is_write_space(space_id: str) -> bool:
        if configured:
            return same_space(space_id, configured)
        return len(spaces) == 1  # writes go to the key's only space

    rows = [
        {"id": s.get("id"), "name": s.get("name"), "write_space": is_write_space(s.get("id") or "")}
        for s in spaces
    ]
    return envelope("spaces", spaces=rows)


def run_types(args: argparse.Namespace, client: Client) -> dict[str, Any]:
    space_id = args.space or client.write_space()
    types = [{"key": t.get("key"), "name": t.get("name")} for t in client.list_types(space_id)]
    return envelope("types", space=space_id, types=types)


def run_props(args: argparse.Namespace, client: Client) -> dict[str, Any]:
    space_id = args.space or client.write_space()
    type_row = resolve_type(client, space_id, args.type)
    return describe_props(client, space_id, type_row, sample=args.sample)


def _source(args: argparse.Namespace, client: Client) -> Source:
    if args.view and not args.list:
        raise ConfigError("--view only applies with --list.")
    space_id = args.space or client.write_space()
    if args.type:
        type_row = resolve_type(client, space_id, args.type)
        return Source("type", space_id, key=type_row.get("key"), name=type_row.get("name"))
    return Source("list", space_id, id=args.list, view=args.view)


def run_extract(args: argparse.Namespace, client: Client, stderr: TextIO | None) -> dict[str, Any]:
    source = _source(args, client)
    props = [p.strip() for p in (args.props or "").split(",") if p.strip()] or None
    result = extract(client, source, props=props, limit=args.limit, resolve=not args.no_resolve)
    meta = result["meta"]
    info(f"Read {meta['count']} row(s) from {source.kind} {source.key or source.id}.", stderr)
    if meta["truncated"]:
        info(f"  stopped at --limit {meta['limit']}; there are more", stderr)
    if meta["skipped"]:
        info(f"  {meta['skipped']} value(s) did not fit their property's format (see meta.skipped_values)", stderr)
    for warning in meta["warnings"]:
        info(f"  warning: {warning}", stderr)
    return result


def run_stats(
    args: argparse.Namespace, client: Client, stdin: TextIO | None, stderr: TextIO | None
) -> dict[str, Any]:
    check_options(agg=args.agg, value=args.value, bucket=args.bucket, sort=args.sort, top=args.top)
    if args.rows:
        if args.space or args.limit or args.view:
            raise ConfigError("--space, --limit and --view don't apply with --rows.")
        rows_doc = _read_rows(args.rows, stdin)
    else:
        source = _source(args, client)
        # Only read the properties the stats need.
        wanted = [p for p in (args.group_by, args.value) if p and p not in ROW_COLUMNS]
        rows_doc = extract(client, source, props=wanted or None, limit=args.limit)
    result = compute(
        rows_doc,
        group_by=args.group_by,
        agg=args.agg,
        value=args.value,
        bucket=args.bucket,
        top=args.top,
        sort=args.sort,
        fallback=args.fallback,
    )
    meta = result["meta"]
    info(
        f"Grouped {meta['total_objects']} object(s) into {len(result['labels'])} group(s) "
        f"by {meta['group_by']['key']} ({meta['agg']}).",
        stderr,
    )
    if meta["skipped"]:
        info(f"  {meta['skipped']} object(s) had no {meta['value']['key']} and were left out", stderr)
    if meta["dropped_groups"]:
        info(f"  --top dropped {meta['dropped_groups']} smaller group(s)", stderr)
    for warning in (rows_doc.get("meta") or {}).get("warnings") or []:
        info(f"  warning: {warning}", stderr)
    for warning in meta["warnings"]:
        info(f"  warning: {warning}", stderr)
    return result


def _read_rows(path: str, stdin: TextIO | None) -> dict[str, Any]:
    try:
        if path == "-":
            text = (stdin or sys.stdin).read()
        else:
            text = Path(path).expanduser().read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"Could not read {path}: {error.strerror or error}.") from None
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ConfigError(f"{path} is not JSON: {error.msg} (line {error.lineno}).") from None
    if not isinstance(document, dict):
        raise ConfigError(f"{path} is not an anychart.rows/1 document.")
    return document


def run_doctor(client: Client) -> tuple[dict[str, Any], AnychartError | None]:
    """Run every check; returns the result and the first failure, if any."""
    settings = client.settings
    checks: list[dict[str, str]] = []
    failure: AnychartError | None = None
    server: dict[str, Any] | None = None
    spaces: list[dict[str, Any]] | None = None

    def record(name: str, status: str, detail: str) -> None:
        checks.append({"check": name, "status": status, "detail": detail})

    if settings.has_key:
        record("api key", "ok", "ANYTYPE_API_KEY is set")
    else:
        failure = ConfigError("No API key: set ANYTYPE_API_KEY.")
        record("api key", "fail", failure.message)

    if failure is None:
        try:
            who = client.whoami()
            grant = who.get("grant") or {}
            server = {
                "api_version": (who.get("api") or {}).get("version"),
                "key_status": who.get("key_status"),
                "restricted": grant.get("restricted"),
                "all_spaces": grant.get("all_spaces"),
                "permission": grant.get("permission"),
            }
            record(
                "connection",
                "ok",
                f"reached {settings.base_url} (API {server['api_version'] or 'unknown'})",
            )
        except AnychartError as error:
            failure = error
            record("connection", "fail", error.message)

    if failure is None:
        try:
            spaces = [{"id": s.get("id"), "name": s.get("name")} for s in client.list_spaces()]
            record("spaces", "ok" if spaces else "warn", f"the key can see {len(spaces)} space(s)")
        except AnychartError as error:
            failure = error
            record("spaces", "fail", error.message)

    write_space: dict[str, Any] = {"id": settings.write_space_id, "source": None, "visible": None}
    if settings.write_space_id:
        write_space["source"] = "configured"
        if spaces is not None:
            match = next((s for s in spaces if same_space(s["id"] or "", settings.write_space_id)), None)
            write_space["visible"] = match is not None
            write_space["name"] = match["name"] if match else None
            if match:
                record("write space", "ok", f"writes go to {match['name']!r} only")
            else:
                record(
                    "write space",
                    "warn",
                    f"{ENV_WRITE_SPACE} is set, but this key cannot see that space",
                )
    elif spaces is not None and len(spaces) == 1:
        write_space.update(id=spaces[0]["id"], name=spaces[0]["name"], source="only-space", visible=True)
        record("write space", "ok", f"not set; writes go to the key's only space, {spaces[0]['name']!r}")
    elif spaces is not None:
        record("write space", "warn", f"not set; writes are refused until {ENV_WRITE_SPACE} is set")

    result = envelope(
        "doctor",
        ok=failure is None,
        anychart_version=__version__,
        base_url=settings.base_url,
        api_version=settings.api_version,
        checks=checks,
        server=server,
        spaces=spaces,
        write_space=write_space,
    )
    return result, failure


def run_demo(
    args: argparse.Namespace, client: Client, renderer: Renderer, stderr: TextIO | None
) -> dict[str, Any]:
    if args.push and not args.page:
        raise ConfigError("--push needs --page, the id of the page to update.")
    if (args.page or args.block or args.space) and not args.push:
        raise ConfigError("--page, --space and --block only apply with --push.")

    output_path = resolve_output_path(args.out)
    info(f"Rendering the demo chart with {renderer.name}...", stderr)
    png = renderer.render(sample_chart_config(args.title))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(png)
    info(f"  saved {output_path}", stderr)

    push = None
    if args.push:
        space_id = args.space or client.write_space()
        info(f"Pushing to page {args.page} in space {space_id}...", stderr)
        push = push_image(client, space_id, args.page, output_path, block_id=args.block).to_dict()
        info(f"  {push['action']} the image block and confirmed it on the page", stderr)
        for warning in push["warnings"]:
            info(f"  warning: {warning.get('message', warning)}", stderr)

    return envelope(
        "demo",
        renderer=renderer.name,
        image={"path": str(output_path), "bytes": len(png)},
        push=push,
    )


def emit_result(
    result: dict[str, Any], args: argparse.Namespace, fmt: str, stdout: TextIO | None, stderr: TextIO | None
) -> None:
    """Print the result, or save it with ``--out``."""
    out = getattr(args, "out", None)
    if not out or args.command == "demo":
        emit(result, fmt, stdout)
        return
    extension = {"json": "json", "csv": "csv", "table": "txt"}[fmt]
    path = resolve_output_path(out, f"{_output_stem(result)}.{extension}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        emit(result, fmt, stream)
    count = len(result.get("rows") or result.get("properties") or result.get("groups") or [])
    noun = "row(s)" if "rows" in result else "group(s)" if "groups" in result else "property(ies)"
    info(f"Saved {count} {noun} as {fmt} to {path}", stderr)


def _output_stem(result: dict[str, Any]) -> str:
    """A file name for a result: the type key, or the list id's last six characters."""
    source = result.get("source") or {}
    if result.get("schema") == "anychart.props/1":
        return f"{(result.get('type') or {}).get('key') or 'type'}-props"
    if result.get("schema") == "anychart.stats/1":
        meta = result.get("meta") or {}
        source = meta.get("source") or {}
        stem = source.get("type") or f"{source.get('kind') or 'rows'}-{str(source.get('id') or '')[-6:]}".rstrip("-")
        return f"{stem}-by-{(meta.get('group_by') or {}).get('key') or 'group'}"
    if source.get("kind") == "type":
        return str(source.get("type") or "rows")
    return f"{source.get('kind') or 'list'}-{str(source.get('id') or '')[-6:]}"


# -------------------------------------------------------------------- main


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    transport: Transport | None = None,
    renderer: Renderer | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run the command line and return the exit code (see :mod:`anychart.errors`)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    fmt = getattr(args, "format", "json")
    if not args.command:
        parser.print_help(stderr or sys.stderr)
        return 2

    try:
        settings = Settings.from_env(env, base_url=getattr(args, "base_url", None))
        client = Client(settings, transport)
        if args.command == "doctor":
            result, failure = run_doctor(client)
            emit(result, fmt, stdout)
            if failure:
                info(f"anychart: doctor: {failure.message}", stderr)
                if failure.hint:
                    info(f"  hint: {failure.hint}", stderr)
                return failure.exit_code
            return 0
        if args.command == "demo":
            emit(run_demo(args, client, renderer or QuickChartRenderer(), stderr), fmt, stdout)
            return 0
        if args.command == "spaces":
            emit(run_spaces(client), fmt, stdout)
            return 0
        if args.command == "types":
            emit(run_types(args, client), fmt, stdout)
            return 0
        if args.command == "props":
            emit_result(run_props(args, client), args, fmt, stdout, stderr)
            return 0
        if args.command == "extract":
            emit_result(run_extract(args, client, stderr), args, fmt, stdout, stderr)
            return 0
        if args.command == "stats":
            emit_result(run_stats(args, client, stdin, stderr), args, fmt, stdout, stderr)
            return 0
        parser.error(f"unknown command {args.command!r}")
    except AnychartError as error:
        emit_error(error, fmt, stdout, stderr)
        return error.exit_code
    except KeyboardInterrupt:
        info("anychart: interrupted", stderr)
        return 130
    except Exception as error:  # noqa: BLE001 - last resort, keep the contract
        unexpected = AnychartError(f"Unexpected error: {type(error).__name__}: {error}")
        emit_error(unexpected, fmt, stdout, stderr)
        return unexpected.exit_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
