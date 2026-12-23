# -*- coding: utf-8 -*-
from collections import namedtuple
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback

import ArenaType
import BattleReplay
import BigWorld
import constants
from constants import ARENA_BONUS_TYPE, ARENA_PERIOD, ATTACK_REASON
from frameworks.wulf import ViewFlags, ViewModel, ViewSettings, WindowFlags, WindowLayer
from gui import SystemMessages
from gui.battle_results.pbs_helpers import team_stats_helpers
from gui.impl.gen import R
from gui.impl.pub import ViewImpl, WindowImpl
from gui.mods.wot_drowning_report_cache import HistoryCache
from gui.mods.wot_drowning_report_i18n import CATALOGS
from gui.mods.wot_drowning_report_status import ReportStatus as Status, support_language, tickets_url, valid_ticket_id
from gui.mods.wot_drowning_report_queue import (
    QueuedBattleReport, QueueWriter, RETRY_DELAYS, expired_entries, next_pending, pending_entries, queue_name,
    replacement_candidate,
)
from gui.mods.wot_drowning_report_settings import (
    DEFAULT_LANGUAGE, DEFAULT_REPORT_SETTINGS, read_language, read_report_settings, save_language, save_report_settings,
)
from gui.shared import events, g_eventBus
from gui.shared.notifications import NotificationPriorityLevel
from helpers import dependency, i18n, isPlayerAccount
from PlayerEvents import g_playerEvents
from skeletons.gui.impl import IGuiLoader
from skeletons.gui.battle_results import IBattleResultsService
from skeletons.gui.shared import IItemsCache

from gui.Scaleform.daapi.view.lobby.user_cm_handlers import UserVehicleCMHandler
from gui.Scaleform.daapi.view.battle.classic.player_menu_handler import PlayerMenuHandler
from gui.impl.lobby.battle_results.submodel_presenters import team_statistics

REPORT_MENU = 'wot_report_to_wg'
REPORT_OPTIONS = (
    ('wot_report_drowning', 'drowning', 'menuReport'),
    ('wot_report_blocking', 'blocking', 'menuBlocking'),
    ('wot_report_crash', 'crash', 'menuCrash'),
)
REPORT_CATEGORIES = {option: category for option, category, _ in REPORT_OPTIONS}
SUPPORTED_BATTLE_TYPES = frozenset(ARENA_BONUS_TYPE.RANDOM_RANGE) | {ARENA_BONUS_TYPE.EPIC_BATTLE}
FRONTLINE_STATS_MODULE = 'frontline.gui.impl.lobby.presenters.sub_presenters.team_statistics'
DROWNING_REASON = ATTACK_REASON.getIndex(ATTACK_REASON.DROWNING)
CRASH_REASON = ATTACK_REASON.getIndex(ATTACK_REASON.WORLD_COLLISION)
DEATH_REPORTS = {
    'drowning': (DROWNING_REASON, Status.NOT_DROWNED),
    'crash': (CRASH_REASON, Status.NOT_CRASHED),
}
ReportRequest = namedtuple('ReportRequest', 'arena account path category vehicle_cd game_account live_path')
MANAGER_ID = 'wot.player_reports'
DATA_DIR = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'WoTDrowningReport')
SESSION_PATH = os.path.join(DATA_DIR, 'session.dpapi')
INTRO_SEEN_PATH = os.path.join(DATA_DIR, 'about-seen')
TicketView = namedtuple('TicketView', 'process account ticket_id')
_ticket_view = None
_context_hooks = {}
_original_options = UserVehicleCMHandler._generateOptions.im_func
_original_select = UserVehicleCMHandler.onOptionSelect.im_func
_original_battle_options = PlayerMenuHandler._generateOptions.im_func
_original_battle_select = PlayerMenuHandler.onOptionSelect.im_func
_battle_owns_select = 'onOptionSelect' in PlayerMenuHandler.__dict__


_STATUS_MESSAGES = {
    Status.SENT: ('reportSent', SystemMessages.SM_TYPE.Information),
    Status.SESSION_REQUIRED: ('sessionRequired', SystemMessages.SM_TYPE.Error),
    Status.SEND_UNCONFIRMED: ('sendUnconfirmed', SystemMessages.SM_TYPE.Error),
    Status.REPLAY_UNAVAILABLE: ('replayUnavailable', SystemMessages.SM_TYPE.Error),
    Status.NOT_DROWNED: ('noDrowning', SystemMessages.SM_TYPE.Error),
    Status.NOT_CRASHED: ('noCrash', SystemMessages.SM_TYPE.Error),
    Status.BUSY: ('busy', SystemMessages.SM_TYPE.Information),
    Status.AUTHENTICATED: ('authenticated', SystemMessages.SM_TYPE.Information),
    Status.UNSUPPORTED_BROWSER: ('unsupportedBrowser', SystemMessages.SM_TYPE.Error),
    Status.SIGNED_OUT: ('signedOut', SystemMessages.SM_TYPE.Information),
    Status.SUPPORT_ACCOUNT_MISMATCH: ('supportAccountMismatch', SystemMessages.SM_TYPE.Error),
    Status.REPLAY_ACCOUNT_MISMATCH: ('replayAccountMismatch', SystemMessages.SM_TYPE.Error),
    Status.ACCOUNT_UNVERIFIED: ('accountUnverified', SystemMessages.SM_TYPE.Error),
    Status.UNSUPPORTED_BATTLE_MODE: ('battleModeUnsupported', SystemMessages.SM_TYPE.Error),
    Status.INVALID_DRAFT: ('invalidDraft', SystemMessages.SM_TYPE.Error),
}
_ERROR_MESSAGE = ('reportFailed', SystemMessages.SM_TYPE.Error)
_language = DEFAULT_LANGUAGE
_report_settings = dict(DEFAULT_REPORT_SETTINGS)


_request = None
_preloaded_process = None
_window = None
_login_window = None
_about_window = None
_login_process = None
_client_realm = getattr(constants, 'CURRENT_REALM', None)
_startup_checked = False
_intro_seen = False
_temporary_session = None
_session_expired = False
_verified_account = None
_login_account = None
_session_problem = None
_mods_list = None
_lobby_account = None
_tracked_arena = None
_battle_started_at = None
_death_events = {}
_battle_queue = []
_deferred = {}  # One-shot approvals stay in this process only.
_queue_owner = None
_queue_loading = None
_results_service = None
_queue_wakeup = 0
_battle_queue_callback = None


def _language_options():
    codes = sorted(CATALOGS, key=lambda code: (code != DEFAULT_LANGUAGE, CATALOGS[code]['languageName'].lower()))
    return [{'code': code, 'name': CATALOGS[code]['languageName']} for code in codes]


def _game_text(key):
    return CATALOGS[_language][key].encode('utf-8')


def _refresh_manager_label():
    update = getattr(_mods_list, 'updateModification', None)
    if update is not None:
        update(
            id=MANAGER_ID, name=_game_text('managerTitle'), description=_game_text('managerDescription'),
            enabled=True, login=False, lobby=True, callback=_open_login,
        )


