"""Offline release checks. No WG connection, real session or personal replay is needed."""
import ast
import os
from collections import namedtuple
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import time
import wot_drowning_report_queue as queue_data
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

import browser
import build
import game_realm
import replay
import report
import support_locale as portal
import session
import wot_drowning_report_history as history
from wot_drowning_report_cache import HistoryCache


def block(data):
    raw = json.dumps(data).encode()
    return struct.pack("<I", len(raw)) + raw


def client_function(name, **env):
    # Execute just the client callback under test, without importing BigWorld.
    source = Path(__file__).with_name("mod_drowning_report.py").read_text(encoding="utf-8-sig")
    node = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == name)
    env.setdefault("_deferred", {})
    env.setdefault("Status", report.ReportStatus)
    if name == "_queue_battle_report":
        env["_battle_details"] = client_function("_battle_details", **env)
        env["replacement_candidate"] = queue_data.replacement_candidate
    if name == "_open_next_battle_report":
        env["expired_entries"] = queue_data.expired_entries
        env["next_pending"] = queue_data.next_pending
        env["_start_pending"] = client_function("_start_pending", **env)
    if name != "_queue_key":
        env.setdefault("_queue_key", client_function("_queue_key"))
    nodes = [node]
    if name == "_preview_ticket":
        nodes.extend(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "_close_ticket")
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "client", "exec"), env)
    return env[name]


class RealmTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.package = root / "res/packages/scripts.pkg"
        self.package.parent.mkdir(parents=True)
        helper = root / build.COMPANION_ROOT / "game_realm.py"
        helper.parent.mkdir(parents=True)
        helper.touch()
        self.enterContext(patch.object(game_realm, "__file__", str(helper)))

    @staticmethod
    def realm_module(realm, timestamp=0, filename=b"scripts/common/realm.py"):
        def string(value):
            return b"s" + struct.pack("<I", len(value)) + value

        return (b"\x03\xf3\r\n" + struct.pack("<I", timestamp)
                + b"c" + struct.pack("<4I", 0, 0, 1, 64)
                + string(b"d\x00\x00Z\x00\x00d\x01\x00S")
                + b"(\x02\0\0\0" + string(realm) + b"N(\x01\0\0\0" + string(b"CURRENT_REALM")
                + b"(\0\0\0\0" * 3 + string(filename) + string(b"<module>")
                + struct.pack("<I", 42) + string(b""))

    def install(self, data):
        with ZipFile(self.package, "w", ZIP_DEFLATED) as archive:
            archive.writestr("unrelated", b"EU")
            archive.writestr(game_realm.REALM_ENTRY, data)

    def test_build_metadata_and_version_folder_do_not_select_realm(self):
        self.install(self.realm_module(b"EU", 123456, b"other/source/realm.py"))
        self.assertTrue(game_realm.is_eu_installation())
        self.install(self.realm_module(b"NA", filename=b"EU/realm.py"))
        self.assertFalse(game_realm.is_eu_installation())

    def test_missing_corrupt_or_ambiguous_package(self):
        self.assertFalse(game_realm.is_eu_installation())
        self.package.write_bytes(b"bad archive")
        self.assertFalse(game_realm.is_eu_installation())
        with ZipFile(self.package, "w") as archive:
            archive.writestr("realm.pyc", self.realm_module(b"EU"))
        self.assertFalse(game_realm.is_eu_installation())
        self.install(self.realm_module(b"EU"))
        with ZipFile(self.package, "a") as archive:
            archive.writestr(game_realm.REALM_ENTRY.upper(), self.realm_module(b"NA"))
        self.assertFalse(game_realm.is_eu_installation())

    def test_reject_unrecognized_code_and_malformed_records(self):
        eu = self.realm_module(b"EU")
        for data in (eu[:-1], eu + b"extra", eu[8:], eu.replace(b"CURRENT_REALM", b"OTHER"),
                     eu.replace(b"Z\x00\x00", b"Z\x01\x00"), b"EU" * 3000):
            self.install(data)
            self.assertFalse(game_realm.is_eu_installation())

    def test_offline_check_never_dispatches_support(self):
        import companion
        self.install(self.realm_module(b"EU"))
        dispatch = Mock()
        with patch.object(sys, "argv", ["helper", "--realm", "EU", "check-realm"]):
            self.assertEqual(companion.main(dispatch), 0)
        dispatch.assert_not_called()

    def test_other_realms_skip_client_and_external_browser(self):
        for realm in (None, "", "NA", "ASIA", "CN", "RU", "EU_TEST"):
            env = dict(_client_realm=realm)
            client_function("init", **env)()
            client_function("fini", **env)()
            client_function("_open_browser", **env)("https://wargaming.net/")
            with self.assertRaises(OSError):
                client_function("_spawn", **env)(["login"])

    def test_browser_fallback_requires_offline_installation_check(self):
        browser_api, spawn = Mock(), Mock()
        show = client_function("_open_browser", _client_realm="EU", BigWorld=browser_api,
                               _spawn=spawn, _poll=lambda process, done: done(process.poll()),
                               traceback=Mock())
        url = "https://wargaming.net/support/"
        spawn.return_value.poll.return_value = 14
        show(url)
        spawn.assert_called_once_with(["check-realm"])
        spawn.side_effect = OSError("missing helper")
        show(url)
        browser_api.wg_openWebBrowser.assert_not_called()
        spawn.side_effect = None
        spawn.return_value.poll.return_value = 0
        show(url)
        browser_api.wg_openWebBrowser.assert_called_once_with(url)

    def test_helper_blocks_before_session_or_browser_dispatch(self):
        import companion
        from contextlib import redirect_stderr
        from io import StringIO
        dispatch = Mock(return_value=0)
        commands = [["login"], ["verify"], ["session-mode", "--remember"], ["logout"],
                    ["view-ticket", "--ticket-id", "1", "--game-account", "7", "--language", "en"],
                    ["report", "--arena", "1", "--account", "2", "--draft-file", "test", "--preload"],
                    ["report", "--arena", "1", "--account", "2", "--temporary-session"]]
        for command in commands:
            for realm in (None, "", "NA", "ASIA", "CN", "EU_TEST"):
                flags = [] if realm is None else ["--realm", realm]
                with patch.object(sys, "argv", ["helper", *flags, *command]), redirect_stderr(StringIO()):
                    self.assertEqual(companion.main(dispatch), report.ReportStatus.FAILED)
            for installed in (b"NA", b"ASIA", b"CN", b"", b"EU_TEST"):
                self.install(self.realm_module(installed))
                with patch.object(sys, "argv", ["helper", "--realm", "EU", *command]), redirect_stderr(StringIO()):
                    self.assertEqual(companion.main(dispatch), report.ReportStatus.FAILED)
            dispatch.assert_not_called()
            self.install(self.realm_module(b"EU"))
            with patch.object(sys, "argv", ["helper", "--realm", "EU", *command]):
                self.assertEqual(companion.main(dispatch), 0)
            dispatch.assert_called_once()
            dispatch.reset_mock()


