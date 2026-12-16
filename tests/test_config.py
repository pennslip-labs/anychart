import pytest

from anychart.config import DEFAULT_API_VERSION, DEFAULT_BASE_URL, Settings, same_space
from anychart.errors import ConfigError


def test_defaults_when_nothing_is_set():
    settings = Settings.from_env({})

    assert settings.api_key is None
    assert settings.base_url == DEFAULT_BASE_URL == "http://127.0.0.1:31009"
    assert settings.api_version == DEFAULT_API_VERSION
    assert settings.write_space_id is None
    assert settings.record_dir is None


def test_reads_the_plugin_variable_names():
    settings = Settings.from_env(
        {
            "ANYTYPE_API_KEY": "k",
            "ANYTYPE_API_BASE_URL": "http://127.0.0.1:31012/",
            "ANYTYPE_API_VERSION": "2030-01-01",
            "ANYTYPE_WRITE_SPACE_ID": "lr5sfu",
            "ANYCHART_RECORD_DIR": "~/rec",
        }
    )

    assert settings.api_key == "k"
    assert settings.base_url == "http://127.0.0.1:31012"  # trailing slash dropped
    assert settings.api_version == "2030-01-01"
    assert settings.write_space_id == "lr5sfu"
    assert settings.record_dir is not None and "~" not in str(settings.record_dir)


def test_old_anytype_api_url_name_still_works_but_the_new_name_wins():
    assert Settings.from_env({"ANYTYPE_API_URL": "http://a:1"}).base_url == "http://a:1"
    both = {"ANYTYPE_API_URL": "http://a:1", "ANYTYPE_API_BASE_URL": "http://b:2"}
    assert Settings.from_env(both).base_url == "http://b:2"


def test_falls_back_to_the_plugin_option_variables():
    settings = Settings.from_env(
        {
            "CLAUDE_PLUGIN_OPTION_API_KEY": "plugin-key",
            "CLAUDE_PLUGIN_OPTION_API_BASE_URL": "http://p:3",
            "CLAUDE_PLUGIN_OPTION_WRITE_SPACE_ID": "space",
        }
    )

    assert (settings.api_key, settings.base_url, settings.write_space_id) == (
        "plugin-key",
        "http://p:3",
        "space",
    )


def test_command_line_base_url_overrides_the_environment():
    settings = Settings.from_env({"ANYTYPE_API_BASE_URL": "http://a:1"}, base_url="http://c:3")
    assert settings.base_url == "http://c:3"


def test_rejects_an_address_without_a_scheme():
    with pytest.raises(ConfigError, match="must start with http"):
        Settings.from_env({"ANYTYPE_API_BASE_URL": "127.0.0.1:31009"})


def test_the_key_never_appears_in_repr():
    settings = Settings.from_env({"ANYTYPE_API_KEY": "super-secret"})
    assert "super-secret" not in repr(settings)


def test_require_key_explains_how_to_get_one():
    with pytest.raises(ConfigError) as caught:
        Settings.from_env({}).require_key()
    assert caught.value.exit_code == 2
    assert "anytype auth apikey create" in caught.value.hint


@pytest.mark.parametrize(
    "a, b, expected",
    [
        ("lr5sfu", "lr5sfu", True),
        ("lr5sfu", "bafyreixyzlr5sfu.17lnep2udt5yl", True),
        ("bafyreixyzlr5sfu.17lnep2udt5yl", "lr5sfu", True),
        ("bafyreixyzlr5sfu.17lnep2udt5yl", "bafyreixyzlr5sfu.17lnep2udt5yl", True),
        ("bafyreiaaalr5sfu.17lnep2udt5yl", "bafyreibbblr5sfu.other", False),
        ("lr5sfu", "abc123", False),
        ("lr5sfu", "bafyreixyzabc123.17lnep2udt5yl", False),
    ],
)
def test_same_space_accepts_both_spellings_of_an_id(a, b, expected):
    assert same_space(a, b) is expected
