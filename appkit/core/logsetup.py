"""Log lines hold an event name and an error kind, and nothing else.

A person's text must never reach the log (BR4.4). Messages from other libraries
can quote a request or a stack frame, so they're reduced to the logger's name.
"""

import logging

from appkit.core.identity import identity

# The app's own loggers are named "<log_prefix>.<area>" (the identity file's
# log_prefix).
APP_LOGGER_PREFIX = identity().log_prefix


class EventFormatter(logging.Formatter):
    def format(self, record):
        is_app_event = record.name.startswith(APP_LOGGER_PREFIX)
        event = record.getMessage() if is_app_event else f"library_log source={record.name}"
        line = f"{record.levelname} event={event}"
        kind = self._error_kind(record)
        return f"{line} error_kind={kind}" if kind else line

    @staticmethod
    def _error_kind(record):
        if record.exc_info and record.exc_info[0]:
            return record.exc_info[0].__name__
        return getattr(record, "error_kind", "")