def _show_status(status, notify=True):
    print("[WoT Player Reports] Helper exit status: %s" % status)
    if status and notify:
        message, message_type = _STATUS_MESSAGES.get(status, _ERROR_MESSAGE)
        priority = NotificationPriorityLevel.MEDIUM if status == Status.SENT else None
        SystemMessages.pushMessage(_game_text(message), type=message_type, priority=priority)


def _poll(process, finished):
    status = process.poll()
    if status is None:
        BigWorld.callback(0.15, lambda: _poll(process, finished))
    else:
        finished(status)


def _receive(process, finished, payload=None):
    def communicate():
        output, _ = process.communicate(payload)
        return process.returncode, output

    _background(communicate, finished)


def _background(work, finished, interval=0.15):
    result = []

    def transfer():
        response = (Status.FAILED, None)
        try:
            response = work()
        except (IOError, OSError, ValueError):
            pass
        finally:
            # Even an unexpected worker error must stop the UI's readiness checks.
            result.append(response)

    worker = threading.Thread(target=transfer)
    worker.daemon = True
    try:
        worker.start()
    except RuntimeError:
        finished(Status.FAILED, None)
        return

    def check():
        if result:
            finished(*result[0])
        else:
            BigWorld.callback(interval, check)

    check()


def _has_seen_intro():
    return _intro_seen or os.path.isfile(INTRO_SEEN_PATH)


def _mark_intro_seen():
    global _intro_seen
    _intro_seen = True
    folder = os.path.dirname(INTRO_SEEN_PATH)
    try:
        try:
            os.makedirs(folder)
        except OSError:
            if not os.path.isdir(folder):
                raise
        with open(INTRO_SEEN_PATH, 'ab'):
            pass
    except (IOError, OSError):
        traceback.print_exc()


def _support_links():
    rules_language = support_language(_language)
    return {
        'tickets': tickets_url(_language),
        'rules': 'https://legal.wargaming.net/{}/user-documents/game-rules/game-rules-wot-wotc-wowp/view/'.format(rules_language),
    }


def _open_support_link(event):
    target = event.get('target')
    if target == 'ticket':
        ticket_id = event.get('ticketId')
        if not valid_ticket_id(ticket_id):
            return
        url = _support_links()['tickets'] + ticket_id + '/'
        if _preview_ticket(ticket_id, url):
            return
    else:
        url = _support_links().get(target)
    if url is not None:
        _open_browser(url)


def _open_browser(url):
    if _client_realm != 'EU':
        return
    # A rejected ticket preview must not bypass the installation check via the default browser.
    def checked(status):
        if status == 0:
            try:
                BigWorld.wg_openWebBrowser(url)
            except Exception:
                traceback.print_exc()

    try:
        _poll(_spawn(['check-realm']), checked)
    except OSError:
        traceback.print_exc()


def _close_ticket():
    global _ticket_view
    view, _ticket_view = _ticket_view, None
    if view is not None:
        try:
            view.process.stdin.close()
        except (IOError, OSError):
            pass


def _preview_ticket(ticket_id, url):
    global _ticket_view
    account = _game_account_id()
    if not account or _login_process or _session_problem or _verified_account not in (None, account):
        return False
    if _session_mode() not in ('temporary', 'remembered'):
        return False
    if _ticket_view is not None:
        if (_ticket_view.account == account and _ticket_view.ticket_id == ticket_id
                and _ticket_view.process.poll() is None):
            return True
        _close_ticket()

    args = ['view-ticket', '--game-account', str(account), '--ticket-id', ticket_id, '--language', _language]
    payload = _temporary_session
    if payload:
        args.append('--temporary-session')
    try:
        process = _spawn(args, capture=True, send_payload=True)
    except OSError:
        return False
    view = _ticket_view = TicketView(process, account, ticket_id)

    def start():
        if payload:
            process.stdin.write(payload + b'\n')
            process.stdin.flush()
        return 0, process.stdout.readline().strip()

    def fallback():
        if _ticket_view is view:
            _close_ticket()
            if _game_account_id() == account:
                _open_browser(url)

    def started(status, reply):
        if _ticket_view is not view:
            return
        BigWorld.cancelCallback(timer)
        if _game_account_id() != account or reply == b'CLOSED':
            _close_ticket()
        elif status or reply != b'READY':
            fallback()

    # Stop checking once the browser is ready. The open pipe ties its lifetime to WoT.
    timer = BigWorld.callback(5.0, fallback)
    _background(start, started, interval=0.05)
    return True


def _session_mode():
    if _session_expired:
        return 'expired'
    if _temporary_session:
        return 'temporary'
    return 'remembered' if os.path.isfile(SESSION_PATH) else 'signedOut'


class ReportModel(ViewModel):
    def __init__(self, draft, center, cancel, login, open_history, move_window, change_settings, save_preferences):
        self._draft = json.dumps(
            dict(draft, language=_language, texts=CATALOGS[_language]),
            ensure_ascii=True,
        )
        self._center = center
        self._cancel = cancel
        self._login = login
        self._open_history = open_history
        self._move_window = move_window
        self._change_settings = change_settings
        self._save_preferences = save_preferences
        super(ReportModel, self).__init__(properties=3, commands=12)

    def _initialize(self):
        super(ReportModel, self)._initialize()
        self._addStringProperty('draft', self._draft)
        self._addStringProperty('history', '')
        self._addStringProperty('settings', '')
        self.onSend = self._addCommand('onSend')
        self.onSend += _send
        self.onCancel = self._addCommand('onCancel')
        self.onCancel += self._cancel
        self.onReady = self._addCommand('onReady')
        self.onReady += self._center
        self.onLogin = self._addCommand('onLogin')
        self.onLogin += self._login
        self.onRemember = self._addCommand('onRemember')
        self.onRemember += _change_session_mode
        self.onLogout = self._addCommand('onLogout')
        self.onLogout += _start_logout
        self.onAbout = self._addCommand('onAbout')
        self.onAbout += _open_about
        self.onSupportLink = self._addCommand('onSupportLink')
        self.onSupportLink += _open_support_link
        self.onHistory = self._addCommand('onHistory')
        self.onHistory += self._open_history
        self.onMoveWindow = self._addCommand('onMoveWindow')
        self.onMoveWindow += self._move_window
        self.onLanguage = self._addCommand('onLanguage')
        self.onLanguage += self._change_settings
        self.onSavePreferences = self._addCommand('onSavePreferences')
        self.onSavePreferences += self._save_preferences

    def set_history(self, data):
        self._setString(1, json.dumps(data, ensure_ascii=True))

    def set_settings(self, data):
        self._setString(2, json.dumps(data, ensure_ascii=True))


