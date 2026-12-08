"""The style sheet keeps to its colour tokens, and the places that repeat them agree
(docs/design-system.md). A new screen that writes a raw colour fails here.

Lifted from the journal's `tests/u1_first_slice/test_design_tokens.py` at `6ef01aa`,
with import-only changes. The icon check is written again: the journal drew one fixed
icon (`ICON_SVG`, `ACCENT`, `SAND`); the kit draws the identity's letter from the
token table (`appkit.core.tokens`).
"""

import json
import re
from pathlib import Path

from django.test import SimpleTestCase

from appkit.core.identity import identity
from appkit.core.tokens import ACCENT_TOKENS, PAGE_BACKGROUND, accent
from appkit.web import icon

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "appkit" / "web"
STYLE_SHEET = (WEB / "assets" / "app.css").read_text(encoding="utf-8")
BASE_PAGE = (WEB / "templates" / "web" / "base.html").read_text(encoding="utf-8")
TOKEN_BLOCK = re.compile(r":root\s*\{[^}]*\}")
RAW_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch)\(")


def token_blocks():
    """The light `:root` block first, then the dark one inside the media query."""
    return TOKEN_BLOCK.findall(STYLE_SHEET)


def tokens(block):
    return dict(re.findall(r"(--[a-z-]+):\s*([^;]+);", block))


class ColourTokenTests(SimpleTestCase):
    def test_there_is_a_light_and_a_dark_set(self):
        self.assertEqual(len(token_blocks()), 2)

    def test_no_raw_colour_is_written_outside_the_token_blocks(self):
        outside = TOKEN_BLOCK.sub("", STYLE_SHEET)
        outside = re.sub(r"/\*.*?\*/", "", outside, flags=re.S)
        self.assertEqual(RAW_COLOUR.findall(outside), [], "Use a var(--token) from the guide.")

    def test_every_token_used_is_defined(self):
        defined = set(tokens(token_blocks()[0])) | set(tokens(token_blocks()[1]))
        used = set(re.findall(r"var\((--[a-z-]+)\)", STYLE_SHEET))
        self.assertEqual(used - defined, set())

    def test_the_dark_set_changes_only_tokens_the_light_set_has(self):
        light, dark = (tokens(block) for block in token_blocks())
        self.assertEqual(set(dark) - set(light), set())


class RepeatedColourTests(SimpleTestCase):
    """Colours that can't read the style sheet are held to it here."""

    def test_the_phone_theme_colour_tags_match_the_page_colours(self):
        light, dark = (tokens(block) for block in token_blocks())
        found = dict(
            (scheme, colour.upper())
            for colour, scheme in re.findall(
                r'name="theme-color" content="(#[0-9A-Fa-f]{6})"'
                r' media="\(prefers-color-scheme: (\w+)\)"',
                BASE_PAGE,
            )
        )
        self.assertEqual(found, {"light": light["--bg"].upper(), "dark": dark["--bg"].upper()})

    def test_the_token_table_matches_the_style_sheets_accent(self):
        light, dark = (tokens(block) for block in token_blocks())
        written = ACCENT_TOKENS["accent"]
        self.assertEqual(written.light, light["--accent"].upper())
        self.assertEqual(written.light_soft, light["--accent-soft"].upper())
        self.assertEqual(written.dark, dark["--accent"].upper())
        self.assertEqual(written.dark_soft, dark["--accent-soft"].upper())
        self.assertEqual(PAGE_BACKGROUND, light["--bg"].upper())

    def test_the_app_icon_uses_the_accent_and_page_colours(self):
        app = identity()
        svg = icon.icon_svg(app)
        self.assertIn(f'fill="{accent(app.accent_colour).light}"', svg)
        self.assertIn(f'fill="{PAGE_BACKGROUND}"', svg)

    def test_the_home_screen_manifest_uses_the_page_colour(self):
        light = tokens(token_blocks()[0])
        manifest = json.loads(icon.manifest_text("/", ("/a.svg", "/a.png")))
        self.assertEqual(manifest["theme_color"], light["--bg"].upper())
        self.assertEqual(manifest["background_color"], light["--bg"].upper())
