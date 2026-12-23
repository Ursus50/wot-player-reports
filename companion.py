"""Windows helper entry point run by the bundled CPython interpreter."""
import argparse
import json
import os
from pathlib import Path
import sys

from replay import BLOCKING, CRASH, DROWNING, parse_account_id
from wot_drowning_report_history import (
    DATA, MAX_RECORD_BYTES, read_pending, read_report_history, recover_pending, save_pending,
)
from wot_drowning_report_queue import pending_entries, pending_rows
from wot_drowning_report_status import ReportStatus


def game_account_arg(value):
    account_id = parse_account_id(value)
    if account_id is None:
        raise argparse.ArgumentTypeError("Nieprawidłowy identyfikator konta World of Tanks.")
    return account_id


LOCAL_COMMANDS = ("history", "queue-load", "queue-save", "queue-recover")


def local_records(args):
    # No browser or Wargaming session is needed for local record access.
    account = args.game_account
    try:
        if args.command == "queue-recover":
            count = recover_pending(DATA, account)
            print(f"Recovered {count} queued draft(s). No reports submitted.")
            return 0
        if args.command == "queue-save":
            payload = sys.stdin.buffer.read(MAX_RECORD_BYTES + 1)
            if len(payload) > MAX_RECORD_BYTES:
                raise ValueError("Oversized queue.")
            rows = json.loads(payload)
            entries = pending_entries(DATA, account, rows, True)
            save_pending(DATA, account, entries)
            return 0
        if args.command == "history":
            rows = read_report_history(DATA, account)
        else:
            rows = pending_rows(account, read_pending(DATA, account, True))
        sys.stdout.buffer.write(json.dumps(rows, ensure_ascii=True).encode("ascii"))
        return 0
    except (OSError, ValueError, TypeError):
        if args.command == "queue-recover":
            print("Recovery failed. Check the current queue, .previous and .damaged files.", file=sys.stderr)
        return ReportStatus.FAILED


def parse_args():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--realm", help="Game client realm supplied by WoT")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-realm", help="Check both EU realm requirements offline")
    for command in LOCAL_COMMANDS:
        local = commands.add_parser(command)
        local.add_argument("--game-account", type=game_account_arg, required=True)
    login_parser = commands.add_parser("login")
    login_parser.add_argument("--in-game", action="store_true", help=argparse.SUPPRESS)
    login_parser.add_argument("--game-account", type=game_account_arg)
    login_mode = login_parser.add_mutually_exclusive_group()
    login_mode.add_argument("--remember", action="store_true")
    login_mode.add_argument("--temporary", action="store_true")
    view = commands.add_parser("view-ticket")
    view.add_argument("--ticket-id", required=True)
    view.add_argument("--game-account", type=game_account_arg, required=True)
    view.add_argument("--language", required=True)
    view.add_argument("--temporary-session", action="store_true")
    verify = commands.add_parser("verify")
    commands.add_parser("logout")
    mode = commands.add_parser("session-mode").add_mutually_exclusive_group(required=True)
    mode.add_argument("--remember", action="store_true")
    mode.add_argument("--temporary", action="store_true")
    report_parser = commands.add_parser("report")
    for command in (login_parser, verify, report_parser):
        command.add_argument("--language", default="en", help="Two-letter mod language code (default: en)")
    report_parser.add_argument("--arena", type=int, required=True)
    report_parser.add_argument("--account", type=int, required=True)
    report_parser.add_argument("--game-account", type=game_account_arg)
    report_parser.add_argument("--category", choices=(DROWNING, BLOCKING, CRASH), default=DROWNING)
    report_parser.add_argument("--vehicle", type=int, default=0, help=argparse.SUPPRESS)
    report_parser.add_argument("--live-file", type=Path, help=argparse.SUPPRESS)
    report_parser.add_argument("--temporary-session", action="store_true", help=argparse.SUPPRESS)
    report_parser.add_argument("--preload", action="store_true", help=argparse.SUPPRESS)
    report_parser.add_argument("--replays", type=Path, default=Path.cwd() / "replays")
    modes = report_parser.add_mutually_exclusive_group()
    modes.add_argument("--prepare-file", type=Path)
    modes.add_argument("--draft-file", type=Path)
    args = parser.parse_args()
    if args.command == "report" and args.preload and (not args.draft_file or args.temporary_session):
        parser.error("--preload wymaga szkicu i zapamiętanej sesji.")
    if args.command == "report" and args.category == BLOCKING and not (args.prepare_file or args.draft_file):
        parser.error("Zgłoszenie blokowania wymaga szkicu z czasem uzupełnionym przed wysłaniem.")
    if args.command == "login":
        if args.temporary and not args.in_game:
            parser.error("--temporary wymaga połączenia z grą.")
        if args.in_game and args.game_account is None:
            parser.error("Logowanie z gry wymaga identyfikatora konta World of Tanks.")
    return args


def main(run_command=None):
    args = parse_args()
    if args.command in LOCAL_COMMANDS:
        return local_records(args)
    from game_realm import is_eu_installation
    if args.realm != "EU" or not is_eu_installation():
        print("Player Support requires both an EU client and a verified EU installation.", file=sys.stderr)
        return ReportStatus.FAILED
    if args.command == "check-realm":
        print("EU client argument and installed EU realm confirmed.")
        return 0
    # Keep Playwright and its dependencies out of short-lived local reads.
    if run_command is None:
        from report import run_command
    return run_command(args)


if __name__ == "__main__":
    # Use the packaged Playwright driver without inherited Node startup hooks.
    for key in ("PLAYWRIGHT_NODEJS_PATH", "NODE_OPTIONS", "NODE_PATH"):
        os.environ.pop(key, None)
    raise SystemExit(main())