class ReportWindow(WindowImpl):
    def __init__(self, draft, parent, cancel=None):
        kind = draft.get('kind', 'report')
        login_prompt = kind == 'login'
        login = _start_login if login_prompt else _open_login
        if cancel is None:
            cancel = _close_login if login_prompt else _cancel_draft
        views = R.mods.wotDrowningReport.views
        layout = views.ReportAbout() if kind == 'about' else views.ReportForm()
        self._history_revision = 0
        self._prefetch_history = (login_prompt and not draft.get('startup') and not draft.get('expired')
                                  and not draft.get('notice') and _request is None)
        self._settings_revision = 0
        self._report_model = ReportModel(
            draft, self._center, cancel, login, self._load_history, self._move_window, self._change_settings,
            self._save_preferences,
        )
        settings = ViewSettings(
            layoutID=layout, flags=ViewFlags.VIEW, model=self._report_model,
        )
        super(ReportWindow, self).__init__(
            WindowFlags.WINDOW, content=ViewImpl(settings),
            layer=WindowLayer.TOP_WINDOW, parent=parent,
            name='WoTPlayerReports' + kind.capitalize(),
        )

    def _center(self, _=None):
        if self.proxy is not None:
            self.center()
            if self is _login_window and self._prefetch_history:
                self._prefetch_history = False
                account = _game_account_id()
                if account and isPlayerAccount():
                    _history.request(account)

    def _move_window(self, event):
        if self.proxy is None or not any(self is view for view in (_window, _login_window, _about_window)):
            return
        try:
            x, y = int(event.get('x')), int(event.get('y'))
        except (TypeError, ValueError, OverflowError):
            return
        self.move(x, y)

    def _change_settings(self, event):
        global _language
        if self is not _login_window:
            return
        language = event.get('language')
        error = 'settingsLanguageError'
        if isinstance(language, basestring) and language in CATALOGS:
            try:
                save_language(DATA_DIR, language)
            except (OSError, IOError):
                traceback.print_exc()
            else:
                _cancel_preload()
                _language = language
                _refresh_manager_label()
                error = None
        self._update_settings(error, language=_language, texts=CATALOGS[_language])

    def _save_preferences(self, event):
        global _report_settings
        if self is not _login_window:
            return
        try:
            settings = json.loads(event.get('preferences'))
            save_report_settings(DATA_DIR, settings)
        except (OSError, IOError, ValueError, TypeError):
            self._update_settings('settingsSaveError')
            return
        _report_settings = settings
        if not settings['autoArtilleryDraft']:
            for entry in _battle_queue:
                if entry.automatic:
                    _deferred.pop(_queue_key(entry), None)
            _battle_queue[:] = [entry for entry in _battle_queue if not entry.automatic]
            _persist_queue()
        self._update_settings(None, preferences=settings, notice='settingsSaved')

    def _update_settings(self, error, **response):
        self._settings_revision += 1
        self._report_model.set_settings(dict(response, revision=self._settings_revision, error=error))

    def _load_history(self, event=None):
        if self is not _login_window:
            return
        self._history_revision += 1
        account = _game_account_id()
        if account is None or not isPlayerAccount():
            self._report_model.set_history({'revision': self._history_revision, 'error': True})
            return
        try:
            page = int((event or {}).get('page', 1))
        except (TypeError, ValueError):
            page = 1

        def display(reports):
            if self is not _login_window or self.proxy is None:
                return
            if reports is None or _game_account_id() != account:
                self._report_model.set_history({'revision': self._history_revision, 'error': True})
                return
            self._show_history_page(page, reports)

        _history.request(account, display)

    def _show_history_page(self, page, reports):
        page_size = 5
        pages = max(1, (len(reports) + page_size - 1) // page_size)
        page = max(1, min(page, pages))
        start = (page - 1) * page_size
        rows = [dict(row) for row in reports[start:start + page_size]]
        for row in rows:
            _localize_battle_details(row)
        self._report_model.set_history({'revision': self._history_revision, 'reports': rows,
                                        'page': page, 'pages': pages})

    def _finalize(self):
        global _window, _login_window, _about_window
        if self is _window:
            _window = None
            _clear_request()
        if self is _login_window:
            _login_window = None
        if self is _about_window:
            _about_window = None
        super(ReportWindow, self)._finalize()
        _schedule_battle_queue()


def _close_about():
    global _about_window
    window, _about_window = _about_window, None
    if window is not None and window.proxy is not None:
        window.destroy()


def _open_about(_=None, welcome=False, after_close=None):
    global _about_window
    if _about_window is not None:
        return
    try:
        parent = _login_window or dependency.instance(IGuiLoader).windowsManager.getMainWindow()
        if parent is None or parent.proxy is None:
            return

        def dismiss(_=None):
            if window is not _about_window:
                return
            if welcome:
                _mark_intro_seen()
            _close_about()
            if after_close is not None:
                BigWorld.callback(0, after_close)

        state = {'kind': 'about', 'supportLinks': _support_links()}
        window = ReportWindow(state, parent, cancel=dismiss)
        _about_window = window
        window.load()
    except Exception:
        traceback.print_exc()
        _close_about()
        _show_status(Status.FAILED)


def _close_login(_=None):
    global _login_window
    window, _login_window = _login_window, None
    if window is not None and window.proxy is not None:
        window.destroy()


def _open_login(_=None, expired=False, startup=False, notice=None):
    global _login_window
    if _login_process is not None:
        _show_status(Status.BUSY)
        return
    if _login_window is not None:
        return
    if not _has_seen_intro():
        after_close = None
        if not startup or expired or _session_mode() == 'signedOut':
            after_close = lambda: _open_login(expired=expired, startup=startup, notice=notice)
        _open_about(welcome=True, after_close=after_close)
        return
    try:
        parent = dependency.instance(IGuiLoader).windowsManager.getMainWindow()
        if parent is None or parent.proxy is None:
            return
        state = {
            'kind': 'login', 'expired': expired, 'startup': startup, 'session': _session_mode(),
            'verified': _verified_account is not None and _verified_account == _game_account_id(),
            'sessionProblem': _session_problem,
            'notice': notice, 'languages': _language_options(), 'preferences': _report_settings,
        }
        _login_window = ReportWindow(state, parent)
        _login_window.load()
        print("[WoT Player Reports] Wargaming sign-in prompt opened")
        return True
    except Exception:
        traceback.print_exc()
        _close_login()
        _show_status(Status.FAILED)


def _game_account_id():
    account_id = getattr(BigWorld.player(), 'databaseID', None)
    if type(account_id) in (int, long) and account_id > 0:
        return account_id
    return None


def _change_session_mode(event):
    global _login_process
    if _login_window is None:
        return
    remember = event.get('remember') == 'yes'
    expected = 'temporary' if remember else 'remembered'
    if _login_process is not None or _session_mode() != expected:
        _login_window._update_settings('sessionFailed', session=_session_mode())
        return
    _cancel_preload()

    def finished(status, output=None):
        global _login_process, _temporary_session
        _login_process = None
        success = status == Status.MODE_CHANGED and (remember or bool(output))
        if success:
            _temporary_session = None if remember else output
        if _login_window is not None:
            _login_window._update_settings(None if success else 'sessionFailed', session=_session_mode())
        elif not success:
            SystemMessages.pushMessage(_game_text('sessionFailed'), type=SystemMessages.SM_TYPE.Error)
        _schedule_battle_queue()

    try:
        mode = '--remember' if remember else '--temporary'
        _login_process = _spawn(['session-mode', mode], capture=True, send_payload=remember)
        _receive(_login_process, finished, _temporary_session if remember else None)
    except OSError:
        finished(Status.FAILED)


def _start_login(event):
    global _login_process, _login_account
    if _login_process is not None:
        _show_status(Status.BUSY)
        return
    account_id = _game_account_id()
    if account_id is None:
        _show_status(Status.ACCOUNT_UNVERIFIED)
        return
    _login_account = account_id
    remember = event.get('remember') == 'yes'
    _close_ticket()
    _cancel_preload()
    _close_login()
    try:
        mode = '--remember' if remember else '--temporary'
        args = ['login', '--in-game', '--game-account', str(account_id), '--language', _language, mode]
        _login_process = _spawn(args, capture=not remember)
        if remember:
            _poll(_login_process, _login_done)
        else:
            _receive(_login_process, _login_done)
    except OSError:
        traceback.print_exc()
        _login_done(Status.FAILED)


def _start_logout(_=None):
    global _login_process
    if _login_process is not None:
        _show_status(Status.BUSY)
        return
    _close_ticket()
    _cancel_preload()
    _close_login()
    try:
        _login_process = _spawn(['logout'])
        _poll(_login_process, _login_done)
    except OSError:
        _login_done(Status.FAILED)


def _login_done(status, output=None):
    global _login_process, _temporary_session, _session_expired
    global _verified_account, _session_problem
    _login_process = None
    _schedule_battle_queue()
    if status in (Status.SUPPORT_ACCOUNT_MISMATCH, Status.ACCOUNT_UNVERIFIED):
        _verified_account = None
        _session_problem = _STATUS_MESSAGES[status][0]
    if status in (Status.AUTHENTICATED, Status.SIGNED_OUT):
        _history.clear()
        _deferred.clear()
        _verified_account = _login_account if status == Status.AUTHENTICATED else None
        _session_problem = None
        _temporary_session = output or None
        _session_expired = False
        notice, _ = _STATUS_MESSAGES[status]
        if status == Status.AUTHENTICATED and _login_account != _game_account_id():
            _show_status(Status.SUPPORT_ACCOUNT_MISMATCH)
            return
        displayed = _request is None and _open_login(notice=notice)
        _show_status(status, notify=not displayed)
        if status == Status.AUTHENTICATED:
            _schedule_battle_queue()
    elif status == Status.FAILED:
        SystemMessages.pushMessage(_game_text('sessionFailed'), type=SystemMessages.SM_TYPE.Error)
    else:
        _show_status(status)


def _on_lobby_loaded(_):
    global _startup_checked
    _on_account_ready()
    if not _startup_checked:
        _startup_checked = True
        if not _has_seen_intro() or _session_mode() == 'signedOut':
            BigWorld.callback(0.5, lambda: _open_login(startup=True))


def _clear_request():
    global _request
    _cancel_preload()
    current, _request = _request, None
    if current is not None:
        for path in (current.path, current.live_path):
            if path is not None:
                try:
                    os.unlink(path)
                except OSError:
                    pass
    _schedule_battle_queue()


def _cancel_draft(_=None):
    if _window is not None and _request is not None:
        _forget_pending(_request)
    _close_draft()


def _close_draft(_=None):
    global _window
    window, _window = _window, None
    _clear_request()
    if window is not None and window.proxy is not None:
        window.destroy()


def _game_directory():
    executable_dir = os.path.dirname(os.path.abspath(sys.executable))
    for path in (executable_dir, os.path.dirname(executable_dir), os.getcwd()):
        if os.path.isfile(os.path.join(path, 'version.xml')):
            return path
    raise OSError('Could not locate the World of Tanks installation')


def _spawn(args, capture=False, send_payload=False):
    if _client_realm != 'EU':
        raise OSError('Player Support is disabled outside the EU realm')
    game = _game_directory()
    root = os.path.join(game, 'mods', 'configs', MANAGER_ID, 'companion')
    executable = os.path.join(root, 'python', 'python.exe')
    script = os.path.join(root, 'companion.py')
    paths = (executable, script, os.path.join(root, 'python', 'python314._pth'))
    if not all(os.path.isfile(path) for path in paths):
        raise OSError('Report companion is missing. Extract the full mods folder from the release archive.')
    if args[0] == 'report':
        args = args + ['--replays', os.path.join(game, 'replays')]
    flags = 0x08000000  # CREATE_NO_WINDOW
    if args[0] == 'history':
        flags |= 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS for this short-lived reader only.
    return subprocess.Popen(
        [executable, '-I', '-B', script, '--realm', _client_realm] + args, cwd=root, creationflags=flags,
        bufsize=0,
        stdout=subprocess.PIPE if capture else None,
        stdin=subprocess.PIPE if send_payload else None,
    )


def _read_records(command, account, finished):
    # Process startup, pipe I/O and decoding the full history stay off the UI thread.
    def read():
        process = _spawn([command, '--game-account', str(account)], capture=True)
        output, _ = process.communicate()
        rows = json.loads(output) if process.returncode == 0 and output else None
        return process.returncode, rows

    def received(status, rows):
        finished(rows if status == 0 and isinstance(rows, list) else None)

    _background(read, received, interval=0.03 if command == 'history' else 0.15)


_history = HistoryCache(_read_records)


def _report_args(request, option):
    args = [
        'report', '--arena', request.arena, '--account', request.account,
        '--game-account', str(request.game_account), '--category', request.category,
        '--vehicle', str(request.vehicle_cd), '--language', _language, option, request.path,
    ]
    if request.live_path is not None:
        args += ['--live-file', request.live_path]
    return args


def _run(request, option, finished):
    args = _report_args(request, option)
    if option == '--draft-file' and _temporary_session:
        process = _spawn(args + ['--temporary-session'], capture=True, send_payload=True)
        _receive(process, finished, _temporary_session)
    else:
        _poll(_spawn(args), finished)


def _start_preload(request):
    global _preloaded_process
    if _preloaded_process is not None or _login_process is not None or _session_mode() != 'remembered':
        return
    try:
        # Reserve a separate destination. The initial preview must never be submitted.
        approved = request._replace(path=request.path + '.approved')
        args = _report_args(approved, '--draft-file') + ['--preload']
        _preloaded_process = _spawn(args, send_payload=True)
    except OSError:
        traceback.print_exc()


def _cancel_preload():
    global _preloaded_process
    process, _preloaded_process = _preloaded_process, None
    if process is not None:
        try:
            process.stdin.close()
        except IOError:
            pass


def _send_draft(request):
    def send_without_preload():
        try:
            _run(request, '--draft-file', lambda status, output=None: _sent(request, status, output))
        except OSError:
            traceback.print_exc()
            _sent(request, Status.FAILED)

    def preloaded_finished(status):
        print("[WoT Player Reports] Preloaded form exit status: %s" % status)
        if request is not _request:
            return
        if status == Status.CANCELLED:
            send_without_preload()
        else:
            _sent(request, status)

    process = _preloaded_process
    if process is not None and process.poll() is None and _session_mode() == 'remembered':
        try:
            process.stdin.write(b'S')
        except IOError:
            pass
        else:
            _cancel_preload()
            _poll(process, preloaded_finished)
            return
    _cancel_preload()
    send_without_preload()


def _localize_battle_details(data):
    if data.get('vehicleCD'):
        try:
            vehicle = dependency.instance(IItemsCache).items.getItemByCD(data['vehicleCD'])
            if vehicle is not None and vehicle.shortUserName:
                data['vehicle'] = vehicle.shortUserName
        except (KeyError, ValueError, TypeError, AssertionError):
            pass
    if data.get('mapKey'):
        map_label = '#arenas:{}/name'.format(data['mapKey'])
        if i18n.doesTextExist(map_label):
            data['map'] = i18n.makeString(map_label)


def _apply_draft_preferences(data):
    if 'timeMode' in data:
        return
    data['template'] = _report_settings[data['category'] + 'Template']
    data['timeMode'] = 'elapsed'
    mode = data.get('battleType')
    if mode not in ARENA_BONUS_TYPE.RANDOM_RANGE:
        return
    elapsed = data.get('elapsedSeconds')
    duration = data.get('battleDuration')
    if duration is None:
        arena_type = ArenaType.g_cache.get(data.get('arenaTypeID'))
        if arena_type is not None:
            with arena_type.useBonusTypeOverrides(mode):
                duration = arena_type.roundLength
    if type(duration) not in (int, long) or not 0 < duration <= 900:
        return
    data['battleDuration'] = duration
    if not _report_settings['countdownTime']:
        return
    if elapsed is None:
        data['timeMode'] = 'countdown'
        return
    if type(elapsed) in (int, long) and 0 <= elapsed <= duration:
        data['time'] = '%02d:%02d' % divmod(duration - elapsed, 60)
        data['timeMode'] = 'countdown'


def _prepared(request, status, _output=None, preload=True):
    global _window
    if request is not _request:
        return
    if status:
        _clear_request()
        _show_status(status)
        if status == Status.SEND_UNCONFIRMED:
            _open_about()
        return
    try:
        with open(request.path, 'rb') as source:
            draft = json.load(source)
        _localize_battle_details(draft)
        _apply_draft_preferences(draft)
        parent = dependency.instance(IGuiLoader).windowsManager.getMainWindow()
        _window = ReportWindow(draft, parent)
        _window.load()
        if preload and not draft.get('waiting') and not draft.get('partial'):
            _start_preload(request)
    except Exception:
        traceback.print_exc()
        _close_draft()
        _show_status(Status.FAILED)


def _sent(request, status, output=None):
    global _temporary_session, _session_expired
    if status == Status.SENT and _history.account == request.game_account:
        _history.clear()
        if _login_window is not None and _game_account_id() == request.game_account and isPlayerAccount():
            _login_window._load_history()
    if request is not _request:
        return
    global _verified_account, _session_problem
    if status in (Status.SESSION_REQUIRED, Status.SUPPORT_ACCOUNT_MISMATCH, Status.ACCOUNT_UNVERIFIED):
        _verified_account = None
        _session_problem = _STATUS_MESSAGES[status][0]
    elif status == Status.SENT:
        _verified_account = request.game_account
        _session_problem = None
    if status == Status.SESSION_REQUIRED:
        _temporary_session = None
        _session_expired = True
        _prepared(request, 0, preload=False)
        _open_login(expired=True)
        return
    if status in (Status.SUPPORT_ACCOUNT_MISMATCH, Status.ACCOUNT_UNVERIFIED, Status.INVALID_DRAFT,
                  Status.PROCESS_ERROR, Status.FAILED, Status.BUSY):
        _prepared(request, 0, preload=False)
        _show_status(status)
        return
    if status in (Status.SENT, Status.SEND_UNCONFIRMED):
        _forget_pending(request)
    elif status == Status.REPLAY_UNAVAILABLE and request.live_path:
        # The replay may have acquired its final results while the user was editing.
        _retry_pending(request)
    if output and _temporary_session is not None:
        _temporary_session = output
    _clear_request()
    _show_status(status)
    if status == Status.SEND_UNCONFIRMED:
        _open_about()


def _send(event):
    global _window, _request
    if _window is None or _request is None:
        return
    if _login_process is not None:
        _window._update_settings('busy')
        return
    request = _request
    account_id = _game_account_id()
    if account_id != request.game_account:
        _close_draft()
        _show_status(Status.ACCOUNT_UNVERIFIED if account_id is None else Status.REPLAY_ACCOUNT_MISMATCH)
        return
    # Publish a new complete draft by changing the request, never truncate the open one.
    path = None
    try:
        draft = json.loads(event.get('draft'))
        if event.get('defer') == 'yes':
            _defer_report(request, draft)
            return
        fd, path = tempfile.mkstemp(prefix='wot-report-', suffix='.json')
        with os.fdopen(fd, 'wb') as target:
            target.write(json.dumps(draft, ensure_ascii=True).encode('ascii'))
        if _preloaded_process is not None:
            # Publish the entire edited JSON before signalling the waiting process.
            approved_path = request.path + '.approved'
            os.rename(path, approved_path)
            path = approved_path
    except (IOError, OSError, ValueError, TypeError, AttributeError):
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
        _window._update_settings('draftSaveError')
        return
    _request = request._replace(path=path)
    try:
        os.unlink(request.path)
    except OSError:
        pass
    window, _window = _window, None
    window.destroy()
    _send_draft(_request)


def _install_context_hook(module):
    original = module.getPlayerContextMenuArgs

    def context_args(reusable, database_id, vehicle_cd):
        args = original(reusable, database_id, vehicle_cd)
        # Scaleform turns numeric menu context values into doubles.
        if reusable.common.arenaBonusType in SUPPORTED_BATTLE_TYPES:
            args['drowningReportArenaID'] = str(reusable.arenaUniqueID)
        return args

    _context_hooks[module] = (original, context_args)
    module.getPlayerContextMenuArgs = context_args


def _remove_context_hooks():
    frontline = sys.modules.get(FRONTLINE_STATS_MODULE)
    shared = _context_hooks.get(team_stats_helpers)
    if (shared and frontline is not None and frontline not in _context_hooks
            and frontline.getPlayerContextMenuArgs is shared[1]):
        # The extension imported the shared function while the mod was installed.
        frontline.getPlayerContextMenuArgs = shared[0]
    for module, (original, hook) in _context_hooks.items():
        if module.getPlayerContextMenuArgs is hook:
            module.getPlayerContextMenuArgs = original
    _context_hooks.clear()


def _report_menu(handler):
    sub_menu = [handler._makeItem(option, _game_text(label)) for option, _, label in REPORT_OPTIONS]
    return handler._makeItem(REPORT_MENU, _game_text('menuWgReport'), optSubMenu=sub_menu)


def _options(handler, ctx=None):
    options = _original_options(handler, ctx)
    arena_id = getattr(ctx, 'drowningReportArenaID', None)
    handler._drowning_report_arena = arena_id
    if options and handler.databaseID > 0 and arena_id:
        options.append(_report_menu(handler))
    return options


def _select(handler, option):
    if option == REPORT_MENU:
        return
    category = REPORT_CATEGORIES.get(option)
    if category is None:
        return _original_select(handler, option)
    arena_id = getattr(handler, '_drowning_report_arena', None)
    if not arena_id or handler.databaseID <= 0:
        return
    if _request is not None:
        _show_status(Status.BUSY)
        return
    account_id = _game_account_id()
    if account_id is None:
        _show_status(Status.ACCOUNT_UNVERIFIED)
        return
    _prepare_report(arena_id, str(handler.databaseID), category, handler.vehicleCD or 0, account_id)


def _prepare_report(arena, target, category, vehicle_cd, account, live=None, finished=_prepared):
    global _request
    try:
        fd, path = tempfile.mkstemp(prefix='wot-report-', suffix='.json')
        os.close(fd)
        request = ReportRequest(arena, target, path, category, vehicle_cd, account, path + '.live' if live else None)
        _request = request
        if request.live_path is not None:
            with open(request.live_path, 'wb') as output:
                json.dump(live, output, ensure_ascii=True)
        _run(request, '--prepare-file', lambda status, output=None: finished(request, status, output))
    except (OSError, IOError, ValueError, TypeError):
        traceback.print_exc()
        # Use the same bounded retry path as a helper that exits with an error.
        finished(_request, Status.PROCESS_ERROR, None)


def _on_account_ready(*_):
    global _lobby_account, _results_service
    if _results_service is None:
        _results_service = dependency.instance(IBattleResultsService)
        if _results_service is not None:
            _results_service.onResultPosted += _results_posted
    _lobby_account = _game_account_id()
    if _ticket_view is not None and _ticket_view.account != _lobby_account:
        _close_ticket()
    if _history.account is not None and _history.account != _lobby_account:
        _history.clear()
        _close_login()
    if _lobby_account:
        _load_queue(_lobby_account)
        _schedule_battle_queue()


def _untrack_battle(*_):
    global _tracked_arena, _battle_started_at
    arena, _tracked_arena = _tracked_arena, None
    if arena is not None:
        arena.onVehicleKilled -= _on_vehicle_killed
        arena.onPeriodChange -= _on_battle_period
    _battle_started_at = None
    _death_events.clear()


def _track_battle(*_):
    global _tracked_arena
    _history.clear()
    _untrack_battle()
    arena = getattr(BigWorld.player(), 'arena', None)
    if (arena is not None and arena.bonusType in SUPPORTED_BATTLE_TYPES
            and not BattleReplay.isPlaying()):
        _tracked_arena = arena
        arena.onVehicleKilled += _on_vehicle_killed
        arena.onPeriodChange += _on_battle_period
        _on_battle_period(arena.period, arena.periodEndTime, arena.periodLength, None)


def _on_battle_period(period, end, duration, _):
    global _battle_started_at
    # Frontline can extend the countdown after combat has already started.
    if _battle_started_at is None and period == ARENA_PERIOD.BATTLE and end > 0 and duration > 0:
        _battle_started_at = end - duration


def _battle_seconds():
    if _battle_started_at is None:
        return None
    return max(0, int(BigWorld.serverTime() - _battle_started_at))


def _on_vehicle_killed(victim, _killer, _equipment, reason, _affected):
    arena = _tracked_arena
    if arena is None or arena.period != ARENA_PERIOD.BATTLE:
        return
    _death_events.pop(victim, None)
    if reason not in (DROWNING_REASON, CRASH_REASON):
        return
    seconds = _battle_seconds()
    _death_events[victim] = (reason, seconds)
    if reason == DROWNING_REASON and _report_settings['autoArtilleryDraft'] and BattleReplay.isRecording():
        _queue_artillery_draft(arena, victim, seconds)


def _queue_artillery_draft(arena, victim, seconds):
    avatar = BigWorld.player()
    if victim == avatar.playerVehicleID:
        return
    provider = getattr(avatar, 'guiSessionProvider', None)
    if provider is None:
        return
    arena_data = provider.getArenaDP()
    if arena_data is None:
        return
    info = arena_data.getVehicleInfo(victim)
    if info is None or info.vehicleID != victim or not info.isSPG():
        return
    account = _battle_account(arena)
    if account is not None and info.player.accountDBID != account and not info.player.isBot:
        _queue_battle_report(arena, info, account, 'drowning', seconds, automatic=True)


def _battle_target(handler):
    avatar = BigWorld.player()
    arena = getattr(avatar, 'arena', None)
    info = getattr(handler, '_PlayerMenuHandler__vInfo', None)
    if (arena is None or arena.bonusType not in SUPPORTED_BATTLE_TYPES or arena.period != ARENA_PERIOD.BATTLE
            or info is None or handler.sessionProvider.isReplayPlaying
            or info.vehicleID == avatar.playerVehicleID):
        return None
    player = info.player
    if player.isBot or not info.vehicleID or (player.accountDBID and player.accountDBID == _lobby_account):
        return None
    if not (player.accountDBID or player.avatarSessionID):
        return None
    return arena, info


def _battle_options(handler, ctx=None):
    options = _original_battle_options(handler, ctx)
    if _battle_target(handler) is not None:
        options.append(_report_menu(handler))
    return options


def _battle_message(key, message_type=SystemMessages.SM_TYPE.Information):
    SystemMessages.pushMessage(_game_text(key), type=message_type)


def _battle_chat_notice(player, key):
    # Use the same local-only notification as the built-in battle complaint.
    name = player.fakeName or player.name or u''
    if isinstance(name, bytes):
        name = name.decode('utf-8', 'replace')
    text = CATALOGS[_language][key]
    if name:
        text = u'%s \u2014 %s' % (name, text)
    escaped = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    try:
        from messenger import MessengerEntry, g_settings
        message = g_settings.htmlTemplates.format('battleErrorMessage', ctx={'error': escaped.encode('utf-8')})
        MessengerEntry.g_instance.gui.addClientMessage(message)
    except (ImportError, AttributeError, KeyError, TypeError, ValueError, RuntimeError):
        _battle_message(key)


def _battle_account(arena):
    own_vehicle = arena.vehicles.get(BigWorld.player().playerVehicleID, {})
    account = own_vehicle.get('accountDBID') or _lobby_account
    if type(account) not in (int, long) or account <= 0 or (_lobby_account is not None and account != _lobby_account):
        return None
    return account


def _battle_select(handler, option):
    if option == REPORT_MENU:
        return
    category = REPORT_CATEGORIES.get(option)
    if category is None:
        return _original_battle_select(handler, option)
    target = _battle_target(handler)
    if target is None:
        return
    arena, info = target
    account = _battle_account(arena)
    if account is None:
        _show_status(Status.ACCOUNT_UNVERIFIED)
        return
    if not BattleReplay.isRecording():
        _battle_message('battleReplayOff', SystemMessages.SM_TYPE.Error)
        return
    if category == 'blocking':
        elapsed = _battle_seconds()
        if elapsed is None:
            elapsed = max(0, int(BigWorld.serverTime() - (arena.periodEndTime - arena.periodLength)))
        seconds = max(0, elapsed - 15)
    else:
        vehicle = arena.vehicles.get(info.vehicleID, {})
        expected, error = DEATH_REPORTS[category]
        event = _death_events.get(info.vehicleID) if arena is _tracked_arena else None
        reason, seconds = event or ((vehicle.get('deathInfo') or {}).get('reasonID'), None)
        if reason != expected:
            _show_status(error)
            return

    queued = _queue_battle_report(arena, info, account, category, seconds)
    if queued is not None:
        _battle_chat_notice(info.player, 'battleQueued' if queued else 'battleAlreadyQueued')


def _battle_details(arena, info, seconds):
    player = info.player
    compact = info.vehicleType.compactDescr
    vehicle_cd = compact if type(compact) in (int, long) and compact > 0 else 0
    live = {'seconds': seconds, 'vehicleID': info.vehicleID, 'vehicleCD': vehicle_cd}
    if arena.bonusType in ARENA_BONUS_TYPE.RANDOM_RANGE and arena.periodLength > 0:
        live['battleDuration'] = int(arena.periodLength)
    started = getattr(BattleReplay.g_replayCtrl, '_BattleReplay__arenaStartTime', None)
    if started and player.name and player.avatarSessionID:
        live.update(started=started, player=player.fakeName or player.name,
                    avatarSessionID=player.avatarSessionID, battleType=arena.bonusType,
                    map=getattr(getattr(arena, 'arenaType', None), 'name', ''))
    return live


def _queue_battle_report(arena, info, account, category, seconds, automatic=False):
    arena_id = str(arena.arenaUniqueID)
    target = info.player.accountDBID
    player_id = str(target if target and target > 0 else -info.vehicleID)
    _load_queue(account)
    if _queue_owner != account:
        if _queue_loading == account:
            _battle_message('busy')
        return None
    key = (arena_id, player_id)
    if _request is not None and (_request.arena, _request.account) == key:
        return False
    previous = replacement_candidate(_battle_queue, arena_id, player_id)
    if previous and (automatic or not previous.automatic):
        return False
    live = _battle_details(arena, info, seconds)
    vehicle_cd = live['vehicleCD']
    if previous:
        _deferred.pop(_queue_key(previous), None)
        _battle_queue.remove(previous)
    _battle_queue.append(QueuedBattleReport(arena_id, player_id, category, vehicle_cd, account, live, 0, automatic, time.time(), 0))
    _persist_queue()
    return True


def _queue_error():
    _battle_message('queueSaveError', SystemMessages.SM_TYPE.Error)


def _write_queue(account, rows, finished):
    try:
        payload = json.dumps(rows, ensure_ascii=True).encode('ascii')
        args = ['queue-save', '--game-account', str(account)]
        process = _spawn(args, send_payload=True)
    except (OSError, ValueError, TypeError):
        finished(False)
        return
    _receive(process, lambda status, _: finished(status == 0), payload)


_queue_writer = QueueWriter(_write_queue, _queue_error)


def _queue_on_disk(account):
    path = os.path.join(DATA_DIR, queue_name(account))
    return os.path.isfile(path) or os.path.isfile(path + '.previous')


def _persist_queue():
    account = _queue_owner
    if account is None:
        return
    if _battle_queue or account in _queue_writer.latest or _queue_on_disk(account):
        _queue_writer.save(account, _battle_queue)


def _load_queue(account):
    global _queue_owner, _queue_loading
    if account == _queue_owner or account == _queue_loading:
        return
    _deferred.clear()
    _battle_queue[:] = []
    _queue_owner = None
    _queue_loading = account

    def loaded(rows):
        global _queue_owner, _queue_loading
        if _queue_loading != account:
            return
        _queue_loading = None
        if rows is None:
            _queue_error()
            return
        allow_auto = _report_settings['autoArtilleryDraft']
        _battle_queue[:] = pending_entries(DATA_DIR, account, rows, allow_auto)
        _queue_owner = account
        if len(_battle_queue) != len(rows):
            _persist_queue()
        _schedule_battle_queue()

    if account in _queue_writer.latest:
        loaded(_queue_writer.latest[account])
    elif _queue_on_disk(account):
        _read_records('queue-load', account, loaded)
    else:
        loaded([])


def _queue_key(request):
    return request.game_account, request.arena, request.account, request.category


def _retry_pending(request):
    for i, entry in enumerate(_battle_queue):
        if _queue_key(entry) == _queue_key(request):
            _battle_queue[i] = entry._replace(attempts=0, retry_at=time.time() + 2)
            return True
    return False


def _defer_report(request, draft):
    if (not request.live_path or not (draft.get('waiting') or draft.get('partial'))
            or not _retry_pending(request)):
        _window._update_settings('draftSaveError')
        return
    _deferred[_queue_key(request)] = draft
    print('[WoT Player Reports] Deferred draft approved, waiting for full results')
    _close_draft()
    _battle_message('deferredQueued')


def _resume_deferred(entry, request):
    approved = _deferred.pop(_queue_key(entry))
    with open(request.path, 'rb') as source:
        ready = json.load(source)
    # A new identity, vehicle or battle must always be reviewed in the Garage.
    identity = ('player', 'vehicleCD', 'started', 'category', 'battleType')
    if (ready.get('partial') or not ready.get('replayHash') or not approved.get('vehicleCD')
            or any(approved.get(k) != ready.get(k) for k in identity)):
        _battle_message('deferredReview')
        _prepared(request, 0, preload=False)
        return
    for field in ('time', 'date', 'description', 'platform', 'timeMode'):
        ready[field] = approved[field]
    if approved.get('battleDuration'):
        ready['battleDuration'] = approved['battleDuration']
    ready.update(descriptionEdited=True, deferred=True)
    with open(request.path, 'wb') as target:
        target.write(json.dumps(ready, ensure_ascii=True).encode('ascii'))
    print('[WoT Player Reports] Complete replay matched, starting approved submission')
    _send_draft(request)


def _forget_pending(request):
    if request.game_account != _queue_owner:
        return
    for entry in _battle_queue:
        if (entry.arena, entry.account) == (request.arena, request.account):
            _deferred.pop(_queue_key(entry), None)
            _battle_queue.remove(entry)
            _persist_queue()
            return


def _results_posted(info, *_):
    _wake_arena(getattr(info, 'arenaUniqueID', None))


def _results_received(_, results):
    if isinstance(results, (tuple, list)) and results:
        results = results[0]
    if isinstance(results, dict):
        _wake_arena(results.get('arenaUniqueID'))


def _wake_arena(arena_id):
    arena = str(arena_id)
    if _request is not None and _request.arena == arena:
        # Other players from the same battle may still be waiting.
        active = _request.account
    else:
        active = None
    for i, entry in enumerate(_battle_queue):
        if entry.arena == arena and entry.account != active:
            _battle_queue[i] = entry._replace(attempts=0, retry_at=0)
            _schedule_battle_queue()


def _schedule_battle_queue(delay=0.5):
    global _battle_queue_callback, _queue_wakeup
    if not _battle_queue:
        return
    wakeup = time.time() + delay
    if _battle_queue_callback is not None:
        if _queue_wakeup <= wakeup:
            return
        BigWorld.cancelCallback(_battle_queue_callback)
    _queue_wakeup = wakeup
    _battle_queue_callback = BigWorld.callback(delay, _open_next_battle_report)


def _open_next_battle_report():
    global _battle_queue_callback
    _battle_queue_callback = None
    if not isPlayerAccount() or not _battle_queue or _game_account_id() != _queue_owner:
        return
    if _request is not None:
        # Closing the current draft wakes the queue.
        return
    now = time.time()
    expired = expired_entries(_battle_queue, now)
    for entry in expired:
        _deferred.pop(_queue_key(entry), None)
        _battle_queue.remove(entry)
    if expired:
        _persist_queue()
    entry = next_pending(_battle_queue)
    if entry is None:
        return
    if entry.retry_at > now:
        _schedule_battle_queue(max(0.1, entry.retry_at - now))
        return
    if _login_process is not None or _login_window is not None or _about_window is not None:
        if _deferred:
            _schedule_battle_queue(5)
        return
    parent = dependency.instance(IGuiLoader).windowsManager.getMainWindow()
    if parent is None or parent.proxy is None:
        _schedule_battle_queue(1)
        return
    _start_pending(entry)


def _replay_stamp(draft):
    # A waiting preview may not know the filename yet. Never scan the replay folder here.
    try:
        path = os.path.join(_game_directory(), 'replays')
        name = draft.get('replay')
        if (name and name == os.path.basename(name) and ':' not in name
                and name.lower().endswith('.wotreplay')):
            path = os.path.join(path, name)
        info = os.stat(path)
        return info.st_size, info.st_mtime
    except (OSError, ValueError, UnicodeError):
        return None


def _start_pending(entry):
    # Keep the durable entry until the user cancels or the submission is resolved.
    index = _battle_queue.index(entry)
    approved = _deferred.get(_queue_key(entry))
    if approved is not None:
        now = time.time()
        stamp = _replay_stamp(approved)
        # A results event sets retry_at to zero and always forces a fresh check.
        if (entry.retry_at and approved.get('_probeUntil', 0) > now
                and approved.get('_stamp') == stamp):
            _battle_queue[index] = entry._replace(retry_at=now + 5)
            _schedule_battle_queue()
            return
        approved['_stamp'] = stamp
        approved['_probeUntil'] = now + (30 if now - entry.created < 3600 else 300)
    entry = entry._replace(retry_at=None)
    _battle_queue[index] = entry
    live = dict(entry.live, waitFull=True) if approved is not None else entry.live
    _prepare_report(
        entry.arena, entry.account, entry.category, entry.vehicle_cd, entry.game_account, live,
        lambda request, status, output: _battle_finished(entry, request, status),
    )


def _battle_finished(entry, request, status):
    if request is not _request:
        return
    if entry.game_account != _queue_owner or entry not in _battle_queue:
        _clear_request()
        return
    index = _battle_queue.index(entry)
    if not isPlayerAccount() or _game_account_id() != entry.game_account:
        _battle_queue[index] = entry._replace(retry_at=0)
    elif status == Status.REPLAY_UNAVAILABLE and _queue_key(entry) in _deferred:
        # Only repeat preparation. Submission still consumes the approval exactly once.
        _battle_queue[index] = entry._replace(attempts=0, retry_at=time.time() + 5)
    elif status in (Status.PROCESS_ERROR, Status.REPLAY_UNAVAILABLE, Status.BUSY):
        if entry.attempts < len(RETRY_DELAYS):
            due = time.time() + RETRY_DELAYS[entry.attempts]
            _battle_queue[index] = entry._replace(attempts=entry.attempts + 1, retry_at=due)
        else:
            _battle_message('queueWaiting')
    else:
        if not status and _queue_key(entry) in _deferred:
            try:
                _resume_deferred(entry, request)
            except (IOError, OSError, TypeError, ValueError, KeyError):
                _retry_pending(request)
                _clear_request()
                _show_status(Status.FAILED)
            return
        if status in (Status.SEND_UNCONFIRMED, Status.NOT_DROWNED, Status.NOT_CRASHED,
                      Status.REPLAY_ACCOUNT_MISMATCH, Status.UNSUPPORTED_BATTLE_MODE):
            _forget_pending(request)
        _prepared(request, status, preload=not entry.automatic)
        return
    _clear_request()


def init():
    global _language, _mods_list, _report_settings
    if _client_realm != 'EU':
        print('[WoT Player Reports] Disabled: EU client required')
        return
    _report_settings = read_report_settings(DATA_DIR)
    saved_language = read_language(DATA_DIR)
    _language = saved_language if saved_language in CATALOGS else DEFAULT_LANGUAGE
    print("[WoT Player Reports] Interface language: %s" % _language)
    try:
        from gui.modsListApi import g_modsListApi
    except ImportError:
        pass
    else:
        _mods_list = g_modsListApi
        _mods_list.addModification(
            id=MANAGER_ID, name=_game_text('managerTitle'), description=_game_text('managerDescription'),
            enabled=True, login=False, lobby=True, callback=_open_login,
        )
    _install_context_hook(team_stats_helpers)
    _install_context_hook(team_statistics)
    frontline = sys.modules.get(FRONTLINE_STATS_MODULE)
    if frontline is not None:
        _install_context_hook(frontline)
    UserVehicleCMHandler._generateOptions = _options
    UserVehicleCMHandler.onOptionSelect = _select
    PlayerMenuHandler._generateOptions = _battle_options
    PlayerMenuHandler.onOptionSelect = _battle_select
    g_playerEvents.onBattleResultsReceived += _results_received
    g_playerEvents.onAccountBecomePlayer += _on_account_ready
    g_playerEvents.onAvatarBecomePlayer += _track_battle
    g_playerEvents.onAvatarBecomeNonPlayer += _untrack_battle
    g_eventBus.addListener(events.GUICommonEvent.LOBBY_VIEW_LOADED, _on_lobby_loaded)
    print("[WoT Player Reports] Battle and post-battle menu hooks installed")


def fini():
    global _temporary_session, _battle_queue_callback, _results_service, _queue_owner, _queue_loading
    if _client_realm != 'EU':
        return
    _close_ticket()
    _temporary_session = None
    _history.clear()
    if _results_service is not None:
        _results_service.onResultPosted -= _results_posted
        _results_service = None
    _queue_owner = None
    _queue_loading = None
    _deferred.clear()
    _battle_queue[:] = []
    if _battle_queue_callback is not None:
        BigWorld.cancelCallback(_battle_queue_callback)
        _battle_queue_callback = None
    g_playerEvents.onBattleResultsReceived -= _results_received
    g_playerEvents.onAccountBecomePlayer -= _on_account_ready
    g_playerEvents.onAvatarBecomePlayer -= _track_battle
    g_playerEvents.onAvatarBecomeNonPlayer -= _untrack_battle
    _untrack_battle()
    if _mods_list is not None:
        _mods_list.removeModification(MANAGER_ID)
    g_eventBus.removeListener(events.GUICommonEvent.LOBBY_VIEW_LOADED, _on_lobby_loaded)
    _close_about()
    _close_login()
    _close_draft()
    _remove_context_hooks()
    if UserVehicleCMHandler._generateOptions.im_func is _options:
        UserVehicleCMHandler._generateOptions = _original_options
    if UserVehicleCMHandler.onOptionSelect.im_func is _select:
        UserVehicleCMHandler.onOptionSelect = _original_select
    if PlayerMenuHandler._generateOptions.im_func is _battle_options:
        PlayerMenuHandler._generateOptions = _original_battle_options
    if PlayerMenuHandler.onOptionSelect.im_func is _battle_select:
        if _battle_owns_select:
            PlayerMenuHandler.onOptionSelect = _original_battle_select
        else:
            del PlayerMenuHandler.onOptionSelect
