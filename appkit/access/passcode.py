"""PasscodeLock: each person's 6-digit passcode and their wrong-guess count.

Owns the Passcode record (appkit/access/models.py). Only a salted hash is stored, made
with Django's configured Argon2 hasher, so nothing here is hand-rolled (NFR1).

Every guess first claims a slot with one atomic update that adds one to the
count only while it is below the limit, and only then is the passcode checked,
outside the write (ADR-003). So no more than GUESS_LIMIT wrong guesses are ever
checked, even when many arrive at once (FR3.5). A right passcode resets the
count. "Locked out" is not stored: it means the count has reached the limit.

The count is separate from the password's limit (ADR-006). This block never
signs anyone in (FR4.1) and never looks at another person's passcode (FR1.4):
every operation takes the signed-in account from its caller.
"""

import enum
import logging
import re
from dataclasses import dataclass

from django.contrib.auth.hashers import check_password, make_password
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from appkit.access.models import Passcode
from appkit.core.identity import logger_name

logger = logging.getLogger(logger_name("access"))

PASSCODE_LENGTH = 6
# 10 wrong guesses in a row, then the password must be re-checked (FR3.2). Changeable.
GUESS_LIMIT = 10
# "N guesses left" shows once this many or fewer remain (FR2.4).
SHOW_GUESSES_LEFT_FROM = 3

# ASCII digits only: Python's \d would also accept other scripts' digits.
PASSCODE_SHAPE = re.compile(rf"[0-9]{{{PASSCODE_LENGTH}}}")


class Outcome(enum.Enum):
    RIGHT = "right"
    WRONG = "wrong"
    LOCKED_OUT = "locked_out"
    NO_PASSCODE = "no_passcode"


@dataclass(frozen=True)
class Verdict:
    outcome: Outcome
    guesses_left: int = 0

    @property
    def is_right(self):
        return self.outcome is Outcome.RIGHT

    @property
    def show_guesses_left(self):
        return self.outcome is Outcome.WRONG and 0 < self.guesses_left <= SHOW_GUESSES_LEFT_FROM


class PasscodeRefused(Exception):
    """A set, change, turn-off or replace was refused. `reason` says why, and
    `verdict` carries the current-passcode check when that was the cause."""

    def __init__(self, reason, verdict=None):
        super().__init__(reason)
        self.reason = reason
        self.verdict = verdict


# Reasons, which the screens turn into messages. None of them repeats a value.
BAD_SHAPE = "bad_shape"
MISMATCH = "mismatch"
ALREADY_SET = "already_set"
NOT_SET = "not_set"
WRONG_CURRENT = "wrong_current"
NO_RECHECK = "no_recheck"


def is_passcode_shape(text):
    return isinstance(text, str) and PASSCODE_SHAPE.fullmatch(text) is not None


def has_passcode(account_id):
    return Passcode.objects.filter(account_id=account_id).exists()


def is_locked_out(account_id):
    return Passcode.objects.filter(account_id=account_id, wrong_in_a_row__gte=GUESS_LIMIT).exists()


def claim_guess_slot(account_id):
    """Count one guess before it is checked. False when the limit is already reached
    or the person has no passcode. One UPDATE, so parallel guesses can't share a slot."""
    claimed = Passcode.objects.filter(account_id=account_id, wrong_in_a_row__lt=GUESS_LIMIT).update(
        wrong_in_a_row=F("wrong_in_a_row") + 1
    )
    return claimed == 1


def reset_count(account_id):
    """A right passcode starts the count again (FR3.3)."""
    Passcode.objects.filter(account_id=account_id).update(wrong_in_a_row=0)


def clear_lockout(account_id):
    """After a password sign-in or re-check, the old passcode works again (FR3.3)."""
    reset_count(account_id)


