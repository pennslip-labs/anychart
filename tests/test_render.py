import json

import pytest
from conftest import PNG

from anychart.errors import RenderError
from anychart.http import HttpResponse
from anychart.render import SAMPLE_CHART_CONFIG, QuickChartRenderer, sample_chart_config


def test_sample_config_is_copied_and_retitled():
    config = sample_chart_config("Sprint")
    assert config["options"]["plugins"]["title"]["text"] == "Sprint"
    assert SAMPLE_CHART_CONFIG["options"]["plugins"]["title"]["text"] == "anychart demo chart"


def test_quickchart_posts_the_config_at_high_dpi(fake):
    fake.on("POST", "/chart", PNG)
    renderer = QuickChartRenderer(url="http://quickchart.test/chart", transport=fake)

    png = renderer.render({"type": "bar"}, width=640, height=360, scale=2)

    assert png == PNG
    body = json.loads(fake.requests[0].body)
    assert body == {
        "chart": {"type": "bar"},
        "width": 640,
        "height": 360,
        "devicePixelRatio": 2,
        "backgroundColor": "white",
        "format": "png",
        "version": "4",
    }


def test_quickchart_errors_are_render_errors(fake):
    fake.on("POST", "/chart", HttpResponse(400, {}, b"bad chart"))
    with pytest.raises(RenderError, match="HTTP 400: bad chart") as caught:
        QuickChartRenderer(url="http://quickchart.test/chart", transport=fake).render({})
    assert caught.value.exit_code == 6


def test_a_response_that_is_not_a_png_is_refused(fake):
    fake.on("POST", "/chart", b"<svg/>")
    with pytest.raises(RenderError, match="not return a PNG"):
        QuickChartRenderer(url="http://quickchart.test/chart", transport=fake).render({})
