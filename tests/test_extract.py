"""Phase 1 commands against the fake API: spaces, types, props, extract.

The response shapes follow the /v2 OpenAPI spec captured in clair-anybot's
probe round (rows are ``{id, name, type, properties}``; a type is an AnyBlock
``object_type`` document) and the AnyBlock value shapes (a select is a list of
option names, a relation a list of ids). Replace them with recorded responses
(``ANYCHART_RECORD_DIR``) once a live space has been captured.
"""

import csv
import io
import json

from conftest import SPACE, SPACE_FULL, FakeAnytype, spaces_page

from anychart.cli import main

S = r"/v2/spaces/[^/]+"

PROPERTIES = [
    {"key": "status", "name": "Status", "format": "select"},
    {"key": "tag", "name": "Tag", "format": "multi_select"},
    {"key": "estimate", "name": "Estimate", "format": "number"},
    {"key": "due_date", "name": "Due date", "format": "date"},
    {"key": "done", "name": "Done", "format": "checkbox"},
    {"key": "assignee", "name": "Assignee", "format": "objects"},
    {"key": "created_date", "name": "Creation date", "format": "date"},
    {"key": "creator", "name": "Created by", "format": "objects"},
    {"key": "backlinks", "name": "Backlinks", "format": "objects"},
    {"key": "name", "name": "Name", "format": "text"},
]

TASK_TYPE = {
    "formatVersion": "2.0",
    "kind": "object_type",
    "internal_key": "task",
    "type_settings": {
        "api_key": "task",
        "property_definitions": [
            {"property": "Status", "name": "Status", "format": "select"},
            {"property": "Tag", "name": "Tag", "format": "multi_select"},
            {"property": "Estimate", "name": "Estimate", "format": "number"},
            {"property": "Due date", "name": "Due date", "format": "date", "internal_key": "dueDate"},
            {"property": "Assignee", "name": "Assignee", "format": "objects"},
            {"property": "Backlinks", "name": "Backlinks", "format": "objects"},
        ],
    },
}

TASKS = [
    {
        "id": "t1",
        "name": "Write docs",
        "type": "task",
        "properties": {
            "status": ["Done"],
            "tag": ["docs", "alpha"],
            "estimate": 3,
            "due_date": "2026-12-01T00:00:00Z",
            "assignee": ["p1"],
            "backlinks": ["x"],
        },
    },
    {
        "id": "t2",
        "name": "Fix bug",
        "type": "task",
        "properties": {"status": "Open", "estimate": "abc", "due_date": "tomorrow"},
    },
    {"id": "t3", "name": "Empty", "type": "task", "properties": {}},
]


def page(items, has_more=False, offset=0, warnings=None):
    data = {"data": items, "total": len(items), "offset": offset, "limit": 100, "has_more": has_more}
    if warnings:
        data["warnings"] = warnings
    return data


def task_space(fake: FakeAnytype, rows=TASKS) -> FakeAnytype:
    fake.on("GET", f"{S}/properties", page(PROPERTIES))
    fake.on("GET", f"{S}/types", page([{"key": "page", "name": "Page"}, {"key": "task", "name": "Task"}]))
    fake.on("GET", f"{S}/types/task", TASK_TYPE)
    fake.on("POST", f"{S}/search", page(rows))
    fake.on("GET", f"{S}/objects/p1", {"id": "p1", "name": "Sam"})
    return fake


