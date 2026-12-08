"""Filling the shared style sheet and page scripts from the app's identity (BR2.7, BR2.9).

The kit's style sheet is the journal's, written with the design system's "accent"
token. An app whose identity names another accent token gets that token's colours
in the same places; an app naming "accent" gets the journal's bytes unchanged.

The page scripts hold two placeholders, filled from the identity: the phone
storage key prefix and the page-script header. Nothing else in them changes
(functional-spec, open item OI-1).
"""

from appkit.core.tokens import ACCENT_TOKENS, accent, rgb

PHONE_KEY_PREFIX = "__APPKIT_PHONE_KEY_PREFIX__"
SCRIPT_HEADER = "__APPKIT_SCRIPT_HEADER__"
PLACEHOLDER_START = "__APPKIT_"

# The token the kit's style sheet is written with.
WRITTEN_WITH = "accent"


class FillError(ValueError):
    """A shared file doesn't hold what the filler expects. Names the file only."""


def fill_script(text, app, name="script"):
    """A page script with its placeholders filled from `app` (an AppIdentity)."""
    filled = text.replace(PHONE_KEY_PREFIX, app.phone_key_prefix).replace(
        SCRIPT_HEADER, app.script_header
    )
    if PLACEHOLDER_START in filled:
        raise FillError(f"{name}: an unknown placeholder is left")
    return filled


def _shadow(colour):
    red, green, blue = rgb(colour)
    return f"rgba({red}, {green}, {blue}, .25)"


def _accent_spots(token):
    """The exact pieces of the style sheet that carry an accent token's colours."""
    return [
        f"--accent: {token.light};",
        f"--accent-soft: {token.light_soft};",
        f"--shadow-accent: 0 8px 24px {_shadow(token.light)};",
        f"--accent: {token.dark};",
        f"--accent-soft: {token.dark_soft};",
    ]


def fill_style_sheet(text, accent_name, name="app.css"):
    """The style sheet with `accent_name`'s colours in the accent token's places.

    Each place must appear exactly once, or a FillError is raised, so a change to
    the style sheet can't leave a colour unfilled. Raises KeyError for a name that
    isn't an accent token (the identity reader refuses those first).
    """
    written = ACCENT_TOKENS[WRITTEN_WITH]
    wanted = accent(accent_name)
    olds, news = _accent_spots(written), _accent_spots(wanted)
    pieces = [text]
    for old in olds:
        if text.count(old) != 1:
            raise FillError(f"{name}: an accent colour place isn't found exactly once")
    # Split on every old piece first, then join with the new ones, so a new colour
    # that equals another old one is never replaced twice.
    for old, new in zip(olds, news, strict=True):
        pieces = [part for piece in pieces for part in _swap(piece, old, new)]
    return "".join(piece if isinstance(piece, str) else piece[0] for piece in pieces)


def _swap(piece, old, new):
    """Split a text piece on `old`, putting `new` in its place as a finished piece.
    Finished pieces (one-item tuples) are never looked at again."""
    if not isinstance(piece, str) or old not in piece:
        return [piece]
    before, after = piece.split(old, 1)
    return [before, (new,), after]
