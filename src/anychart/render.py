"""Chart.js configs and the renderers that turn them into PNG images.

A renderer is anything with ``render(config, width=, height=, scale=) -> bytes``
that returns PNG bytes. :class:`QuickChartRenderer` is the only one so far.
**It sends the chart config, including its labels and values, to
quickchart.io.** An offline renderer is planned after the MVP.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Protocol

from anychart.http import HttpRequest, Transport, TransportError, urllib_transport
from anychart.errors import RenderError

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DEFAULT_WIDTH = 800
DEFAULT_HEIGHT = 450
DEFAULT_SCALE = 2.0
QUICKCHART_URL = "https://quickchart.io/chart"
# QuickChart defaults to Chart.js v2, which ignores v3+ options such as
# ``options.plugins.title`` and ``scales.y``. anychart writes v4 configs.
CHARTJS_VERSION = "4"

DEFAULT_PALETTE = ["#4CAF50", "#2196F3", "#FF9800", "#9C27B0", "#F44336", "#00BCD4"]

SAMPLE_CHART_CONFIG: dict[str, Any] = {
    "type": "bar",
    "data": {
        "labels": ["Done", "In Progress", "To Do"],
        "datasets": [
            {
                "label": "Sample Tasks",
                "data": [95, 32, 44],
                "backgroundColor": DEFAULT_PALETTE[:3],
                "borderRadius": 6,
            }
        ],
    },
    "options": {
        "plugins": {
            "legend": {"display": False},
            "title": {
                "display": True,
                "text": "anychart demo chart",
                "font": {"size": 18},
            },
        },
        "scales": {"y": {"beginAtZero": True}},
    },
}


def sample_chart_config(title: str | None = None) -> dict[str, Any]:
    """A copy of the demo bar chart, optionally with a different title."""
    config = copy.deepcopy(SAMPLE_CHART_CONFIG)
    if title:
        config["options"]["plugins"]["title"]["text"] = title
    return config


class Renderer(Protocol):
    name: str

    def render(
        self,
        config: dict[str, Any],
        *,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        scale: float = DEFAULT_SCALE,
    ) -> bytes: ...


class QuickChartRenderer:
    """Render through the QuickChart web service. Sends the chart data to quickchart.io."""

    name = "quickchart"

    def __init__(
        self,
        url: str = QUICKCHART_URL,
        transport: Transport | None = None,
        timeout: float = 30.0,
        background: str = "white",
    ) -> None:
        self.url = url
        self.transport = transport or urllib_transport
        self.timeout = timeout
        self.background = background

    def render(
        self,
        config: dict[str, Any],
        *,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        scale: float = DEFAULT_SCALE,
    ) -> bytes:
        payload = {
            "chart": config,
            "width": width,
            "height": height,
            "devicePixelRatio": scale,
            "backgroundColor": self.background,
            "format": "png",
            "version": CHARTJS_VERSION,
        }
        request = HttpRequest(
            "POST",
            self.url,
            {"Content-Type": "application/json", "Accept": "image/png"},
            json.dumps(payload).encode("utf-8"),
            self.timeout,
        )
        try:
            response = self.transport(request)
        except TransportError as error:
            raise RenderError(f"Could not reach QuickChart at {self.url}: {error}") from error
        if response.status >= 400:
            detail = response.body[:300].decode("utf-8", errors="replace")
            raise RenderError(f"QuickChart answered HTTP {response.status}: {detail}")
        if not response.body.startswith(PNG_MAGIC):
            raise RenderError("QuickChart did not return a PNG image.")
        return response.body