class TicketViewTests(unittest.TestCase):
    url = "https://wargaming.net/support/pl/products/wot/my-tickets/123/"

    def setUp(self):
        self.game = Mock()
        self.process = Mock()
        self.process.poll.return_value = None
        self.process.stdout.readline.return_value = b"READY\r\n"
        self.spawn = Mock(return_value=self.process)
        self.preview = client_function(
            "_preview_ticket", BigWorld=self.game, _open_browser=self.game.wg_openWebBrowser,
            _game_account_id=lambda: 7, _verified_account=None, _session_problem=None,
            _login_process=None, _session_mode=lambda: "remembered", _temporary_session=None,
            _spawn=self.spawn, _language="pl", _ticket_view=None, TicketView=namedtuple(
                "TicketView", "process account ticket_id"),
            _background=lambda work, done, interval: done(*work()),
        )
        self.env = self.preview.__globals__

    def test_remembered_session_stops_polling_and_ignores_double_click(self):
        self.assertTrue(self.preview("123", self.url))
        self.assertTrue(self.preview("123", self.url))
        self.spawn.assert_called_once()
        self.game.cancelCallback.assert_called_once()
        self.game.wg_openWebBrowser.assert_not_called()
        self.process.stdin.write.assert_not_called()
        self.env["_close_ticket"]()
        self.process.stdin.close.assert_called_once()

    def test_temporary_session_only_uses_pipe(self):
        self.env.update(_temporary_session=b"sealed", _session_mode=lambda: "temporary")
        self.preview("123", self.url)
        args = self.spawn.call_args.args[0]
        self.assertIn("--temporary-session", args)
        self.assertNotIn("sealed", str(args))
        self.process.stdin.write.assert_called_once_with(b"sealed\n")

    def test_missing_or_mismatched_session_skips_launch(self):
        for mode in ("expired", "signedOut"):
            self.env["_session_mode"] = lambda: mode
            self.assertFalse(self.preview("123", self.url))
        self.env.update(_session_mode=lambda: "remembered", _verified_account=8)
        self.assertFalse(self.preview("123", self.url))
        self.spawn.assert_not_called()

    def test_slow_launch_falls_back_once_and_ignores_late_result(self):
        self.env["_background"] = worker = Mock()
        self.preview("123", self.url)
        delay, expire = self.game.callback.call_args.args
        self.assertEqual(delay, 5)
        expire()
        worker.call_args.args[1](1, None)
        self.game.wg_openWebBrowser.assert_called_once_with(self.url)
        self.process.stdin.close.assert_called_once()

    def test_closing_window_does_not_reopen_but_failed_launch_falls_back(self):
        self.process.stdout.readline.side_effect = [b"CLOSED\n", b""]
        self.preview("123", self.url)
        self.game.wg_openWebBrowser.assert_not_called()
        self.preview("123", self.url)
        self.game.wg_openWebBrowser.assert_called_once_with(self.url)

    def test_ticket_account_and_redirect_guards(self):
        from unittest.mock import MagicMock
        page = MagicMock(url=self.url)
        page.locator.return_value.first.evaluate.return_value = 8
        with self.assertRaises(report.SupportAccountMismatch):
            report.load_ticket(page, self.url, 7)
        page.url = self.url + "other"
        with self.assertRaises(report.SessionRequired):
            report.load_ticket(page, self.url, 7)
        page.evaluate.assert_not_called()

    def test_invalid_ticket_cannot_launch_browser(self):
        args = NS(command="view-ticket", ticket_id="../", game_account=7)
        with patch.object(report, "browser_page") as launch:
            self.assertEqual(report.run_command(args), report.ReportStatus.FAILED)
            launch.assert_not_called()


class BrowserTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.edge = self.root / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        self.edge.parent.mkdir(parents=True)
        self.edge.touch()
        self.enterContext(patch.dict(os.environ, {"ProgramFiles(x86)": str(self.root)}, clear=True))
        self.open_key = self.enterContext(patch.object(browser.winreg, "OpenKey"))
        self.query = self.enterContext(patch.object(browser.winreg, "QueryValueEx"))

    def configure(self, program, command):
        self.query.side_effect = [(program, 1), (command, 1)]

    def test_supported_default_wins(self):
        for name in browser.CHROMIUM_EXECUTABLES:
            with self.subTest(name=name):
                exe = self.root / "My Browser" / name
                exe.parent.mkdir(exist_ok=True)
                exe.touch()
                self.configure("OperaStable" if name == "launcher.exe" else "Browser",
                               f'"%ProgramFiles(x86)%\\My Browser\\{name}" "%1"')
                self.assertEqual(browser.default_browser(), exe)

    def test_firefox_uses_edge_in_both_modes(self):
        firefox = self.root / "firefox.exe"
        firefox.touch()
        for hidden in (True, False):
            self.configure("FirefoxURL", f'"{firefox}" -url "%1"')
            chromium = Mock()
            browser.launch_browser(NS(chromium=chromium), headless=hidden)
            chromium.launch.assert_called_once_with(
                executable_path=self.edge, headless=hidden, chromium_sandbox=True)

    def test_missing_https_choice_checks_each_installation_folder(self):
        self.open_key.side_effect = FileNotFoundError
        for variable in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432", "LOCALAPPDATA"):
            with self.subTest(variable=variable), patch.dict(os.environ, {variable: str(self.root)}, clear=True):
                self.assertEqual(browser.default_browser(), self.edge)

    def test_broken_default_uses_edge(self):
        for program, command in (("ChromeHTML", f'"{self.root / "chrome.exe"}" "%1"'),
                                 ("Browser", "chrome.exe"), ("Browser", 42),
                                 ("Browser", ""), (None, None)):
            with self.subTest(program=program, command=command):
                self.configure(program, command)
                self.assertEqual(browser.default_browser(), self.edge)

    def test_no_supported_browser_does_not_search_path_or_launch(self):
        self.open_key.side_effect = FileNotFoundError
        chromium = Mock()
        env = {"ProgramFiles": ".", "PATH": str(self.edge.parent)}
        with patch.dict(os.environ, env, clear=True), self.assertRaises(browser.UnsupportedDefaultBrowser):
            browser.launch_browser(NS(chromium=chromium), headless=False)
        chromium.launch.assert_not_called()


