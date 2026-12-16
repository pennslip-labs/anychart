import email
import json

import pytest
from conftest import BASE, KEY, SPACE, SPACE_FULL, spaces_page, unreachable

from anychart.client import Client, encode_params
from anychart.config import Settings
from anychart.errors import ApiError, ConfigError, WriteRefused
from anychart.http import HttpResponse


def test_every_request_sends_the_key_and_api_version(fake, settings):
    fake.on("GET", "/v2/auth/whoami", {"api": {"version": "2025-11-08"}})

    Client(settings, fake).whoami()

    (request,) = fake.requests
    assert request.url == f"{BASE}/v2/auth/whoami"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert request.headers["Anytype-Version"] == "2025-11-08"
    assert request.headers["User-Agent"].startswith("anychart/")


def test_no_request_is_sent_without_a_key(fake):
    client = Client(Settings.from_env({"ANYTYPE_API_BASE_URL": BASE}), fake)
    with pytest.raises(ConfigError):
        client.whoami()
    assert fake.requests == []


def test_list_parameters_are_sent_comma_joined():
    # The server ignores the `fields[]=a` form; `fields=a,b` works.
    assert encode_params({"fields": ["status", "estimate"], "limit": 5}) == "fields=status%2Cestimate&limit=5"
    assert encode_params({"dry_run": True, "skip": None}) == "dry_run=true"


def test_paginate_follows_has_more(fake, settings):
    fake.on("GET", "/v2/spaces", spaces_page(("a", "A"), ("b", "B"), has_more=True, total=3), times=1)
    fake.on("GET", "/v2/spaces", spaces_page(("c", "C"), offset=2, total=3), times=1)

    spaces = Client(settings, fake).list_spaces()

    assert [s["id"] for s in spaces] == ["a", "b", "c"]
    offsets = [fake.query(r)["offset"] for r in fake.requests]
    assert offsets == [["0"], ["2"]]


def test_api_errors_carry_status_code_message_and_issues(fake, settings):
    fake.on(
        "GET",
        "/v2/spaces/x/objects/y",
        {"status": 404, "code": "not_found", "message": "object not found", "issues": [{"path": "/object_id", "message": "unknown id"}]},
        status=404,
    )

    with pytest.raises(ApiError) as caught:
        Client(settings, fake).get_object("x", "y")

    error = caught.value
    assert (error.status, error.code, error.exit_code) == (404, "not_found", 3)
    assert "object not found" in error.message
    assert error.issues == [{"path": "/object_id", "message": "unknown id"}]


def test_a_401_suggests_checking_the_port(fake, settings):
    fake.on("GET", "/v2/auth/whoami", {"status": 401, "code": "unauthorized", "message": "bad key", "issues": []}, status=401)
    with pytest.raises(ApiError) as caught:
        Client(settings, fake).whoami()
    assert "31012" in caught.value.hint and "31009" in caught.value.hint


def test_an_unreachable_server_is_an_api_error_with_a_hint(settings):
    with pytest.raises(ApiError) as caught:
        Client(settings, unreachable).whoami()
    assert "Could not reach" in caught.value.message
    assert caught.value.exit_code == 3
    assert KEY not in caught.value.message


def test_a_non_json_error_body_is_still_reported(fake, settings):
    fake.on("GET", "/v2/auth/whoami", HttpResponse(502, {}, b"<html>Bad gateway</html>"))
    with pytest.raises(ApiError, match="Bad gateway"):
        Client(settings, fake).whoami()


# ------------------------------------------------------------ write guard


def test_writes_to_the_write_space_are_allowed_in_either_spelling(fake, settings):
    fake.on("PATCH", "/v2/spaces/[^/]+/objects/p", {"etag": "2"})
    client = Client(settings, fake)

    client.patch_object(SPACE, "p", [{"op": "noop"}])
    client.patch_object(SPACE_FULL, "p", [{"op": "noop"}])

    assert len(fake.calls("PATCH")) == 2


def test_writes_to_any_other_space_are_refused_before_sending(fake, settings):
    with pytest.raises(WriteRefused) as caught:
        Client(settings, fake).patch_object("other1", "p", [{"op": "noop"}])
    assert caught.value.exit_code == 4
    assert fake.requests == []


def test_writes_outside_any_space_are_refused(fake, settings):
    with pytest.raises(WriteRefused):
        Client(settings, fake).post("/v2/spaces", {"name": "new space"})
    assert fake.requests == []


