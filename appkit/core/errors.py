"""The shared storage error (FR1.2, BR3.1).

It lives in shared code so invites and the shared screens can raise and catch it
without importing an app. An app's own storage error can be this very class.
"""


class StorageFailed(Exception):
    """The database couldn't do what was asked. Holds no person's text."""
