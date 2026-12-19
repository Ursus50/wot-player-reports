import base64
import binascii
from ctypes import windll
import json
from hashlib import file_digest
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
import msvcrt
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from urllib.parse import urlencode, urlsplit

from playwright.sync_api import Error as BrowserError, expect, sync_playwright
from browser import UnsupportedDefaultBrowser, launch_browser
from replay import (
    BLOCKING,
    CRASH,
    NoCrash,
    FRONTLINE_BATTLE_TYPE,
    SUPPORTED_BATTLE_TYPES,
    AccountUnverified,
    AmbiguousReplay,
    NoCompleteReplay,
    NoDrowning,
    ReplayAccountMismatch,
    ReplayIndex,
    UnsupportedBattleMode,
    VehicleMismatch,
    find_incident,
    find_live_incident,
    parse_account_id,
)
from session import forget_session, protect_json, read_session, save_session, unprotect_json
from wot_drowning_report_history import DATA, save_confirmed_report
from wot_drowning_report_status import ReportStatus, tickets_url, valid_ticket_id

FORM_URL = "https://wargaming.net/support/pl/products/wot/help/29691/29692/29698/29701/"
SIGN_IN_URL = "https://wargaming.net/id/signin/?" + urlencode({"next": FORM_URL})
ORIGIN = "https://wargaming.net"
SESSION = DATA / "session.dpapi"
REPLAY_INDEX = DATA / "replay-index-v1.json"
TITLE = "WoT Player Reports"
MONTHS = ("sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru")


PLATFORMS = ("Wargaming Game Center", "Steam")


@dataclass(frozen=True)
class Draft:
    replay: Path
    player: str
    date: date
    time: str
    description: str
    platform: str


def replay_digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def prepare_draft(incident):
    catalog = json.loads(Path(__file__).with_name("locales").joinpath("pl.json").read_text(encoding="utf-8"))
    suffix = "WithVehicle" if incident.vehicle else "WithoutVehicle"
    prefix = {BLOCKING: "blocking", CRASH: "crash"}.get(incident.category, "description")
    template = prefix + suffix
    description = catalog[template].format(
        player=incident.player, time=incident.time, vehicle=incident.vehicle, map=incident.map_name,
    )
    return {
        "category": incident.category,
        "player": incident.player,
        "vehicle": incident.vehicle,
        "vehicleCD": incident.vehicle_cd,
        "date": incident.date.isoformat(),
        "time": incident.time,
        "elapsedSeconds": incident.seconds,
        "battleType": incident.battle_type,
        "arenaTypeID": incident.arena_type_id,
        "battleDuration": incident.battle_duration,
        "actualDuration": incident.actual_duration,
        "started": incident.started.isoformat() if incident.started else None,
        "timeSuggested": incident.category == BLOCKING and incident.seconds is not None,
        "description": description,
        "map": incident.map_name,
        "mapKey": incident.map_key,
        "platform": PLATFORMS[0],
        "replay": incident.replay.name,
        "replayHash": replay_digest(incident.replay),
    }


class InvalidDraft(ValueError):
    pass


def _check_moment(incident, data, timestamp, event_date):
    minutes, seconds = map(int, timestamp.split(":"))
    elapsed = minutes * 60 + seconds
    regular = incident.battle_type != FRONTLINE_BATTLE_TYPE
    ceiling = 900 if regular else 3600
    period = incident.battle_duration or data.get("battleDuration") or ceiling
    if type(period) is not int or not 0 < period <= ceiling:
        raise InvalidDraft("Invalid round length.")
    if data.get("timeMode", "elapsed") == "countdown":
        if not regular:
            raise InvalidDraft("Countdown unavailable.")
        elapsed = period - elapsed
    limit = incident.actual_duration
    if type(limit) is not int or limit <= 0:
        limit = period
    if not 0 <= elapsed <= min(limit, period):
        raise InvalidDraft("Time outside battle.")
    expected = (incident.started + timedelta(seconds=elapsed)).date() if incident.started else incident.date
    if event_date != expected:
        raise InvalidDraft("Date does not match battle.")