def test_read_only_posts_are_not_guarded(fake, settings):
    fake.on("POST", "/v2/spaces/other1/search", {"data": []})
    Client(settings, fake).post("/v2/spaces/other1/search", {"query": "x"})
    assert len(fake.calls("POST")) == 1


def test_without_a_write_space_the_keys_only_space_is_used(fake):
    fake.on("GET", "/v2/spaces", spaces_page((SPACE, "Testing")))
    fake.on("PATCH", "/v2/spaces/lr5sfu/objects/p", {})
    client = Client(Settings.from_env({"ANYTYPE_API_KEY": KEY, "ANYTYPE_API_BASE_URL": BASE}), fake)

    client.patch_object(SPACE, "p", [{"op": "noop"}])

    assert client.write_space() == SPACE


def test_without_a_write_space_and_several_spaces_writes_are_refused(fake):
    fake.on("GET", "/v2/spaces", spaces_page(("a", "A"), ("b", "B")))
    client = Client(Settings.from_env({"ANYTYPE_API_KEY": KEY, "ANYTYPE_API_BASE_URL": BASE}), fake)

    with pytest.raises(WriteRefused, match="can see 2 spaces"):
        client.patch_object("a", "p", [{"op": "noop"}])
    assert fake.calls("PATCH") == []


# --------------------------------------------------------- upload, patch


def test_upload_sends_one_multipart_file_field(fake, settings):
    fake.on("POST", "/v2/spaces/lr5sfu/files", {"id": "file-1", "name": "c.png"}, status=201)

    result = Client(settings, fake).upload_file(SPACE, b"\x89PNGdata", "c.png", "image/png")

    assert result["id"] == "file-1"
    (request,) = fake.calls("POST")
    content_type = request.headers["Content-Type"]
    assert content_type.startswith("multipart/form-data; boundary=")
    message = email.message_from_bytes(
        f"Content-Type: {content_type}\r\n\r\n".encode() + request.body
    )
    (part,) = message.get_payload()
    assert part.get_param("name", header="content-disposition") == "file"
    assert part.get_filename() == "c.png"
    assert part.get_content_type() == "image/png"
    assert part.get_payload(decode=True) == b"\x89PNGdata"


def test_an_upload_without_an_id_is_an_error(fake, settings):
    fake.on("POST", "/v2/spaces/lr5sfu/files", {"name": "c.png"}, status=201)
    with pytest.raises(ApiError, match="no file id"):
        Client(settings, fake).upload_file(SPACE, b"x", "c.png")


def test_patch_sends_ops_and_if_match(fake, settings):
    fake.on("PATCH", "/v2/spaces/lr5sfu/objects/p", {"etag": "2", "warnings": [{"message": "w"}]})

    response = Client(settings, fake).patch_object(SPACE, "p", [{"op": "update_block"}], if_match="1", dry_run=True)

    (request,) = fake.requests
    assert fake.json_body(request) == {"ops": [{"op": "update_block"}]}
    assert request.headers["If-Match"] == "1"
    assert fake.query(request)["dry_run"] == ["true"]
    assert response.warnings == [{"message": "w"}]


def test_etag_is_read_from_the_header_or_the_body(fake, settings):
    fake.on("GET", "/v2/spaces/lr5sfu/objects/a", {"id": "a"}, headers={"ETag": "from-header"})
    fake.on("GET", "/v2/spaces/lr5sfu/objects/b", {"id": "b", "etag": "from-body"})
    client = Client(settings, fake)
    assert client.get_object(SPACE, "a").etag == "from-header"
    assert client.get_object(SPACE, "b").etag == "from-body"


def test_recording_saves_responses_without_the_key(fake, tmp_path):
    fake.on("GET", "/v2/auth/whoami", {"api": {"version": "v"}})
    settings = Settings.from_env(
        {"ANYTYPE_API_KEY": KEY, "ANYTYPE_API_BASE_URL": BASE, "ANYCHART_RECORD_DIR": str(tmp_path)}
    )

    Client(settings, fake).whoami()

    (saved,) = tmp_path.iterdir()
    text = saved.read_text()
    assert KEY not in text
    assert json.loads(text) == {
        "method": "GET",
        "path": "/v2/auth/whoami",
        "query": "",
        "status": 200,
        "body": {"api": {"version": "v"}},
    }
