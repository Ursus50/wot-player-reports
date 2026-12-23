# WoT Player Reports v1.0.11 | WGMods 8389

## EU client restriction

The [client reads constants.CURRENT_REALM](mod_drowning_report.py#L102) from WoT. Only the exact value EU enables [initialization](mod_drowning_report.py#L1546-L1551). Missing and unknown realms leave all menu hooks and sign-in prompts disabled. The [browser fallback](mod_drowning_report.py#L239-L245) and [launcher](mod_drowning_report.py#L729-L748) also check the realm.

The client passes its realm to the helper. [companion.py](companion.py#L105-L115) rejects Support commands without an explicit EU realm before importing the Support module, restoring a session or starting a browser. Local history and queue utilities do not access Support. The argument is supplied by the game integration and is not independent proof of region. Interface language has no bearing on this check.

## Inspect the Windows helper directly

Open `WoT-Player-Reports-v1.0.11.zip`. Under `mods/configs/wot.player_reports/companion/` the files `companion.py`, `report.py`, `session.py` and six supporting modules are plain Python source. These are the files the game runs. The player package contains no custom helper EXE, PyInstaller archive or separate installer.

[Client launcher](mod_drowning_report.py#L729-L748) invokes the bundled `python/python.exe -I -B companion.py --realm EU` with the helper folder as the working directory. Arguments are passed as a list. The client uses pipes for local commands and temporary sessions. `python/python314._pth` restricts import paths to the bundled Python library, interpreter folder, packages and helper directory. [Entry point](companion.py) clears the Node startup overrides before running commands.

## Sign-in and saved sessions

- **Destination.** [support_locale.py lines 8-9](support_locale.py#L8-L9) and [report.py lines 228-254](report.py#L228-L254) open https://wargaming.net/id/signin/ in a visible, isolated Playwright context and return to the EU Support form. The helper checks the account and tests reuse in a fresh headless context. It does not collect or store the password.
- **Selection and storage.** [report.py lines 172-207](report.py#L172-L207) keeps matching Wargaming cookies, including eligible site-wide cookies, and discards origin storage. [session.py lines 14-69](session.py#L14-L69) protects the snapshot with Windows DPAPI for the current Windows user. Remembered sessions use `%LOCALAPPDATA%\WoTDrowningReport\session.dpapi`. A process running as that user may access the data.
- **Temporary mode.** [report.py lines 710-749](report.py#L710-L749) passes protected session data over pipes for the client to keep in memory. Changing to temporary mode removes the saved file.
- **Logout.** [report.py lines 739-741](report.py#L739-L741) calls [session.py lines 72-74](session.py#L72-L74) to remove local files. [Client lines 640-669](mod_drowning_report.py#L640-L669) close the preview and preload process and clear client state on success. Shutdown drops in-memory state at lines 1582-1594. Local logout does not revoke server sessions, delete report history or cancel an upload already in progress.

## Player confirmation and replay upload

1. [ReportForm.js lines 570-571](ReportForm.js#L570-L571) handle Send and Send when ready. Lines 524-545 validate the draft and emit `onSend`. [Client lines 336-337](mod_drowning_report.py#L336-L337) connect this event to [lines 950-993](mod_drowning_report.py#L950-L993), which check the active game account and handle the player's selection. Automatic artillery drafts use the same buttons.
2. [Client lines 1360-1390](mod_drowning_report.py#L1360-L1390) keep delayed approval in memory, consume it once and recheck player, vehicle, start time, category and battle type. The final hash becomes available only when the replay is complete. A mismatch returns the incident for review.
3. [Client lines 812-840](mod_drowning_report.py#L812-L840) start the helper or signal a waiting helper. [report.py lines 682-707](report.py#L682-L707) may open an empty form before approval. The waiting process cancels without the client's S signal within 45 seconds.
4. **Confirmation boundary.** The helper trusts the caller supplying `--draft-file`. It cannot verify the human click independently. Only the path without a draft file asks for a separate Windows confirmation at [report.py lines 673-674](report.py#L673-L674).
5. [report.py lines 640-679](report.py#L640-L679) check draft identity and SHA-256 of a replay snapshot. [Lines 535-553](report.py#L535-L553) check the Support account before attaching the replay. The site may start uploading at [line 375](report.py#L375), before the final form submission. The client can offer immediate submission of an explicitly approved partial recording. The deferred path requires a complete recording.
6. The form receives platform, reported nickname, date, time, description and the replay. Replay files may contain other players' data. The website controls the upload destination. The helper checks for a receipt and can read matching tickets on the official portal. The mod author operates no reporting server.

## Compare the package without launching the helper

Use a trusted local Python 3.11+ interpreter. From the review bundle root run the following in PowerShell. The first check works offline. The second downloads the official CPython archive and both PyPI wheels, verifies their pinned hashes and compares all shipped runtime files. Neither command starts the game, opens a browser, signs in or submits a report.

```powershell
$zip = '.\WoT-Player-Reports-v1.0.11.zip'
Get-FileHash $zip -Algorithm SHA256
python -I -B .\src\review\verify_embedded.py $zip
python -I -B .\src\review\verify_embedded.py $zip --upstream
```

[build.py lines 17-40](build.py#L17-L40) list the inputs. [Lines 146-193](build.py#L146-L193) package the sources and select runtime files. Compare the pins against the [CPython 3.14.11 Windows x64 embeddable distribution](https://www.python.org/downloads/release/python-31411/), [Playwright 1.65.2](https://pypi.org/project/playwright/1.65.2/#files) and [greenlet 3.5.6](https://pypi.org/project/greenlet/3.5.6/#files). The CPython import path file is customized and checked separately. Playwright supplies Node.js. The browser is not bundled.

The checker covers the companion directory and does not attest publisher identity or rebuild the game client. For a full local build see [README.md](README.md#building-from-source). The legacy [v1.0.9 guide](https://github.com/Ursus50/wot-player-reports/blob/v1.0.9/WGMODS_REVIEW.md) applies to the earlier PyInstaller package only.
