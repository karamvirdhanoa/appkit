"""Two made-up models for the kit's tests (BR7.1, BR7.2, contract C8).

`Note` is the one per-person record. `NoteTag` is a child record: its owner is
always its note's owner, set on the server, never taken from a form.
"""

from django.db import models
from django.utils import timezone

from appkit.records import PersonalRecord

NOTE_TEXT_MAX = 200
TAG_LABEL_MAX = 40


class Note(PersonalRecord):
    text = models.CharField(max_length=NOTE_TEXT_MAX)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]


class NoteTag(PersonalRecord):
    note = models.ForeignKey(Note, on_delete=models.CASCADE, related_name="tags")
    label = models.CharField(max_length=TAG_LABEL_MAX)

    class Meta:
        ordering = ["id"]

    @classmethod
    def for_note(cls, note, label):
        """A new tag on `note`, owned by the note's owner (BR7.2)."""
        return cls(note=note, owner=note.owner, label=label)
