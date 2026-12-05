import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import BASE, KEY, PAGE, SPACE, FakeRenderer, page_document, spaces_page, unreachable

from anychart import __version__
from anychart.cli import DEMO_FILENAME, main, resolve_output_path


def run(argv, env, fake=None, renderer=None):
    out, err = io.StringIO(), io.StringIO()
    code = main(argv, env=env, transport=fake, renderer=renderer, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def whoami():
    return {
        "api": {"version": "2025-11-08"},
        "key_status": "scoped",
        "grant": {"restricted": False, "all_spaces": True, "permission": "rw"},
    }


# ------------------------------------------------------------- output path
# (These replace the old ``resolve_export_path`` tests: the folder prompt is
# now the ``--out`` option, and the default is the current folder.)


def test_no_out_option_writes_the_demo_png_in_the_current_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert resolve_output_path("  ") == tmp_path.resolve() / DEMO_FILENAME


def test_an_out_folder_receives_the_default_filename(tmp_path):
    assert resolve_output_path(str(tmp_path)) == tmp_path.resolve() / DEMO_FILENAME
    assert resolve_output_path(str(tmp_path / "new") + "/") == tmp_path.resolve() / "new" / DEMO_FILENAME


def test_an_out_file_is_used_as_given(tmp_path):
    assert resolve_output_path(str(tmp_path / "x.png")) == tmp_path.resolve() / "x.png"


# ------------------------------------------------------------------ basics


def test_version(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["--version"])
    assert caught.value.code == 0
    assert capsys.readouterr().out.strip() == f"anychart {__version__}"


def test_no_command_prints_help_and_exits_2(env):
    code, out, err = run([], env)
    assert code == 2 and "usage: anychart" in err and out == ""


def test_python_dash_m_works():
    src = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run(
        [sys.executable, "-m", "anychart", "--version"],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(src)},
    )
    assert result.returncode == 0 and __version__ in result.stdout


# ------------------------------------------------------------------ doctor


def test_doctor_reports_connection_spaces_and_write_space(fake, env):
    fake.on("GET", "/v2/auth/whoami", whoami())
    fake.on("GET", "/v2/spaces", spaces_page((SPACE, "claude testing grounds"), ("abc123", "Personal")))

    code, out, err = run(["doctor"], env, fake)

    assert code == 0, err
    result = json.loads(out)
    assert result["schema"] == "anychart.doctor/1"
    assert result["ok"] is True
    assert result["base_url"] == BASE
    assert result["server"]["api_version"] == "2025-11-08"
    assert result["spaces"] == [
        {"id": SPACE, "name": "claude testing grounds"},
        {"id": "abc123", "name": "Personal"},
    ]
    assert result["write_space"]["visible"] is True
    assert result["write_space"]["name"] == "claude testing grounds"
    assert [c["status"] for c in result["checks"]] == ["ok", "ok", "ok", "ok"]
    assert KEY not in out + err


def test_doctor_without_a_key_exits_2(fake):
    code, out, _ = run(["doctor"], {"ANYTYPE_API_BASE_URL": BASE}, fake)
    assert code == 2
    assert json.loads(out)["checks"][0] == {"check": "api key", "status": "fail", "detail": "No API key: set ANYTYPE_API_KEY."}
    assert fake.requests == []


def test_doctor_when_anytype_is_not_running_exits_3_with_a_hint(env):
    code, out, err = run(["doctor"], env, unreachable)
    assert code == 3
    assert json.loads(out)["ok"] is False
    assert "31012" in err


def test_doctor_warns_when_the_write_space_is_not_visible(fake, env):
    fake.on("GET", "/v2/auth/whoami", whoami())
    fake.on("GET", "/v2/spaces", spaces_page(("abc123", "Personal")))

    code, out, _ = run(["doctor"], env, fake)

    result = json.loads(out)
    assert code == 0
    assert result["write_space"]["visible"] is False
    assert result["checks"][-1]["status"] == "warn"


