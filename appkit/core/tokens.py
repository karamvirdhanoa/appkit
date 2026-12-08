"""The design-token table for an app's accent colour (BR2.9, NFR11.2, docs/design-system.md).

An app's identity names its accent colour by token name, never as a raw colour. The kit
turns the name into colours only through this table, which holds the tokens that pass
contrast. The style sheet, the icons and nothing else read the colours from here.

This module imports nothing from Django, so the identity reader and the scripts can use it.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class AccentToken:
    """One accent token's colours, light and dark, as the style sheet's tokens hold them."""

    light: str
    light_soft: str
    dark: str
    dark_soft: str


# The design system's accent tokens. Today the guide has one: sage, the journal's
# "--accent". A new token is added to docs/design-system.md first, then here.
ACCENT_TOKENS = {
    "accent": AccentToken(
        light="#4F6B45",
        light_soft="#DDE7D5",
        dark="#9DBB8E",
        dark_soft="#2F3A2A",
    ),
}

# The page colour the icons draw the letter in (the style sheet's light "--bg").
PAGE_BACKGROUND = "#FBF6EE"

HEX_COLOUR = re.compile(r"^#[0-9A-F]{6}$")


def is_accent_token(name):
    """Whether `name` is an accent token's name. A raw colour never is."""
    return isinstance(name, str) and name in ACCENT_TOKENS


def accent(name):
    """The colours of an accent token. Raises KeyError for a name not in the table."""
    return ACCENT_TOKENS[name]


def rgb(colour):
    """A "#RRGGBB" colour as three numbers."""
    if not HEX_COLOUR.match(colour):
        raise ValueError("not a #RRGGBB colour")
    return tuple(int(colour[i : i + 2], 16) for i in (1, 3, 5))
