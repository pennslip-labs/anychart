"""The ``anychart`` command.

Phase 0 commands:

``anychart --version``
    Print the version.
``anychart doctor``
    Check settings, reach the API, list the key's spaces and the write space.
``anychart demo [--out PATH] [--push --page ID [--space ID] [--block ID]]``
    Render the sample chart and optionally put it on a page.

See ``docs/CLI.md`` for the output envelopes and exit codes.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO

from anychart import __version__
from anychart.client import Client
from anychart.config import ENV_WRITE_SPACE, Settings, same_space
from anychart.errors import AnychartError, ConfigError
from anychart.http import Transport
from anychart.output import FORMATS, emit, emit_error, envelope, info
from anychart.push import push_image
from anychart.render import QuickChartRenderer, Renderer, sample_chart_config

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
    return parser


# ---------------------------------------------------------------- commands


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


# -------------------------------------------------------------------- main


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    transport: Transport | None = None,
    renderer: Renderer | None = None,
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
