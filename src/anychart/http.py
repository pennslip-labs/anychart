"""Minimal HTTP plumbing on the standard library.

Every outbound request goes through a *transport*: a callable that takes an
:class:`HttpRequest` and returns an :class:`HttpResponse`. Production code uses
:func:`urllib_transport`; tests pass a fake, so nothing needs a live server.
"""

from __future__ import annotations

import json
import mimetypes
import socket
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

DEFAULT_TIMEOUT = 30.0


@dataclass
class HttpRequest:
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes | None = None
    timeout: float = DEFAULT_TIMEOUT


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""

    def header(self, name: str) -> str | None:
        name = name.lower()
        for key, value in self.headers.items():
            if key.lower() == name:
                return value
        return None

    def json(self) -> Any:
        if not self.body:
            return None
        return json.loads(self.body.decode("utf-8"))


Transport = Callable[[HttpRequest], HttpResponse]


class TransportError(Exception):
    """The request never got an HTTP response (refused, timed out, DNS failure)."""


def urllib_transport(request: HttpRequest) -> HttpResponse:
    """Send a request with ``urllib``. HTTP error statuses are returned, not raised."""
    req = urllib.request.Request(
        request.url, data=request.body, headers=request.headers, method=request.method
    )
    try:
        with urllib.request.urlopen(req, timeout=request.timeout) as resp:
            return HttpResponse(resp.status, dict(resp.headers.items()), resp.read())
    except urllib.error.HTTPError as error:
        return HttpResponse(error.code, dict(error.headers.items()), error.read())
    except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise TransportError(str(reason)) from error


def encode_multipart(
    field_name: str, filename: str, content: bytes, content_type: str | None = None
) -> tuple[bytes, str]:
    """Encode one file as ``multipart/form-data``; returns ``(body, content_type_header)``."""
    boundary = f"anychart-{uuid.uuid4().hex}"
    file_type = (
        content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    )
    safe_name = filename.replace("\\", "_").replace('"', "_").replace("\r", "").replace("\n", "")
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field_name}"; filename="{safe_name}"\r\n'
        f"Content-Type: {file_type}\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("ascii")
    return head + content + tail, f"multipart/form-data; boundary={boundary}"
