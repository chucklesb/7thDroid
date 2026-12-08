# 7thDroid

> [!WARNING]
> **THIS SOFTWARE IS EXPERIMENTAL.** It is provided "as is", without warranty of any kind, express or
> implied. The authors and contributors accept no liability for any damage, data loss, lost saves or
> other problems arising from its use. It changes files on your device, downloads and runs third-party
> software (7th Heaven, .NET, DroidDeck-Proton), and has had very little testing. Back up anything you
> care about first, and use it at your own risk. See the [license](LICENSE) for the full terms.
>
> 7thDroid is not affiliated with or endorsed by Square Enix, Valve, GOG, the Tsunamods / 7th Heaven
> team or the DroidDeck project.

Installs the [7th Heaven](https://github.com/tsunamods-codes/7th-Heaven) mod manager for FINAL FANTASY VII on
[DroidDeck](https://github.com/Droid-Deck/DroidDeck), the Android app that runs Steam and Windows games with
Valve's ARM64 Proton and FEX.

7thDroid grew out of [7thDeck](https://github.com/dotaxis/7thDeck), which is now deprecated in favour of
[MateriaForge](https://github.com/dotaxis/MateriaForge-rs). It is a new project, written only for DroidDeck.

## What it does

1. **Finds your copy of FINAL FANTASY VII.** It looks in these places:
   - Steam: the 2013 release (app 39140) and the 2026 release (app 3837340), in any Steam library.
   - The GOG release (1698970154), installed with DroidDeck's own GOG store, with Heroic (AppImage, Flatpak or Nix), or with Lutris (native or Flatpak).

   If none is found, you give it a path to one of these:
   - an installed game folder;
   - a GOG installer (`setup_final_fantasy_vii_*.exe`);
   - the 1998 CD-ROM release, as `.cue`/`.bin`/`.iso` disc images or folders copied from the
     discs. A complete set is assembled straight from the discs; a lone Install Disc still runs
     the original `setup.exe`.
2. **Prepares a Proton prefix of 7th Heaven's own**, made by [DroidDeck-Proton](https://github.com/Droid-Deck/DroidDeck-Proton).
   - For an installed Steam or GOG game, or a game folder you name, it offers to copy the game (3–4 GB) into the prefix and point 7th Heaven at the copy (`C:\FINAL FANTASY VII`), so the original game files are never changed. Without the copy, the game files stay where they are, and 7th Heaven reaches them through Wine's `Z:` drive, which is the whole Linux file system.
   - No other prefix is touched, including the one Steam made for FF7, so vanilla FF7 from Steam keeps working as before.
   - If DroidDeck-Proton isn't your default Proton, 7thDroid sets it for its own prefix only, the same way picking a game's Proton in the DroidDeck app does.
   - It installs the .NET 10 Desktop Runtime that 7th Heaven needs, both x64 and x86, in their newest patch.
   - It turns off WinForms/WPF hardware acceleration, because 7th Heaven's controls vanish without that.
   - It makes Wine prefer 7th Heaven's `dinput.dll`. Without that, mods silently don't load.
3. **Installs 7th Heaven** silently into `C:\7th Heaven` in that prefix, then points it at your game.
   - You choose the build: the newest stable release, or the canary (development) build.
4. **For a Steam copy of FF7, adds 7th Heaven to Steam** as two non-Steam games: **7th Heaven**,
   which plays FF7 headlessly with Steam's overlay and achievements, and **7th Heaven (Mod Manager)**,
   which opens 7th Heaven for managing mods. If Steam is running during the install, they are added
   the first time you choose **Launch 7th Heaven with Steam** instead.
5. **Manages the mods itself**, in 7thDroid's own app: browse the subscribed catalogs, download and
   install or update mods, import local folders and archives, and enable, disable, reorder,
   configure and remove them. This writes the same `library.xml` and profiles 7th Heaven uses, so the
   two managers stay in step and **Play** loads the result.

7thDroid asks all its questions first; once it starts preparing the prefix, it runs without stopping
(only a GOG or CD installer that has to run shows its own windows).

Installers run with the FEX settings DroidDeck uses for .NET programs, including full x87 precision.
Without that, the GOG installer stops with "File not fpund". 7thDroid passes these settings through `droiddeck-proton-run --verb run`, so your FEX preset in the DroidDeck app doesn't override them. Your preset is left unchanged, and it still applies when you play.

## Requirements

- DroidDeck 0.6.9 through 0.7.1, with Steam set up (open it once and let it finish downloading what it needs). 7thDroid uses the DroidDeck-Proton support that arrived in 0.6.7, and its window runs on the GTK 3 for Python that DroidDeck includes from 0.6.9; on an older DroidDeck it asks you to update first. On 0.7.1 it works with DroidDeck's **Run without proot** setting on or off.
- **Not DroidDeck 0.7.11 or newer yet.** Those builds turn on **Run without proot** and **Zero copy presentation** by default, which break 7thDroid and 7th Heaven. Use 0.7.1, or turn those two settings off, until a later release supports them.
- DroidDeck-Proton. If it's missing, 7thDroid offers to install the newest release with DroidDeck's `droiddeck-proton-extra`; that needs about 4 GB free.
- Steam closed while 7thDroid sets DroidDeck-Proton for its prefix, if that turns out to be needed (it asks).

### Good to know

- **Saves:** FF7 run through 7th Heaven keeps its saves in 7th Heaven's prefix, separate from vanilla FF7 started from Steam.
- **Game files:** 7th Heaven itself writes into the game folder on first run (for the 2026 and GOG releases, `ff7/workingdir` and its own patched `ff7_en.exe`), as it does on Windows. With the copy in 7th Heaven's prefix (offered during install), that's the copy, and the original game stays untouched. Without it, Steam's "Verify integrity of game files" restores the originals. The copy is part of the prefix, so uninstalling removes it.
- **Disc folders you supply are never written to:** 7thDroid maps them as CD drives through small folders of links under `~/.local/share/7thdroid/cd/`.
- **Launch from 7thDroid's menu.** Just before each launch, the menu sets two of FFNx's options (7th Heaven's Game Driver settings):
  - **Graphics API:** Vulkan in place of Auto, since Auto picks Direct3D 12 and crashes under DroidDeck. A different API you choose in 7th Heaven is kept.
  - **Steam Compatibility:** on for **Play FINAL FANTASY VII with Steam**, **Launch 7th Heaven with Steam** and the Steam play entry, off otherwise.

  7th Heaven installs FFNx, with its default settings, the first time you play, so these apply from the second launch on. 7th Heaven also resets them when it updates FFNx, and the menu sets them again on the next launch.

  **Play FINAL FANTASY VII** does the same setup without opening 7th Heaven: it writes AppWrapper's
  runtime profile, copies AppWrapper's DLLs beside FF7, applies the active mods' FFNx settings, and
  starts the game directly. It removes those files and restores `FFNx.toml` when the game exits. With
  no active mods it starts FF7 vanilla, without AppWrapper.
- **Game preparation:** before the game starts, 7thDroid does what 7th Heaven's first Play does,
  without opening its window: it creates `direct/*` and `mods/Textures`, applies the 4 GB patch
  (keeping the original as `<exe>.7thdroid-bak`), and copies 7th Heaven's selected `ff7input.cfg`.
  For the 2026 Steam and GOG releases it copies the game's executables from `ff7/resources/ff7_1.02`
  into `ff7/workingdir`. Steam copies also get `steam_appid.txt` (3837340 for the 2026 release,
  39140 for the 2013 one). A 1998 install also gets the game's paths, graphics driver, sound and
  volume registry values.
- **FFNx updates:** 7th Heaven 4.6 and newer need FFNx 1.25 or newer, but updating 7th Heaven doesn't update the FFNx already in the game folder. When that FFNx is too old, 7thDroid installs the newest one from 7th Heaven's FFNx update channel, during **Update or repair 7th Heaven** or just before a launch. Your FFNx settings are kept, and the old `FFNx.toml` is saved beside the new one as `FFNx.toml.7thdroid-bak`.
- **Backups:** **Back up 7th Heaven** saves your FF7 saves, 7th Heaven's settings and profiles, your FFNx settings and controls, and, if you want, your mods, as one `.tar` file in Android's Documents folder (`Documents/7thDroid Backups`). That folder outlives uninstalling 7th Heaven and reinstalling DroidDeck, and you can copy it to a PC.
  - 7thDroid also offers a backup before **Update or repair** and before uninstalling, and offers to restore one after a fresh install.
  - **Restore a backup** puts everything back into the current install, keeping its game and mod-library locations. Saves from a different FF7 release are left out unless you ask for them, since they don't always carry over.
  - FFNx settings restored before FFNx is installed apply after your first play, like 7thDroid's other FFNx settings.
  - Each backup is read back right after it is saved, and again before a restore changes anything, so a damaged or incomplete one (from a full card, say) is caught instead of half-restored.
  - Backups are never deleted automatically; remove old ones in Android's Documents folder.
- **Logs:** **Save logs** (in the menu even before 7th Heaven is installed) gathers, in one `.zip` in `Documents/7thDroid Logs`:
  - DroidDeck's three newest session logs (desktop, Steam and app sessions alike), and its recent tool and store logs;
  - 7thDroid's install logs (the last three runs), launch logs (the last two launches) and its window's log;
  - 7th Heaven's `applog.txt`, its settings and its installer log;
  - `FFNx.log`, `FFNx.toml` and `AppLoader.log` from the game folder;
  - an `info.txt` with the versions and setup.

  Every file goes through the same redaction as DroidDeck's own Share logs. It removes tokens, passwords, Steam Guard codes, account names, emails, Steam IDs, device serials and network addresses, and leaves out binary files. Still, look through it before you share it. The launch log needs a launcher written by this version: run **Update or repair** once after updating 7thDroid.
- **Steam achievements (Steam copies only):** choose **Play FINAL FANTASY VII with Steam** in 7thDroid's app, or the **7th Heaven** entry in Steam's library. FFNx's Steam Compatibility is turned on and FF7's Steam app (39140 or 3837340) is passed to the Steam API, so the overlay and achievements work. 7thDroid installs FFNx before the game starts, so this works on the first play. Steam Cloud doesn't sync these saves, because they're kept in 7th Heaven's prefix.

## Installing

### The easy way: from the DroidDeck app

1. In DroidDeck, open **Desktop > Add an app > GitHub**.
2. Enter `chucklesb/7thDroid`. DroidDeck downloads the newest 7thDroid AppImage from this repository's
   releases and adds a **7thDroid** tile to the Desktop page.
3. Open the tile. 7thDroid opens full screen with its menu, which offers **Install 7th Heaven**. It
   first shows its warning, then asks its questions one page at a time: which copy of FF7 to use, which
   7th Heaven build, and whether to copy the game into 7th Heaven's prefix. A file browser opens in
   Android's Downloads folder when you need to point it at an installer or disc images. While it works,
   the **Log** tab shows the install log as it is written.
4. When it's done, the menu comes back with everything else, in tabs:
   - **Play:** **Play FINAL FANTASY VII** (and **Play FINAL FANTASY VII with Steam** for Steam
     copies), **Installed mods**, **Profiles**, **Game settings**, **Catalogs**, **Open 7th
     Heaven** (and **Open 7th Heaven with Steam**), and **Quit**;
   - **Manage:** **Update or repair 7th Heaven**, **Back up 7th Heaven**, **Restore a backup** and
     **Uninstall 7th Heaven**;
   - **Logs:** **Show the last log** and **Save logs**.

   Each task returns to the menu when it finishes.
   The 7thDroid tile is how you start 7th Heaven: 7thDroid adds no tile or menu entry of its own.

   **Play FINAL FANTASY VII** starts the game through AppWrapper, using the selected profile, without
   opening 7th Heaven's window. The game covers the app with its own window and the menu comes back
   when it exits.
   **Play FINAL FANTASY VII with Steam** asks Steam to start the same headless launch through its
   **7th Heaven** entry, so Steam's overlay and achievements apply; the app stays open.
   **Open 7th Heaven** is still there for managing mods.

   **Installed mods** shows 7th Heaven's current profile and everything in it: each mod's version,
   load order, category, whether it is active, and mods whose files are missing. Open a mod to
   **Enable** or **Disable** it, **Move up/Move down** (load order), **Configure** its options, or
   **Remove** it (from the profile and the library, with the files). Enabling a mod activates its
   required mods, disables mods it forbids, refuses when an active mod forbids it, and checks
   version ranges and the selected game language. A mod with a readme gets a **Readme** viewer.
   Code mods list the DLLs, assemblies, plugins or programs they can run and ask before being
   enabled. **Sort by category** reorders the profile the way 7th Heaven does, and a move that
   would break a mod's `OrderConstraints` is refused with the reason. Removing a mod whose files
   are locked queues the files and retries later.

   **Catalogs** browses the subscribed catalogs. **Subscriptions** adds, removes and refreshes
   them; a refresh fetches each catalog once and keeps the last good copy when one fails. Search
   matches names, authors, tags, categories and languages. Each row shows the mod's name, author,
   category and size, plus an installed or update marker. **Filter** narrows by category, game
   language, installed state or update available; **Sort** orders by name, author, release date,
   category or size. Opening a mod shows a **Mod Info** card (name, author, release date, category,
   version, size, languages, tags, status and update policy), the description, release notes, links,
   a preview image, a full-size screenshot and any requirement warnings; **Install**/**Update**
   downloads from its HTTP or Google Drive link with a progress bar and a cancel button while the
   rest of the app stays usable. HTTP mirrors and Google Drive links are downloaded; Mega links are
   not supported yet. Installed mods land in 7th Heaven's library as
   `<ModID>_<Name>_<Version>.iro` or a folder, get a profile entry, and **Play** uses them
   immediately. Local `.iro`, `.zip`, `.7z` and folder mods can be installed too. Updates use a
   catalog `.irop` patch when one is available and fall back to the full version; the update policy
   can be Notify, Install automatically, or Ignore. Automatic updates are queued, so every mod with
   a new version is installed one after another. An interrupted or unreadable download leaves the
   library unchanged. A catalog's `DownloadSize` is only a hint (7th Heaven catalogs often leave it
   stale), so the downloaded archive is what gets verified.

   **Profiles** lists 7th Heaven's profiles, marks the current one, and lets you switch, create an
   empty profile and delete a profile. **Play** loads the current profile; creating a profile starts
   it empty, with the mods still installed in the library. The current profile can't be deleted.

   **Game settings** chooses the game language (English, French, German, Spanish or Japanese for
   the Steam re-release, Windows Store and GOG versions) and the `ff7input.cfg` controls preset.
   The language affects which mods can be enabled; switching it turns off active mods that don't
   support the new language. **Play** copies the selected preset from 7th Heaven's
   `Resources/Controls` the first time, without replacing an existing remap. The selected preset
   can also be edited: each of the 14 game actions has a keyboard and a gamepad binding, and
   choosing an input that another action already uses clears it there. **Save changes** writes the
   preset in place.

   **Game files** runs the same preparation Play does, on demand: it copies the re-release's
   executables into `ff7/workingdir`, applies the 4 GB patch, creates the `direct/*` folders and
   copies the selected controls preset. **Movies** lists the pre-rendered `.avi` files the game
   needs, copies language copies from `data/lang-*/movies`, and imports missing movies from a
   1998 PC `.cue`/`.bin`/`.iso` disc image or a folder. Existing movies are never overwritten.
   For a 1998 install, Play exposes a labelled `FF7DISC1` CD drive automatically, so the game's
   disc check passes without a physical disc. **Install a 1998 game** assembles a 1998 install
   from a folder of the Install Disc and three play discs, keeping the stock executables in
   `7H2.0-BACKUP`, applying 7th Heaven's patched 1.02 files and copying all movies. French,
   German and Spanish discs are converted to English file names, including the special Condor,
   snowboard and sub-game archives, so the English 1.02 executable and mods work with them. It
   reports the target and never changes which game 7th Heaven currently uses; run Install or
   Update with that folder as the source to switch to it. The installer's `--source` accepts the
   same `.cue`/`.bin`/`.iso` files or folders and assembles a complete set the same way.

Touch works throughout: drag a list to scroll it and tap a row to open it; a drag doesn't move the
selection. The header keeps **7thDroid** on the left with the tabs centred, and there is no
title-bar close button. With a controller, the D-pad or left stick moves between items, **A**
selects, **B** cancels or goes back, **LB/RB** or **L2/R2** switch tabs, and the right stick scrolls
long text. Going back returns to the tab and item you left. At the main menu, **B** asks before
exiting 7thDroid, or use **Quit**. The window follows the session's shape, landscape or portrait, at
any resolution.

To update 7thDroid itself, update the tile from the Desktop page when a new release is out; your 7th
Heaven install is kept.

Uninstalling removes 7th Heaven's prefix (7th Heaven, its mods, the FF7 saves made through it, and the
game copy if you made one), its launcher, its Steam entries and its downloads. Your original FF7 game files
are never touched. It offers to back up first, and its backups are kept.

### From a terminal

Shared Android storage is mounted `noexec`, so run the script with `bash` from a terminal such as
Konsole on DroidDeck's KDE desktop:

1. Download this repository and unpack it, for example into `/root/Storage/Download/7thDroid`
   (Android's Downloads folder).
2. Run:

```bash
bash /root/Storage/Download/7thDroid/7thdroid.sh
```

It shows the same menu, with typed answers. Start 7th Heaven from that menu too.
The questions are typed answers there, so the script needs a terminal; on the Desktop page, use the
AppImage instead.

### Options

Without a task option the script shows its menu. A task option runs that task on its own instead:

| Option | |
|---|---|
| `--install` | Install 7th Heaven, or update or repair it. `--yes` on its own implies it. |
| `--assemble-1998` | Assemble a 1998 PC install from the discs in `--source` into `--game-dir`, without installing 7th Heaven. |
| `--steam-shortcut` | Only add 7th Heaven's Steam entries, for example after closing Steam. |
| `--backup` | Back up the saves, 7th Heaven's settings and profiles, FFNx settings and (asked) the mods. |
| `--restore [FILE]` | Restore a backup; without FILE, the script asks which. |
| `--save-logs` | Save every log, redacted, to `Documents/7thDroid Logs`. |
| `--uninstall` | Remove 7th Heaven's prefix, launcher, Steam entries and downloads (not the original game). |
| `--status` | Print the install state as JSON (the app uses this). |
| `--launch` | Prepare FFNx and start 7th Heaven's launcher (the app uses this). |
| `--launch-steam` | The same through Steam, for a Steam copy of FF7. |
| `--play` | Start FINAL FANTASY VII directly through AppWrapper, using the current profile, without opening 7th Heaven (the app's Play uses this). |
| `--play-steam` | The same with FFNx's Steam Compatibility on (the Steam play entry runs this). |
| `--play-via-steam` | Ask Steam to run the headless play entry, for the overlay and achievements (the app's Play with Steam uses this). |
| `--version stable\|canary` | The 7th Heaven build. If you leave it out, the script asks. |
| `--source PATH` | Use this game instead of searching. Repeat it once per disc; for the 1998 release it accepts `.cue`/`.bin`/`.iso` files or extracted disc folders. |
| `--game-dir DIR` | Where a GOG installer puts the game (default `~/Games/FINAL FANTASY VII`). |
| `--copy-game`, `--no-copy-game` | Copy the game into 7th Heaven's prefix, or use it where it is, without asking. |
| `--mods`, `--no-mods` | Include the mods in a backup, or leave them out, without asking. |
| `--no-backup` | Don't offer a backup before updating or uninstalling, or a restore after a fresh install. |
| `--winetricks-dinput` | Also run winetricks' `dinput` verb, if a Proton build that ships protonfixes is installed (e.g. DroidDeck-Proton). |
| `--update` | With `--install` over an existing 7th Heaven, run its installer again without asking (the menu's **Update or repair**). |
| `--reinstall` | Run every step again. |
| `--yes` | Accept every default without asking. |
| `--dry-run` | Show what would run without changing anything. |

The log is written to `~/.local/state/7thdroid/install.log`.

## Troubleshooting

To report a problem, choose **Save logs** in 7thDroid's menu or on an error page, and attach the
`.zip` it saves in `Documents/7thDroid Logs`.

- **The Steam play entry doesn't start.** The **7th Heaven** and **7th Heaven (Mod Manager)** entries are Linux scripts. If Steam tries to run either with Proton, open its Properties → Compatibility and turn off the forced compatibility tool.
- **The Steam entries weren't added.** Steam has to be closed while they are written. Choose **Play FINAL FANTASY VII with Steam** or **Open 7th Heaven with Steam**, and 7thDroid offers to add them once Steam is closed.
- **FF7 says "Steam must be running".** Steam Compatibility is on, which happens when FF7 was last started with Steam. Start it from 7thDroid's app (**Play FINAL FANTASY VII with Steam**) or from the **7th Heaven** entry in Steam's library.
- **Achievements don't unlock.** They need a Steam copy of FF7, **Play FINAL FANTASY VII with Steam** (or the **7th Heaven** entry in Steam), and Steam online. If you installed with an earlier 7thDroid, run **Update or repair 7th Heaven** once so the play entry exists and reports FF7's app id to Steam.
- **"Could not find file '…\FFNx_steam_api.dll'" when launching the game.** The game folder still has an FFNx older than 1.25, installed by an earlier 7th Heaven, and 7th Heaven 4.6 refuses to start FF7 with it. Start 7th Heaven from 7thDroid's menu, or run **Update or repair 7th Heaven**, and 7thDroid updates FFNx first. You can also update it in 7th Heaven: **Settings > General Settings**, the FFNx **Check for Updates** button, then **Yes** (that resets your FFNx settings).
- **Mods don't load.** Re-run with `--winetricks-dinput` if a Proton with protonfixes is installed, and please report it.
- **An earlier 7thDroid installed into Steam's FF7 prefix.** That prefix is left as it is. If vanilla FF7 misbehaves, delete `~/.local/share/Steam/steamapps/compatdata/39140` (or `3837340`) and Steam recreates it the next time the game starts.
- **Paths to DroidDeck's helpers changed.** Each one can be overridden: `DROIDDECK_BIN` (the folder with DroidDeck's helper scripts), `DROIDDECK_PROTON_RUN`, `DROIDDECK_PROTON_EXTRA`, `DROIDDECK_INNOEXTRACT`, `DROIDDECK_MSITOOLS`, `DROIDDECK_STEAM_SHORTCUTS`, `DROIDDECK_STEAM_LAUNCH`, `DROIDDECK_APPS_DIR` (where earlier versions' tiles are removed from) and `STEAM_ROOT`.

## Development

The tests run on any Linux machine against a DroidDeck checkout (`DROIDDECK_SRC`), whose own Python helpers decide Proton choices and Steam shortcuts. Stubs replace running Wine and downloading DroidDeck-Proton:

```bash
DROIDDECK_SRC=../DroidDeck bash tests/test_install.sh
```

```bash
DROIDDECK_SRC=../DroidDeck python3 -m unittest discover -s tests
```

The window's own tests (`tests/test_ui.py`) need GTK 3 for Python and a display; without them they are
skipped. With `python3-gi`, `gir1.2-gtk-3.0` and `xvfb` installed:

```bash
DROIDDECK_SRC=../DroidDeck xvfb-run -a python3 -m unittest discover -s tests
```

To build the AppImage locally, see [docs/BUILDING.md](docs/BUILDING.md). The build needs
`squashfs-tools`, `p7zip` and `curl`, and produces an artefact in `dist/`.

The app is `lib/app.py`. It owns the menu and starts `7thdroid.sh` tasks, which attach to its window
through `lib/ui.sh`, so their questions and progress appear in the same window. `lib/manager/` is the
manager core — 7th Heaven's settings, library and profile writers, catalogs and their cache,
downloads, installation, `.iro` archives and `mod.xml` — and runs without a display;
`tests/test_manager.py` and `tests/test_install.py` cover it. The window is `lib/ui_gtk.py`, on
DroidDeck's own `python3` and GTK 3; `lib/ui.sh` talks to it one request at a time. A run with no
terminal and a display (the AppImage, or `bash 7thdroid.sh` started under DroidDeck's gamescope) uses
the app; a terminal gets typed answers.

```bash
shellcheck -x 7thdroid.sh
```

### Releases

Pushing a tag `vX.Y.Z` that matches the `VERSION` file runs `.github/workflows/release.yml`: it runs
the tests, builds `7thDroid-X.Y.Z-aarch64.AppImage` with `packaging/build-appimage.sh` (7thDroid's
scripts in a SquashFS image behind the [AppImage type2 runtime](https://github.com/AppImage/type2-runtime)
for aarch64, pinned by its SHA-256; no programs or libraries are bundled), and publishes it as a release, which is what DroidDeck's **Add an app > GitHub** installs. Without a way to push
tags, run the workflow by hand on `master` instead (**Actions > Release > Run workflow**): it does the
same and creates the tag `v<VERSION>` itself.

For a testing pre-release, set `VERSION` on a branch to a SemVer pre-release (for example `0.2.0-beta.1`)
and run the workflow by hand on that branch. To test several feature or fix branches together, build
them on a `canary` branch: start it from `master`, merge each branch in, and commit the pre-release
`VERSION` on top, so the feature branches themselves never carry it. For the next beta, rebuild
`canary` the same way and raise the number. It publishes a pre-release, which DroidDeck's **Add an
app > GitHub** passes over while a normal release is among the 15 newest. Install it by downloading the
AppImage and adding it with **Desktop > Add an app > AppImage**. Delete old pre-releases once the normal
release is out. `master` only publishes normal releases.

A pre-release is built as `7thDroid-Canary-<version>-aarch64.AppImage`, named **7thDroid Canary** and
with a red icon (`packaging/7thdroid-canary.png`), so its tile is told apart from the release's. Both
tiles work on the same 7th Heaven install.

Release notes: a normal release uses its `## [X.Y.Z]` section of `CHANGELOG.md` ([Keep a
Changelog](https://keepachangelog.com/) format), and the workflow stops if that section is missing. A
pre-release lists the commit subjects since the last normal release, leaving out merges and `VERSION`
bumps.

## License

GPL-3.0. See [LICENSE](LICENSE).