def build_draft(incident, data):
    player = data["player"].strip()
    timestamp = data["time"].strip()
    description = data["description"].strip()
    platform = data["platform"]
    event_date = date.fromisoformat(data["date"])
    if (
        not player or len(player) > 64 or player.casefold() != incident.player.casefold()
        or not re.fullmatch(r"[0-9]{1,2}:[0-5][0-9]", timestamp)
        or event_date > date.today()
        or not description or len(description) > 4000
        or platform not in PLATFORMS
    ):
        raise InvalidDraft("Nieprawidłowe dane zgłoszenia.")
    _check_moment(incident, data, timestamp, event_date)
    return Draft(incident.replay, incident.player, event_date, timestamp, description, platform)


class ReportBusy(ValueError):
    pass


class SessionRequired(ValueError):
    pass


class SubmissionUnconfirmed(ValueError):
    pass


class SupportAccountMismatch(ValueError):
    pass



@contextmanager
def single_instance():
    DATA.mkdir(exist_ok=True)
    with (DATA / "profile.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ReportBusy("Program do zgłoszeń jest już otwarty.") from exc
        yield


def _support_cookie(cookie):
    if cookie.get("domain") not in {"wargaming.net", ".wargaming.net"}:
        return False
    path = cookie.get("path", "/")
    if not path or not any(urlsplit(url).path.startswith(path) for url in (FORM_URL, SIGN_IN_URL)):
        return False
    name = cookie.get("name", "").lower()
    return bool(name) and not name.startswith(("_ga", "_gid", "_gcl_", "_fbp", "_ym_", "_clck", "_clsk"))


def _support_storage(storage):
    # Also narrow snapshots from older versions before restoring a browser context.
    return {"cookies": [c for c in storage.get("cookies", []) if _support_cookie(c)], "origins": []}


def session_state(page):
    ensure_support_page(page)
    # Support also checks the Wargaming sign-in path during session renewal.
    cookies = page.context.cookies([FORM_URL, SIGN_IN_URL])
    return _session_data({"storage": {"cookies": cookies}})


def _session_data(state):
    if not isinstance(state, dict) or not isinstance(state.get("storage"), dict):
        raise SessionRequired("Invalid session.")
    storage = _support_storage(state["storage"])
    if not storage["cookies"]:
        raise SessionRequired("Empty session.")
    return {"storage": storage}


def saved_session():
    try:
        return _session_data(read_session(SESSION))
    except (OSError, ValueError) as exc:
        raise SessionRequired("Sesja Wargaming wymaga logowania.") from exc


@contextmanager
def browser_page(state=None, *, headless=True):
    if state is None:
        state = saved_session()
    with sync_playwright() as playwright:
        browser = launch_browser(playwright, headless=headless)
        try:
            context = browser.new_context(
                storage_state=_support_storage(state["storage"]), accept_downloads=False,
                service_workers="block", no_viewport=not headless,
            )
            page = context.new_page()
            page.set_default_timeout(12_000)
            yield page
        finally:
            browser.close()


def support_url(url):
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.netloc == "wargaming.net"
        and parts.path.startswith("/support/pl/products/wot/")
    )


def login(expected_account_id=None):
    # The visible browser is isolated and Playwright uses a private pipe.
    with sync_playwright() as playwright:
        browser = launch_browser(playwright, headless=False)
        page = None
        try:
            context = browser.new_context(accept_downloads=False)
            page = context.new_page()
            page.goto(SIGN_IN_URL, wait_until="domcontentloaded")
            page.wait_for_url(support_url, timeout=600_000, wait_until="domcontentloaded")
            open_ticket(page)
            form, _ = ticket_form(page)
            account_id = require_support_account(page, form, expected_account_id)
            state = session_state(page)
        except BrowserError:
            if not browser.is_connected() or (page is not None and page.is_closed()):
                return None
            raise
        finally:
            browser.close()

    # Keep the previous snapshot until the replacement opens Support headlessly.
    with browser_page(state) as page:
        open_ticket(page)
        form, _ = ticket_form(page)
        require_support_account(page, form, account_id)
        return session_state(page)


