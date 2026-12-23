# WoT Player Reports

**World of Tanks EU 2.4.2.2 · Windows x64 · v1.0.12**

**EU clients only.** WoT Player Reports checks the game realm at startup. If the realm is outside the EU or cannot be identified, the mod stays disabled. It will not open Wargaming sign-in or restore a saved session. The helper independently checks the installed realm in `res/packages/scripts.pkg` before using Player Support. Changing the interface language does not change the game realm. If a game update changes the format, Support stays disabled until the mod recognizes it. See [offline checks](WGMODS_REVIEW.md#offline-verification).

WoT Player Reports is an unofficial mod for reporting suspected intentional drowning, deliberate crashes, and vehicle pushing or blocking in **Random Battles** and **Frontline**. Mark an incident during battle or in the team results. The mod finds the local replay and opens an editable draft in the Garage. **Every report requires your approval.**

[Windows releases](https://github.com/Ursus50/wot-player-reports/releases) · [Installation](#installation) · [Windows helper review](WGMODS_REVIEW.md) · [Building from source](#building-from-source) · [Third-party notices](THIRD_PARTY.md)

https://github.com/user-attachments/assets/92270535-f10d-4c73-9ec0-b79284ed6d91

[Watch the demo on YouTube](https://www.youtube.com/watch?v=KNdEtRlQLS8)

## Installation

Use the installation archive `WoT-Player-Reports-v1.0.12.zip` for this version. GitHub’s **Code → Download ZIP** contains only the source files.

1. Close World of Tanks. If upgrading, move the previous `wot.player_reports_*.wotmod` or `wot.drowning_report_*.wotmod` and the old `mods\configs\wot.player_reports\companion` folder outside the game directory.
2. Extract the ZIP. Copy the entire `mods` folder into the game directory next to `version.xml`. Merge it with the existing folder. Keep **both** `mods\2.4.2.2` and `mods\configs`.
3. If you use a modpack, keep one compatible copy each of Gameface and ModsList API in the active game version folder.
4. Start the game through the launcher and enable **replay recording for all battles**. The mod can only use replays saved on your computer.

The ZIP includes readable helper scripts and the official CPython 3.14.11 x64 embedded runtime. The game launches `companion.py` with that interpreter. No separate Python installation is required. See [INSTALL.md](INSTALL.md) for the instructions included in the release.

## First sign-in

On first launch, close **About the mod** to continue to sign-in. You can reopen the settings from **Modifications List → WoT Player Reports** in the lower-right corner of the Garage or use **Wargaming account** in a draft.

Sign in on Wargaming’s website using the same account you played on. Enter your password and any two-factor authentication code on the Wargaming page. The mod checks that the game account, replay owner and Player Support account match.

The helper opens a separate window in your default browser if you use Chrome, Edge, Brave, Opera, Vivaldi or Chromium. Otherwise it looks for Microsoft Edge. You can keep Firefox as your default. The mod leaves Windows browser settings unchanged.

- Select **Remember me** to keep the session on this computer after you close WoT. Clear it to keep the session in memory only until the game closes. You can change this setting after signing in.
- **Sign out of the mod** removes the local session. Sessions in other browser windows remain independent.
- If the session expires, sign in again, review the reopened draft and choose **Send report**.

## Report an incident

1. Right-click a player in the team list during battle or in the team results afterwards. Choose **Report to WG** and select a reason. During battle, a private chat message confirms that the incident is in your queue.
2. In the Garage, check the player, platform, date, time, description and attached replay. Open a new draft to select a different player.
3. Choose **Send report**. The Windows helper fills in the Player Support form, attaches the replay and submits the ticket. With a remembered session, it may load the empty form in the background while you review the draft.
4. A notification appears when Wargaming confirms receipt. If the result is unclear, check [My Tickets](https://wargaming.net/support/en/products/wot/my-tickets/) before trying again.

| Reason | How to check the time |
| --- | --- |
| Intentional drowning or deliberate crashing | The mod checks the recorded cause of destruction and fills in the time when available. In Frontline, check the replay if the time is blank. A vehicle can spawn after the battle starts. |
| Pushing and blocking | In battle, the suggested time is 15 seconds before you clicked, or the start of battle if you clicked sooner. From team results, enter the time yourself. |

You decide whether the incident looked deliberate. Review the evidence and avoid including unrelated personal information. Wargaming decides whether to take action.

### When the replay is still being saved

Choose **Send when replay is ready** to approve that draft once. The mod waits for a verified full replay and final results, then sends from the Garage. If the replay never receives final results, deferred sending cannot complete. If you left early and the mod can uniquely match a partial recording, you can choose to send it immediately.

The mod checks each queued incident independently. It retries missing recordings with delays of 2, 10, 60, 300 and 900 seconds between attempts. New battle results or a game restart can trigger another check.

Deferred approval and edits stay in game memory. After signing out, switching accounts or restarting WoT, review the draft again. If the player or battle details change, the mod asks for confirmation again. An ambiguous match stops submission. Cancel a draft to remove it from the queue.

## Settings and languages

Open **Mod settings → Mod language** to choose from 24 languages. English is the default. Your selection is saved locally and is independent of the game language.

The Support form and My Tickets use Czech, English, French, German, Hungarian, Italian, Polish, Russian, Spanish, Turkish or Ukrainian when selected. The other 13 languages open the English portal. Drafts still use your selected language. Custom templates and manual edits stay as written.

- Edit each report template using `{player}`, `{vehicle}`, `{map}` and `{time}`.
- Enable **Use the battle countdown** to enter the remaining time in Random Battles. By default, time is measured from the start of battle.
- **Auto-report drowned artillery** prepares a draft in the Garage. You still decide whether to send it.

## Report history

**Report history** lists confirmed reports saved locally for the current WoT account. Each page shows up to five entries with the submission date, player, vehicle, reason and map. Use the arrows below the list to change pages. Older tickets are available in **My Tickets**.

Click a row with a ticket ID to open it. The helper checks the account before displaying the ticket in a separate window. If the session is unavailable, verification fails or opening the ticket takes longer than five seconds, the mod opens the link in your default browser using that browser’s own session. Save any comment before opening another ticket, signing out or closing the game.

History loads in the background when you open the manager. The mod caches the list while you browse and refreshes it after a confirmed submission. Entering battle, switching accounts or signing out clears the cached copy.

## Local data and privacy

The helper keeps selected Wargaming sign-in and Support cookies. It does not save passwords or browser local storage. Before attaching a replay, it checks the SHA-256 hash of a temporary copy against the draft. If the file changed, open a new draft.

The mod stores data in `%LOCALAPPDATA%\WoTDrowningReport`. Close WoT before managing these files.

| File | Contents |
| --- | --- |
| `session.dpapi` | Remembered session protected with Windows DPAPI for the current Windows user. |
| `pending-<account ID>.json` | Protected queue with battle, player, vehicle and incident details. Entries expire after seven days. The queue excludes replay files, credentials, approvals and manual edits. To clear an account’s queue, remove its pending file and any matching `.previous` backup. |
| `<arena>-<target>.txt` | Submission attempt marker or protected report history. Deleting these files also removes local duplicate protection. |
| `replay-index-v1.json` | Replay filenames and battle IDs. The mod rebuilds this index on demand if you delete it. |

Programs running as your Windows user may access DPAPI-protected data. File names can expose IDs. Preferences, the replay index, temporary drafts and replay copies are unencrypted. The helper migrates readable legacy history and queue entries to protected storage. Older versions may be unable to read them.

### Recover a damaged draft queue

Close WoT first. Use this only if a damaged pending file has a matching `.json.previous` backup in `%LOCALAPPDATA%\WoTDrowningReport`. The current version writes atomically and does not create rolling backups. Older backups may contain drafts you previously dismissed.

Open PowerShell in `mods\configs\wot.player_reports\companion`. Replace `123456` with the account ID from the pending filename.

```powershell
.\python\python.exe -I -B companion.py queue-recover --game-account 123456
```

Recovery refuses a readable current file. It checks the backup, filters expired and already marked incidents, preserves the damaged file as `.json.damaged` and writes the recovered queue using DPAPI. An existing `.damaged` file blocks recovery until you move it elsewhere. Legacy plaintext backups have no embedded account ID. Verify their origin first. Recovery never sends a ticket or restores approval.

## Project structure

| Source | Purpose |
| --- | --- |
| `mod_drowning_report.py` | Adds in-game menus and launches `python\python.exe -I -B companion.py` in the companion folder. |
| `ReportForm.html`, `ReportForm.js`, `report_layout.json` | Define the Gameface interface and draft controls. |
| `locales/` | Contains translations and default report templates. |
| `replay.py` | Matches complete recordings and partial replays to incidents. |
| `game_realm.py` | Checks the installed game realm without executing game code. |
| `companion.py` | Provides the Windows helper entry point and handles local history and queue commands without loading Playwright. |
| `report.py`, `support_locale.py` | Handle sign-in, localized Support forms and ticket submission. |
| `session.py` | Protects local data using Windows DPAPI. |
| `test_reports.py` | Contains offline tests using fixtures and mocks. |

## Building from source

See the [Windows helper review guide](WGMODS_REVIEW.md) for session handling, upload approval and source comparison. The [archive checker](review/verify_embedded.py) uses the Python standard library. The files named for v1.0.8 and v1.0.9, `review/SHA256SUMS` and `review/verify_helper.py` cover earlier releases.

For a full development build, use a fresh checkout on Windows x64 and CPython 3.14.11. Replace the last path with your Python 2.7 compiler. Run from the repository root in PowerShell.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements.lock
.\.venv\Scripts\python.exe -B -m unittest -v test_reports
.\.venv\Scripts\python.exe build.py 'C:\path\to\Python27\python.exe'
```

The full build downloads and checks the game dependencies, compiles the WoT client with Python 2.7 and packages the helper scripts, CPython and pinned wheels, then writes the mod, ZIP and checksum to `dist\`. The [review files](review/) are separate from the installed mod.

To check the ZIP, compare the output below with the first value in the matching `.zip.sha256` file. A checksum verifies file integrity but cannot establish publisher identity.

```powershell
Get-FileHash .\dist\WoT-Player-Reports-v1.0.12.zip -Algorithm SHA256
```

After a WoT update, check `version.xml` and test compatibility before publishing another build. The message `[WoT Player Reports] Battle and post-battle menu hooks installed` in `game.log` confirms that the client loaded the menu hooks.
