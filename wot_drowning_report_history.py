"""Local Windows storage. Only the companion opens protected records."""
import json
import os
from pathlib import Path
import re

from session import save_protected, unprotect_json
from wot_drowning_report_queue import pending_entries, pending_rows, queue_name
from wot_drowning_report_status import valid_ticket_id


DATA = Path(os.environ["LOCALAPPDATA"]) / "WoTDrowningReport"
MARKER_NAME = re.compile(r"^[0-9]+-[0-9]+[.]txt$")
HISTORY_VERSION = 2
HISTORY_FIELDS = ("sentAt", "player", "vehicle", "map", "mapKey")
MAX_RECORD_BYTES = 1024 * 1024


def _read_record(path):
    with path.open("rb") as source:
        payload = source.read(MAX_RECORD_BYTES + 1)
    if len(payload) > MAX_RECORD_BYTES:
        raise ValueError("Oversized local record.")
    if payload.lstrip().startswith((b"{", b"[")):
        return json.loads(payload), True
    if payload.strip() in (b"niepotwierdzone", b"potwierdzone"):
        return None, False
    try:
        return unprotect_json(payload), False
    except OSError as error:
        # Truncated DPAPI blobs can return INVALID_DATA or INVALID_PARAMETER.
        if getattr(error, "winerror", None) in (13, 87):
            raise ValueError("Invalid protected record.") from error
        raise


def save_confirmed_report(marker, details):
    # A failed write must retain the marker protecting against a duplicate submission.
    save_protected(marker, dict(details, version=HISTORY_VERSION))


def _history_row(details, account_id):
    if not isinstance(details, dict) or details.get("version") != HISTORY_VERSION:
        return None
    if details.get("account") != account_id or details.get("category") not in ("drowning", "blocking", "crash"):
        return None
    if type(details.get("vehicleCD")) is not int or not all(isinstance(details.get(k), str) for k in HISTORY_FIELDS):
        return None
    row = {key: details[key] for key in HISTORY_FIELDS + ("vehicleCD", "category")}
    if valid_ticket_id(details.get("ticketId")):
        row["ticketId"] = details["ticketId"]
    return row


def read_report_history(directory, account_id):
    reports = []
    directory = Path(directory)
    if not directory.exists():
        return reports
    for path in directory.iterdir():
        if not MARKER_NAME.fullmatch(path.name):
            continue
        try:
            details, legacy = _read_record(path)
            row = _history_row(details, account_id)
            if row:
                reports.append(row)
                if legacy:
                    save_confirmed_report(path, details)
        except (OSError, ValueError):
            # One inaccessible entry must not hide the rest of the history.
            continue
    return sorted(reports, key=lambda report: report["sentAt"], reverse=True)


def save_pending(directory, account, entries):
    path = Path(directory) / queue_name(account)
    rows = pending_rows(account, entries)
    if rows:
        path.parent.mkdir(exist_ok=True)
        save_protected(path, {"account": account, "entries": rows})
    path.with_suffix(".json.previous").unlink(missing_ok=True)
    if not rows:
        path.unlink(missing_ok=True)


def _queue_entries(path, account):
    data, legacy = _read_record(path)
    if legacy:
        rows = data
    elif isinstance(data, dict) and data.get("account") == account:
        rows = data.get("entries")
    else:
        raise ValueError("Incorrect queue owner.")
    entries = pending_entries(path.parent, account, rows, True)
    return entries, legacy or len(entries) != len(rows)


def read_pending(directory, account, allow_auto):
    path = Path(directory) / queue_name(account)
    backup = path.with_suffix(".json.previous")
    try:
        entries, rewrite = _queue_entries(path, account)
    except FileNotFoundError:
        if not backup.exists():
            return []
        entries, rewrite = _queue_entries(backup, account)
    if rewrite or backup.exists():
        save_pending(directory, account, entries)
    return [entry for entry in entries if allow_auto or not entry.automatic]


def recover_pending(directory, account):
    """Explicit offline recovery only. Never replace a readable queue."""
    path = Path(directory) / queue_name(account)
    try:
        _read_record(path)
    except ValueError:
        pass
    else:
        raise ValueError("Current queue is readable.")

    entries, _ = _queue_entries(path.with_suffix(".json.previous"), account)
    if not entries:
        raise ValueError("No recoverable drafts.")
    # Windows rename refuses to overwrite an earlier recovery copy.
    damaged = path.with_suffix(".json.damaged")
    path.rename(damaged)
    try:
        save_pending(directory, account, entries)
    except (OSError, ValueError):
        if not path.exists():
            damaged.rename(path)
        raise
    return len(entries)