def ensure_support_page(page):
    if support_url(page.url):
        return
    parts = urlsplit(page.url)
    if parts.scheme == "https" and parts.netloc == "wargaming.net" and parts.path.startswith("/id/"):
        raise SessionRequired("Sesja Wargaming wymaga logowania.")
    raise ValueError("Wargaming opuścił stronę Wsparcia Gracza.")


def open_ticket(page):
    page.goto(FORM_URL, wait_until="domcontentloaded")
    ensure_support_page(page)
    create = page.locator('button[data-msgid="Create Ticket"]')
    create.wait_for()
    cookies = page.locator("#onetrust-reject-all-handler")
    if cookies.is_visible():
        cookies.click()
    create.click()


def ticket_form(page):
    send_name = re.compile(r"^Wyślij zgłoszenie$", re.I)
    form = page.locator("form").filter(has=page.get_by_role("button", name=send_name))
    login_prompt = page.get_by_text(re.compile("musisz się zalogować", re.I))
    form.or_(login_prompt).first.wait_for()
    ensure_support_page(page)
    if login_prompt.is_visible():
        raise SessionRequired("Sesja Wargaming wymaga logowania.")
    return form, send_name


def require_support_account(page, form, expected_account_id, *, ticket_url=None):
    def check_location():
        if ticket_url is None:
            ensure_support_page(page)
        elif page.url != ticket_url:
            raise SessionRequired("Unexpected ticket location.")

    check_location()
    try:
        # Read only the account ID from the authenticated state used by the ticket form.
        value = form.evaluate(
            """form => {
                for (let element = form; element; element = element.parentElement) {
                    const user = element.__vue__?.$store?.state?.auth?.user;
                    if (user?.id != null) return user.id;
                }
                return null;
            }"""
        )
    except BrowserError as exc:
        check_location()
        raise AccountUnverified("Nie udało się odczytać konta Wsparcia Gracza.") from exc
    check_location()
    account_id = parse_account_id(value)
    if account_id is None:
        raise AccountUnverified("Nie udało się odczytać konta Wsparcia Gracza.")
    if expected_account_id is not None and expected_account_id != account_id:
        raise SupportAccountMismatch("Konto Wsparcia różni się od konta użytego w World of Tanks.")
    return account_id


def ticket_controls(page):
    form, send_name = ticket_form(page)
    editor = form.locator("textarea:visible")
    attachment = form.locator('input[type="file"]')
    send = form.get_by_role("button", name=send_name)
    player = form.get_by_label(re.compile("Nick gracza, którego chcesz zgłosić", re.I))
    moment = form.get_by_label(re.compile("podaj minutę bitwy", re.I))
    platform = form.locator(".field-select_search")
    calendar = form.locator(".field-date_input")
    if any(control.count() != 1 for control in (editor, attachment, send, player, moment, platform, calendar)):
        raise ValueError("Nie udało się jednoznacznie rozpoznać pól formularza Wargaming.")
    return form, editor, attachment, send, player, moment


def choose_date(form, incident_date):
    form.locator(".field-date_input").click()
    calendar = form.locator(".field-date_calendar")
    header = calendar.locator(".field-date_calendar-header-month")
    month_pattern = re.compile(r"^\s*(\S+)\s+(\d{4})\s*$")
    current = month_pattern.match(header.inner_text())
    if current is None or current[1].lower().rstrip(".") not in MONTHS:
        raise ValueError("Nie udało się odczytać miesiąca w formularzu Wargaming.")
    year, month = int(current[2]), MONTHS.index(current[1].lower().rstrip(".")) + 1
    steps = (year - incident_date.year) * 12 + month - incident_date.month
    if steps < 0 or incident_date > date.today():
        raise ValueError("Data zgłoszenia jest poza zakresem formularza.")
    previous = calendar.locator(".field-date_calendar-button").first
    for _ in range(steps):
        if "field-date_calendar-button__disabled" in (previous.get_attribute("class") or ""):
            raise ValueError("Data powtórki jest poza zakresem formularza.")
        previous.dispatch_event("click")
    expected_month = MONTHS[incident_date.month - 1]
    if not re.fullmatch(rf"{expected_month}\.?\s+{incident_date.year}", header.inner_text().strip(), re.I):
        raise ValueError("Kalendarz nie przeszedł do miesiąca zdarzenia.")
    day = calendar.locator(".field-date_cell__day:not(.field-date_cell__disabled)").filter(
        has_text=re.compile(rf"^{incident_date.day}$")
    )
    day.click()


