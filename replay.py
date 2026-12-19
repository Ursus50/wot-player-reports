from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
import json
import os
import re
import struct
from tempfile import NamedTemporaryFile


DROWNING = "drowning"
BLOCKING = "blocking"
CRASH = "crash"
DEATH_REASONS = {DROWNING: 5, CRASH: 3}  # ATTACK_REASON indices in the replay results.
REPLAY_MAGIC = 0x11343212
MAX_JSON_BLOCK_SIZE = 16 * 1024 * 1024
FRONTLINE_BATTLE_TYPE = 27  # ARENA_BONUS_TYPE.EPIC_BATTLE
# ARENA_BONUS_TYPE.RANDOM_RANGE (REGULAR, EPIC_RANDOM, RANDOM_NP2).
SUPPORTED_BATTLE_TYPES = frozenset((1, 24, 46, FRONTLINE_BATTLE_TYPE))


@dataclass(frozen=True)
class Incident:
    replay: Path
    player: str
    map_name: str
    seconds: Optional[int]
    date: date
    vehicle: str = ""
    vehicle_cd: int = 0
    map_key: str = ""
    category: str = DROWNING
    replay_account_id: Optional[int] = None
    battle_type: Optional[int] = None
    arena_type_id: Optional[int] = None
    battle_duration: Optional[int] = None
    started: Optional[datetime] = None
    actual_duration: Optional[int] = None
    target_account: Optional[int] = None

    @property
    def time(self):
        if self.seconds is None:
            return ""
        minutes, seconds = divmod(self.seconds, 60)
        return f"{minutes:02d}:{seconds:02d}"


def _read_block_size(replay):
    size, = struct.unpack("<I", replay.read(4))
    if size > MAX_JSON_BLOCK_SIZE:
        raise ValueError("Replay JSON block is too large.")
    return size


def _read_json_block(replay):
    size = _read_block_size(replay)
    data = replay.read(size)
    if len(data) != size:
        raise ValueError("Truncated replay JSON block.")
    return json.loads(data)


def _read_result_block(replay):
    results = _read_json_block(replay)
    if isinstance(results, list):
        results = results[0]
    return results


