"""Two made-up people on the kit's example app: neither can see, fetch or add to the
other's records, and a child record takes its owner from its parent, never from the
form (BR7.1, BR7.2, NFR2.5; contracts C7 and C8).

Built on the kit's own two-person test base (`TwoPersonTestCase`), as an app's test
would be. New for the kit (no journal source).
"""

from appkit.testing import TwoPersonTestCase, route_sweep
from kitdemo.models import Note, NoteTag

ALPACA_NOTE = "Made-up alpaca note"
BISON_NOTE = "Made-up bison note"


class KitDemoTwoPersonTests(TwoPersonTestCase):
    def setUp(self):
        super().setUp()
        self.alpaca = Note.objects.create(owner=self.person_a.account, text=ALPACA_NOTE)
        self.bison = Note.objects.create(owner=self.person_b.account, text=BISON_NOTE)
        NoteTag.for_note(self.alpaca, "made-up-alpaca-tag").save()
        NoteTag.for_note(self.bison, "made-up-bison-tag").save()
        for person in self.people:
            self.keep(person)
        self.notes = {self.person_a.name: self.alpaca, self.person_b.name: self.bison}

    def rows_of(self, person):
        notes = list(Note.objects.filter(owner=person.account).order_by("pk").values())
        tags = list(NoteTag.objects.filter(owner=person.account).order_by("pk").values())
        return {"notes": notes, "tags": tags}

    def test_each_list_shows_only_its_own_notes(self):
        for viewer, other in self.pairs():
            with self.subTest(viewer=viewer.name):
                page = self.device_of(viewer).get("/")
                self.assertEqual(page.status_code, 200)
                text = page.content.decode()
                self.assertIn(viewer.words[0], text)
                self.assert_none_of_their_words(text, other)

    def test_the_others_note_answers_not_found_as_a_missing_one(self):
        for viewer, other in self.pairs():
            theirs = self.notes[other.name]
            missing = f"/notes/{theirs.pk + 1000}"
            with self.subTest(viewer=viewer.name):
                visited = route_sweep(self.device_of(viewer), [f"/notes/{theirs.pk}", missing])
                self.assertEqual(visited, 2)
                page = self.device_of(viewer).get(f"/notes/{theirs.pk}")
                self.assert_none_of_their_words(page.content.decode(), other)
            self.assert_unchanged(other)

    def test_each_opens_their_own_note_with_their_own_tags(self):
        for viewer, other in self.pairs():
            with self.subTest(viewer=viewer.name):
                note = self.notes[viewer.name]
                page = self.device_of(viewer).get(f"/notes/{note.pk}")
                self.assertEqual(page.status_code, 200)
                self.assertContains(page, f"made-up-{viewer.words[0]}-tag")
                self.assert_none_of_their_words(page.content.decode(), other)

    def test_a_tag_cannot_be_added_to_the_others_note(self):
        for viewer, other in self.pairs():
            theirs = self.notes[other.name]
            with self.subTest(viewer=viewer.name):
                response = self.device_of(viewer).post(
                    f"/notes/{theirs.pk}", {"label": "made-up-intruder"}
                )
                self.assertEqual(response.status_code, 404)
            self.assert_unchanged(other)
        self.assertFalse(NoteTag.objects.filter(label="made-up-intruder").exists())

    def test_a_new_tag_takes_its_notes_owner_and_ignores_a_posted_owner(self):
        for viewer, other in self.pairs():
            note = self.notes[viewer.name]
            label = f"made-up-new-{viewer.name}"
            with self.subTest(viewer=viewer.name):
                response = self.device_of(viewer).post(
                    f"/notes/{note.pk}",
                    {"label": label, "owner": str(other.account.pk), "owner_id": other.account.pk},
                )
                self.assertEqual(response.status_code, 302)
                tag = NoteTag.objects.get(label=label)
                self.assertEqual(tag.owner, viewer.account)
            self.assert_unchanged(other)
            # The viewer changed their own rows on purpose; that is the new "before".
            self.keep(viewer)

    def test_a_new_note_ignores_a_posted_owner(self):
        for viewer, other in self.pairs():
            text = f"Made-up fresh note by {viewer.name}"
            with self.subTest(viewer=viewer.name):
                response = self.device_of(viewer).post(
                    "/", {"text": text, "owner": str(other.account.pk)}
                )
                self.assertEqual(response.status_code, 302)
                self.assertEqual(Note.objects.get(text=text).owner, viewer.account)
            self.assert_unchanged(other)
            self.keep(viewer)

    def test_a_signed_out_device_sees_no_note(self):
        device = self.device_of(self.person_a)
        device.post("/sign-out")
        response = device.get(f"/notes/{self.alpaca.pk}")
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(ALPACA_NOTE, response.content.decode())