def choose_platform(form, platform):
    form.locator(".field-select_search").click()
    form.locator(".field-select_dropdown-item").get_by_text(platform, exact=True).click()


def fill_details(page, incident):
    form, editor, attachment, send, player, moment = ticket_controls(page)
    player.fill(incident.player)
    moment.fill(incident.time)
    editor.fill(incident.description)
    choose_platform(form, incident.platform)
    choose_date(form, incident.date)
    return form, attachment, send


def fill_ticket(page, incident):
    form, attachment, send = fill_details(page, incident)
    ensure_support_page(page)
    attachment.set_input_files(str(incident.replay))
    tag = form.locator(".file-tag").and_(form.get_by_title(incident.replay.name, exact=True))
    completed = tag.locator(".file-tag_check-mark__completed")
    rejected = tag.and_(form.locator(".file-tag__has-error"))
    completed.or_(rejected).wait_for(state="attached", timeout=90_000)
    if rejected.count():
        raise ValueError("Wargaming odrzucił załącznik.")
    try:
        expect(send).to_be_enabled(timeout=12_000)
    except AssertionError as exc:
        raise ValueError("Formularz nie potwierdził gotowości do wysłania.") from exc
    return send


def created_ticket_id(response):
    try:
        body = response.json()
    except (BrowserError, ValueError):
        return None
    if isinstance(body, dict):
        for ticket in (body, body.get("data"), body.get("ticket")):
            if isinstance(ticket, dict):
                value = str(ticket.get("external_id", ""))
                if valid_ticket_id(value):
                    return value
    return None


def receipt_ticket_id(page, responses):
    if len(responses) == 1:
        ticket_id = created_ticket_id(responses[0])
        if ticket_id:
            return ticket_id
    # Some receipts link only to the list. Never associate its first ticket with this report.
    try:
        urls = page.locator(".ticket-created-screen a[href]").evaluate_all(
            "(links) => links.map(link => link.href)"
        )
    except BrowserError:
        return None
    ids = set()
    for url in urls:
        match = re.fullmatch(r"https://wargaming\.net/support/[a-z_\-]+/(?:products/wot/)?my-tickets/([1-9][0-9]{0,19})/?", url)
        if match:
            ids.add(match[1])
    return ids.pop() if len(ids) == 1 else None


def near_submission(timestamp, sent_at):
    if not timestamp:
        return False
    observed = datetime.fromisoformat(timestamp)
    return observed.tzinfo is not None and abs((observed - sent_at).total_seconds()) <= 60


