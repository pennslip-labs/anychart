"""Phase 2: grouping and aggregating rows (``anychart.stats/1``).

``compute`` is pure, so most tests hand it an ``anychart.rows/1`` document
directly. The command-line tests at the end cover reading rows from a file,
from stdin, and from the fake API.
"""

import io
import json

import pytest
from conftest import FakeAnytype
from test_extract import S, task_space

from anychart.cli import main
from anychart.errors import ConfigError
from anychart.stats import compute

COLUMNS = [
    {"key": "status", "name": "Status", "format": "select"},
    {"key": "tag", "name": "Tag", "format": "multi_select"},
    {"key": "estimate", "name": "Estimate", "format": "number"},
    {"key": "due_date", "name": "Due date", "format": "date"},
    {"key": "done", "name": "Done", "format": "checkbox"},
    {"key": "assignee", "name": "Assignee", "format": "objects"},
]


def row(id, **values):
    base = {"id": id, "name": id, "type": "task"}
    base.update({c["key"]: None for c in COLUMNS})
    base.update(values)
    return base


ROWS = [
    row("t1", status="Done", tag=["docs", "alpha"], estimate=3.0, due_date="2026-12-01T09:00:00Z", done=True,
        assignee=[{"id": "p1", "name": "Sam"}]),
    row("t2", status="Open", tag=["docs"], estimate=5.0, due_date="2026-12-03", done=False,
        assignee=[{"id": "p1", "name": "Sam"}, {"id": "p2", "name": "Ana"}]),
    row("t3", status="Open", tag=[], estimate=None, due_date="2026-12-15T23:30:00Z", done=False),
    row("t4", status=None, estimate=2.0, due_date="2027-01-02"),
]


def doc(rows=ROWS, **meta):
    return {
        "schema": "anychart.rows/1",
        "source": {"kind": "type", "space": "s", "type": "task", "name": "Task"},
        "fetched_at": "2026-12-16T12:00:00Z",
        "columns": COLUMNS,
        "rows": rows,
        "meta": {"count": len(rows), "limit": None, "truncated": False, **meta},
    }


def pairs(result):
    return list(zip(result["labels"], result["values"]))


# ------------------------------------------------------------------- count


def test_count_by_select_sorts_largest_first_and_puts_empties_in_the_fallback():
    result = compute(doc(), group_by="status")
    assert result["schema"] == "anychart.stats/1"
    assert pairs(result) == [("Open", 2), ("Done", 1), ("Uncategorized", 1)]
    assert result["groups"][0] == {"label": "Open", "value": 2, "objects": 2}
    meta = result["meta"]
    assert meta["agg"] == "count" and meta["total_objects"] == 4 and meta["skipped"] == 0
    assert meta["group_by"] == COLUMNS[0] and meta["source"]["type"] == "task"


def test_a_display_name_finds_the_column_and_the_fallback_label_can_change():
    result = compute(doc(), group_by="STATUS", fallback="No status")
    assert ("No status", 1) in pairs(result)


def test_each_multi_select_option_counts_toward_its_own_group():
    result = compute(doc(), group_by="tag")
    assert pairs(result) == [("docs", 2), ("Uncategorized", 2), ("alpha", 1)]
    assert any("counts in each group" in w for w in result["meta"]["warnings"])


def test_objects_group_by_name():
    assert pairs(compute(doc(), group_by="assignee")) == [("Sam", 2), ("Uncategorized", 2), ("Ana", 1)]


def test_checkboxes_group_as_yes_and_no():
    assert pairs(compute(doc(), group_by="done", sort="label")) == [("Yes", 1), ("No", 2), ("Uncategorized", 1)]


def test_group_by_the_row_type():
    assert pairs(compute(doc(), group_by="type")) == [("task", 4)]


# --------------------------------------------------------------- aggregate


def test_sum_leaves_out_rows_without_the_value_and_counts_them_as_skipped():
    result = compute(doc(), group_by="status", agg="sum", value="estimate")
    assert pairs(result) == [("Open", 5.0), ("Done", 3.0), ("Uncategorized", 2.0)]
    assert result["meta"]["skipped"] == 1 and result["meta"]["skipped_ids"] == ["t3"]
    assert result["meta"]["value"]["key"] == "estimate"


@pytest.mark.parametrize(
    "agg, expected",
    [("avg", 10 / 3), ("min", 2.0), ("max", 5.0), ("sum", 10.0)],
)
def test_avg_min_max_over_one_group(agg, expected):
    result = compute(doc(), group_by="type", agg=agg, value="Estimate")
    assert result["values"] == [round(expected, 6)]


def test_a_multi_select_row_adds_its_value_to_each_of_its_groups():
    assert pairs(compute(doc(), group_by="tag", agg="sum", value="estimate")) == [
        ("docs", 8.0), ("alpha", 3.0), ("Uncategorized", 2.0)
    ]


# ------------------------------------------------------------------- dates


def test_dates_group_by_day_in_date_order_by_default():
    result = compute(doc(), group_by="due_date")
    assert result["meta"]["bucket"] == "day" and result["meta"]["sort"] == "label"
    assert result["labels"] == ["2026-12-01", "2026-12-03", "2026-12-15", "2027-01-02"]


@pytest.mark.parametrize(
    "bucket, expected",
    [
        ("week", [("2026-W49", 2), ("2026-W51", 1), ("2026-W53", 1)]),
        ("month", [("2026-12", 3), ("2027-01", 1)]),
        ("year", [("2026", 3), ("2027", 1)]),
    ],
)
def test_date_buckets(bucket, expected):
    assert pairs(compute(doc(), group_by="due_date", bucket=bucket)) == expected


