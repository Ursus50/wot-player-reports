# WoT Player Reports 1.0.9 | Windows helper review

WGMods [8389](https://wgmods.net/8389/) · ursus_50 · World of Tanks EU 2.4.2.2 · Windows x64

[Reviewed source](https://github.com/Ursus50/wot-player-reports/tree/v1.0.9) · [Public release](https://github.com/Ursus50/wot-player-reports/releases/tag/v1.0.9) · [Build function](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/build.py#L124-L134) · [Sign-in](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L228-L254) · [Session storage](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/session.py#L14-L74) · [Upload and submission](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L535-L553)

**Start with the ZIP submitted to WGMods.** Compare it with the GitHub release below. The helper rebuilt from the tagged source matched the released EXE byte for byte. Use the [optional verifier](review/verify_helper.py) for a full runtime comparison. The [v1.0.8 review](https://github.com/Ursus50/wot-player-reports/blob/1667b9d9da4ec8d6390d44106e097275a7764c45/WGMODS_REVIEW.md) is available separately.

## 1. Identify the package

| Item | Reference |
| --- | --- |
| Source tag | `v1.0.9` |
| [Release ZIP](https://github.com/Ursus50/wot-player-reports/releases/download/v1.0.9/WoT-Player-Reports-v1.0.9.zip) | `WoT-Player-Reports-v1.0.9.zip` · 51,829,533 bytes |
| ZIP SHA-256 | `b96b2412dd676923664c4c71b47a22be35725b1a678f0c4050ca7a871a7a4944` |
| Helper inside the ZIP | `mods/configs/wot.player_reports/companion/wot-report.exe` · 4,283,528 bytes |
| EXE SHA-256 | `971cc24a1c89182411ff1ac31665d57a564142dcff6311d8b8771eaca883f57c` |

In a **new working directory**, place the ZIP next to the files you will create. In PowerShell, check its hash first. Extract only a matching archive to a fresh directory. No executable from the submitted package needs to run.

```powershell
$zip = (Resolve-Path .\WoT-Player-Reports-v1.0.9.zip).Path
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne 'b96b2412dd676923664c4c71b47a22be35725b1a678f0c4050ca7a871a7a4944') {
    throw 'ZIP differs from the public release. Check which file was submitted.'
}
Expand-Archive -LiteralPath $zip -DestinationPath .\submitted
$exe = '.\submitted\mods\configs\wot.player_reports\companion\wot-report.exe'
Get-FileHash $exe -Algorithm SHA256
(Get-Item $exe).Length
```

[SHA256SUMS](review/SHA256SUMS) covers the original ZIP and all 77 files inside it, including the Playwright Node driver, Python DLL, client packages and notices. [The manifest](review/manifest-v1.0.9.json) records the comparison environment, inputs and reference hashes. A ZIP mismatch can result from repacking. In that case compare the individual files separately before drawing conclusions.

## 2. Rebuild only the helper

**Observed result.** A clean Windows x64 build from the tag above reproduced all 4,283,528 EXE bytes when PyInstaller used the original PE timestamp. Across the shipped helper runtime, 66 files including the EXE matched byte for byte. The remaining `_internal/base_library.zip` differed as a container. All 155 member names and uncompressed contents matched. These counts exclude six separately added license files.

The rebuild comparison covers the helper. The full release ZIP and Python 2.7 game client were outside the rebuild scope.

### Get the exact inputs

Continue in the same PowerShell window. Use Git and the x64 CPython 3.14.11 interpreter. The comparison used the Python Software Foundation's [Windows x64 NuGet package](https://www.nuget.org/packages/python/3.14.11). Neither Python 2.7 nor a game, browser, login or saved session is required for this check.

```powershell
git clone --branch v1.0.9 --depth 1 https://github.com/Ursus50/wot-player-reports.git src
git -C .\src rev-parse HEAD
$python = 'C:\path\to\python.exe'  # 64-bit CPython 3.14.11
& $python -c "import sys,struct; assert sys.version_info[:3]==(3,14,11) and struct.calcsize('P')==8"
if ($LASTEXITCODE) { throw 'Check Python version and architecture' }
& $python -m venv .\env
$py = (Resolve-Path .\env\Scripts\python.exe).Path
& $py -m pip install --require-hashes --only-binary=:all: -r .\src\requirements.lock
if ($LASTEXITCODE) { throw 'Dependency installation failed' }
Push-Location .\src
try {
    & $py -B -m unittest -v test_reports
    if ($LASTEXITCODE) { throw 'Tests failed' }
} finally { Pop-Location }
```

For an exact interpreter reference, the SHA-256 of the [NuGet package used for the comparison](https://api.nuget.org/v3-flatcontainer/python/3.14.11/python.3.14.11.nupkg) was `8a4fa1ea5416120d30b6488ac4757cd0ccca3f132e3b7da22d696ccad30090ae`. Use its `tools/python.exe` as the interpreter.

The [lock file](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/requirements.lock#L1-L10) pins all ten packages and wheel hashes, including PyInstaller 6.22.3, its hooks 2026.10 and Playwright 1.65.2. No `playwright install` step is needed. The helper uses an installed browser at runtime.

### Run the original function directly

Read the COFF timestamp from the verified EXE. PyInstaller 6.22.3 accepts `SOURCE_DATE_EPOCH` at build time. The value here is `1797872338`. The timestamp is a build input. It cannot establish the date of publication. No binary patching is involved.

```powershell
$epoch = & $py -c "import pefile,sys; print(pefile.PE(sys.argv[1], fast_load=True).FILE_HEADER.TimeDateStamp)" $exe
if ($epoch -ne '1797872338') { throw 'Unexpected timestamp' }
$previous = $env:SOURCE_DATE_EPOCH
Push-Location .\src
try {
    $env:SOURCE_DATE_EPOCH = $epoch
    & $py -B -c "import build; from pathlib import Path; p=Path('../comparison').resolve(); p.mkdir(); print(build.build_companion(p))"
    if ($LASTEXITCODE) { throw 'Build failed' }
} finally {
    Pop-Location
    $env:SOURCE_DATE_EPOCH = $previous
}
$rebuilt = '.\comparison\portable\wot-report\wot-report.exe'
Get-FileHash $rebuilt -Algorithm SHA256
fc.exe /b $exe $rebuilt
if ($LASTEXITCODE) { throw 'EXE bytes differ' }
```

The function runs the freshly built helper with `--help` once. It creates a **one-folder** application. Keep `_internal` with the EXE. Each run of the manual example needs a new `comparison` directory.

### Optional automated comparison

For an automated check, download [verify_helper.py](review/verify_helper.py) and [manifest-v1.0.9.json](review/manifest-v1.0.9.json) into a folder named `review` beside `src`. Inspect both files, then use the same virtual environment.

```powershell
& $py -I -B .\review\verify_helper.py $zip --source .\src
if ($LASTEXITCODE) { throw 'Verification failed' }
```

The verifier checks both hashes, package versions and the source inputs, copies those inputs to a temporary directory, invokes the same tagged function and compares the shipped runtime files. It reads the submitted ZIP in memory. Add `--hash-only` to skip compilation and check only the ZIP and EXE. The verifier never calls the release packager.

## 3. Source to installed process

| Stage | What to inspect at the release tag |
| --- | --- |
| Entry point | [companion.py](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/companion.py#L47-L108) parses the command. History and queue commands use [local storage](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/companion.py#L22-L44). Other commands enter [report.run_command](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L834-L882). |
| Helper build | [build_companion](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/build.py#L124-L134) passes `companion.py` to PyInstaller with `--onedir --console --noupx` and includes all 24 `locales/*.json` catalogs. The embedded Python archive includes `browser`, `companion`, `replay`, `report`, `session`, `support_locale` and `wot_drowning_report_{history,queue,status}`. |
| Packaging | [build_release](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/build.py#L137-L170) copies the helper tree under `mods/configs/wot.player_reports/companion/` with [Playwright exclusions](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/build.py#L19-L32). It adds licenses, installation instructions and two [hash-checked dependencies](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/build.py#L101-L121). The bundled Playwright driver includes `_internal/playwright/driver/node.exe`. No Chromium browser is bundled. |
| Client | [build_mod and main](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/build.py#L173-L217) use Python 2.7 for the WoT client bytecode and generated language catalog. The client package contains the Gameface form and layout. The HTML, JavaScript and layout JSON match the pinned files. Both external `.wotmod` files match the hashes in [build.py](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/build.py#L33-L43). |
| Launch | [Client process creation](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L717-L741) resolves the game root, starts the specific installed EXE with `subprocess.Popen` and passes the replay directory for reports. [Arguments and pipes](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L761-L790) carry IDs, paths, category and control data. Session material stays out of command-line arguments. |

A complete game package build is optional. Only in a **separate disposable checkout** with the same dependencies, run `& $py .\build.py 'C:\path\to\Python27\python.exe'` from its source root. This also downloads dependencies and license files over HTTPS from the URLs in `build.py` and writes to `dist`. See [third-party notices](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/THIRD_PARTY.md#L1-L5). The helper check above does not run this step.

### EU language selection

The client passes the mod language to the helper during sign-in, draft preparation, preload, submission and ticket viewing. The [portal mapping](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/wot_drowning_report_status.py#L38-L47) selects Czech, English, French, German, Hungarian, Italian, Polish, Russian, Spanish, Turkish or Ukrainian. Other mod languages use the English portal. [Draft text](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L66-L97) still uses the selected catalog. The form preserves player edits.

[URL checks](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/support_locale.py#L36-L61) require HTTPS on wargaming.net and a supported WoT path. The helper checks the exact category before attaching the replay and again before sending. [Field selection](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L319-L354) uses WG field identifiers and [localized month labels](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/support_locale.py#L11-L33). Missing or ambiguous fields stop the operation.

## 4. Sign-in, session lifetime and privacy

1. [The game](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L609-L633) supplies the active WoT account ID and the selected retention mode. [Browser selection](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/browser.py#L17-L60) tries the registered HTTPS handler if supported, then Edge in standard locations. Playwright requests the Chromium sandbox and opens a fresh visible context. The helper does not import the player's normal profile or change the Windows default.
2. [Login](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L228-L254) visits Wargaming sign-in with a localized return URL for Support. The player enters credentials and any second factor on the WG page. The helper controls this browser. Its code does not read password fields or store passwords. It waits for a supported EU WoT Support page, opens the form and reads the [authenticated numeric user ID](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L288-L316) from the page's Vue state. A missing ID or mismatch stops this flow. A second headless context tests the captured session before replacing an older one. A failed login can leave the previous session intact.
3. [Cookie selection and reuse](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L172-L225) retain cookies for `wargaming.net` or `.wargaming.net` with paths fitting the form or sign-in URL. Several analytics prefixes are excluded. This can include site-wide cookies. Origins and local storage are dropped. Treat the remaining cookies as account access material.
4. [Remembered mode](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L710-L763) stores the filtered snapshot at `%LOCALAPPDATA%\WoTDrowningReport\session.dpapi`. [Windows DPAPI](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/session.py#L14-L70) protects JSON for the current Windows user before the code stages and replaces the file. Temporary mode sends a Base64-encoded DPAPI blob over pipes for the client to keep in memory. [Switching modes](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L578-L606) can move the session between memory and disk. [Microsoft's DPAPI scope](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) leaves processes running as the same Windows user inside the trust boundary.
5. [Sign out](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L636-L669) closes the preview and preload pipes and requests [local deletion](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/session.py#L72-L74). Successful logout clears the client session, cached history and deferred approvals. [Client shutdown](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L1537-L1550) drops the temporary session and approvals. Local sign-out leaves saved reports, queue entries and preferences in place. It does not revoke WG sessions server-side or undo a request already sent.

### Other local data

Under `%LOCALAPPDATA%\WoTDrowningReport\`, [history and pending records](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/wot_drowning_report_history.py#L12-L103) use DPAPI for new structured records. History can contain the reporter ID, submission time, target nickname, vehicle, map, reason and ticket ID. Legacy JSON records can be migrated on read. [Pending entries](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/wot_drowning_report_queue.py#L10-L69) contain account, battle and vehicle references, live event details and queue metadata. Their seven-day expiry is checked during processing. They contain no saved send approval.

File names can expose IDs. Plaintext data includes status markers, `profile.lock`, [settings and templates](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/wot_drowning_report_settings.py#L8-L90), language, first-run state and the [replay index](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/replay.py#L152-L224) with directory, file names, metadata and arena IDs. [Draft and live JSON](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L1048-L1061), edited drafts and the replay copy are ordinary temporary files. [Cleanup](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L689-L700) is best effort. A crash or file lock may leave copies behind. Keep descriptions free of unrelated personal data.

## 5. From a draft to a Support ticket

| Action | Effect and limits |
| --- | --- |
| Select a player | [Preparation](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L657-L669) returns draft JSON without calling submission. Optional [artillery detection](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L1118-L1146) queues a draft for another player's drowned SPG. It defaults [off](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/wot_drowning_report_settings.py#L8-L16). [Queue processing](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L1461-L1501) opens a draft without preloading on the automatic path. |
| Review the draft | For a complete replay with remembered login, [the client](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L877-L896) may start [headless preload](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L682-L707). This can contact WG and click [Create Ticket](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L267-L285) to expose the empty form. It waits up to 45 seconds after opening the form for an `S` on stdin. Timeout, EOF or another signal cancels that attempt. No replay is attached during preload. |
| Send now | [Button handlers](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/ReportForm.js#L569-L573) call [form validation](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/ReportForm.js#L524-L546). [The client](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L942-L985) checks the active account and writes the edited draft. It [signals the preload or starts a process](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L804-L832). [Closing the draft](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L703-L714) before approval cancels the normal flow. |
| Send when ready | [Approval](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L1340-L1380) stays in client memory keyed by game account, arena, target and category. The client waits for full results, consumes the approval with `pop` and compares player, vehicle, start time, category and battle type. A mismatch returns to review. The final replay hash is established when the full file is available. The player is approving the identified incident before those final bytes exist. |
| Validate and attach | [The helper](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L640-L679) checks draft identity, [fields and time bounds](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L104-L141), re-reads a [temporary copy](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L570-L584) and compares its SHA-256 with the prepared hash. [Submission](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L535-L553) checks the Support ID against the replay owner and refreshes the session. It [fills the fields and sets the file input](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L362-L386). **The site can receive the entire replay at this point**, before the final web button click. A subsequent error can leave an upload without a ticket. |
| Create the ticket | The helper checks the account again, creates an exclusive [attempt marker and clicks once](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L472-L496). It waits for the ticket-created screen on the expected Support site. [Receipt handling](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L499-L532) saves local history. A confirmed submission does not establish a sanction. |

**Approval boundary.** The normal in-game flow requires a player action on each draft, including automatic drafts. The helper trusts the local caller of `--draft-file`. [Only the path without a draft file](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L671-L679) asks for a [separate Windows confirmation](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L556-L566). The [CLI](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/companion.py#L71-L93) makes `--game-account` optional for reports. The normal client supplies it. The helper cannot independently prove a human clicked, authenticate the calling mod or prevent another process with the same user's access from invoking it.

### Evidence and duplicate controls

- [Complete recordings](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/replay.py#L226-L245) require a unique battle match, two data blocks and a [stream length check](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/replay.py#L72-L87). [Participant checks](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/replay.py#L341-L376) compare the owner with the supplied game account, resolve the target and reject self-reporting. [Event selection](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/replay.py#L315-L338) looks for one matching death reason (5 for drowning, 3 for crashing). It cannot determine intent. Pushing and blocking are player assertions. The [in-battle suggestion](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L1201-L1226) starts 15 seconds before selection, bounded at zero.
- [Early exit](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L602-L630) can leave a one-block replay without final results. [Live matching](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/replay.py#L248-L298) uses owner, start time, player and vehicle/session metadata, stream length and live timing. This evidence is weaker. The [UI permits immediate submission of a partial recording](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/ReportForm.js#L271-L279) with explicit approval. A preview with no recording cannot be sent immediately. Deferred sending requires full results. SHA-256 checks consistency with the prepared evidence. It cannot establish the authenticity of game events.
- [A local lock](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L162-L169) serializes submission. A [marker](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L633-L637) named `<arena>-<target>.txt` blocks another attempt across categories, even after an uncertain result. The marker is written and flushed before clicking Send, **after** the attachment step. An earlier failure may therefore allow another upload. A timeout after the click can block a legitimate retry. [The client](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L903-L939) removes confirmed and uncertain sends from the queue. Check My Tickets before any further action. These controls are local, with no server-side guarantee across installations or deleted records.

## 6. Network activity

| Destination | Interaction |
| --- | --- |
| [Wargaming sign-in and Support](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/support_locale.py#L36-L58) | Visible login via `https://wargaming.net/id/signin/` with a return URL. The helper opens the [EU physics abuse form](https://wargaming.net/support/en/products/wot/help/29691/29692/29698/29701/) in a supported portal language. The browser sends applicable cookies. The form receives platform, target nickname, date, time, description and the full replay, which can include data about other players. |
| `https://tf-eu.wargaming.net/tickets/` | [A response listener](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L478-L496) watches successful POSTs made by the Support page. The helper operates the web UI. The listener does not issue a second POST. |
| [My Tickets](https://wargaming.net/support/en/products/wot/my-tickets/) | The helper checks [receipt IDs and links](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L389-L420). If needed it can [read up to three candidate conversations](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L430-L469) to match submission time, description and filename. [Opening a past ticket](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/report.py#L766-L831) uses a visible context with an account check. [Fallback](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L254-L302) can open the URL in the normal browser using its own session. The client also offers [WG rules](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/mod_drowning_report.py#L211-L239). |

No application endpoint for sending credentials, cookies, analytics or replays to the mod author was found in the pinned source. These destinations describe application code. They are not a packet capture or a network allowlist. WG pages, redirects, file upload services, third-party resources and the installed browser can contact additional hosts. The upload host is chosen by the website. Build-time downloads are separate from gameplay.

## 7. Check without filing a ticket

1. **Offline after setup.** The 74 tests above passed on Windows using fixtures and mocks. See [one-shot approval and changed identity](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/test_reports.py#L527-L574), [replay changes, duplicates and accounts](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/test_reports.py#L575-L608), [session protection](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/test_reports.py#L617-L663), [preload handoff](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/test_reports.py#L900-L925) and [uncertain submission](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/test_reports.py#L1028-L1036). No live ticket or player login is required.
2. **Optional game inspection.** With a local recording available, select a player in team results, choose **Report to WG → Pushing and blocking**, inspect the draft and click **Cancel**. Do not select either send option. A remembered session may load the empty Support form during this check. Use only the offline tests for a zero-contact review.
3. **Optional live form check.** With an existing remembered session, run `& $exe verify --language de` only after verifying the package. This contacts WG and checks the signed-in account and form fields. It does not choose a player, attach a file or send a report. Use `fi` to check the English portal fallback.

The [language tests](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/test_reports.py#L194-L270) cover URL construction, form controls, account session scope and calendar labels. During release checks the packaged helper prepared synthetic drafts in all 24 languages. A saved session opened the form in all 11 supported portal languages. No live report was submitted.