def find_submitted_ticket(page, draft, sent_at, account_id):
    """Read the Support portal only when the confirmation did not identify the ticket."""
    base = ORIGIN + "/support/pl/products/wot/my-tickets/"
    try:
        page.goto(base, wait_until="domcontentloaded", timeout=6000)
        links = page.locator(".tickets-list_item a.ticket")
        links.first.wait_for(timeout=3000)
        require_support_account(page, links.first, account_id)
        entries = links.evaluate_all("""links => links.map(a => ({
            url: a.href, updated: a.querySelector('time')?.dateTime
        }))""")
        candidates = set()
        for item in entries:
            if item["url"].startswith(base) and near_submission(item.get("updated"), sent_at):
                ticket_id = item["url"][len(base):].rstrip("/")
                if valid_ticket_id(ticket_id):
                    candidates.add(ticket_id)
        if not 1 <= len(candidates) <= 3:
            return None

        matches = []
        for ticket_id in candidates:
            url = base + ticket_id + "/"
            page.goto(url, wait_until="domcontentloaded", timeout=6000)
            posts = page.locator(".conversation-post").filter(has=page.locator(".zd-comment"))
            posts.first.wait_for(timeout=3000)
            if page.url != url:
                return None
            comments = posts.evaluate_all("""posts => posts.map(p => ({
                created: p.querySelector('time')?.dateTime,
                text: p.querySelector('.zd-comment').innerText,
                files: Array.from(p.querySelectorAll('a.file-link'), a => a.title)
            }))""")
            if any(near_submission(post.get("created"), sent_at)
                   and post["text"].split() == draft.description.split()
                   and draft.replay.name in post["files"] for post in comments):
                matches.append(ticket_id)
        return matches[0] if len(matches) == 1 else None
    except (BrowserError, ValueError):
        return None


def _send_once(page, send, marker):
    # A timeout after the click can still mean the ticket was created.
    with marker.open("x", encoding="utf-8") as status:
        status.write("niepotwierdzone\n")
        status.flush()
        os.fsync(status.fileno())
    creation_responses = []

    def track_creation(response):
        if (response.url == "https://tf-eu.wargaming.net/tickets/" and response.ok
                and response.request.method == "POST"):
            creation_responses.append(response)

    page.on("response", track_creation)
    try:
        send.click()
        page.locator(".ticket-created-screen").wait_for()
        ensure_support_page(page)
    except (BrowserError, ValueError) as exc:
        raise SubmissionUnconfirmed(
            "Wynik wysyłki jest nieznany. Sprawdź «Moje zgłoszenia» na koncie Wargaming."
        ) from exc
    finally:
        page.remove_listener("response", track_creation)
    return creation_responses


def _record_receipt(page, marker, draft, incident, responses):
    sent_at = datetime.now().replace(microsecond=0)
    details = {
        "account": incident.replay_account_id,
        "sentAt": sent_at.isoformat(),
        "player": draft.player,
        "vehicle": incident.vehicle,
        "vehicleCD": incident.vehicle_cd,
        "category": incident.category,
        "map": incident.map_name,
        "mapKey": incident.map_key,
    }
    ticket_id = receipt_ticket_id(page, responses)
    if ticket_id:
        details["ticketId"] = ticket_id
    try:
        # Keep the confirmation even if the optional ticket lookup fails.
        save_confirmed_report(marker, details)
    except OSError as exc:
        print(f"Could not save the report history: {type(exc).__name__}", file=sys.stderr)
        try:
            marker.write_text("potwierdzone\n", encoding="utf-8")
        except OSError:
            pass
        return
    if ticket_id:
        return
    ticket_id = find_submitted_ticket(page, draft, sent_at.astimezone(), incident.replay_account_id)
    if ticket_id:
        try:
            save_confirmed_report(marker, dict(details, ticketId=ticket_id))
        except OSError as exc:
            print(f"Could not save the ticket link: {type(exc).__name__}", file=sys.stderr)


def submit(draft, marker, incident, temporary_state=None, *, ready_page=None):
    expected_account_id = incident.replay_account_id
    context = browser_page(temporary_state) if ready_page is None else nullcontext(ready_page)
    with context as page:
        if ready_page is None:
            open_ticket(page)
        form, _ = ticket_form(page)
        require_support_account(page, form, expected_account_id)
        refreshed = session_state(page)
        if temporary_state is None:
            save_session(SESSION, refreshed)
        else:
            send_session_to_game(refreshed)
        send = fill_ticket(page, draft)
        require_support_account(page, form, expected_account_id)
        responses = _send_once(page, send, marker)
        _record_receipt(page, marker, draft, incident, responses)
    return ReportStatus.SENT