def run(argv, env, fake):
    out, err = io.StringIO(), io.StringIO()
    code = main(argv, env=env, transport=fake, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


# ------------------------------------------------------------------ spaces


def test_spaces_marks_the_write_space(env, fake):
    fake.on("GET", "/v2/spaces", spaces_page((SPACE, "claude testing grounds"), ("2gj6ou", "pennslip-labs")))
    code, out, _ = run(["spaces"], env, fake)
    result = json.loads(out)
    assert code == 0 and result["schema"] == "anychart.spaces/1"
    assert [s["write_space"] for s in result["spaces"]] == [True, False]


def test_types_lists_keys_and_names(env, fake):
    task_space(fake)
    code, out, _ = run(["types"], env, fake)
    result = json.loads(out)
    assert code == 0 and result["space"] == SPACE_FULL
    assert result["types"] == [{"key": "page", "name": "Page"}, {"key": "task", "name": "Task"}]


# ----------------------------------------------------------------- extract


def test_extract_a_type_gives_flat_rows(env, fake):
    task_space(fake)
    code, out, err = run(["extract", "--type", "task"], env, fake)
    result = json.loads(out)

    assert code == 0, err
    assert result["schema"] == "anychart.rows/1"
    assert result["source"] == {"kind": "type", "space": SPACE_FULL, "type": "task", "name": "Task"}
    # The type's declared properties, minus bookkeeping ones like backlinks.
    assert [c["key"] for c in result["columns"]] == ["status", "tag", "estimate", "due_date", "assignee"]
    assert result["columns"][0] == {"key": "status", "name": "Status", "format": "select"}

    first, second, empty = result["rows"]
    assert first == {
        "id": "t1",
        "name": "Write docs",
        "type": "task",
        "status": "Done",
        "tag": ["docs", "alpha"],
        "estimate": 3.0,
        "due_date": "2026-12-01T00:00:00Z",
        "assignee": [{"id": "p1", "name": "Sam"}],
    }
    assert second["status"] == "Open" and second["estimate"] is None and second["due_date"] is None
    assert all(empty[c] is None for c in ("status", "tag", "estimate", "due_date", "assignee"))

    meta = result["meta"]
    assert meta["count"] == 3 and meta["skipped"] == 2 and meta["truncated"] is False
    assert {(s["id"], s["key"], s["value"]) for s in meta["skipped_values"]} == {
        ("t2", "estimate", "abc"),
        ("t2", "due_date", "tomorrow"),
    }
    assert "2 value(s) did not fit" in err


def test_extract_asks_for_the_columns_as_fields(env, fake):
    task_space(fake)
    run(["extract", "--type", "Task"], env, fake)  # a type name works too
    (search,) = fake.calls("POST", "/search")
    body = fake.json_body(search)
    assert body == {"type": "task", "fields": ["status", "tag", "estimate", "due_date", "assignee"]}
    assert fake.query(search)["limit"] == ["100"]


def test_extract_props_picks_columns_by_key_or_name(env, fake):
    task_space(fake)
    code, out, _ = run(["extract", "--type", "task", "--props", "Due date,status,backlinks"], env, fake)
    result = json.loads(out)
    assert code == 0
    assert [c["key"] for c in result["columns"]] == ["due_date", "status", "backlinks"]


def test_extract_unknown_prop_is_a_config_error(env, fake):
    task_space(fake)
    code, out, _ = run(["extract", "--type", "task", "--props", "nope"], env, fake)
    assert code == 2 and json.loads(out)["error"]["kind"] == "config"


def test_extract_unknown_type_names_the_choices(env, fake):
    task_space(fake)
    code, out, err = run(["extract", "--type", "bug"], env, fake)
    assert code == 2 and "task (Task)" in err


def test_extract_limit_stops_and_says_so(env, fake):
    task_space(fake)
    code, out, err = run(["extract", "--type", "task", "--limit", "2"], env, fake)
    meta = json.loads(out)["meta"]
    assert meta["count"] == 2 and meta["truncated"] is True and "--limit 2" in err


def test_extract_follows_pages(env, fake):
    fake.on("POST", f"{S}/search", page(TASKS[:2], has_more=True), times=1)
    fake.on("POST", f"{S}/search", page(TASKS[2:], offset=2), times=1)
    task_space(fake)
    code, out, _ = run(["extract", "--type", "task", "--no-resolve"], env, fake)
    assert code == 0 and json.loads(out)["meta"]["count"] == 3
    offsets = [fake.query(r)["offset"][0] for r in fake.calls("POST", "/search")]
    assert offsets == ["0", "2"]


def test_no_resolve_leaves_reference_names_empty(env, fake):
    task_space(fake)
    code, out, _ = run(["extract", "--type", "task", "--no-resolve"], env, fake)
    assert json.loads(out)["rows"][0]["assignee"] == [{"id": "p1", "name": None}]
    assert not fake.calls("GET", "/objects/p1")


def test_rows_without_values_fall_back_to_reading_each_object(env, fake):
    # H3: a list can answer without the requested values. Each object is then
    # read on its own; its document spells properties by display name.
    bare = [{"id": "t1", "name": "Write docs", "type": "task"}]
    fake.on("GET", f"{S}/objects/t1", {"id": "t1", "properties": {"Status": ["Done"], "Due date": "2026-12-01T00:00:00Z", "Name": "Write docs"}})
    task_space(fake, rows=bare)
    code, out, err = run(["extract", "--type", "task"], env, fake)
    result = json.loads(out)
    assert code == 0
    assert result["rows"][0]["status"] == "Done"
    assert result["rows"][0]["due_date"] == "2026-12-01T00:00:00Z"
    assert result["meta"]["fallback"] == "get-object"
    assert "read on its own" in err


# -------------------------------------------------------------- list source


def test_extract_a_query_uses_the_columns_the_rows_have(env, fake):
    fake.on("GET", f"{S}/properties", page(PROPERTIES))
    fake.on(
        "GET",
        f"{S}/queries/q1/objects",
        page(TASKS[:2], warnings=[{"message": "the query has 2 views; applied 'All'"}]),
    )
    code, out, err = run(["extract", "--list", "q1", "--no-resolve"], env, fake)
    result = json.loads(out)
    assert code == 0
    assert result["source"]["kind"] == "query" and result["source"]["id"] == "q1"
    # backlinks is left out by default even though a row has it.
    assert [c["key"] for c in result["columns"]] == ["status", "tag", "estimate", "due_date", "assignee"]
    assert result["meta"]["warnings"] == ["the query has 2 views; applied 'All'"]
    assert "applied 'All'" in err


def test_extract_a_collection_after_the_query_route_refuses(env, fake):
    fake.on("GET", f"{S}/properties", page(PROPERTIES))
    fake.on("GET", f"{S}/queries/c1/objects", {"message": "not a query"}, status=400)
    fake.on("GET", f"{S}/collections/c1/objects", page(TASKS[:1]))
    code, out, _ = run(["extract", "--list", "c1", "--view", "v1", "--no-resolve"], env, fake)
    result = json.loads(out)
    assert code == 0 and result["source"]["kind"] == "collection" and result["source"]["view"] == "v1"
    (call,) = fake.calls("GET", "/collections/c1/objects")
    assert fake.query(call)["view"] == ["v1"]


def test_view_needs_list(env, fake):
    code, out, _ = run(["extract", "--type", "task", "--view", "v1"], env, fake)
    assert code == 2


def test_reading_never_writes(env, fake):
    task_space(fake)
    run(["extract", "--type", "task"], env, fake)
    assert {r.method for r in fake.requests} <= {"GET", "POST"}
    assert all("/search" in r.url for r in fake.calls("POST"))


# --------------------------------------------------------------------- csv


def test_extract_as_csv(env, fake):
    task_space(fake)
    code, out, _ = run(["extract", "--type", "task", "--format", "csv"], env, fake)
    assert code == 0
    rows = list(csv.reader(io.StringIO(out)))
    assert rows[0] == ["id", "name", "type", "status", "tag", "estimate", "due_date", "assignee"]
    assert rows[1] == ["t1", "Write docs", "task", "Done", "docs; alpha", "3", "2026-12-01T00:00:00Z", "Sam"]
    assert rows[3] == ["t3", "Empty", "task", "", "", "", "", ""]


# ------------------------------------------------------------------- props


def test_props_reports_fill_rates_and_samples(env, fake):
    task_space(fake)
    code, out, _ = run(["props", "--type", "task"], env, fake)
    result = json.loads(out)
    assert code == 0 and result["schema"] == "anychart.props/1" and result["sampled"] == 3
    by_key = {p["key"]: p for p in result["properties"]}
    assert by_key["status"] == {
        "key": "status",
        "name": "Status",
        "format": "select",
        "declared": True,
        "filled": 2,
        "fill_rate": 0.667,
        "skipped": 0,
        "samples": ["Done", "Open"],
    }
    assert by_key["estimate"]["filled"] == 1 and by_key["estimate"]["skipped"] == 1
    assert by_key["assignee"]["samples"] == ["p1"]
    # Declared properties are listed even when hidden from extract's defaults.
    assert by_key["backlinks"]["declared"] is True
    # A type search only accepts the type's own keys, so the sample asks for those.
    body = fake.json_body(fake.calls("POST", "/search")[0])
    assert body["fields"] == ["status", "tag", "estimate", "due_date", "assignee", "backlinks"]


def test_a_declared_property_missing_from_the_property_list_is_kept(env, fake):
    # Seen live: the video type declares file_mime_type, which GET /properties omits.
    hidden = {"property": "file_mime_type", "internal_key": "fileMimeType", "name": "Mime type", "format": "text"}
    doc = json.loads(json.dumps(TASK_TYPE))
    doc["type_settings"]["property_definitions"].append(hidden)
    fake.on("GET", f"{S}/types/task", doc)
    task_space(fake)
    code, out, _ = run(["props", "--type", "task"], env, fake)
    result = json.loads(out)
    assert code == 0 and result["warnings"] == []
    assert {"key": "file_mime_type", "name": "Mime type", "format": "text"}.items() <= result["properties"][-1].items()


def test_fields_the_server_refuses_are_dropped_and_retried_once(env, fake):
    # The live 400 for a type search naming keys the type doesn't have.
    refusal = {
        "status": 400,
        "code": "bad_request",
        "message": "unknown property keys",
        "issues": [{"path": "/fields/1", "message": 'unknown property key "tag" — known property keys: …'}],
    }
    fake.on("POST", f"{S}/search", refusal, status=400, times=1)
    task_space(fake)
    code, out, err = run(["extract", "--type", "task", "--props", "status,tag"], env, fake)
    result = json.loads(out)
    assert code == 0, err
    first, second = (fake.json_body(r)["fields"] for r in fake.calls("POST", "/search"))
    assert first == ["status", "tag"] and second == ["status"]
    assert result["meta"]["warnings"] == ["left out properties this source does not have: tag"]


def test_other_400s_are_not_retried(env, fake):
    fake.on("POST", f"{S}/search", {"message": "bad filter", "issues": [{"path": "/type", "message": "x"}]}, status=400)
    task_space(fake)
    code, _, _ = run(["extract", "--type", "task"], env, fake)
    assert code == 3 and len(fake.calls("POST", "/search")) == 1


# ---------------------------------------------------------------- recorded


def test_replay_answers_with_recorded_responses(tmp_path, env):
    from anychart.client import Client
    from anychart.config import Settings

    record = dict(env, ANYCHART_RECORD_DIR=str(tmp_path))
    live = task_space(FakeAnytype())
    Client(Settings.from_env(record), live).list_types(SPACE)

    replayed = FakeAnytype().replay(tmp_path)
    assert Client(Settings.from_env(env), replayed).list_types(SPACE) == [
        {"key": "page", "name": "Page"},
        {"key": "task", "name": "Task"},
    ]


# --------------------------------------------------------------------- --out


def test_out_folder_saves_a_file_named_after_the_type(env, fake, tmp_path):
    task_space(fake)
    code, out, err = run(["extract", "--type", "task", "--format", "csv", "--out", str(tmp_path)], env, fake)
    saved = tmp_path / "task.csv"
    assert code == 0 and out == ""
    assert saved.read_text().startswith("id,name,type,status")
    assert f"Saved 3 row(s) as csv to {saved}" in err


def test_out_file_and_relative_paths(env, fake, tmp_path, monkeypatch):
    task_space(fake)
    monkeypatch.chdir(tmp_path)
    code, _, err = run(["props", "--type", "task", "--out", "exports/props.json"], env, fake)
    saved = tmp_path / "exports" / "props.json"
    assert code == 0 and json.loads(saved.read_text())["schema"] == "anychart.props/1"
    assert str(saved) in err


def test_out_folder_name_for_a_list_and_for_props(env, fake, tmp_path):
    fake.on("GET", f"{S}/properties", page(PROPERTIES))
    fake.on("GET", f"{S}/queries/bafyquery123456/objects", page(TASKS[:1]))
    task_space(fake)
    run(["extract", "--list", "bafyquery123456", "--no-resolve", "--out", f"{tmp_path}/"], env, fake)
    run(["props", "--type", "task", "--format", "csv", "--out", str(tmp_path)], env, fake)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["query-123456.json", "task-props.csv"]
