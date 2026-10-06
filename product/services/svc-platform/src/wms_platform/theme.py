"""Theme tokens (docs/design/09-branding-and-theming.md).

The web app writes these values into CSS custom properties, so anything an admin can store must be
restricted to harmless forms: no ``url()``, no ``;``, no ``}``, no expressions.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

_COLOR = re.compile(
    r"^(#[0-9a-fA-F]{3,8}"
    r"|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*(,\s*(0|1|0?\.\d+)\s*)?\)"
    r"|hsla?\(\s*\d{1,3}(deg)?\s*,\s*\d{1,3}%\s*,\s*\d{1,3}%\s*(,\s*(0|1|0?\.\d+)\s*)?\))$"
)
_LENGTH = re.compile(r"^\d{1,3}(\.\d{1,2})?(px|rem|em)$")
_FONT_STACK = re.compile(r"^[A-Za-z0-9 ,\"'_-]{1,200}$")


def _matches(pattern: re.Pattern[str], what: str) -> AfterValidator:
    def check(value: str) -> str:
        if not pattern.fullmatch(value):  # fullmatch: "$" would also accept a trailing newline
            raise ValueError(f"not a valid {what}")
        return value

    return AfterValidator(check)


def _balanced_quotes(value: str) -> str:
    # an unbalanced quote could swallow the rest of a stylesheet if a client interpolates the value
    if value.count('"') % 2 or value.count("'") % 2:
        raise ValueError("unbalanced quotes")
    return value


Color = Annotated[str, _matches(_COLOR, "color (hex, rgb[a] or hsl[a])")]
Length = Annotated[str, _matches(_LENGTH, "length (px, rem or em)")]
FontStack = Annotated[str, _matches(_FONT_STACK, "font family list"), AfterValidator(_balanced_quotes)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Colors(_Strict):
    background: Color
    foreground: Color
    surface: Color
    primary: Color
    primary_foreground: Color = Field(alias="primaryForeground")
    accent: Color
    muted: Color
    border: Color
    danger: Color
    success: Color
    warning: Color

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Radius(_Strict):
    sm: Length
    md: Length
    lg: Length


class Typography(_Strict):
    font_sans: FontStack = Field(alias="fontSans")
    font_display: FontStack = Field(alias="fontDisplay")
    base_size_px: int = Field(alias="baseSizePx", ge=12, le=24)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Theme(_Strict):
    color: Colors
    radius: Radius
    typography: Typography
    mode: Literal["light", "dark"] = "light"

    def to_json(self) -> dict[str, object]:
        return self.model_dump(by_alias=True)


# Neutral defaults: structural tokens only, overridable per tenant. Not tied to any brand.
DEFAULT_THEME = Theme.model_validate(
    {
        "color": {
            "background": "#f7f8fa",
            "foreground": "#12141a",
            "surface": "#ffffff",
            "primary": "#0b6e4f",
            "primaryForeground": "#ffffff",
            "accent": "#c45d26",
            "muted": "#e8ebf0",
            "border": "#d5dae3",
            "danger": "#b42318",
            "success": "#1b7f4e",
            "warning": "#a15c00",
        },
        "radius": {"sm": "4px", "md": "8px", "lg": "12px"},
        "typography": {
            "fontSans": '"IBM Plex Sans", "Noto Sans", sans-serif',
            "fontDisplay": '"IBM Plex Sans", "Noto Sans", sans-serif',
            "baseSizePx": 16,
        },
        "mode": "light",
    }
)

_DARK = Theme.model_validate(
    {
        "color": {
            "background": "#111418",
            "foreground": "#e8eaed",
            "surface": "#1b1f24",
            "primary": "#4cc38a",
            "primaryForeground": "#0b1410",
            "accent": "#f0a35e",
            "muted": "#262b31",
            "border": "#353b43",
            "danger": "#f97066",
            "success": "#4cc38a",
            "warning": "#f5b74f",
        },
        "radius": DEFAULT_THEME.radius.model_dump(),
        "typography": DEFAULT_THEME.typography.model_dump(by_alias=True),
        "mode": "dark",
    }
)

_HIGH_CONTRAST = Theme.model_validate(
    {
        "color": {
            "background": "#ffffff",
            "foreground": "#000000",
            "surface": "#ffffff",
            "primary": "#003d99",
            "primaryForeground": "#ffffff",
            "accent": "#8a3c00",
            "muted": "#e6e6e6",
            "border": "#000000",
            "danger": "#a30000",
            "success": "#005c2e",
            "warning": "#6b4200",
        },
        "radius": {"sm": "2px", "md": "4px", "lg": "6px"},
        "typography": {**DEFAULT_THEME.typography.model_dump(by_alias=True), "baseSizePx": 18},
        "mode": "light",
    }
)

# Built-in themes every tenant has; read-only, copied when an admin wants a variant. Ids are not UUIDs, so
# they can never collide with a saved theme. Names are English; the web app shows its own translation.
PRESETS: dict[str, tuple[str, Theme]] = {
    "light": ("Light", DEFAULT_THEME),
    "dark": ("Dark", _DARK),
    "contrast": ("High contrast", _HIGH_CONTRAST),
}