def confirm(incident):
    text = (
        f"{incident.description}\n\nData: {incident.date:%d.%m.%Y}\n"
        f"Załącznik: {incident.replay.name}\n\nWysłać do Wargaming?"
    )
    # Yes/No with No selected by default. Keep the prompt above the game window.
    flags = 0x0004 | 0x0020 | 0x0100 | 0x10000 | 0x40000
    result = windll.user32.MessageBoxW(None, text, TITLE, flags)
    if result == 0:
        raise OSError("Nie można wyświetlić potwierdzenia w systemie Windows.")
    return result == 6


@contextmanager
def verified_snapshot(incident, args, live, partial):
    # Upload only an independent copy that passes the same checks as the original.
    with TemporaryDirectory(prefix="wot-report-replay-") as directory:
        folder = Path(directory)
        target = folder / incident.replay.name
        shutil.copyfile(incident.replay, target)
        if partial:
            snapshot = find_live_incident(folder, live, args.game_account, args.category)
        else:
            snapshot = find_incident(
                folder, args.arena, args.account, args.category, args.vehicle, args.game_account, live,
            )
        if snapshot != replace(incident, replay=target.resolve()):
            raise NoCompleteReplay("Replay changed before upload.")
        yield snapshot


def _waiting_draft(live, category):
    # This draft carries no attachment or usable file hash. Only preparation may return it.
    started = datetime.strptime(live["started"], "%d.%m.%Y %H:%M:%S")
    seconds = live.get("seconds")
    when = started + timedelta(seconds=seconds or 0)
    return {
        "category": category, "player": live["player"], "vehicleCD": live["vehicleCD"],
        "vehicle": live.get("vehicle", ""), "date": when.date().isoformat(),
        "time": "%02d:%02d" % divmod(seconds, 60) if seconds is not None else "",
        "elapsedSeconds": seconds, "battleType": live["battleType"], "started": started.isoformat(),
        "battleDuration": live.get("battleDuration"), "timeSuggested": category == BLOCKING,
        "map": live.get("map", ""), "platform": PLATFORMS[0], "waiting": True,
    }


def _find_report_incident(args, live):
    index = ReplayIndex(args.replays, REPLAY_INDEX)
    try:
        incident = find_incident(
            args.replays, args.arena, args.account, args.category, args.vehicle, args.game_account, live,
            index=index,
        )
        return incident, False
    except (AmbiguousReplay, VehicleMismatch):
        raise
    except NoCompleteReplay:
        if not live:
            raise

    if live.get("waitFull"):
        raise NoCompleteReplay("Full battle results required.")
    if args.account > 0:
        try:
            incident = find_live_incident(args.replays, live, args.game_account, args.category, index=index)
            return incident, True
        except NoCompleteReplay:
            if not args.prepare_file:
                raise

    # A missing recording may still produce a preview from verified live battle data.
    if (args.prepare_file and live.get("started")
            and live.get("player") and live.get("battleType") in SUPPORTED_BATTLE_TYPES):
        return None, False
    raise NoCompleteReplay("Full battle results required.")


def _submission_marker(arena, account):
    marker = DATA / f"{arena}-{account}.txt"
    if marker.exists():
        raise SubmissionUnconfirmed("Próba wysyłki już istnieje. Sprawdź «Moje zgłoszenia» w portalu Wargaming.")
    return marker


def _read_approved_draft(args, incident, partial):
    if not args.draft_file:
        return prepare_draft(incident)
    data = json.loads(args.draft_file.read_text(encoding="utf-8"))
    if data.get("waiting") or (partial and data.get("deferred")):
        raise NoCompleteReplay("Waiting for full replay.")
    expected = {
        "replay": incident.replay.name,
        "category": incident.category,
        "vehicleCD": incident.vehicle_cd,
        "started": incident.started.isoformat() if incident.started else None,
    }
    if any(data.get(field) != value for field, value in expected.items()):
        raise NoCompleteReplay("Draft evidence has changed.")
    return data


