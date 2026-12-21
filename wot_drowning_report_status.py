"""Exit codes and ticket ID validation shared by the Python 2 game client and the Python 3 companion."""
import re
import sys

if sys.version_info[0] == 2:
    StatusBase = object
else:
    from enum import IntEnum as StatusBase


class ReportStatus(StatusBase):
    CANCELLED = 0
    DRAFT_READY = 0  # Preparing a draft also exits successfully.
    PROCESS_ERROR = 1
    SENT = 10
    SESSION_REQUIRED = 11
    SEND_UNCONFIRMED = 12
    REPLAY_UNAVAILABLE = 13
    FAILED = 14
    NOT_DROWNED = 15
    BUSY = 16
    AUTHENTICATED = 17
    UNSUPPORTED_BROWSER = 18
    SIGNED_OUT = 19
    SUPPORT_ACCOUNT_MISMATCH = 20
    REPLAY_ACCOUNT_MISMATCH = 21
    ACCOUNT_UNVERIFIED = 22
    UNSUPPORTED_BATTLE_MODE = 23
    INVALID_DRAFT = 24
    MODE_CHANGED = 25
    NOT_CRASHED = 26


def valid_ticket_id(value):
    return isinstance(value, (str, type(u""))) and re.match(r"^[1-9][0-9]{0,19}\Z", value) is not None


SUPPORT_LANGUAGES = ('cs', 'de', 'en', 'es', 'fr', 'hu', 'it', 'pl', 'ru', 'tr', 'uk')


def support_language(language):
    return language if language in SUPPORT_LANGUAGES else 'en'


def tickets_url(language):
    language = support_language(language)
    return 'https://wargaming.net/support/{}/products/wot/my-tickets/'.format(language)
