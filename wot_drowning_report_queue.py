"""Battle queue shared by the Python 2 client and Python 3 companion."""
from collections import namedtuple
import os
import time


QueuedBattleReport = namedtuple(
    "QueuedBattleReport", "arena account category vehicle_cd game_account live attempts automatic created retry_at"
)
QUEUE_TTL = 7 * 86400
RETRY_DELAYS = (2, 10, 60, 300, 900)


def queue_name(account):
    return "pending-%d.json" % account


def pending_rows(account, entries):
    # No approved text, browser state, file contents or transient retry counters.
    return [[e.arena, e.account, e.category, e.vehicle_cd, e.live, e.automatic, e.created]
            for e in entries if e.game_account == account]


def _positive_id(value):
    return (isinstance(value, (str, type(u""))) and 0 < len(value) <= 20
            and all(c in "0123456789" for c in value) and int(value) > 0)


def _valid_player(player, live):
    if _positive_id(player):
        return True
    # Until results are posted, a negative identifier refers to the selected vehicle.
    vehicle = live.get("vehicleID")
    return type(vehicle) is int and vehicle > 0 and player == "-%d" % vehicle


def _pending_entry(row, account, allow_auto, now):
    if not isinstance(row, list) or len(row) != 7:
        return None
    arena, player, category, vehicle, live, auto, created = row
    if not isinstance(live, dict) or not _positive_id(arena) or not _valid_player(player, live):
        return None
    if type(vehicle) is not int or vehicle < 0 or live.get("vehicleCD") != vehicle:
        return None
    if category not in ("blocking", "drowning", "crash") or type(auto) is not bool:
        return None
    if auto and (not allow_auto or category != "drowning"):
        return None
    if type(created) not in (float, int) or not now - QUEUE_TTL < created <= now + 60:
        return None
    return QueuedBattleReport(str(arena), str(player), str(category), vehicle,
                              account, live, 0, auto, created, 0)


def pending_entries(directory, account, rows, allow_auto):
    if not isinstance(rows, list):
        raise ValueError("Invalid pending queue.")
    entries, seen = [], set()
    now = time.time()
    for row in rows:
        entry = _pending_entry(row, account, allow_auto, now)
        if entry is None:
            continue
        key = entry.arena, entry.account
        if key in seen or os.path.isfile(os.path.join(directory, "%s-%s.txt" % key)):
            continue
        seen.add(key)
        entries.append(entry)
    return entries


def replacement_candidate(entries, arena_id, player_id):
    return next((entry for entry in entries if entry.arena == arena_id and entry.account == player_id), None)


def expired_entries(entries, now):
    return [entry for entry in entries if now - entry.created >= QUEUE_TTL]


def next_pending(entries):
    waiting = [entry for entry in entries if entry.retry_at is not None]
    return min(waiting, key=lambda entry: entry.retry_at) if waiting else None


class QueueWriter(object):
    """Serialize writes per account. A rapid edit supersedes any waiting snapshot."""

    def __init__(self, send, on_error):
        self._send = send
        self._on_error = on_error
        self.latest = {}

    def save(self, account, entries):
        writing = account in self.latest
        self.latest[account] = pending_rows(account, entries)
        if not writing:
            self._write(account)

    def _write(self, account):
        rows = self.latest[account]

        def finished(ok):
            if self.latest[account] is not rows:
                self._write(account)
                return
            del self.latest[account]
            if not ok:
                self._on_error()

        self._send(account, rows, finished)