def verify(account_id, passcode):
    """Check a passcode guess for the signed-in person (FR2.2 to FR2.4, FR3.1 to FR3.5).

    A guess that isn't 6 digits can never be right, so it is refused without
    using up a guess. The hash is checked only after a slot has been claimed.
    """
    if not is_passcode_shape(passcode):
        return Verdict(Outcome.WRONG, _guesses_left(account_id))
    if not claim_guess_slot(account_id):
        if has_passcode(account_id):
            logger.info("passcode_refused_locked_out")
            return Verdict(Outcome.LOCKED_OUT)
        return Verdict(Outcome.NO_PASSCODE)

    record = Passcode.objects.filter(account_id=account_id).first()
    if record is None:  # turned off between the claim and now
        return Verdict(Outcome.NO_PASSCODE)
    if check_password(passcode, record.passcode_hash):
        reset_count(account_id)
        logger.info("passcode_right")
        return Verdict(Outcome.RIGHT)

    left = max(0, GUESS_LIMIT - record.wrong_in_a_row)
    if left == 0:
        logger.warning("passcode_locked_out")
        return Verdict(Outcome.LOCKED_OUT)
    logger.info("passcode_wrong")
    return Verdict(Outcome.WRONG, left)


def _guesses_left(account_id):
    record = Passcode.objects.filter(account_id=account_id).only("wrong_in_a_row").first()
    if record is None:
        return 0
    return max(0, GUESS_LIMIT - record.wrong_in_a_row)


def _check_new(new_passcode, repeated):
    if not is_passcode_shape(new_passcode):
        raise PasscodeRefused(BAD_SHAPE)
    if new_passcode != repeated:
        raise PasscodeRefused(MISMATCH)


def _require_right(account_id, current):
    verdict = verify(account_id, current)
    if verdict.outcome is Outcome.NO_PASSCODE:
        raise PasscodeRefused(NOT_SET)
    if not verdict.is_right:
        raise PasscodeRefused(WRONG_CURRENT, verdict)


def set_passcode(account, new_passcode, repeated):
    """Set a first passcode, entered twice (FR1.1). Refused if one is already set."""
    _check_new(new_passcode, repeated)
    now = timezone.now()
    try:
        with transaction.atomic():
            Passcode.objects.create(
                account=account,
                passcode_hash=make_password(new_passcode),
                set_at=now,
                changed_at=now,
            )
    except IntegrityError as error:
        raise PasscodeRefused(ALREADY_SET) from error
    logger.info("passcode_set")


def change_passcode(account, current, new_passcode, repeated):
    """Change it with the current passcode and the new one twice (FR5.1).

    The new one is checked first, so a typo there doesn't use up a guess. A wrong
    current passcode counts toward the same limit (FR3.4).
    """
    _check_new(new_passcode, repeated)
    _require_right(account.pk, current)
    _store_new(account, new_passcode)
    logger.info("passcode_changed")


def turn_off(account, current):
    """Remove the passcode. Always needs the current passcode (FR5.2, FR5.3)."""
    _require_right(account.pk, current)
    Passcode.objects.filter(account_id=account.pk).delete()
    logger.info("passcode_turned_off")


def replace_after_recheck(account, new_passcode, repeated, password_rechecked):
    """Set a new passcode without the old one (FR5.3).

    Only when the caller has just used up a fresh password re-check for this
    session (FR3.3a). It can set a passcode, never turn the lock off.
    """
    _check_new(new_passcode, repeated)
    if not password_rechecked:
        raise PasscodeRefused(NO_RECHECK)
    _store_new(account, new_passcode)
    logger.info("passcode_replaced_after_recheck")


def _store_new(account, new_passcode):
    now = timezone.now()
    passcode_hash = make_password(new_passcode)
    updated = Passcode.objects.filter(account_id=account.pk).update(
        passcode_hash=passcode_hash, changed_at=now, wrong_in_a_row=0
    )
    if not updated:
        Passcode.objects.create(
            account=account, passcode_hash=passcode_hash, set_at=now, changed_at=now
        )