def test_doctor_table_format(fake, env):
    fake.on("GET", "/v2/auth/whoami", whoami())
    fake.on("GET", "/v2/spaces", spaces_page((SPACE, "Testing")))
    code, out, _ = run(["doctor", "--format", "table"], env, fake)
    assert code == 0
    assert "check" in out and "connection" in out and not out.startswith("{")


def test_global_options_work_before_the_command(fake, env):
    fake.on("GET", "/v2/auth/whoami", whoami())
    fake.on("GET", "/v2/spaces", spaces_page((SPACE, "Testing")))
    code, out, _ = run(["--base-url", "http://other.test", "doctor"], env, fake)
    assert code == 0
    assert json.loads(out)["base_url"] == "http://other.test"
    assert fake.requests[0].url.startswith("http://other.test/")


# -------------------------------------------------------------------- demo


def test_demo_renders_to_a_file_without_touching_anytype(fake, env, tmp_path):
    renderer = FakeRenderer()
    target = tmp_path / "out.png"

    code, out, _ = run(["demo", "--out", str(target), "--title", "Hello"], env, fake, renderer)

    assert code == 0
    assert target.read_bytes() == renderer.png
    result = json.loads(out)
    assert result == {
        "schema": "anychart.demo/1",
        "renderer": "fake",
        "image": {"path": str(target.resolve()), "bytes": len(renderer.png)},
        "push": None,
    }
    assert renderer.configs[0]["options"]["plugins"]["title"]["text"] == "Hello"
    assert fake.requests == []


def test_demo_push_puts_the_chart_on_the_page(fake, env, tmp_path):
    fake.on("GET", f"/v2/spaces/{SPACE}/objects/{PAGE}", page_document([{"id": "img", "type": "image", "object_id": "old"}]), times=1)
    fake.on("GET", f"/v2/spaces/{SPACE}/objects/{PAGE}", page_document([{"id": "img", "type": "image", "object_id": "file-1"}]))
    fake.on("POST", f"/v2/spaces/{SPACE}/files", {"id": "file-1"}, status=201)
    fake.on("PATCH", f"/v2/spaces/{SPACE}/objects/{PAGE}", {})

    code, out, err = run(
        ["demo", "--out", str(tmp_path), "--push", "--space", SPACE, "--page", PAGE],
        env,
        fake,
        FakeRenderer(),
    )

    assert code == 0, err
    push = json.loads(out)["push"]
    assert (push["action"], push["file_id"], push["verified"]) == ("replaced", "file-1", True)


def test_demo_push_defaults_to_the_write_space(fake, env, tmp_path):
    env["ANYTYPE_WRITE_SPACE_ID"] = SPACE
    fake.on("GET", f"/v2/spaces/{SPACE}/objects/{PAGE}", page_document([]), times=1)
    fake.on("GET", f"/v2/spaces/{SPACE}/objects/{PAGE}", page_document([{"id": "n", "type": "image", "object_id": "file-1"}]))
    fake.on("POST", f"/v2/spaces/{SPACE}/files", {"id": "file-1"}, status=201)
    fake.on("PATCH", f"/v2/spaces/{SPACE}/objects/{PAGE}", {})

    code, out, err = run(["demo", "--out", str(tmp_path), "--push", "--page", PAGE], env, fake, FakeRenderer())

    assert code == 0, err
    assert json.loads(out)["push"]["action"] == "inserted"


def test_demo_push_needs_a_page(env, tmp_path):
    code, out, _ = run(["demo", "--out", str(tmp_path), "--push"], env, renderer=FakeRenderer())
    error = json.loads(out)
    assert code == 2
    assert error["schema"] == "anychart.error/1"
    assert error["error"]["kind"] == "config"


def test_demo_push_to_another_space_exits_4(fake, env, tmp_path):
    code, out, _ = run(
        ["demo", "--out", str(tmp_path), "--push", "--space", "other1", "--page", PAGE],
        env,
        fake,
        FakeRenderer(),
    )
    assert code == 4
    assert json.loads(out)["error"]["kind"] == "write_refused"
    assert fake.requests == []
