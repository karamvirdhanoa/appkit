"""The "belongs to this person" guard, with two made-up people (contract C8; FR1.5,
BR4.1 to BR4.3, BR2.10, NFR2.2, NFR2.3).

Lifted from the journal's `tests/sp2_untangle_identity/test_person_guard.py` at
`6ef01aa`. The guard checks have import-only changes. The journal's test made a
throwaway note model of its own; the kit's example app has real ones (`Note` and its
child `NoteTag`), so those are used instead. The checks on the journal's own helpers
stay in the journal.
"""

import uuid

from django.contrib.auth.models import AnonymousUser
from django.http import Http404
from django.test import SimpleTestCase, TestCase

from appkit import records
from appkit.records import (
    NO_PERSON_MESSAGE,
    NoPerson,
    PersonalRecord,
    for_person,
    get_for_person,
    require_person,
)
from kitdemo.models import Note, NoteTag
from tests.access.helpers import make_account


class RequirePersonTests(SimpleTestCase):
    def test_a_key_and_its_text_are_accepted_and_given_back(self):
        key = uuid.uuid4()
        self.assertIs(require_person(key), key)
        self.assertEqual(require_person(str(key)), str(key))

    def test_a_missing_person_is_refused_as_the_journal_refused_it(self):
        for value in (None, "", "   ", AnonymousUser(), 0, [], 12):
            with self.subTest(value=value), self.assertRaises(NoPerson) as caught:
                require_person(value)
            self.assertIsInstance(caught.exception, ValueError)
            self.assertEqual(str(caught.exception), NO_PERSON_MESSAGE)

    def test_the_base_is_abstract_with_a_required_owner(self):
        self.assertTrue(PersonalRecord._meta.abstract)
        owner = PersonalRecord._meta.get_field("owner")
        self.assertFalse(owner.null)
        self.assertEqual(owner.related_model._meta.label, "access.Account")

    def test_the_contract_names_and_u2s_names_are_both_importable(self):
        """C8's names and the names the journal used (BR2.10) are the same names."""
        for name in ("PersonalRecord", "for_person", "get_for_person", "require_person"):
            with self.subTest(name=name):
                self.assertIn(name, records.__all__)
                self.assertTrue(callable(getattr(records, name)))


class GuardWithRecordsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alex = make_account("made-up-alex")
        cls.sam = make_account("made-up-sam")
        cls.alex_note = Note.objects.create(owner=cls.alex, text="Made-up Zorblewick")
        cls.sam_note = Note.objects.create(owner=cls.sam, text="Made-up Quillamore")

    def test_an_account_is_accepted_without_a_query(self):
        with self.assertNumQueries(0):
            self.assertIs(require_person(self.alex), self.alex)
            require_person(self.alex.pk)
            require_person(str(self.alex.pk))

    def test_each_person_sees_only_their_own_rows(self):
        for person, note in ((self.alex, self.alex_note), (self.sam, self.sam_note)):
            for form in (person, person.pk, str(person.pk)):
                with self.subTest(person=person.internal_name, form=type(form).__name__):
                    found = list(for_person(Note.objects.all(), form))
                    self.assertEqual(found, [note])

    def test_rows_without_a_person_are_refused(self):
        for value in (None, "", AnonymousUser()):
            with self.subTest(value=value), self.assertRaises(NoPerson):
                for_person(Note.objects.all(), value)

    def test_a_person_gets_their_own_record_by_id(self):
        self.assertEqual(get_for_person(Note, self.alex_note.pk, self.alex), self.alex_note)
        self.assertEqual(get_for_person(Note, self.sam_note.pk, self.sam.pk), self.sam_note)

    def test_someone_elses_record_answers_not_found_both_ways(self):
        for viewer, other_note in ((self.alex, self.sam_note), (self.sam, self.alex_note)):
            with self.subTest(viewer=viewer.internal_name), self.assertRaises(Http404):
                get_for_person(Note, other_note.pk, viewer)
        self.assertEqual(Note.objects.get(pk=self.sam_note.pk).text, "Made-up Quillamore")

    def test_a_missing_or_malformed_id_answers_not_found(self):
        for record_id in (self.sam_note.pk + 1000, "made-up", None):
            with self.subTest(record_id=record_id), self.assertRaises(Http404):
                get_for_person(Note, record_id, self.alex)

    def test_a_lookup_without_a_person_is_refused_before_any_query(self):
        with self.assertNumQueries(0), self.assertRaises(NoPerson):
            get_for_person(Note, self.alex_note.pk, None)

    def test_a_child_record_takes_its_owner_from_its_parent(self):
        # The owner comes from the parent on the server, never from the browser.
        child = NoteTag.for_note(self.alex_note, "made-up-tag")
        child.save()
        self.assertEqual(child.owner, self.alex)
        self.assertEqual(get_for_person(NoteTag, child.pk, self.alex), child)
        with self.assertRaises(Http404):
            get_for_person(NoteTag, child.pk, self.sam)

    def test_deleting_a_person_deletes_their_records_only(self):
        self.sam.delete()
        self.assertEqual(list(Note.objects.all()), [self.alex_note])