def _valid_stream(replay):
    raw, packed = struct.unpack("<II", replay.read(8))
    expected = replay.tell() + ((packed + 7) // 8) * 8
    return raw > 0 and packed > 0 and replay.seek(0, os.SEEK_END) == expected


def read_results(path):
    with path.open("rb") as replay:
        magic, count = struct.unpack("<II", replay.read(8))
        if magic != REPLAY_MAGIC or count != 2:
            return None
        metadata = _read_json_block(replay)
        results = _read_result_block(replay)
        if not isinstance(metadata, dict) or not _valid_stream(replay):
            return None
    return metadata, results


class NoCompleteReplay(ValueError):
    pass


class VehicleMismatch(NoCompleteReplay):
    pass


class AmbiguousReplay(NoCompleteReplay):
    pass


class NoCrash(ValueError):
    pass


class NoDrowning(ValueError):
    pass


class AccountUnverified(ValueError):
    pass


class ReplayAccountMismatch(ValueError):
    pass


class UnsupportedBattleMode(ValueError):
    pass


def _require_supported_mode(metadata, results=None):
    common = (results or {}).get("common") or {}
    mode = common.get("bonusType", metadata.get("battleType"))
    if type(mode) is not int or mode not in SUPPORTED_BATTLE_TYPES:
        raise UnsupportedBattleMode("Zgłoszenia są dostępne tylko w Bitwach losowych i Linii frontu.")
    return mode


def parse_account_id(value):
    if type(value) not in (int, str) or not re.fullmatch(r"[0-9]{1,16}", str(value)):
        return None
    number = int(value)
    return number if 0 < number <= 2**53 - 1 else None


def _replay_summary(path):
    with path.open("rb") as replay:
        magic, count = struct.unpack("<II", replay.read(8))
        if magic != REPLAY_MAGIC or count == 0:
            return None, False
        if count == 1:
            return None, True
        # The arena ID is in the results block. Read the metadata only for a match.
        size = _read_block_size(replay)
        replay.seek(size, os.SEEK_CUR)
        results = _read_result_block(replay)
        arena = results.get("arenaUniqueID") if isinstance(results, dict) else None
        return str(arena) if arena is not None else None, False


class ReplayIndex:
    def __init__(self, directory, cache_path):
        self.directory = directory.resolve()
        self.cache_path = cache_path
        self.completed = {}
        self.partial = []
        previous = self._load()
        records = {}
        try:
            entries = os.scandir(self.directory)
        except (FileNotFoundError, NotADirectoryError):
            return
        with entries:
            for entry in entries:
                if not entry.name.lower().endswith(".wotreplay"):
                    continue
                try:
                    if not entry.is_file():
                        continue
                    info = entry.stat()
                    stamp = [info.st_size, info.st_mtime_ns, info.st_ctime_ns]
                except OSError:
                    stamp = None
                path = Path(entry.path)
                cached = previous.get(entry.name)
                if (stamp is not None and isinstance(cached, list) and len(cached) == 5
                        and cached[:3] == stamp and (cached[3] is None or isinstance(cached[3], str))
                        and isinstance(cached[4], bool)):
                    arena, partial = cached[3:]
                else:
                    try:
                        arena, partial = _replay_summary(path)
                    except OSError:
                        # A file still held by the client can be read on a later request.
                        continue
                    except (ValueError, struct.error, IndexError):
                        arena, partial = None, False
                if stamp is not None:
                    records[entry.name] = [*stamp, arena, partial]
                if arena is not None:
                    self.completed.setdefault(arena, []).append(path)
                if partial:
                    self.partial.append(path)
        if records != previous:
            self._save(records)

    def _load(self):
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if isinstance(data, dict) and data.get("directory") == str(self.directory):
            records = data.get("files")
            if isinstance(records, dict):
                return records
        return {}

    def _save(self, records):
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_path.parent,
                                    prefix="replays-", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({"directory": str(self.directory), "files": records}, stream, separators=(",", ":"))
            temporary.replace(self.cache_path)
        except OSError:
            # The index is an optimization. A failed cache write cannot prevent a report.
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass


def find_battle_replay(directory, arena_id, index=None):
    matches = []
    arena = str(arena_id)
    paths = index.completed.get(arena, ()) if index is not None else directory.glob("*.wotreplay")
    for path in paths:
        try:
            docs = read_results(path)
        except (OSError, ValueError, struct.error, IndexError):
            continue
        if docs is None:
            continue
        metadata, results = docs
        if isinstance(results, dict) and str(results.get("arenaUniqueID")) == arena:
            matches.append((path, metadata, results))

    if len(matches) > 1:
        raise AmbiguousReplay("Znaleziono kilka powtórek z danej bitwy.")
    if not matches:
        raise NoCompleteReplay("Potrzebna jest jedna kompletna powtórka z danej bitwy.")
    return matches[0]


def _read_partial_replay(path, live, game_account_id):
    with path.open("rb") as replay:
        magic, count = struct.unpack("<II", replay.read(8))
        if magic != REPLAY_MAGIC or count != 1:
            return None
        size = _read_block_size(replay)
        data = replay.read(size)
        if len(data) != size:
            return None
        metadata = json.loads(data)
        if not isinstance(metadata, dict) or (
            parse_account_id(metadata.get("playerID")) != game_account_id
            or metadata.get("dateTime") != live["started"]
        ):
            return None
        vehicle = (metadata.get("vehicles") or {}).get(str(live["vehicleID"]), {})
        if (str(vehicle.get("avatarSessionID")) != str(live["avatarSessionID"])
                or vehicle.get("name") != live["player"]
                or vehicle.get("fakeName") not in (None, "", live["player"])):
            return None
        if not _valid_stream(replay):
            return None
        return metadata, vehicle


def find_live_incident(directory, live, game_account_id, category=DROWNING, *, index=None):
    seconds = live.get("seconds")
    if type(seconds) is not int or seconds < 0 or game_account_id is None or not live.get("started"):
        raise NoCompleteReplay("Missing verified battle evidence.")
    started = datetime.strptime(live["started"], "%d.%m.%Y %H:%M:%S")
    matches = []
    paths = index.partial if index is not None else directory.glob("*.wotreplay")
    for path in paths:
        try:
            data = _read_partial_replay(path, live, game_account_id)
        except (OSError, ValueError, struct.error, AttributeError):
            continue
        if data is not None:
            matches.append((path, *data))
    if len(matches) != 1:
        raise NoCompleteReplay("No unique playable recording for the selected battle.")
    path, metadata, vehicle = matches[0]
    mode = _require_supported_mode(metadata)
    map_key = metadata.get("mapName", "")
    vehicle_name = vehicle.get("vehicleType", "").rsplit(":", 1)[-1]
    vehicle_name = (vehicle_name.partition("_")[2] or vehicle_name).replace("_", " ")
    return Incident(
        path.resolve(), live["player"], metadata.get("mapDisplayName") or map_key, seconds,
        (started + timedelta(seconds=seconds)).date(), vehicle_name, live["vehicleCD"], map_key,
        category, game_account_id, mode, battle_duration=live.get("battleDuration"), started=started,
    )


def _matching_vehicles(vehicles, vehicle_cd, live):
    if live:
        matching = [entry for entry in vehicles if str(entry[0]) == str(live.get("vehicleID"))]
        if matching:
            vehicles = matching
        elif not vehicle_cd:
            raise NoCompleteReplay("Missing vehicle.")
    if vehicle_cd:
        vehicles = [entry for entry in vehicles if entry[1].get("typeCompDescr") == vehicle_cd]
        if not vehicles:
            raise VehicleMismatch("Vehicle mismatch.")
    return vehicles


def _select_event(vehicles, vehicle_cd, live, category, mode):
    vehicles = _matching_vehicles(vehicles, vehicle_cd, live)
    seconds = None
    if category in DEATH_REASONS:
        reason = DEATH_REASONS[category]
        events = [(key, row) for key, row in vehicles if row.get("deathReason") == reason]
        if len(events) != 1:
            if category == CRASH:
                raise NoCrash("Powtórka nie potwierdza jednego rozbicia wskazanego gracza.")
            raise NoDrowning("Powtórka nie potwierdza jednego utopienia wskazanego gracza.")
        vehicle_id, row = events[0]
        # Frontline's per-vehicle lifetime starts at its spawn, not at the start of the battle.
        seconds = (live or {}).get("seconds") if mode == FRONTLINE_BATTLE_TYPE else row.get("lifeTime")
        if (seconds is not None or mode != FRONTLINE_BATTLE_TYPE) and (type(seconds) is not int or seconds < 0):
            raise ValueError("Powtórka nie zawiera czasu zdarzenia.")
    else:
        if len(vehicles) != 1:
            raise NoCompleteReplay("Ambiguous vehicle.")
        vehicle_id, row = vehicles[0]
        if live:
            seconds = live.get("seconds")
            if type(seconds) is not int or seconds < 0:
                raise ValueError("Nieprawidłowy czas zdarzenia z bitwy.")
    return vehicle_id, row, seconds


def _resolve_target(metadata, results, account_id, live):
    if account_id > 0 and not (live and live.get("waitFull")):
        return account_id
    # A negative queue key identifies the selected vehicle until the results arrive.
    if not live or (account_id <= 0 and live.get("vehicleID") != -account_id):
        raise AccountUnverified("Missing selected vehicle.")
    key = str(live["vehicleID"])
    vehicle = metadata.get("vehicles", {}).get(key) or {}
    if (not live.get("avatarSessionID") or str(vehicle.get("avatarSessionID")) != str(live["avatarSessionID"])
            or metadata.get("dateTime") != live.get("started")):
        raise AccountUnverified("Vehicle session mismatch.")
    rows = results["vehicles"].get(key, [])
    ids = {parse_account_id(row.get("accountDBID")) for row in (rows if isinstance(rows, list) else [rows])}
    if len(ids) != 1 or None in ids:
        raise AccountUnverified("No unique participant.")
    resolved = ids.pop()
    if account_id > 0 and account_id != resolved:
        raise AccountUnverified("Selected account mismatch.")
    return resolved


def _participants(metadata, results, game_account_id, account_id, live):
    replay_account_id = parse_account_id(metadata.get("playerID"))
    players = results.get("players")
    if replay_account_id is None or not isinstance(players, dict) or str(replay_account_id) not in players:
        raise AccountUnverified("Nie udało się potwierdzić konta autora powtórki.")
    if game_account_id is not None and replay_account_id != game_account_id:
        raise ReplayAccountMismatch("Powtórkę nagrano na innym koncie World of Tanks.")
    account_id = _resolve_target(metadata, results, account_id, live)
    if account_id == replay_account_id:
        raise AccountUnverified("Cannot report the replay owner.")
    player_info = players.get(str(account_id), {})
    player = player_info.get("realName") or player_info.get("name")
    if not player:
        raise NoCompleteReplay("Missing player.")
    return replay_account_id, account_id, player


def _player_vehicles(results, account_id):
    return [
        (vehicle_id, row)
        for vehicle_id, rows in results["vehicles"].items()
        for row in (rows if isinstance(rows, list) else [rows])
        if str(row.get("accountDBID")) == str(account_id)
    ]


def _vehicle_label(metadata, vehicle_id):
    vehicle_type = metadata.get("vehicles", {}).get(vehicle_id, {}).get("vehicleType", "")
    vehicle_name = vehicle_type.rsplit(":", 1)[-1]
    return (vehicle_name.partition("_")[2] or vehicle_name).replace("_", " ")


def find_incident(directory, arena_id, account_id, category=DROWNING, vehicle_cd=0, game_account_id=None, live=None,
                  *, index=None):
    path, metadata, results = find_battle_replay(directory, arena_id, index=index)
    mode = _require_supported_mode(metadata, results)
    replay_account_id, account_id, player = _participants(metadata, results, game_account_id, account_id, live)
    vehicles = _player_vehicles(results, account_id)
    started = datetime.strptime(metadata["dateTime"], "%d.%m.%Y %H:%M:%S")
    vehicle_id, row, seconds = _select_event(vehicles, vehicle_cd, live, category, mode)
    incident_date = (started + timedelta(seconds=seconds or 0)).date()
    map_key = metadata.get("mapName", "")
    map_name = metadata.get("mapDisplayName") or map_key
    vehicle = _vehicle_label(metadata, vehicle_id)
    return Incident(path.resolve(), player, map_name, seconds, incident_date,
                    vehicle, row.get("typeCompDescr") or vehicle_cd, map_key, category, replay_account_id,
                    mode, (results.get("common") or {}).get("arenaTypeID"), (live or {}).get("battleDuration"),
                    started, (results.get("common") or {}).get("duration"), account_id)
