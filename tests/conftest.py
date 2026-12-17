"""A fake Anytype API, so tests never need a live server.

``FakeAnytype`` is a transport: it records every request and answers from
routes registered with :meth:`FakeAnytype.on`, in registration order, with the
first matching route winning. A route's answer may be a callable taking the
request.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pytest

from anychart.config import Settings
from anychart.http import HttpRequest, HttpResponse, TransportError

BASE = "http://anytype.test"
KEY = "test-key-never-printed"
SPACE_FULL = "bafyreiabcdefghijklmnopqrstuvwxyzlr5sfu.17lnep2udt5yl"
SPACE = "lr5sfu"
PAGE = "bafyreipage"
PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-data"


@dataclass
class Route:
    method: str
    pattern: re.Pattern
    answer: Any
    status: int
    headers: dict[str, str]
    times: int | None


class FakeAnytype:
    def __init__(self) -> None:
        self.routes: list[Route] = []
        self.requests: list[HttpRequest] = []

    def on(
        self,
        method: str,
        path_regex: str,
        answer: Any = None,
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
        times: int | None = None,
    ) -> "FakeAnytype":
        self.routes.append(
            Route(method.upper(), re.compile(path_regex + r"$"), answer, status, headers or {}, times)
        )
        return self

    def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        path = urllib.parse.urlsplit(request.url).path
        for route in self.routes:
            if route.method != request.method or not route.pattern.match(path):
                continue
            if route.times is not None:
                if route.times == 0:
                    continue
                route.times -= 1
            answer = route.answer(request) if callable(route.answer) else route.answer
            if isinstance(answer, HttpResponse):
                return answer
            if isinstance(answer, Exception):
                raise answer
            body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            return HttpResponse(route.status, dict(route.headers), body)
        return HttpResponse(404, {}, json.dumps({"status": 404, "code": "not_found", "message": f"no fake route for {request.method} {path}", "issues": []}).encode())

    def replay(self, folder: "Path") -> "FakeAnytype":
        """Answer from responses saved with ``ANYCHART_RECORD_DIR``, oldest first.

        Each saved file becomes a route for its exact method and path; a path
        recorded more than once answers with each saved body in turn, then keeps
        the last one.
        """
        by_route: dict[tuple[str, str], list[dict]] = {}
        for file in sorted(Path(folder).glob("*.json")):
            saved = json.loads(file.read_text())
            by_route.setdefault((saved["method"], saved["path"]), []).append(saved)
        for (method, path), saves in by_route.items():
            for index, saved in enumerate(saves):
                last = index == len(saves) - 1
                self.on(method, re.escape(path), saved["body"], status=saved["status"], times=None if last else 1)
        return self

    # helpers for assertions
    def calls(self, method: str | None = None, contains: str = "") -> list[HttpRequest]:
        return [
            r
            for r in self.requests
            if (method is None or r.method == method) and contains in r.url
        ]

    @staticmethod
    def query(request: HttpRequest) -> dict[str, list[str]]:
        return urllib.parse.parse_qs(urllib.parse.urlsplit(request.url).query)

    @staticmethod
    def json_body(request: HttpRequest) -> Any:
        return json.loads(request.body.decode()) if request.body else None


def unreachable(_request: HttpRequest) -> HttpResponse:
    raise TransportError("[Errno 111] Connection refused")


@pytest.fixture
def fake() -> FakeAnytype:
    return FakeAnytype()


@pytest.fixture
def env() -> dict[str, str]:
    return {
        "ANYTYPE_API_KEY": KEY,
        "ANYTYPE_API_BASE_URL": BASE,
        "ANYTYPE_WRITE_SPACE_ID": SPACE_FULL,
    }


@pytest.fixture
def settings(env: dict[str, str]) -> Settings:
    return Settings.from_env(env)


def spaces_page(*spaces: tuple[str, str], has_more: bool = False, offset: int = 0, total: int | None = None) -> dict:
    data = [{"id": i, "name": n} for i, n in spaces]
    return {
        "data": data,
        "total": len(data) if total is None else total,
        "offset": offset,
        "limit": 100,
        "has_more": has_more,
        "has_not_granted_spaces": False,
    }


def page_document(blocks: list[dict], page_id: str = PAGE, etag: str = "etag-1") -> dict:
    return {"id": page_id, "type": "page", "blocks": blocks, "etag": etag}


class FakeRenderer:
    name = "fake"

    def __init__(self, png: bytes = PNG) -> None:
        self.png = png
        self.configs: list[dict] = []

    def render(self, config: dict, **_: Any) -> bytes:
        self.configs.append(config)
        return self.png


Answer = Callable[[HttpRequest], Any]