class SupportLanguageTests(unittest.TestCase):
    def test_mod_to_portal_mapping(self):
        catalogs = list((build.ROOT / "locales").glob("*.json"))
        self.assertEqual(len(catalogs), 24)
        supported = set("cs de en es fr hu it pl ru tr uk".split())
        self.assertEqual(set(portal.SUPPORT_LANGUAGES), supported)
        for catalog in catalogs:
            code = catalog.stem
            expected = code if code in supported else "en"
            with self.subTest(language=code):
                url = portal.form_url(code)
                self.assertEqual(portal.portal_language(url, form_only=True), expected)
                self.assertIn(f"/support/{expected}/", report.tickets_url(code))
                self.assertTrue(url.endswith("?redirect_lang=" + expected))
                self.assertEqual(parse_qs(urlsplit(portal.sign_in_url(code)).query), {"next": [url]})

    def test_foreign_urls_and_wrong_categories_are_rejected(self):
        url = portal.form_url("fr")
        for invalid in ("http:" + url[6:], url.replace(".net/", ".net.example.org/"),
                        url.replace("/fr/", "/zz/"), url.replace("29701", "12345"),
                        report.tickets_url("fr"), url.replace("wargaming.net", "user@wargaming.net")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                report.ensure_support_page(NS(url=invalid), form_only=True)
        self.assertEqual(portal.form_url("../pl"), portal.form_url("en"))

    def test_all_calendar_headers(self):
        self.assertEqual(set(portal.MONTHS), set(portal.SUPPORT_LANGUAGES))
        for code, months in portal.MONTHS.items():
            self.assertEqual(len(set(months.split())), 12)
            for month, name in enumerate(months.split(), 1):
                self.assertEqual(portal.calendar_month(name + ". 2026", code), (2026, month))
        self.assertEqual(portal.calendar_month("  říj 2025 ", "cs"), (2025, 10))
        self.assertEqual(portal.calendar_month("Лист 2026", "uk"), (2026, 11))
        with self.assertRaises(ValueError):
            portal.calendar_month("Lis 2026", "en")

    def test_login_and_draft_commands_carry_language(self):
        spawn = Mock()
        login = client_function("_start_login", _language="fr", _game_account_id=lambda: 7,
                                _login_process=None, _close_ticket=Mock(), _cancel_preload=Mock(),
                                _close_login=Mock(), _spawn=spawn, _poll=Mock(), _login_done=Mock())
        login({"remember": "yes"})
        args = spawn.call_args.args[0]
        self.assertEqual(args[args.index("--language") + 1], "fr")
        command = client_function("_report_args", _language="fi")
        request = NS(game_account=7, arena="5", account="8", category="blocking",
                     vehicle_cd=9, path="draft.json", live_path=None)
        for mode in ("--prepare-file", "--draft-file"):
            args = command(request, mode)
            self.assertEqual(args[args.index("--language") + 1], "fi")

    def test_cli_language_and_default(self):
        import companion
        for command in (["login"], ["verify"], ["report", "--arena", "1", "--account", "2"]):
            with patch.object(sys, "argv", ["helper", *command]):
                self.assertEqual(companion.parse_args().language, "en")
            with patch.object(sys, "argv", ["helper", *command, "--language", "tr"]):
                self.assertEqual(companion.parse_args().language, "tr")

    def test_session_snapshot_for_active_portal_only(self):
        page = Mock(url=portal.form_url("de"))
        cookie = dict(domain=".wargaming.net", name="session", value="dummy", path="/support/de/")
        page.context.cookies.return_value = [cookie, dict(cookie, path="/support/xx/")]
        self.assertEqual(report.session_state(page)["storage"]["cookies"], [cookie])
        page.context.cookies.assert_called_once_with([portal.form_url("de"), portal.sign_in_url("de")])

    def test_ambiguous_field_aborts_before_upload(self):
        page, form = Mock(), Mock()
        duplicate = Mock()
        duplicate.count.return_value = 2
        normal = Mock()
        normal.count.return_value = 1
        form.locator.side_effect = lambda selector: duplicate if selector == "input#field_49" else normal
        with patch.object(report, "ticket_form", return_value=form), self.assertRaises(ValueError):
            report.fill_ticket(page, Mock())
        normal.set_input_files.assert_not_called()
        normal.fill.assert_not_called()


class BuildTests(unittest.TestCase):
    def test_client_launches_bundled_python_with_pipes_and_replay_path(self):
        with tempfile.TemporaryDirectory(prefix="WoT game ") as folder:
            root = Path(folder) / build.COMPANION_ROOT
            (root / "python").mkdir(parents=True)
            for name in ("python/python.exe", "python/python314._pth", "companion.py"):
                (root / name).touch()
            popen = Mock()
            spawn = client_function("_spawn", _client_realm="EU", _game_directory=lambda: folder, os=os,
                                    MANAGER_ID=build.MOD_ID, subprocess=NS(Popen=popen, PIPE=subprocess.PIPE))
            spawn(["report", "--preload"], capture=True, send_payload=True)
            args, kwargs = popen.call_args
            self.assertEqual(args[0], [str(root / "python/python.exe"), "-I", "-B",
                                       str(root / "companion.py"), "--realm", "EU", "report", "--preload",
                                       "--replays", str(Path(folder) / "replays")])
            self.assertEqual(kwargs["cwd"], str(root))
            self.assertEqual((kwargs["stdin"], kwargs["stdout"]), (subprocess.PIPE, subprocess.PIPE))
            (root / "python/python314._pth").unlink()
            (root / "wot-report.exe").touch()
            with self.assertRaises(OSError):
                spawn(["login"])
            popen.assert_called_once()

    def test_runtime_keeps_driver_extension_and_licenses(self):
        for package, name in (("python", "python314.zip"), ("greenlet", "greenlet/_greenlet.pyd"),
                              ("playwright", "playwright/driver/node.exe"),
                              ("playwright", "playwright/driver/package/cli.js"),
                              ("greenlet", "greenlet-3.5.6.dist-info/licenses/LICENSE")):
            self.assertTrue(build.runtime_member(package, name))
        self.assertFalse(build.runtime_member("greenlet", "greenlet/tests/test_greenlet.py"))
        self.assertFalse(build.runtime_member("playwright", "playwright/driver/package/lib/vite/app.js"))

    def test_verifier_rejects_missing_driver_and_incomplete_upstream(self):
        from hashlib import sha256
        from review import verify_embedded as verifier

        files = {"python/python.exe", "python/python314.dll", "python/python314.zip",
                 "packages/playwright/driver/node.exe", "packages/greenlet/_greenlet.cp314-win_amd64.pyd"}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "incomplete.zip"
            with ZipFile(path, "w") as archive:
                for name in build.HELPER_SOURCES:
                    archive.write(build.ROOT / name, verifier.PREFIX + name)
                for catalog in (build.ROOT / "locales").glob("*.json"):
                    archive.write(catalog, verifier.PREFIX + "locales/" + catalog.name)
                archive.writestr(verifier.PREFIX + "python/python314._pth", build.PYTHON_PATHS)
                for name in files:
                    archive.writestr(verifier.PREFIX + name, b"example")
            with self.assertRaisesRegex(SystemExit, "cli.js"):
                verifier.verify(path)
            upstream = {name: sha256(b"example").digest() for name in files}
            upstream["packages/playwright/driver/package/cli.js"] = sha256(b"example").digest()
            with patch.object(verifier, "upstream_files", return_value=upstream):
                with self.assertRaisesRegex(SystemExit, "cli.js"):
                    verifier.verify(path, upstream=True)

    def test_only_pinned_https_downloads(self):
        url, digest = next(iter(build.DEPENDENCIES.values()))
        with patch.object(build, "build_opener") as opener:
            with self.assertRaises(ValueError):
                build.fetch_dependency(url, "0" * 64)
            with self.assertRaises(ValueError):
                build.fetch_dependency("file:///example", digest)
            opener.assert_not_called()
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = b"unexpected"
            with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                build.fetch_dependency(url, digest)
        with self.assertRaises(ValueError):
            build.HTTPSRedirects().redirect_request(None, None, 302, "", {}, "http://example.org/")


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.read = Mock()
        self.cache = HistoryCache(self.read)

    def test_local_commands_skip_browser_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            check = (
                "import sys, companion\n"
                "assert companion.main() == 0\n"
                "assert 'report' not in sys.modules and 'playwright' not in sys.modules\n"
            )
            for command in ("history", "queue-load"):
                result = subprocess.run(
                    [sys.executable, "-B", "-c", check, command, "--game-account", "123"],
                    cwd=Path(__file__).parent, env=dict(os.environ, LOCALAPPDATA=tmp),
                    capture_output=True, check=True, timeout=10,
                )
                self.assertEqual(json.loads(result.stdout), [])

    def test_prefetch_and_early_click_share_read(self):
        first, second = Mock(), Mock()
        self.cache.request(1)
        self.cache.request(1, first)
        self.cache.request(1, second)
        self.read.assert_called_once()
        self.read.call_args.args[2]([])
        first.assert_not_called()
        second.assert_called_once_with([])
        self.cache.request(1, first)
        first.assert_called_once_with([])
        self.read.assert_called_once()

    def test_failed_prefetch_retries_and_old_account_is_discarded(self):
        show = Mock()
        self.cache.request(1)
        self.read.call_args.args[2](None)
        self.cache.request(1, show)
        late = self.read.call_args.args[2]
        self.cache.request(2, show)
        late([{"player": "Previous"}])
        show.assert_not_called()
        self.read.call_args.args[2]([{"player": "Current"}])
        show.assert_called_once_with([{"player": "Current"}])
        self.assertEqual(self.read.call_count, 3)

    def test_history_does_not_start_during_battle_or_startup(self):
        window = NS(proxy=True, center=Mock(), _prefetch_history=False)
        garage = Mock(return_value=True)
        center = client_function("_center", _login_window=window, _game_account_id=lambda: 1,
                                 isPlayerAccount=garage, _history=self.cache)
        center(window)
        garage.return_value = False
        window._prefetch_history = True
        center(window)
        self.read.assert_not_called()
        garage.return_value = window._prefetch_history = True
        center(window)
        center(window)
        self.read.assert_called_once()

    def test_battle_releases_history_and_discards_late_read(self):
        show = Mock()
        self.cache.request(1, show)
        callback = self.read.call_args.args[2]
        enter = client_function("_track_battle", _history=self.cache, _untrack_battle=Mock(),
                                BigWorld=NS(player=lambda: NS(arena=None)))
        enter()
        callback([{"player": "Late"}])
        show.assert_not_called()
        self.assertIsNone(self.cache.account)
        self.cache.request(1, show)
        self.assertEqual(self.read.call_count, 2)

    def test_only_confirmed_send_invalidates_and_refreshes_open_window(self):
        window = Mock()
        request = NS(game_account=1)
        sent = client_function("_sent", _history=self.cache, _request=request, _show_status=Mock(),
                               _login_window=window, _game_account_id=lambda: 1, isPlayerAccount=lambda: True,
                               _clear_request=Mock(), _forget_pending=Mock(), _open_about=Mock())
        self.cache.request(1)
        self.read.call_args.args[2]([])
        sent(request, report.ReportStatus.SEND_UNCONFIRMED)
        self.assertEqual(self.cache.account, 1)
        window._load_history.assert_not_called()
        sent(request, report.ReportStatus.SENT)
        self.assertIsNone(self.cache.account)
        window._load_history.assert_called_once_with()

    def test_closed_manager_does_not_start_read_after_send(self):
        self.cache.request(1)
        late = self.read.call_args.args[2]
        request = NS(game_account=1)
        sent = client_function("_sent", _history=self.cache, _request=request, _show_status=Mock(),
                               _login_window=None, _clear_request=Mock(), _forget_pending=Mock())
        sent(request, report.ReportStatus.SENT)
        self.read.assert_called_once()
        show = Mock()
        self.cache.request(1, show)
        late([])
        show.assert_not_called()
        self.read.call_args.args[2]([{"ticketId": "123"}])
        show.assert_called_once_with([{"ticketId": "123"}])

    def test_tab_reentry_and_paging_reuse_cache(self):
        window = NS(proxy=True, _history_revision=0, _report_model=Mock(), _show_history_page=Mock())
        load = client_function("_load_history", _history=self.cache, _login_window=window,
                               _game_account_id=lambda: 1, isPlayerAccount=lambda: True)
        load(window)
        rows = [{"player": str(i)} for i in range(25)]
        self.read.call_args.args[2](rows)
        load(window, {"page": 3})
        load(window)
        self.assertEqual([call.args[0] for call in window._show_history_page.call_args_list], [1, 3, 1])
        self.read.assert_called_once()
        self.assertEqual(window._history_revision, 3)

    def test_poll_interval_changes_only_for_history(self):
        worker = Mock()
        read = client_function("_read_records", _background=worker)
        read("history", 1, Mock())
        self.assertEqual(worker.call_args.kwargs["interval"], 0.03)
        read("queue-load", 1, Mock())
        self.assertEqual(worker.call_args.kwargs["interval"], 0.15)


class Reports(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.file = self.root / "battle.wotreplay"
        self.meta = {"dateTime": "01.01.2025 23:59:30", "playerID": 1, "battleType": 1,
                     "vehicles": {"3": {"name": "Target", "avatarSessionID": 7}}}
        self.result = {"arenaUniqueID": 55, "common": {"bonusType": 1, "duration": 120},
                       "players": {"1": {}, "2": {"name": "Target"}},
                       "vehicles": {"3": [{"accountDBID": 2, "deathReason": 5,
                                           "lifeTime": 60, "typeCompDescr": 9}]}}
        self.stream = struct.pack("<II", 20, 6) + b"abcdefgh"
        self.file.write_bytes(struct.pack("<II", replay.REPLAY_MAGIC, 2)
                              + block(self.meta) + block([self.result]) + self.stream)
        self.args = NS(language="en", arena=55, account=2, category="drowning", vehicle=9, game_account=1,
                       draft_file=self.root / "draft.json", replays=self.root, prepare_file=None, live_file=None)
        self.incident = replay.find_incident(self.root, 55, 2, vehicle_cd=9, game_account_id=1)
        self.data = report.prepare_draft(self.incident)
        self.args.draft_file.write_text(json.dumps(self.data), encoding="utf-8")
        self.enterContext(patch.multiple(report, DATA=self.root, REPLAY_INDEX=self.root / "index.json",
                                         SESSION=self.root / "test.dpapi"))

    def test_draft_descriptions_use_mod_language_even_on_english_portal(self):
        for catalog in (build.ROOT / "locales").glob("*.json"):
            texts = json.loads(catalog.read_text(encoding="utf-8"))
            for category, key in (("blocking", "blocking"), ("drowning", "description"), ("crash", "crash")):
                incident = replace(self.incident, category=category, vehicle="TestTank")
                with self.subTest(code=catalog.stem, category=category):
                    draft = report.prepare_draft(incident, catalog.stem)
                    expected = texts[key + "WithVehicle"].format(player=incident.player, vehicle="TestTank",
                                                                 time=incident.time, map=incident.map_name)
                    self.assertEqual(draft["description"], expected)
        self.assertEqual(report.prepare_draft(self.incident, "../pl"), report.prepare_draft(self.incident, "en"))

    def test_wrong_category_after_form_change_never_sends(self):
        page = Mock(url=portal.form_url("de"))
        marker = self.root / "55-2.txt"

        def change_form(*args):
            page.url = report.tickets_url("de")

        with patch.multiple(report, ticket_form=Mock(), require_support_account=Mock(),
                            session_state=Mock(), save_session=Mock(), fill_ticket=change_form), \
                patch.object(report, "_send_once") as click, self.assertRaises(ValueError):
            report.submit(report.build_draft(self.incident, self.data), marker, self.incident,
                          language="de", ready_page=page)
        click.assert_not_called()
        self.assertFalse(marker.exists())

    def test_prepared_draft_matches_selected_locale(self):
        self.args.language = "es"
        self.args.prepare_file, self.args.draft_file = self.args.draft_file, None
        with patch.object(report, "submit") as submit:
            self.assertEqual(report.report(self.args), report.ReportStatus.DRAFT_READY)
            submit.assert_not_called()
        draft = json.loads(self.args.prepare_file.read_text(encoding="utf-8"))
        self.assertEqual(draft["description"], report.prepare_draft(self.incident, "es")["description"])
        self.assertNotEqual(draft["description"], self.data["description"])

    def test_midnight_and_countdown(self):
        for mode, value in [("elapsed", "01:00"), ("countdown", "14:00")]:
            draft = report.build_draft(self.incident, dict(self.data, timeMode=mode, time=value, player="target"))
            self.assertEqual(draft.date.isoformat(), "2025-01-02")
            self.assertEqual(draft.player, "Target")

    def test_invalid_fields(self):
        for changes in (dict(player="Other"), dict(time="99:59"), dict(time="02:01"),
                        dict(date="2025-01-01"), dict(timeMode="countdown", time="15:01")):
            with self.subTest(changes=changes), self.assertRaises(report.InvalidDraft):
                report.build_draft(self.incident, dict(self.data, **changes))

    def test_vehicle_mismatch(self):
        with self.assertRaises(replay.NoCompleteReplay):
            replay.find_incident(self.root, 55, 2, vehicle_cd=10)

    def test_frontline_does_not_use_spawn_clock(self):
        self.assertIsNone(replay._select_event([("3", self.result["vehicles"]["3"][0])],
                                                9, None, "drowning", 27)[2])
        with self.assertRaises(report.InvalidDraft):
            report.build_draft(replace(self.incident, battle_type=27), dict(self.data, timeMode="countdown"))

    def test_truncated_recordings(self):
        original = self.file.read_bytes()
        for missing in (1, 8, 16):
            self.file.write_bytes(original[:-missing])
            with self.assertRaises(replay.NoCompleteReplay):
                replay.find_incident(self.root, 55, 2)

    def test_missing_battle_id_still_shows_menu(self):
        player = NS(isBot=False, accountDBID=0, avatarSessionID="7")
        info = NS(vehicleID=3, player=player)
        avatar = NS(arena=NS(bonusType=1, period=3), playerVehicleID=4)
        target = client_function("_battle_target", BigWorld=NS(player=lambda: avatar), _lobby_account=1,
                                 ARENA_PERIOD=NS(BATTLE=3), SUPPORTED_BATTLE_TYPES={1, 27})
        handler = NS(_PlayerMenuHandler__vInfo=info, sessionProvider=NS(isReplayPlaying=False))
        self.assertEqual(target(handler), (avatar.arena, info))
        player.isBot = True
        self.assertIsNone(target(handler))
        player.isBot = False
        info.vehicleID = 4
        self.assertIsNone(target(handler))

    def test_deferred_vehicle_resolves_and_survives_restart(self):
        entry = self.pending(55)._replace(account="-3")
        history.save_pending(self.root, 1, [entry])
        live = history.read_pending(self.root, 1, True)[0].live
        result = replay.find_incident(self.root, 55, -3, vehicle_cd=9, game_account_id=1, live=live)
        self.assertEqual(result.target_account, 2)
        with self.assertRaises(replay.AccountUnverified):
            replay.find_incident(self.root, 55, -3, live=dict(live, avatarSessionID=11))

    def test_waiting_draft_and_one_shot_approval(self):
        self.file.unlink()
        args = self.args
        args.account = -3
        args.live_file = self.root / "live.json"
        entry = self.pending(55)._replace(account="-3")
        live = dict(entry.live, battleType=1)
        args.live_file.write_text(json.dumps(live))
        args.prepare_file, args.draft_file = args.draft_file, None
        with patch.object(report, "submit") as submit:
            report.report(args)
            submit.assert_not_called()
        waiting = json.loads(args.prepare_file.read_text())
        self.assertTrue(waiting["waiting"])
        waiting.update(description="Edited text", timeMode="elapsed")
        args.live_file.write_text(json.dumps(dict(live, waitFull=True)))
        with self.assertRaises(replay.NoCompleteReplay):
            report.report(args)
        self.file.write_bytes(struct.pack("<II", replay.REPLAY_MAGIC, 2)
                              + block(self.meta) + block([self.result]) + self.stream)
        report.report(args)
        request = NS(path=args.prepare_file)
        key = client_function("_queue_key")(entry)
        approvals = {key: waiting}
        send = Mock()
        resume = client_function("_resume_deferred", _deferred=approvals, json=json, _send_draft=send)
        resume(entry, request)
        send.assert_called_once_with(request)
        self.assertFalse(approvals)
        args.draft_file, args.prepare_file = args.prepare_file, None
        with patch.object(report, "submit") as submit:
            report.report(args)
            self.assertEqual(submit.call_args.args[0].description, "Edited text")
            self.assertEqual(submit.call_args.args[1].name, "55-2.txt")
        (self.root / "55-2.txt").write_text("pending")
        with self.assertRaises(report.SubmissionUnconfirmed):
            report.report(args)

    def test_deferred_name_change_requires_new_confirmation(self):
        entry = self.pending(55)
        key = client_function("_queue_key")(entry)
        send, review = Mock(), Mock()
        resume = client_function("_resume_deferred", _deferred={key: dict(self.data, player="Alias")},
                                 json=json, _send_draft=send, _prepared=review, _battle_message=Mock())
        resume(entry, NS(path=self.args.draft_file))
        send.assert_not_called()
        review.assert_called_once()

    def test_partial_recording(self):
        self.file.write_bytes(struct.pack("<II", replay.REPLAY_MAGIC, 1) + block(self.meta) + self.stream)
        live = dict(started=self.meta["dateTime"], seconds=60, vehicleID=3, vehicleCD=9,
                    player="Target", avatarSessionID=7)
        incident = replay.find_live_incident(self.root, live, 1)
        with report.verified_snapshot(incident, self.args, live, True) as copy:
            self.assertNotEqual(copy.replay, self.file)
        with self.assertRaises(replay.NoCompleteReplay):
            replay.find_live_incident(self.root, dict(live, player="Other"), 1)

    def test_snapshot_is_independent_and_removed(self):
        with report.verified_snapshot(self.incident, self.args, None, False) as copy:
            self.file.write_bytes(b"replaced")
            self.assertTrue(copy.replay.read_bytes().endswith(self.stream))
        self.assertFalse(copy.replay.exists())

    def test_changed_stream_cannot_reach_submit(self):
        self.file.write_bytes(self.file.read_bytes()[:-1] + b"!")
        with patch.object(report, "submit") as submit, self.assertRaises(replay.NoCompleteReplay):
            report.report(self.args)
        submit.assert_not_called()

    def test_duplicate(self):
        (self.root / "55-2.txt").write_text("pending")
        with self.assertRaises(report.SubmissionUnconfirmed):
            report.report(self.args)

    def test_support_account_mismatch(self):
        form = Mock()
        form.evaluate.return_value = 22
        with self.assertRaises(report.SupportAccountMismatch):
            report.require_support_account(NS(url=portal.form_url("en")), form, 1)
        with self.assertRaises(replay.ReplayAccountMismatch):
            replay.find_incident(self.root, 55, 2, game_account_id=22)

    def test_sandbox_arguments(self):
        chromium = Mock()
        with patch.object(browser, "default_browser", return_value="stub"):
            for hidden in [True, False]:
                browser.launch_browser(NS(chromium=chromium), headless=hidden)
                self.assertTrue(chromium.launch.call_args.kwargs["chromium_sandbox"])

    def test_session_scope_and_dpapi(self):
        page = Mock(url=portal.form_url("en"))
        cookie = dict(domain=".wargaming.net", name="session", value="dummy-only", path="/")
        page.context.cookies.return_value = [
            cookie, dict(cookie, domain="other.wargaming.net"), dict(cookie, domain="example.org"),
            dict(cookie, name="_ga_42"), dict(cookie, path="/shop/"),
        ]
        state = report.session_state(page)
        self.assertEqual(state, {"storage": {"cookies": [cookie], "origins": []}})
        page.evaluate.assert_not_called()
        session.save_session(report.SESSION, state)
        self.assertEqual(session.read_session(report.SESSION), state)
        self.assertNotIn(b"dummy-only", report.SESSION.read_bytes())

    def test_session_mode_switch(self):
        cookies = [{"domain": "wargaming.net", "name": "session", "value": "dummy-only"}]
        state = {"storage": {"cookies": cookies, "origins": []}}
        old = {"storage": {"cookies": cookies, "origins": [{"origin": portal.ORIGIN}]},
               "session_storage": {"unused": True}}
        session.save_session(report.SESSION, old)
        report.SESSION.with_suffix(".tmp").write_bytes(b"stale")
        with patch.object(report, "send_session_to_game") as send:
            self.assertEqual(report.change_session_mode(False), report.ReportStatus.MODE_CHANGED)
            send.assert_called_once_with(state)
        self.assertFalse(report.SESSION.exists())
        self.assertFalse(report.SESSION.with_suffix(".tmp").exists())
        with patch.object(report, "session_from_game", return_value=state):
            self.assertEqual(report.change_session_mode(True), report.ReportStatus.MODE_CHANGED)
        self.assertEqual(session.read_session(report.SESSION), state)
        self.assertEqual(report.run_login(NS(command="logout")), report.ReportStatus.SIGNED_OUT)
        self.assertFalse(report.SESSION.exists())

    def test_failed_session_write_preserves_previous(self):
        session.save_session(report.SESSION, {"old": True})
        files = set(self.root.iterdir())
        with patch.object(session.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            session.save_session(report.SESSION, {"new": True})
        self.assertEqual(set(self.root.iterdir()), files)
        self.assertEqual(session.read_session(report.SESSION), {"old": True})

    def test_private_battle_notice(self):
        gui = Mock(spec=["addClientMessage"])
        templates = Mock()
        messenger = NS(MessengerEntry=NS(g_instance=NS(gui=gui)), g_settings=NS(htmlTemplates=templates))
        notice = client_function("_battle_chat_notice", CATALOGS={"en": {"battleQueued": "Report queued."}},
                                 _language="en", _battle_message=Mock())
        with patch.dict("sys.modules", messenger=messenger):
            notice(NS(name="PrivateName", fakeName=b"Alias<&>"), "battleQueued")
        templates.format.assert_called_once_with("battleErrorMessage",
                                                 ctx={"error": "Alias&lt;&amp;&gt; \u2014 Report queued.".encode()})
        gui.addClientMessage.assert_called_once_with(templates.format.return_value)

    def test_crash_replay_and_wrong_reasons(self):
        for reason in (0, 2, 5, 7, -1):
            with self.assertRaises(replay.NoCrash):
                replay._select_event([("3", {"deathReason": reason})], 0, None, "crash", 1)
        self.result["vehicles"]["3"][0]["deathReason"] = 3
        self.file.write_bytes(struct.pack("<II", replay.REPLAY_MAGIC, 2)
                              + block(self.meta) + block([self.result]) + self.stream)
        incident = replay.find_incident(self.root, 55, 2, "crash", 9, 1)
        draft = report.prepare_draft(incident, "pl")
        self.assertEqual((draft["category"], draft["time"]), ("crash", "01:00"))
        self.assertIn("rozbił", draft["description"])
        with self.assertRaises(replay.NoDrowning):
            replay.find_incident(self.root, 55, 2, "drowning", 9, 1)
        self.assertEqual(replay._select_event([("3", self.result["vehicles"]["3"][0])],
                                              9, None, "crash", 27)[2], None)

    def test_live_crash_and_no_automatic_report(self):
        arena = NS(period=1, vehicles={})
        events, auto, enqueue, error = {}, Mock(), Mock(), Mock()
        killed = client_function("_on_vehicle_killed", _tracked_arena=arena, ARENA_PERIOD=NS(BATTLE=1),
                                 _death_events=events, DROWNING_REASON=5, CRASH_REASON=3,
                                 _battle_seconds=lambda: 47, _queue_artillery_draft=auto,
                                 _report_settings={"autoArtilleryDraft": True}, BattleReplay=NS(isRecording=lambda: True))
        killed(3, None, None, 3, None)
        auto.assert_not_called()
        info = NS(vehicleID=3, player=NS())
        select = client_function("_battle_select", REPORT_MENU="menu", REPORT_CATEGORIES={"hit": "crash"},
                                 _battle_target=lambda _: (arena, info), _battle_account=lambda _: 1,
                                 BattleReplay=NS(isRecording=lambda: True), DEATH_REPORTS={"crash": (3, 26)},
                                 _tracked_arena=arena, _death_events=events, _show_status=error,
                                 _queue_battle_report=enqueue, _battle_chat_notice=Mock())
        select(None, "hit")
        enqueue.assert_called_once_with(arena, info, 1, "crash", 47)
        killed(3, None, None, 2, None)
        select(None, "hit")
        error.assert_called_once_with(26)
        self.assertEqual(enqueue.call_count, 1)

    def test_crash_queue_and_history(self):
        entry = self.pending(55)._replace(category="crash")
        history.save_pending(self.root, 1, [entry])
        self.assertEqual(history.read_pending(self.root, 1, False), [entry])
        history.save_confirmed_report(self.root / "55-2.txt", dict(
            account=1, player="Example", category="crash", sentAt="2026-01-01", map="Map",
            vehicle="Demo", mapKey="map", vehicleCD=9, ticketId="987"))
        self.assertEqual(history.read_report_history(self.root, 1)[0]["category"], "crash")

    def test_manual_battle_chat_feedback(self):
        info = NS(vehicleID=3, player=NS(name="Player", fakeName=None))
        arena = NS(vehicles={})
        enqueue = Mock(side_effect=[True, False, None])
        chat = Mock()
        select = client_function("_battle_select", REPORT_MENU="menu",
                                 REPORT_CATEGORIES={"push": "blocking", "sink": "drowning"},
                                 _battle_target=lambda _: (arena, info), _battle_account=lambda _: 1,
                                 BattleReplay=NS(isRecording=lambda: True), _battle_seconds=lambda: 60,
                                 _tracked_arena=arena, _death_events={3: (5, 50)}, DEATH_REPORTS={"drowning": (5, 15)},
                                 _queue_battle_report=enqueue, _battle_chat_notice=chat)
        select(None, "push")
        chat.assert_called_once_with(info.player, "battleQueued")
        select(None, "sink")
        chat.assert_called_with(info.player, "battleAlreadyQueued")
        select(None, "sink")
        self.assertEqual(chat.call_count, 2)

    def test_manual_priority(self):
        queue = []
        entry = queue_data.QueuedBattleReport
        enqueue = client_function("_queue_battle_report", _request=None, _battle_queue=queue, long=int,
                                  ARENA_BONUS_TYPE=NS(RANDOM_RANGE={1}), QueuedBattleReport=entry,
                                  _load_queue=Mock(), _queue_owner=1, _persist_queue=Mock(), time=time,
                                  BattleReplay=NS(g_replayCtrl=None))
        arena = NS(arenaUniqueID=55, bonusType=1, periodLength=900)
        info = NS(player=NS(accountDBID=2), vehicleID=3, vehicleType=NS(compactDescr=9))
        self.assertTrue(enqueue(arena, info, 1, "drowning", 100, True))
        self.assertTrue(enqueue(arena, info, 1, "blocking", 45))
        self.assertFalse(enqueue(arena, info, 1, "drowning", 100, True))
        self.assertEqual([(x.category, x.live["seconds"]) for x in queue], [("blocking", 45)])

    def pending(self, arena, automatic=False):
        live = dict(vehicleID=3, vehicleCD=9, seconds=60, started=self.meta["dateTime"],
                    player="Target", avatarSessionID=7, battleDuration=900)
        return queue_data.QueuedBattleReport(str(arena), "2", "drowning", 9, 1, live, 0,
                                           automatic, time.time(), 0)

    def test_queue_restart_and_account_isolation(self):
        rows = [self.pending(i) for i in range(10, 13)]
        history.save_pending(self.root, 1, rows)
        self.assertEqual(history.read_pending(self.root, 1, True), rows)
        self.assertEqual(history.read_pending(self.root, 2, True), [])
        self.assertLess((self.root / "pending-1.json").stat().st_size, 1024)
        history.save_pending(self.root, 1, [])
        self.assertEqual(history.read_pending(self.root, 1, True), [])

    def test_legacy_queue_migration(self):
        rows = [self.pending(11)]
        path = self.root / "pending-1.json"
        previous = path.with_suffix(".json.previous")
        previous.write_text(json.dumps(queue_data.pending_rows(1, rows)), encoding="utf-8")
        self.assertEqual(history.read_pending(self.root, 1, True), rows)
        self.assertFalse(previous.exists())
        self.assertNotIn(b"Target", path.read_bytes())
        self.assertEqual(history.read_pending(self.root, 1, True), rows)
        (self.root / "pending-2.json").write_bytes(path.read_bytes())
        with self.assertRaises(ValueError):
            history.read_pending(self.root, 2, True)

    def test_damaged_queue_not_replaced(self):
        path = self.root / "pending-1.json"
        history.save_pending(self.root, 1, [self.pending(10)])
        damaged = path.read_bytes()[:-2]
        path.write_bytes(damaged)
        with self.assertRaises((OSError, ValueError)):
            history.read_pending(self.root, 1, True)
        self.assertEqual(path.read_bytes(), damaged)

    def test_explicit_queue_recovery_keeps_damaged_file_and_skips_sent(self):
        path = self.root / "pending-1.json"
        previous = path.with_suffix(".json.previous")
        rows = [self.pending(11), self.pending(12)]
        history.save_pending(self.root, 1, rows)
        previous.write_bytes(path.read_bytes())
        damaged = path.read_bytes()[:16]
        path.write_bytes(damaged)
        (self.root / "12-2.txt").touch()
        with self.assertRaises((OSError, ValueError)):
            history.read_pending(self.root, 1, True)
        self.assertEqual(path.read_bytes(), damaged)
        self.assertEqual(history.recover_pending(self.root, 1), 1)
        self.assertEqual(path.with_suffix(".json.damaged").read_bytes(), damaged)
        self.assertFalse(previous.exists())
        self.assertEqual(history.read_pending(self.root, 1, True), rows[:1])

    def test_recovery_refuses_readable_queue_and_wrong_account_backup(self):
        path = self.root / "pending-1.json"
        previous = path.with_suffix(".json.previous")
        history.save_pending(self.root, 1, [self.pending(10)])
        original = path.read_bytes()
        session.save_protected(previous, {"account": 2, "entries": queue_data.pending_rows(1, [self.pending(11)])})
        with self.assertRaisesRegex(ValueError, "readable"):
            history.recover_pending(self.root, 1)
        self.assertEqual(path.read_bytes(), original)
        path.write_bytes(original[:-2])
        with self.assertRaisesRegex(ValueError, "owner"):
            history.recover_pending(self.root, 1)
        self.assertEqual(path.read_bytes(), original[:-2])
        self.assertTrue(previous.exists())

    def test_recovery_preserves_files_on_write_failure(self):
        path = self.root / "pending-1.json"
        previous = path.with_suffix(".json.previous")
        history.save_pending(self.root, 1, [self.pending(10)])
        backup = path.read_bytes()
        previous.write_bytes(backup)
        path.write_bytes(backup[:16])
        with patch.object(history, "save_protected", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                history.recover_pending(self.root, 1)
        self.assertEqual(path.read_bytes(), backup[:16])
        self.assertEqual(previous.read_bytes(), backup)

    def test_queue_writer_preserves_last_edit(self):
        send, error = Mock(), Mock()
        writer = queue_data.QueueWriter(send, error)
        first = self.pending(10)
        writer.save(1, [first])
        writer.save(1, [first, self.pending(11)])
        writer.save(1, [])
        self.assertEqual(send.call_count, 1)
        send.call_args.args[2](True)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(send.call_args.args[:2], (1, []))
        send.call_args.args[2](True)
        self.assertEqual(writer.latest, {})
        error.assert_not_called()
        writer.save(1, [first])
        send.call_args.args[2](False)
        error.assert_called_once_with()
        self.assertEqual(writer.latest, {})

    def test_legacy_history_migration_preserves_links(self):
        path = self.root / "55-2.txt"
        record = dict(version=2, account=1, category="blocking", player="Target", vehicle="Test", vehicleCD=9,
                      map="Test map", mapKey="test", ticketId="12345", sentAt="2025-02-01T10:30:00")
        path.write_text(json.dumps(record), encoding="utf-8")
        (self.root / "10-1.txt").write_bytes(b"not readable")
        (self.root / "20-1.txt").write_text("niepotwierdzone")
        self.assertEqual(history.read_report_history(self.root, 2), [])
        self.assertIn(b"Target", path.read_bytes())
        rows = history.read_report_history(self.root, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ticketId"], "12345")
        self.assertNotIn(b"Target", path.read_bytes())
        self.assertEqual(history.read_report_history(self.root, 1), rows)
        with self.assertRaises(report.SubmissionUnconfirmed):
            report._submission_marker(55, 2)

    def test_client_session_mode_result(self):
        window = Mock()
        receive = Mock()
        session_mode = Mock(return_value="remembered")
        toggle = client_function("_change_session_mode", _login_window=window, _login_process=None,
                                 _temporary_session=None, _session_mode=session_mode, _cancel_preload=Mock(),
                                 _spawn=Mock(), _receive=receive, _schedule_battle_queue=Mock())
        toggle({"remember": "no"})
        receive.call_args.args[1](report.ReportStatus.FAILED, b"ignored")
        self.assertIsNone(toggle.__globals__["_temporary_session"])
        window._update_settings.assert_called_once_with("sessionFailed", session="remembered")
        toggle({"remember": "no"})
        session_mode.return_value = "temporary"
        receive.call_args.args[1](report.ReportStatus.MODE_CHANGED, b"protected")
        self.assertEqual(toggle.__globals__["_temporary_session"], b"protected")
        toggle({"remember": "yes"})
        self.assertEqual(receive.call_args.args[2], b"protected")
        session_mode.return_value = "remembered"
        receive.call_args.args[1](report.ReportStatus.MODE_CHANGED)
        self.assertIsNone(toggle.__globals__["_temporary_session"])

    def test_queue_filters(self):
        rows = [self.pending(10), self.pending(10), self.pending(11, True), self.pending(12),
                self.pending(13)._replace(created=time.time() - queue_data.QUEUE_TTL - 10)]
        history.save_pending(self.root, 1, rows)
        (self.root / "12-2.txt").write_text("pending")
        self.assertEqual(history.read_pending(self.root, 1, False), [rows[0]])
        self.assertEqual(history.read_pending(self.root, 1, True), [rows[0], rows[2]])

    def test_queue_retries_when_helper_cannot_start(self):
        rows = [self.pending(11)]
        request = NS(game_account=1, live_path=str(self.root / "live.json"))
        clear = Mock()
        run = Mock(side_effect=OSError("cannot start"))
        finish = client_function("_battle_finished", _request=request, _battle_queue=rows,
                                 _queue_owner=1, _game_account_id=lambda: 1, isPlayerAccount=lambda: True,
                                 _clear_request=clear, time=time, RETRY_DELAYS=queue_data.RETRY_DELAYS)
        prepare = client_function("_prepare_report", _request=None, _prepared=Mock(), os=os,
                                  tempfile=NS(mkstemp=lambda **kw: tempfile.mkstemp(dir=self.root, **kw)),
                                  _run=run, ReportRequest=Mock(return_value=request),
                                  # Python 3's json.dump needs a text stream for the Python 2 client fixture.
                                  open=lambda path, mode: open(path, "w", encoding="ascii"),
                                  json=json, traceback=Mock())
        start = client_function("_start_pending", _battle_queue=rows, _prepare_report=prepare,
                                _battle_finished=finish)
        start(rows[0])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[:2], (request, "--prepare-file"))
        self.assertEqual(rows[0].attempts, 1)
        self.assertGreater(rows[0].retry_at, time.time())
        self.assertIs(queue_data.next_pending(rows), rows[0])
        clear.assert_called_once()

    def test_queue_missing_recording_does_not_block_second_battle(self):
        rows = [self.pending(10)._replace(retry_at=None), self.pending(11)]
        request = NS(game_account=1, arena="10", account="2")
        env = dict(_battle_queue=rows, _queue_owner=1, _game_account_id=lambda: 1,
                   isPlayerAccount=lambda: True, time=time, _clear_request=Mock(),
                   _battle_message=Mock(), RETRY_DELAYS=queue_data.RETRY_DELAYS)
        finish = client_function("_battle_finished", _request=request, **env)
        finish(rows[0], request, 13)
        self.assertGreater(rows[0].retry_at, time.time())
        prepare = Mock()
        run = client_function("_open_next_battle_report", _request=None, _login_process=None,
                              _login_window=None, _about_window=None,
                              _prepare_report=prepare, IGuiLoader=None,
                              dependency=NS(instance=lambda _: NS(windowsManager=NS(
                                  getMainWindow=lambda: NS(proxy=True)))), **env)
        run()
        self.assertEqual(prepare.call_args.args[0], "11")
        wake = client_function("_wake_arena", _request=None, _schedule_battle_queue=Mock(), **env)
        wake(10)
        self.assertEqual(rows[0].retry_at, 0)
        self.assertIsNone(rows[1].retry_at)
        run()
        self.assertEqual(prepare.call_args.args[0], "10")

    def test_deferred_queue_detects_file_update_without_events(self):
        folder = self.root / "replays"
        folder.mkdir(exist_ok=True)
        path = folder / "test.wotreplay"
        path.write_bytes(b"partial")
        entry = self.pending(11)._replace(retry_at=1)
        rows = [entry]
        draft = {"replay": path.name}
        approvals = {client_function("_queue_key")(entry): draft}
        now = Mock(return_value=entry.created)
        request = NS(game_account=1)
        prepare = Mock()
        env = dict(_battle_queue=rows, _deferred=approvals, time=NS(time=now), _request=request,
                   _queue_owner=1, _game_account_id=lambda: 1, isPlayerAccount=lambda: True,
                   _clear_request=Mock(), _schedule_battle_queue=Mock(), _resume_deferred=Mock())
        finish = client_function("_battle_finished", **env)
        stamp = client_function("_replay_stamp", os=os, _game_directory=lambda: str(self.root))
        start = client_function("_start_pending", _prepare_report=prepare, _battle_finished=finish,
                                _replay_stamp=stamp, **env)
        for i in range(3):
            now.return_value = entry.created + i * 5
            start(rows[0])
            if not i:
                prepare.call_args.args[-1](request, report.ReportStatus.REPLAY_UNAVAILABLE, None)
            self.assertEqual(rows[0].retry_at, now.return_value + 5)
        prepare.assert_called_once()
        self.assertTrue(prepare.call_args.args[-2]["waitFull"])
        path.write_bytes(b"complete results")
        now.return_value += 5
        start(rows[0])
        self.assertEqual(prepare.call_count, 2)
        prepare.call_args.args[-1](request, 0, None)
        env["_resume_deferred"].assert_called_once_with(rows[0], request)

    def test_deferred_queue_fallback_and_results_event(self):
        entry = self.pending(11)._replace(attempts=5, retry_at=None)
        rows = [entry]
        now = Mock(return_value=entry.created)
        draft = {"waiting": True, "_stamp": None, "_probeUntil": entry.created + 30}
        request = NS(game_account=1)
        prepare = Mock()
        env = dict(_battle_queue=rows, _deferred={client_function("_queue_key")(entry): draft},
                   time=NS(time=now), _request=request, _queue_owner=1, _game_account_id=lambda: 1,
                   isPlayerAccount=lambda: True, _clear_request=Mock(), _schedule_battle_queue=Mock())
        finish = client_function("_battle_finished", **env)
        start = client_function("_start_pending", _prepare_report=prepare, _battle_finished=finish,
                                _replay_stamp=lambda _: None, **env)
        finish(entry, request, report.ReportStatus.REPLAY_UNAVAILABLE)
        self.assertEqual(rows[0].retry_at, entry.created + 5)
        now.return_value += 30
        start(rows[0])
        prepare.assert_called_once()
        prepare.call_args.args[-1](request, report.ReportStatus.REPLAY_UNAVAILABLE, None)
        env["_request"] = None
        client_function("_wake_arena", **env)(11)
        start(rows[0])
        self.assertEqual(prepare.call_count, 2)

    def test_queue_retry_exhaustion_and_restore(self):
        entry = self.pending(10)._replace(attempts=len(queue_data.RETRY_DELAYS), retry_at=None)
        rows = [entry]
        history.save_pending(self.root, 1, rows)
        request = NS(game_account=1)
        message = Mock()
        finish = client_function("_battle_finished", _request=request, _battle_queue=rows,
                                 _queue_owner=1, _game_account_id=lambda: 1, isPlayerAccount=lambda: True,
                                 _clear_request=Mock(), _battle_message=message, RETRY_DELAYS=queue_data.RETRY_DELAYS)
        finish(entry, request, 13)
        message.assert_called_once_with("queueWaiting")
        self.assertIsNone(rows[0].retry_at)
        restored = history.read_pending(self.root, 1, True)
        self.assertEqual(restored[0].retry_at, 0)
        self.assertEqual(restored[0].attempts, 0)

    def test_queue_cancel_does_not_remove_other_battles(self):
        rows = [self.pending(10), self.pending(11)]
        def persist():
            history.save_pending(self.root, 1, rows)
        persist()
        forget = client_function("_forget_pending", _queue_owner=1, _battle_queue=rows,
                                 _persist_queue=persist)
        forget(NS(game_account=1, arena="10", account="2"))
        self.assertEqual([r.arena for r in history.read_pending(self.root, 1, True)], ["11"])

    def test_first_click_uses_approved_draft_with_preload(self):
        request_type = namedtuple("Request", "path game_account")
        initial = request_type(str(self.args.draft_file), 1)
        spawn = Mock()
        start = client_function("_start_preload", _preloaded_process=None, _login_process=None,
                                _session_mode=lambda: "remembered", _spawn=spawn,
                                _report_args=lambda req, flag: [flag, req.path])
        start(initial)
        preload_path = Path(spawn.call_args.args[0][1])
        sent = Mock()
        send = client_function("_send", _login_process=None, _window=Mock(), _request=initial, _game_account_id=lambda: 1,
                               _preloaded_process=spawn.return_value, _send_draft=sent,
                               json=json, tempfile=tempfile, os=os)
        edited = dict(self.data, description="Reviewed on first click")
        send({"draft": json.dumps(edited)})
        sent.assert_called_once()
        actual_path = Path(sent.call_args.args[0].path)
        self.addCleanup(actual_path.unlink, missing_ok=True)
        self.assertEqual(preload_path, actual_path)
        self.assertEqual(json.loads(preload_path.read_bytes()), edited)
        self.args.draft_file = preload_path
        with patch.object(report, "submit") as submit:
            report.report(self.args, ready_page=Mock())
            submit.assert_called_once()
            self.assertEqual(submit.call_args.args[0].description, edited["description"])

    def test_disk_error_preserves_draft(self):
        window = Mock()
        request = NS(game_account=1, path=self.args.draft_file)
        send = client_function("_send", _login_process=None, _window=window, _request=request, _game_account_id=lambda: 1,
                               json=json, tempfile=NS(mkstemp=Mock(side_effect=IOError())))
        send({"draft": "{}"})
        window._update_settings.assert_called_once_with("draftSaveError")
        window.destroy.assert_not_called()
        self.assertEqual(json.loads(request.path.read_text()), self.data)

    def test_only_active_dialogs_move(self):
        dialogs = [Mock() for _ in range(3)]
        move = client_function("_move_window", _window=dialogs[0], _login_window=dialogs[1],
                               _about_window=dialogs[2])
        for dialog in dialogs:
            move(dialog, {"x": 31, "y": 42})
            move(dialog, {"x": None})
            dialog.move.assert_called_once_with(31, 42)
        closed = Mock()
        move(closed, {"x": 100, "y": 200})
        closed.move.assert_not_called()

    def test_history_pages(self):
        window = NS(_history_revision=1, _report_model=Mock())
        show = client_function("_show_history_page", _localize_battle_details=lambda row: None)
        for count in (0, 1, 5, 6, 10, 101):
            reports = [{"player": str(i)} for i in range(count)]
            pages = [reports[i:i + 5] for i in range(0, count, 5)] or [[]]
            for page, expected in enumerate(pages, 1):
                show(window, page, reports)
                data = window._report_model.set_history.call_args.args[0]
                self.assertEqual((data["page"], data["pages"], data["reports"]), (page, len(pages), expected))

    def test_ticket_link_from_submission_to_history(self):
        marker = self.root / "55-2.txt"
        page = Mock(url=portal.form_url("en"))
        response = Mock(url="https://tf-eu.wargaming.net/tickets/", ok=True)
        response.request.method = "POST"
        response.json.return_value = {"external_id": 12345, "id": 88}
        send = Mock()
        send.click.side_effect = lambda: page.on.call_args.args[1](response)
        with patch.multiple(report, ticket_form=Mock(return_value=Mock()),
                            require_support_account=Mock(), session_state=Mock(return_value={}),
                            fill_ticket=Mock(return_value=send), save_session=Mock()):
            result = report.submit(report.build_draft(self.incident, self.data), marker, self.incident, ready_page=page)
        self.assertEqual(result, report.ReportStatus.SENT)
        self.assertEqual(history.read_report_history(self.root, 1)[0]["ticketId"], "12345")
        self.assertEqual(history.read_report_history(self.root, 2), [])
        base = "https://wargaming.net/support/pl/products/wot/my-tickets/"
        browser = Mock()
        open_link = client_function("_open_support_link", BigWorld=browser, valid_ticket_id=history.valid_ticket_id,
                                    _support_links=lambda: {"tickets": base}, _preview_ticket=lambda *_: False,
                                    _open_browser=browser.wg_openWebBrowser)
        open_link({"target": "ticket", "ticketId": "12345"})
        open_link({"target": "ticket", "ticketId": "../another"})
        browser.wg_openWebBrowser.assert_called_once_with(base + "12345/")

    def test_receipt_without_external_id(self):
        page, response = Mock(), Mock()
        base = "https://wargaming.net/support/pl/products/wot/my-tickets/"
        response.json.return_value = {"id": 88}
        links = page.locator.return_value.evaluate_all
        links.return_value = [base, "https://example.com/support/pl/my-tickets/99/"]
        self.assertIsNone(report.receipt_ticket_id(page, [response]))
        links.return_value = [base + "42/"]
        self.assertEqual(report.receipt_ticket_id(page, []), "42")
        links.return_value.append(base + "43/")
        self.assertIsNone(report.receipt_ticket_id(page, []))

    def test_find_submitted_ticket_uses_description_replay_and_timestamp(self):
        base = portal.ORIGIN + "/support/pl/products/wot/my-tickets/"
        sent = report.datetime.fromisoformat("2026-12-16T19:38:47+01:00")
        timestamp = "2026-12-16T18:38:45Z"
        draft = NS(description="Submitted text", replay=self.file)
        posts = {
            "11": dict(text="Different report", files=[self.file.name], created=timestamp),
            "12": dict(text="Submitted text", files=[self.file.name], created=timestamp),
        }
        page = Mock()
        page.goto.side_effect = lambda url, **kw: setattr(page, "url", url)
        links = [dict(url=base + k + "/", updated=timestamp) for k in posts]
        def locate(selector):
            widget = Mock()
            if "tickets-list" in selector:
                widget.evaluate_all.return_value = links
            else:
                widget.filter.return_value.evaluate_all.return_value = [posts[page.url.split("/")[-2]]]
            return widget
        page.locator.side_effect = locate
        with patch.object(report, "require_support_account"):
            def lookup():
                return report.find_submitted_ticket(page, draft, sent, 1, "pl")
            self.assertEqual(lookup(), "12")
            posts["11"]["text"] = draft.description
            self.assertIsNone(lookup())
            posts["12"]["files"] = ["other.wotreplay"]
            self.assertEqual(lookup(), "11")
            posts["11"]["created"] = "2026-12-15T18:38:45Z"
            self.assertIsNone(lookup())
            page.goto.side_effect = report.BrowserError("offline")
            self.assertIsNone(lookup())

    def test_timeout_creates_only_pending_marker(self):
        marker = self.root / "55-2.txt"
        page = Mock(url=portal.form_url("en"))
        page.locator.return_value.wait_for.side_effect = report.BrowserError("timeout")
        with patch.multiple(report, ticket_form=Mock(return_value=Mock()),
                            require_support_account=Mock(), session_state=Mock(return_value={}),
                            fill_ticket=Mock(return_value=Mock())), self.assertRaises(report.SubmissionUnconfirmed):
            report.submit(report.build_draft(self.incident, self.data), marker, self.incident, ready_page=page)
        self.assertTrue(marker.exists())
        self.assertEqual(history.read_report_history(self.root, 1), [])


if __name__ == "__main__":
    unittest.main()
