"""The app icon draws the identity's letter, and the fillers refuse a shared file that
doesn't hold what they expect (BR2.8, BR2.9).

New for the kit (no journal source): the journal drew one fixed icon.
"""

import struct
import zlib
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from appkit.core.identity import AppIdentity, identity
from appkit.core.tokens import PAGE_BACKGROUND, AccentToken, accent
from appkit.web import icon
from appkit.web.fill import FillError, fill_script, fill_style_sheet
from tests.helpers import JOURNAL_VALUES, KIT_VALUES

JOURNAL = AppIdentity(**JOURNAL_VALUES, web_address=None)
KIT = AppIdentity(**KIT_VALUES, web_address=None)
STYLE_SHEET_FILE = Path(__file__).resolve().parents[2] / "appkit" / "web" / "assets" / "app.css"
MADE_UP_TOKEN = AccentToken(
    light="#123456", light_soft="#234567", dark="#345678", dark_soft="#456789"
)


def png_pixels(data):
    """The PNG's pixels as rows of (red, green, blue) tuples, from its 8-bit RGBA rows
    with no filter, as the kit writes them. Standard library only."""
    position, chunks = 8, {}
    while position < len(data):
        (length,) = struct.unpack(">I", data[position : position + 4])
        kind = data[position + 4 : position + 8]
        chunks.setdefault(kind, b"")
        chunks[kind] += data[position + 8 : position + 8 + length]
        position += 12 + length
    width, height = struct.unpack(">II", chunks[b"IHDR"][:8])
    raw = zlib.decompress(chunks[b"IDAT"])
    stride = width * 4 + 1
    rows = []
    for row in range(height):
        line = raw[row * stride + 1 : (row + 1) * stride]
        rows.append([tuple(line[i : i + 3]) for i in range(0, len(line), 4)])
    return rows


def hex_rgb(colour):
    return tuple(int(colour[i : i + 2], 16) for i in (1, 3, 5))


class LetterShapeTests(SimpleTestCase):
    def test_every_letter_a_to_z_has_a_shape(self):
        self.assertEqual(sorted(icon.LETTERS), [chr(code) for code in range(65, 91)])
        for letter, shape in icon.LETTERS.items():
            with self.subTest(letter=letter):
                self.assertEqual(len(shape), icon.ROWS)
                self.assertTrue(all(len(line) == icon.COLUMNS for line in shape))
                self.assertTrue(icon.letter_cells(letter))

    def test_the_letters_are_told_apart(self):
        drawn = {tuple(icon.letter_cells(letter)) for letter in icon.LETTERS}
        self.assertEqual(len(drawn), 26)


class IconTests(SimpleTestCase):
    def assert_letter_drawn(self, app):
        svg = icon.icon_svg(app)
        cells = icon.letter_cells(app.icon_letter)
        self.assertEqual(svg.count("h14v14h-14z"), len(cells))
        for column, row in cells:
            left, top = icon.LEFT + column * icon.CELL, icon.TOP + row * icon.CELL
            self.assertIn(f"M{left} {top}h", svg)
        self.assertIn(f'fill="{accent(app.accent_colour).light}"', svg)
        self.assertIn(f'fill="{PAGE_BACKGROUND}"', svg)

        pixels = png_pixels(icon.icon_png(app))
        self.assertEqual(len(pixels), icon.PNG_SIZE)
        middle = icon.CELL // 2
        for column, row in cells:
            x = icon.LEFT + column * icon.CELL + middle
            y = icon.TOP + row * icon.CELL + middle
            self.assertEqual(pixels[y][x], hex_rgb(PAGE_BACKGROUND))
        self.assertEqual(pixels[icon.PNG_SIZE // 2][4], hex_rgb(accent(app.accent_colour).light))

    def test_the_journals_icon_draws_j(self):
        self.assert_letter_drawn(JOURNAL)

    def test_the_made_up_identitys_icon_draws_its_letter(self):
        self.assertEqual(KIT.icon_letter, "K")
        self.assert_letter_drawn(KIT)

    def test_j_and_k_are_drawn_differently(self):
        self.assertNotEqual(icon.icon_svg(JOURNAL), icon.icon_svg(KIT))

    def test_the_served_icon_is_the_kits_own(self):
        self.assertIn("h14v14", icon.icon_svg(identity()))


class FillTests(SimpleTestCase):
    def test_an_unknown_placeholder_is_refused_naming_the_file(self):
        with self.assertRaises(FillError) as caught:
            fill_script("const x = '__APPKIT_MADE_UP__';", KIT, "made-up.js")
        self.assertEqual(str(caught.exception), "made-up.js: an unknown placeholder is left")

    def test_a_style_sheet_missing_an_accent_place_is_refused(self):
        with self.assertRaises(FillError) as caught:
            fill_style_sheet(":root { --bg: #FBF6EE; }", "accent", "made-up.css")
        self.assertIn("made-up.css", str(caught.exception))

    def test_an_accent_place_written_twice_is_refused(self):
        sheet = STYLE_SHEET_FILE.read_text(encoding="utf-8").replace(
            "--accent-soft: #DDE7D5;", "--accent-soft: #DDE7D5; --accent-soft: #DDE7D5;"
        )
        with self.assertRaises(FillError):
            fill_style_sheet(sheet, "accent")

    def test_another_accent_token_fills_all_five_places(self):
        sheet = STYLE_SHEET_FILE.read_text(encoding="utf-8")
        with patch.dict("appkit.core.tokens.ACCENT_TOKENS", {"made-up": MADE_UP_TOKEN}):
            filled = fill_style_sheet(sheet, "made-up")
        for colour in ("#123456", "#234567", "#345678", "#456789", "rgba(18, 52, 86, .25)"):
            self.assertEqual(filled.count(colour), 1, colour)
        for old in ("#4F6B45", "#DDE7D5", "#9DBB8E", "#2F3A2A", "rgba(79, 107, 69, .25)"):
            self.assertNotIn(old, filled)
