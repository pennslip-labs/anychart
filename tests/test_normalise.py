import pytest

from anychart.normalise import normalise


def value(fmt, raw):
    result = normalise(fmt, raw)
    assert not result.skipped, result.reason
    return result.value


def skipped(fmt, raw):
    result = normalise(fmt, raw)
    assert result.skipped and result.value is None
    return result.reason


@pytest.mark.parametrize("raw", [None, "", [], {}])
def test_missing_values_become_none_and_are_not_skipped(raw):
    for fmt in ("select", "multi_select", "number", "date", "checkbox", "objects", "text", None):
        result = normalise(fmt, raw)
        assert result.value is None and not result.skipped


def test_select_is_the_option_name_in_any_spelling():
    assert value("select", ["Done"]) == "Done"  # AnyBlock: a list of names
    assert value("select", "Done") == "Done"  # a bare name
    assert value("select", {"id": "opt1", "name": "Done", "color": "lime"}) == "Done"


def test_multi_select_is_a_list_of_names():
    assert value("multi_select", ["alpha", {"name": "beta"}]) == ["alpha", "beta"]
    assert value("multi_select", "alpha") == ["alpha"]


def test_numbers_become_floats_and_garbage_is_skipped():
    assert value("number", 6) == 6.0
    assert value("number", "42") == 42.0
    # The probe stored "abc" in a number property without complaint (H1).
    assert "not a number" in skipped("number", "abc")
    skipped("number", True)
    skipped("number", "nan")


def test_dates_become_iso_strings():
    assert value("date", "2026-12-01T00:00:00Z") == "2026-12-01T00:00:00Z"
    assert value("date", "2026-12-01T02:00:00+02:00") == "2026-12-01T00:00:00Z"
    assert value("date", "2026-12-01") == "2026-12-01"
    assert value("date", 1796083200) == "2026-12-01T00:00:00Z"  # unix seconds
    # The probe stored "tomorrow" in a date property (H1).
    skipped("date", "tomorrow")
    skipped("date", "2026-13-45")
    skipped("date", 10**20)


def test_checkbox():
    assert value("checkbox", False) is False
    assert value("checkbox", "true") is True
    skipped("checkbox", "maybe")


def test_object_references_become_id_and_name():
    assert value("objects", ["bafy1", {"id": "bafy2", "name": "Two"}]) == [
        {"id": "bafy1", "name": None},
        {"id": "bafy2", "name": "Two"},
    ]
    assert value("files", "bafyfile") == [{"id": "bafyfile", "name": None}]
    skipped("objects", [42])


def test_text_formats_are_strings():
    assert value("text", "hello") == "hello"
    assert value("url", "https://example.org") == "https://example.org"
    assert value("text", 42) == "42"


def test_unknown_formats_keep_flat_values_only():
    assert value("emoji", "x") == "x"
    assert value(None, ["a", "b"]) == ["a", "b"]
    assert value("weird", {"nested": {"deep": 1}}) is None