def report(args, temporary_state=None, *, ready_page=None):
    marker = _submission_marker(args.arena, args.account)
    live = json.loads(args.live_file.read_text(encoding="utf-8")) if args.live_file else None
    incident, partial = _find_report_incident(args, live)
    if incident and incident.target_account and incident.target_account != args.account:
        marker = _submission_marker(args.arena, incident.target_account)

    if args.prepare_file:
        data = _waiting_draft(live, args.category) if incident is None else prepare_draft(incident)
        if partial:
            data["partial"] = True
        args.prepare_file.write_text(json.dumps(data), encoding="utf-8")
        return ReportStatus.DRAFT_READY

    data = _read_approved_draft(args, incident, partial)
    draft = build_draft(incident, data)
    if not args.draft_file and not confirm(draft):
        return ReportStatus.CANCELLED
    with verified_snapshot(incident, args, live, partial) as snapshot:
        if data.get("replayHash") != replay_digest(snapshot.replay):
            raise NoCompleteReplay("Recording changed since the draft was opened.")
        return submit(replace(draft, replay=snapshot.replay), marker, snapshot, temporary_state,
                      ready_page=ready_page)


def preload_report(args):
    initial_session = saved_session()
    confirmation = Event()
    command = b""

    def wait_for_game():
        nonlocal command
        try:
            command = os.read(sys.stdin.fileno(), 1)
        except OSError:
            command = b""
        confirmation.set()

    Thread(target=wait_for_game, daemon=True).start()
    with browser_page(initial_session) as page:
        if confirmation.is_set() and command != b"S":
            return ReportStatus.CANCELLED
        open_ticket(page)
        ticket_form(page)
        if not confirmation.wait(45) or command != b"S":
            return ReportStatus.CANCELLED
        with single_instance():
            # A login or logout can change the stored session while the draft is open.
            current_session = saved_session()
            ready_page = page if current_session == initial_session else None
            return report(args, ready_page=ready_page)


def send_session_to_game(state):
    sys.stdout.buffer.write(base64.b64encode(protect_json(state)))
    sys.stdout.buffer.flush()


def session_from_game(*, one_line=False):
    try:
        data = sys.stdin.buffer.readline().rstrip(b"\r\n") if one_line else sys.stdin.buffer.read()
        protected = base64.b64decode(data, validate=True)
        return _session_data(unprotect_json(protected))
    except (ValueError, OSError, binascii.Error) as exc:
        raise SessionRequired("Sesja gry wymaga zalogowania.") from exc


def change_session_mode(remember):
    # Switching storage never authenticates the account or opens a browser.
    if remember:
        save_session(SESSION, session_from_game())
    else:
        send_session_to_game(saved_session())
        forget_session(SESSION)
    return ReportStatus.MODE_CHANGED


def run_login(args):
    try:
        with single_instance():
            if args.command == "session-mode":
                return change_session_mode(args.remember)
            if args.command == "logout":
                forget_session(SESSION)
                return ReportStatus.SIGNED_OUT
            state = login(args.game_account)
            if state is None:
                return ReportStatus.CANCELLED
            if args.temporary:
                send_session_to_game(state)
                forget_session(SESSION)
            else:
                save_session(SESSION, state)
        if not args.in_game:
            print("Zapisano zaszyfrowaną sesję Wargaming.")
        return ReportStatus.AUTHENTICATED if args.in_game else 0
    except ReportBusy:
        return ReportStatus.BUSY
    except UnsupportedDefaultBrowser:
        return ReportStatus.UNSUPPORTED_BROWSER
    except SupportAccountMismatch:
        return ReportStatus.SUPPORT_ACCOUNT_MISMATCH
    except AccountUnverified:
        return ReportStatus.ACCOUNT_UNVERIFIED
    except (ValueError, BrowserError, OSError, KeyError, TypeError) as exc:
        print(f"Wargaming login failed: {type(exc).__name__}", file=sys.stderr)
        return ReportStatus.FAILED


