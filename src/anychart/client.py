"""Client for the local Anytype API (``/v2``), on the standard library.

``/v2`` is the API the app documents (``GET /docs/openapi.json`` serves only
``/v2``); every route anychart needs is there. Notes from probing it:

* Space ids come back compact (six characters) unless ``?ids=full`` is asked
  for, and either spelling is accepted back. :func:`anychart.config.same_space`
  compares them.
* List parameters must be sent as ``fields=a,b``: the server silently ignores
  the ``fields[]=a`` form some clients send. :meth:`Client.request` joins lists
  with commas.
* Lists answer ``{data, total, offset, limit, has_more}``.
* Writes can succeed with ``warnings``; callers should surface them.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from anychart import __version__
from anychart.config import ENV_WRITE_SPACE, Settings, same_space
from anychart.errors import ApiError, WriteRefused
from anychart.http import (
    HttpRequest,
    HttpResponse,
    Transport,
    TransportError,
    encode_multipart,
    urllib_transport,
)

API_PREFIX = "/v2"
_SPACE_PATH = re.compile(r"^/v2/spaces/([^/?]+)")
# POST routes that only read, so the write-space guard does not apply to them.
_READ_ONLY_POSTS = (
    re.compile(r"^/v2/search$"),
    re.compile(r"^/v2/spaces/[^/]+/search(/stream)?$"),
    re.compile(r"^/v2/validate$"),
)
PORT_HINT = (
    "The desktop app serves the API on port 31009 and anytype-cli on 31012, and a "
    "key only works on the one it was made for (a bot key gets 401 from the desktop app). "
    "Check ANYTYPE_API_BASE_URL."
)


@dataclass
class ApiResponse:
    status: int
    data: Any
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def etag(self) -> str | None:
        for key, value in self.headers.items():
            if key.lower() == "etag":
                return value
        if isinstance(self.data, dict) and isinstance(self.data.get("etag"), str):
            return self.data["etag"]
        return None

    @property
    def warnings(self) -> list[dict[str, Any]]:
        if isinstance(self.data, dict) and isinstance(self.data.get("warnings"), list):
            return self.data["warnings"]
        return []


def encode_params(params: dict[str, Any] | None) -> str:
    """Encode query parameters. Lists become ``a,b``; ``None`` values are dropped."""
    if not params:
        return ""
    pairs = []
    for key, value in params.items():
        if value is None:
            continue
        if isinstance(value, bool):
            value = "true" if value else "false"
        elif isinstance(value, (list, tuple)):
            value = ",".join(str(item) for item in value)
        pairs.append((key, str(value)))
    return urllib.parse.urlencode(pairs)


class Client:
    """Talks to one Anytype API endpoint with one key.

    Every request other than a read is checked by the write-space guard before
    it is sent, so no caller can skip it.
    """

    def __init__(
        self,
        settings: Settings,
        transport: Transport | None = None,
        *,
        timeout: float = 30.0,
    ) -> None:
        self.settings = settings
        self.transport = transport or urllib_transport
        self.timeout = timeout
        self._sole_space: str | None = None

    # ------------------------------------------------------------------ core

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        body: bytes | None = None,
        content_type: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> ApiResponse:
        method = method.upper()
        if not path.startswith("/"):
            path = "/" + path
        if method != "GET":
            self.check_write(method, path)

        query = encode_params(params)
        url = f"{self.settings.base_url}{path}" + (f"?{query}" if query else "")
        request_headers = {
            "Authorization": f"Bearer {self.settings.require_key()}",
            "Anytype-Version": self.settings.api_version,
            "Accept": "application/json",
            "User-Agent": f"anychart/{__version__}",
        }
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            content_type = "application/json"
        if content_type:
            request_headers["Content-Type"] = content_type
        request_headers.update(headers or {})

        try:
            raw = self.transport(
                HttpRequest(method, url, request_headers, body, self.timeout)
            )
        except TransportError as error:
            raise ApiError(
                f"Could not reach the Anytype API at {self.settings.base_url}: {error}",
                method=method,
                path=path,
                hint="Is the Anytype desktop app or `anytype serve` running? " + PORT_HINT,
            ) from error

        data = _decode(raw)
        self._record(method, path, query, raw.status, data)
        if raw.status >= 400:
            raise _api_error(method, path, raw.status, data)
        return ApiResponse(raw.status, data, dict(raw.headers))

    def get(self, path: str, **params: Any) -> ApiResponse:
        return self.request("GET", path, params=params)

    def post(self, path: str, json_body: Any, **params: Any) -> ApiResponse:
        return self.request("POST", path, params=params, json_body=json_body)

    def patch(
        self, path: str, json_body: Any, *, if_match: str | None = None, **params: Any
    ) -> ApiResponse:
        headers = {"If-Match": if_match} if if_match else None
        return self.request(
            "PATCH", path, params=params, json_body=json_body, headers=headers
        )

    def paginate(
        self, path: str, *, page_size: int = 100, max_items: int | None = None, **params: Any
    ) -> Iterator[Any]:
        """Yield every item of a list endpoint, following ``offset``/``has_more``."""
        yielded = 0
        for page in self.list_pages(path, page_size=page_size, **params):
            for item in page.get("data") or []:
                if max_items is not None and yielded >= max_items:
                    return
                yield item
                yielded += 1

    # -------------------------------------------------------------- routes

    def whoami(self) -> dict[str, Any]:
        return self.get(f"{API_PREFIX}/auth/whoami").data or {}

    def list_spaces(self) -> list[dict[str, Any]]:
        return list(self.paginate(f"{API_PREFIX}/spaces"))

    def list_types(self, space_id: str) -> list[dict[str, Any]]:
        return list(self.paginate(f"{API_PREFIX}/spaces/{_seg(space_id)}/types"))

    def get_type(self, space_id: str, type_key: str) -> dict[str, Any]:
        """The type's ``object_type`` document (its ``type_settings`` hold the property definitions)."""
        data = self.get(f"{API_PREFIX}/spaces/{_seg(space_id)}/types/{_seg(type_key)}").data
        return data if isinstance(data, dict) else {}

    def list_properties(self, space_id: str) -> list[dict[str, Any]]:
        return list(self.paginate(f"{API_PREFIX}/spaces/{_seg(space_id)}/properties"))

    def search_pages(
        self, space_id: str, body: dict[str, Any], *, page_size: int = 100
    ) -> Iterator[dict[str, Any]]:
        """Yield each page of ``POST /search`` (a read). Pagination stays in the query string."""
        offset = 0
        while True:
            page = self.post(
                f"{API_PREFIX}/spaces/{_seg(space_id)}/search", body, offset=offset, limit=page_size
            ).data or {}
            yield page
            items = page.get("data") or []
            if not page.get("has_more") or not items:
                return
            offset += len(items)

    def list_pages(
        self, path: str, *, page_size: int = 100, **params: Any
    ) -> Iterator[dict[str, Any]]:
        """Yield each page of a ``GET`` list, warnings included (``paginate`` yields only items)."""
        offset = 0
        while True:
            page = self.get(path, offset=offset, limit=page_size, **params).data or {}
            yield page
            items = page.get("data") or []
            if not page.get("has_more") or not items:
                return
            offset += len(items)

    def get_object(self, space_id: str, object_id: str, **params: Any) -> ApiResponse:
        return self.get(f"{API_PREFIX}/spaces/{_seg(space_id)}/objects/{_seg(object_id)}", **params)

    def patch_object(
        self,
        space_id: str,
        object_id: str,
        ops: list[dict[str, Any]],
        *,
        if_match: str | None = None,
        dry_run: bool = False,
    ) -> ApiResponse:
        return self.patch(
            f"{API_PREFIX}/spaces/{_seg(space_id)}/objects/{_seg(object_id)}",
            {"ops": ops},
            if_match=if_match,
            dry_run=dry_run or None,
        )

    def upload_file(
        self,
        space_id: str,
        content: bytes,
        filename: str,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Upload a file into a space; returns the API's result, including its ``id``."""
        body, multipart_type = encode_multipart("file", filename, content, content_type)
        response = self.request(
            "POST",
            f"{API_PREFIX}/spaces/{_seg(space_id)}/files",
            body=body,
            content_type=multipart_type,
        )
        result = response.data if isinstance(response.data, dict) else {}
        if not result.get("id"):
            raise ApiError(
                "The upload succeeded but returned no file id "
                f"(got keys: {sorted(result)}).",
                method="POST",
                path=f"{API_PREFIX}/spaces/{space_id}/files",
                status=response.status,
            )
        return result

    # --------------------------------------------------------- write guard

    def check_write(self, method: str, path: str) -> None:
        """Refuse any write outside the write space. Raises :class:`WriteRefused`."""
        bare_path = path.split("?", 1)[0]
        if method == "POST" and any(p.match(bare_path) for p in _READ_ONLY_POSTS):
            return
        match = _SPACE_PATH.match(bare_path)
        if not match:
            raise WriteRefused(
                f"anychart only writes inside a space; refusing {method} {bare_path}."
            )
        target = urllib.parse.unquote(match.group(1))
        allowed = self.write_space()
        if not same_space(target, allowed):
            raise WriteRefused(
                f"Refusing to write to space {target!r}: the write space is {allowed!r}.",
                hint=f"Set {ENV_WRITE_SPACE} to the space anychart may write to.",
            )

    def write_space(self) -> str:
        """The space writes may target: the configured one, or the key's only space."""
        if self.settings.write_space_id:
            return self.settings.write_space_id
        if self._sole_space is None:
            page = self.get(f"{API_PREFIX}/spaces", limit=2).data or {}
            spaces = page.get("data") or []
            if len(spaces) != 1 or page.get("total", len(spaces)) != 1:
                raise WriteRefused(
                    f"No write space is set and this key can see {page.get('total', len(spaces))} "
                    "spaces, so anychart will not guess which one to write to.",
                    hint=f"Set {ENV_WRITE_SPACE} (run `anychart doctor` to list the spaces).",
                )
            self._sole_space = spaces[0]["id"]
        return self._sole_space

    # ----------------------------------------------------------- recording

    def _record(self, method: str, path: str, query: str, status: int, data: Any) -> None:
        """Save a response for use as a test fixture. Never includes request headers."""
        record_dir = self.settings.record_dir
        if not record_dir:
            return
        record_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^A-Za-z0-9]+", "_", path).strip("_")[:120]
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.monotonic_ns() % 10**6:06d}-{method}-{slug}.json"
        payload = {"method": method, "path": path, "query": query, "status": status, "body": data}
        (Path(record_dir) / name).write_text(json.dumps(payload, indent=2, ensure_ascii=False))


def _seg(value: str) -> str:
    return urllib.parse.quote(value, safe="")


def _decode(raw: HttpResponse) -> Any:
    try:
        return raw.json()
    except (ValueError, UnicodeDecodeError):
        return {"raw": raw.body[:2000].decode("utf-8", errors="replace")}


def _api_error(method: str, path: str, status: int, data: Any) -> ApiError:
    data = data if isinstance(data, dict) else {}
    message = data.get("message") or data.get("error") or data.get("raw") or "no message"
    issues = data.get("issues") if isinstance(data.get("issues"), list) else []
    hint = None
    if status == 401:
        hint = "The API key was rejected. " + PORT_HINT
    elif status == 403:
        hint = "The key cannot reach this space or action; check its grant with `anychart doctor`."
    elif status == 409:
        hint = "The object changed since it was read; read it again and retry."
    elif status == 429:
        hint = "Anytype's write rate limit was hit; wait and retry."
    return ApiError(
        f"{method} {path} failed with HTTP {status}: {message}",
        method=method,
        path=path,
        status=status,
        code=data.get("code"),
        issues=issues,
        hint=hint,
    )