def test_a_date_with_a_timezone_is_bucketed_by_its_utc_day():
    rows = [row("a", due_date="2026-12-31T23:30:00-05:00")]
    assert compute(doc(rows), group_by="due_date", bucket="year")["labels"] == ["2027"]


def test_bucket_only_applies_to_dates():
    with pytest.raises(ConfigError, match="only applies to date"):
        compute(doc(), group_by="status", bucket="month")


# ------------------------------------------------------------- sort and top


def test_sort_ascending_and_by_label():
    assert pairs(compute(doc(), group_by="status", sort="asc")) == [("Done", 1), ("Uncategorized", 1), ("Open", 2)]
    assert compute(doc(), group_by="status", sort="label")["labels"] == ["Done", "Open", "Uncategorized"]


def test_numbers_sort_as_numbers_by_label():
    rows = [row("a", estimate=10.0), row("b", estimate=9.0), row("c", estimate=2.5)]
    assert compute(doc(rows), group_by="estimate", sort="label")["labels"] == ["2.5", "9", "10"]


def test_top_keeps_the_largest_groups_then_applies_the_sort():
    result = compute(doc(), group_by="tag", top=2, sort="label")
    assert pairs(result) == [("docs", 2), ("Uncategorized", 2)]
    assert result["meta"]["dropped_groups"] == 1 and result["meta"]["dropped_objects"] == 1


# ----------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    "options, message",
    [
        ({"agg": "sum"}, "needs --value"),
        ({"value": "estimate"}, "only applies to sum"),
        ({"agg": "sum", "value": "status"}, "must be a number"),
        ({"group_by": "nope"}, "No column 'nope'"),
        ({"agg": "median", "value": "estimate"}, "Unknown aggregate"),
    ],
)
def test_bad_options_are_refused(options, message):
    with pytest.raises(ConfigError, match=message):
        compute(doc(), **{"group_by": "status", **options})


def test_input_must_be_rows():
    with pytest.raises(ConfigError, match="anychart.rows/1"):
        compute({"schema": "anychart.props/1"}, group_by="status")


def test_stats_on_truncated_rows_warn_that_they_are_partial():
    result = compute(doc(truncated=True, limit=4), group_by="status")
    assert any("only part" in w for w in result["meta"]["warnings"])


def test_no_rows_gives_no_groups():
    result = compute(doc([]), group_by="status")
    assert result["labels"] == [] and result["meta"]["total_objects"] == 0


# ------------------------------------------------------------ command line


def run(argv, env, fake=None, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    code = main(argv, env=env, transport=fake, stdin=io.StringIO(stdin), stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def test_stats_from_a_rows_file_needs_no_api(env, tmp_path):
    path = tmp_path / "task.json"
    path.write_text(json.dumps(doc()))
    fake = FakeAnytype()  # answers nothing; a request would 404
    code, out, err = run(["stats", "--rows", str(path), "--group-by", "status"], env, fake)
    assert code == 0, err
    assert json.loads(out)["labels"] == ["Open", "Done", "Uncategorized"]
    assert fake.requests == [] and "into 3 group(s) by status" in err


def test_stats_reads_rows_from_stdin_and_prints_csv(env):
    code, out, _ = run(["stats", "--rows", "-", "--group-by", "status", "--format", "csv"], env, stdin=json.dumps(doc()))
    assert code == 0
    assert out.splitlines() == ["label,value,objects", "Open,2,2", "Done,1,1", "Uncategorized,1,1"]


def test_stats_refuses_bad_input_with_exit_2(env, tmp_path):
    code, out, _ = run(["stats", "--rows", "-", "--group-by", "status"], env, stdin="not json")
    assert code == 2 and json.loads(out)["error"]["kind"] == "config"
    code, _, err = run(["stats", "--rows", str(tmp_path / "missing.json"), "--group-by", "status"], env)
    assert code == 2 and "Could not read" in err


def test_option_mistakes_are_caught_before_reading_anytype(env, fake):
    task_space(fake)
    code, _, err = run(["stats", "--type", "task", "--group-by", "status", "--agg", "sum"], env, fake)
    assert code == 2 and "needs --value" in err and fake.requests == []


def test_stats_from_the_api_requests_only_the_needed_properties(env, fake):
    task_space(fake)
    code, out, err = run(
        ["stats", "--type", "task", "--group-by", "Status", "--agg", "sum", "--value", "estimate"], env, fake
    )
    assert code == 0, err
    result = json.loads(out)
    # t1 is Done with 3; t2's estimate "abc" is skipped by the normaliser, t3 has none.
    assert pairs(result) == [("Done", 3.0)]
    assert result["meta"]["skipped"] == 2 and result["meta"]["source"]["type"] == "task"
    search = fake.calls("POST", "/search")[0]
    assert FakeAnytype.json_body(search)["fields"] == ["status", "estimate"]


def test_stats_out_saves_a_file_named_after_the_source(env, fake, tmp_path):
    task_space(fake)
    code, _, err = run(["stats", "--type", "task", "--group-by", "status", "--out", str(tmp_path) + "/"], env, fake)
    assert code == 0, err
    saved = json.loads((tmp_path / "task-by-status.json").read_text())
    assert saved["schema"] == "anychart.stats/1"


def test_rows_cannot_be_combined_with_api_options(env):
    code, _, err = run(["stats", "--rows", "-", "--group-by", "status", "--limit", "3"], env, stdin=json.dumps(doc()))
    assert code == 2 and "don't apply with --rows" in err