def load_ticket(page, url, account):
    # Hide the initial document until WG confirms the account. Reloads work normally.
    with page.add_init_script("""if (window === window.top) {
        const mask = () => {
            document.documentElement.style.opacity = "0";
            document.documentElement.inert = true;
        };
        if (document.documentElement) mask();
        else {
            const observer = new MutationObserver(() => {
                if (!document.documentElement) return;
                observer.disconnect();
                mask();
            });
            observer.observe(document, { childList: true });
        }
    }"""):
        response = page.goto(url, wait_until="domcontentloaded", timeout=4000)
        if page.url != url or not response or not response.ok:
            raise SessionRequired("Ticket unavailable.")
        post = page.locator(".conversation-post").first
        post.or_(page.locator(".heading1__error")).first.wait_for(state="attached", timeout=3500)
        if not post.count():
            raise SessionRequired("Ticket unavailable.")
        require_support_account(page, post, account, ticket_url=url)


def view_ticket(args):
    if not valid_ticket_id(args.ticket_id) or not args.game_account:
        return ReportStatus.FAILED
    url = tickets_url(args.language) + args.ticket_id + "/"
    state = session_from_game(one_line=True) if args.temporary_session else saved_session()
    closed = Event()

    def watch_game():
        try:
            os.read(sys.stdin.fileno(), 1)
        except OSError:
            pass
        finally:
            closed.set()

    # The game closes this pipe on logout, a new preview or shutdown.
    Thread(target=watch_game, daemon=True).start()
    with browser_page(state, headless=False) as page:
        try:
            load_ticket(page, url, args.game_account)
            if closed.is_set():
                return ReportStatus.CANCELLED
            page.evaluate("""() => {
                document.documentElement.style.removeProperty('opacity');
                document.documentElement.inert = false;
            }""")
        except BrowserError:
            if not page.is_closed():
                raise
            print("CLOSED", flush=True)
            return ReportStatus.CANCELLED
        print("READY", flush=True)
        try:
            while not closed.is_set() and not page.is_closed():
                page.wait_for_timeout(400)
        except BrowserError:
            if not page.is_closed():
                raise
    return ReportStatus.CANCELLED


def run_command(args):
    if args.command in {"login", "logout", "session-mode"}:
        return run_login(args)
    if args.command == "verify":
        try:
            with single_instance(), browser_page() as page:
                open_ticket(page)
                form, *_ = ticket_controls(page)
                require_support_account(page, form, None)
            print("Sesja działa. Rozpoznano konto i pola zgłoszenia Wargaming.")
            return 0
        except (ValueError, BrowserError, OSError) as exc:
            print(f"Weryfikacja sesji: {type(exc).__name__}", file=sys.stderr)
            return 1
    try:
        if args.command == "view-ticket":
            return view_ticket(args)
        if args.preload:
            return preload_report(args)
        with single_instance():
            state = session_from_game() if args.temporary_session else None
            return report(args, state)
    except ReportBusy:
        return ReportStatus.BUSY
    except SessionRequired:
        return ReportStatus.SESSION_REQUIRED
    except UnsupportedDefaultBrowser:
        return ReportStatus.UNSUPPORTED_BROWSER
    except SubmissionUnconfirmed:
        return ReportStatus.SEND_UNCONFIRMED
    except InvalidDraft:
        return ReportStatus.INVALID_DRAFT
    except NoCompleteReplay:
        return ReportStatus.REPLAY_UNAVAILABLE
    except NoCrash:
        return ReportStatus.NOT_CRASHED
    except NoDrowning:
        return ReportStatus.NOT_DROWNED
    except SupportAccountMismatch:
        return ReportStatus.SUPPORT_ACCOUNT_MISMATCH
    except ReplayAccountMismatch:
        return ReportStatus.REPLAY_ACCOUNT_MISMATCH
    except AccountUnverified:
        return ReportStatus.ACCOUNT_UNVERIFIED
    except UnsupportedBattleMode:
        return ReportStatus.UNSUPPORTED_BATTLE_MODE
    except (ValueError, BrowserError, OSError, KeyError, TypeError) as exc:
        print(f"Report failed: {type(exc).__name__}", file=sys.stderr)
        return ReportStatus.FAILED


if __name__ == "__main__":
    from companion import main
    raise SystemExit(main(run_command))
