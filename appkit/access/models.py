"""The people who can sign in, and their invites, built on Django's own user parts."""

import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

# Long enough for any email address (the standard's limit).
EMAIL_MAX = 254


class AccountManager(BaseUserManager):
    def get_by_natural_key(self, username):
        return self.get(internal_name=username)


class Account(AbstractBaseUser):
    account_id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False, db_column="accountId"
    )
    # Django's login expects a name. It's hidden and never shown: "owner" for the
    # existing account, random for new people. The wrong-password count is kept
    # under it (NFR2.7). Sign-in asks only for the password.
    internal_name = models.CharField(
        max_length=40, unique=True, editable=False, db_column="internalName"
    )
    # The person's email, as Cloudflare checks it: the only source of who they are
    # (BR1.2). Lower-cased; blank only for the owner from before the update, until
    # the link command runs (C2). A blank email is never matched, so it can't be
    # signed into. The database fills in the defaults too, so the previous version
    # of the app can still write accounts after a rollback, as Entry's count does.
    email = models.CharField(
        max_length=EMAIL_MAX, blank=True, default="", db_default="", db_column="email"
    )
    # At most one account carries the owner mark (C2).
    is_owner = models.BooleanField(default=False, db_default=False, db_column="isOwner")
    password = models.CharField(max_length=128, db_column="passwordHash")
    created_at = models.DateTimeField(default=timezone.now, db_column="createdAt")
    password_changed_at = models.DateTimeField(db_column="passwordChangedAt")

    # entities.md has no last-login field, so Django's is removed.
    last_login = None

    USERNAME_FIELD = "internal_name"
    REQUIRED_FIELDS = []

    objects = AccountManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["email"],
                condition=~models.Q(email=""),
                name="account_email_unique_when_set",
            ),
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")),
                name="account_email_lower_case",
            ),
            models.UniqueConstraint(
                fields=["is_owner"],
                condition=models.Q(is_owner=True),
                name="account_one_owner",
            ),
        ]

    def __str__(self):
        return self.internal_name


class Invite(models.Model):
    """A waiting invitation for one email, holding a one-time link (entities.md).

    Owned by appkit/access/invites.py. Never an account and holds no journal. Only a
    SHA-256 hash of the link is kept, never the link (BR2.6). It works while it
    is neither used nor replaced and hasn't expired.
    """

    invite_id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False, db_column="inviteId"
    )
    email = models.CharField(max_length=EMAIL_MAX, db_column="email", db_index=True)
    link_hash = models.CharField(max_length=64, unique=True, db_column="linkHash")
    created_at = models.DateTimeField(default=timezone.now, db_column="createdAt")
    expires_at = models.DateTimeField(db_column="expiresAt")
    used_at = models.DateTimeField(null=True, blank=True, db_column="usedAt")
    replaced_at = models.DateTimeField(null=True, blank=True, db_column="replacedAt")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")),
                name="invite_email_lower_case",
            ),
        ]

    def __str__(self):
        return "invite"

    def works(self, now=None):
        now = now or timezone.now()
        return self.used_at is None and self.replaced_at is None and now < self.expires_at


class Passcode(models.Model):
    """A person's phone passcode, owned by PasscodeLock (appkit/access/passcode.py).

    Only a salted Argon2 hash is kept, never the passcode (NFR1). There is at
    most one per account, and it goes when the account goes (ADR-006). The
    wrong-guess count is separate from the password's limit (ADR-003).
    """

    account = models.OneToOneField(
        Account,
        on_delete=models.CASCADE,
        primary_key=True,
        db_column="accountId",
        related_name="passcode",
    )
    passcode_hash = models.CharField(max_length=128, db_column="passcodeHash")
    set_at = models.DateTimeField(db_column="setAt")
    changed_at = models.DateTimeField(db_column="changedAt")
    wrong_in_a_row = models.PositiveSmallIntegerField(default=0, db_column="wrongInARow")

    def __str__(self):
        return "passcode"


class SessionLockState(models.Model):
    """Whether one signed-in session is unlocked, owned by LockGate (appkit/access/lockgate.py).

    One small row per session, changed in single atomic updates so parallel
    requests never lose an unlock (ADR-002). No row means locked for a person
    with a passcode, and open for a person without one.
    """

    session_key = models.CharField(max_length=40, primary_key=True, db_column="sessionKey")
    account = models.ForeignKey(
        Account, on_delete=models.CASCADE, db_column="accountId", related_name="+"
    )
    unlocked_at = models.DateTimeField(null=True, db_column="unlockedAt")
    last_request_at = models.DateTimeField(db_column="lastRequestAt")
    rechecked_at = models.DateTimeField(null=True, db_column="recheckedAt")

    def __str__(self):
        return "session lock state"
