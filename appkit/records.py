"""Belongs to this person: the shared guard for a person's records (contract C8;
FR1.5, BR4.1 to BR4.3, BR2.10, ADR-003).

Every way to reach a person's records goes through here, and each one needs the
person:

- `require_person(person)` refuses a missing person before anything is read;
- `for_person(queryset, person)` keeps only that person's rows;
- `get_for_person(model, record_id, person)` finds one record by its id *and* its
  person, so someone else's record answers "not found", exactly as a missing one.

`PersonalRecord` is the base a new app's per-person model takes.

A child record (one that belongs to another record, such as a tag on a note)
takes its owner from its parent, on the server, never from the browser:

    tag = NoteTag(note=note, owner=note.owner, ...)

The contract names (C8) and the names the journal used before the kit (U2) are
the same four names plus `NoPerson`, so the U2 names need no separate alias.
"""

import uuid

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import models
from django.http import Http404

from appkit.access.models import Account

NO_PERSON_MESSAGE = "an account is required"

__all__ = [
    "NO_PERSON_MESSAGE",
    "NoPerson",
    "PersonalRecord",
    "for_person",
    "get_for_person",
    "require_person",
]


class NoPerson(ValueError):
    """No person was given. A `ValueError` with the journal's own message, so every
    caller that handled the journal's check handles this the same way."""

    def __init__(self):
        super().__init__(NO_PERSON_MESSAGE)


def require_person(person):
    """Return `person` unchanged if it names a person: an `Account`, an account's
    key (`uuid.UUID`) or that key as non-empty text. Refuses `None`, an empty value
    and a signed-out visitor with `NoPerson`. Makes no database query."""
    if not person or isinstance(person, AnonymousUser):
        raise NoPerson
    if isinstance(person, Account | uuid.UUID):
        return person
    if isinstance(person, str) and person.strip():
        return person
    raise NoPerson


def for_person(queryset, person, field="owner"):
    """Only `person`'s rows of `queryset`, matched on its `field` link (default
    `owner`, as `PersonalRecord` names it)."""
    require_person(person)
    return queryset.filter(**{field: person})


def get_for_person(model, record_id, person, field="owner"):
    """The record with this id that belongs to `person`. A missing id and someone
    else's record both raise `Http404`, so neither can be told apart."""
    rows = for_person(model._default_manager.all(), person, field)
    try:
        return rows.get(pk=record_id)
    except model.DoesNotExist, ValueError, TypeError, ValidationError:
        raise Http404 from None


class PersonalRecord(models.Model):
    """The base for a record that belongs to one person. `owner` is required and
    set on the server from the signed-in account, or, for a child record, from its
    parent's owner."""

    owner = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="+")

    class Meta:
        abstract = True
