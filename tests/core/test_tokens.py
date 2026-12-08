"""The accent colour is a design-token name, never a raw colour (BR2.9). New for the kit."""

from django.test import SimpleTestCase

from appkit.core import tokens
from appkit.core.identity import IdentityError, load_identity
from tests.helpers import IdentityFolder, identity_values


class AccentTokenTests(SimpleTestCase):
    def setUp(self):
        self.folder = IdentityFolder()
        self.addCleanup(self.folder.cleanup)

    def test_a_raw_colour_is_refused_as_the_accent_colour(self):
        for raw in ("#4F6B45", "#4f6b45", "rgb(79, 107, 69)", "green"):
            with self.subTest(raw=raw):
                path = self.folder.write(identity_values(accent_colour=raw))
                with self.assertRaises(IdentityError) as caught:
                    load_identity(path)
                message = str(caught.exception)
                self.assertEqual(
                    message,
                    "app-identity.toml: accent_colour is not an accent colour token "
                    "of the design system",
                )
                self.assertNotIn(raw, message)

    def test_every_token_in_the_table_is_accepted(self):
        for name in tokens.ACCENT_TOKENS:
            with self.subTest(name=name):
                path = self.folder.write(identity_values(accent_colour=name))
                self.assertEqual(load_identity(path).accent_colour, name)

    def test_the_accent_token_holds_the_journals_colours(self):
        self.assertEqual(
            tokens.accent("accent"),
            tokens.AccentToken("#4F6B45", "#DDE7D5", "#9DBB8E", "#2F3A2A"),
        )
        self.assertEqual(tokens.PAGE_BACKGROUND, "#FBF6EE")

    def test_every_token_colour_is_a_six_digit_colour(self):
        for name, token in tokens.ACCENT_TOKENS.items():
            for colour in (token.light, token.light_soft, token.dark, token.dark_soft):
                with self.subTest(name=name, colour=colour):
                    self.assertEqual(len(tokens.rgb(colour)), 3)

    def test_an_unknown_name_is_not_a_token(self):
        self.assertFalse(tokens.is_accent_token("made-up-pink"))
        self.assertFalse(tokens.is_accent_token(None))
        with self.assertRaises(KeyError):
            tokens.accent("made-up-pink")

    def test_rgb_refuses_anything_but_a_six_digit_colour(self):
        self.assertEqual(tokens.rgb("#4F6B45"), (79, 107, 69))
        for bad in ("4F6B45", "#4F6B4", "#4f6b45", "#GGGGGG"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                tokens.rgb(bad)
