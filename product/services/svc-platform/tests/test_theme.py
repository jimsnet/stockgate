from __future__ import annotations

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from wms_platform.theme import DEFAULT_THEME, Theme


def theme_with(path: tuple[str, ...], value: Any) -> dict[str, Any]:
    data = copy.deepcopy(DEFAULT_THEME.to_json())
    node: Any = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return data


def test_default_theme_round_trips_with_documented_keys() -> None:
    data = DEFAULT_THEME.to_json()
    assert Theme.model_validate(data) == DEFAULT_THEME
    assert data["color"]["primaryForeground"] == "#ffffff"  # type: ignore[index]
    assert data["typography"]["baseSizePx"] == 16  # type: ignore[index]


@pytest.mark.parametrize(
    "color", ["#fff", "#0b6e4f", "#0b6e4fcc", "rgb(1, 2, 3)", "rgba(1,2,3,.5)", "hsl(200, 50%, 40%)"]
)
def test_accepts_normal_colors(color: str) -> None:
    Theme.model_validate(theme_with(("color", "primary"), color))


@pytest.mark.parametrize(
    "color",
    [
        "red; background: url(http://evil)",
        "url(http://evil)",
        "#fff}body{display:none",
        "expression(alert(1))",
        "var(--x)",
        "",
        "#12",
        "rgb(1,2)",
        "#fff\n",
    ],
)
def test_rejects_css_injection_in_colors(color: str) -> None:
    with pytest.raises(ValidationError):
        Theme.model_validate(theme_with(("color", "primary"), color))


@pytest.mark.parametrize("value", ["8px", "0.5rem", "12.5px"])
def test_accepts_lengths(value: str) -> None:
    Theme.model_validate(theme_with(("radius", "md"), value))


@pytest.mark.parametrize("value", ["8", "8px; color:red", "calc(1px)", "-4px", "100%"])
def test_rejects_bad_lengths(value: str) -> None:
    with pytest.raises(ValidationError):
        Theme.model_validate(theme_with(("radius", "md"), value))


@pytest.mark.parametrize("value", ["a;b", "x}y", "url(x)", '"Inter, sans', "a\nb", "<script>"])
def test_rejects_bad_font_stacks(value: str) -> None:
    with pytest.raises(ValidationError):
        Theme.model_validate(theme_with(("typography", "fontSans"), value))


def test_rejects_unknown_keys_and_out_of_range_sizes() -> None:
    with pytest.raises(ValidationError):
        Theme.model_validate(theme_with(("color", "sneaky"), "#fff"))
    with pytest.raises(ValidationError):
        Theme.model_validate(theme_with(("typography", "baseSizePx"), 99))
    with pytest.raises(ValidationError):
        Theme.model_validate(theme_with(("mode",), "neon"))
