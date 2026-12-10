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

A mod manager for FINAL FANTASY VII on [DroidDeck](https://github.com/Droid-Deck/DroidDeck), the Android app
that runs Steam and Windows games with Valve's ARM64 Proton and FEX.

7thDroid is its own front end for [7th Heaven](https://github.com/tsunamods-codes/7th-Heaven) mods. It loads
mods into the game with its own mod loader (a single `dinput.dll`, see [docs/LOADER.md](docs/LOADER.md)), and uses
7th Heaven's library, profiles and settings files and its controls presets, but never opens 7th Heaven's window.

7thDroid was inspired by [7thDeck](https://github.com/dotaxis/7thDeck) (now deprecated in favour of
[MateriaForge](https://github.com/dotaxis/MateriaForge-rs)) and started in a fork of its repository, but it
is a separate program written for DroidDeck and shares no code with it.

## What it does

1. **Finds your copy of FINAL FANTASY VII.** It looks in these places:
   - Steam: the 2013 release (app 39140) and the 2026 release (app 3837340), in any Steam library.
   - The GOG release (1698970154), installed with DroidDeck's own GOG store, with Heroic (AppImage, Flatpak or Nix), or with Lutris (native or Flatpak).

   If none is found, you give it a path to one of these:
   - an installed game folder;
   - a GOG installer (`setup_final_fantasy_vii_*.exe`);
   - the 1998 CD-ROM release, as `.cue`/`.bin`, cdrdao `.toc`/`.toc.bin`, Alcohol `.mds`/`.mdf`
     or `.iso` disc images, or folders copied from the discs. Picking one image finds the other
     discs in its folder, and a missing one is asked for; a complete set is assembled straight from
     the discs. Copied folders with no play discs still run the original `setup.exe`.
2. **Prepares a Proton prefix of its own**, made by [DroidDeck-Proton](https://github.com/Droid-Deck/DroidDeck-Proton).
   - It copies the game (3–4 GB) into the prefix and uses the copy (`C:\FINAL FANTASY VII`), so the original game files are never changed. The copy is part of the prefix, so uninstalling removes it.
   - No other prefix is touched, including the one Steam made for FF7, so vanilla FF7 from Steam keeps working as before.
   - If DroidDeck-Proton isn't your default Proton, 7thDroid sets it for its own prefix only, the same way picking a game's Proton in the DroidDeck app does.
   - It makes Wine prefer 7th Heaven's `dinput.dll`. Without that, mods silently don't load.
3. **Sets up `C:\7thDroid`** in that prefix with 7th Heaven's controls presets and language files, from the
   4.6.1 files bundled with 7thDroid, then points its settings at your game.
   - 7th Heaven is never started: its own program and Start Menu shortcuts are not installed, and no .NET
     runtime is needed. An install made by an earlier 7thDroid is updated by removing the AppWrapper files it
     copied; the .NET runtime it unpacked stays in the prefix and is no longer used.
4. **For a Steam copy of FF7, adds 7thDroid to Steam** as a non-Steam game. A game played from that
   entry has Steam's overlay and achievements. If Steam is running during the install, add it later
   with **Manage > Add to Steam**.
5. **Manages the mods and starts the game:** browse the subscribed catalogs, download and install or
   update mods, import local folders and archives, enable, disable, reorder, configure and remove
   them, and play with or without them.

7thDroid asks all its questions first; once it starts preparing the prefix, it runs without stopping
(only a GOG or CD installer that has to run shows its own windows).

Installers run with the FEX settings DroidDeck uses for .NET programs, including full x87 precision.
Without that, the GOG installer stops with "File not fpund". 7thDroid passes these settings through `droiddeck-proton-run --verb run`, so your FEX preset in the DroidDeck app doesn't override them. Your preset is left unchanged, and it still applies when you play.

## Requirements

- DroidDeck 0.6.9 or newer, with Steam set up (open it once and let it finish downloading what it
  needs). 7thDroid uses the DroidDeck-Proton support that arrived in 0.6.7, and its window runs on
  the GTK 3 for Python that DroidDeck includes from 0.6.9; on an older DroidDeck it asks you to
  update first.
- DroidDeck 0.8.0 runs without proot, and 7thDroid uses its ARM64 DroidDeck-Proton build there. The
  x86-64 build cannot start 32-bit FINAL FANTASY VII: FEX has no 32-bit Vulkan there, so the game
  exits in `bgfx::Dxgi::init`. An install made with the x86-64 build switches to the ARM64 one on
  the next Play.
- DroidDeck-Proton. If it's missing, 7thDroid offers to install the newest release with DroidDeck's `droiddeck-proton-extra`; that needs about 4 GB free.
- Steam closed while 7thDroid sets DroidDeck-Proton for its prefix, if that turns out to be needed (it asks). Play switches an install to the ARM64 build without asking.

### Good to know

- **Saves:** FF7 played from 7thDroid keeps its saves in 7thDroid's prefix, separate from vanilla FF7 started from Steam.
- **Game files:** preparing the game writes into the game folder (for the 2026 and GOG releases, `ff7/workingdir` and the patched `ff7_en.exe`), as 7th Heaven does on Windows. The installer copies the game into 7thDroid's prefix, so that's the copy; Steam's, GOG's or another launcher's folder is never changed. The copy is part of the prefix, so uninstalling removes it.
- **Disc folders you supply are never written to:** 7thDroid maps them as CD drives through small folders of links under `~/.local/share/7thdroid/cd/`.
- **Playing:** **Play with mods** loads the current profile through 7thDroid's own mod loader, a single
  `dinput.dll` (see [docs/LOADER.md](docs/LOADER.md)): 7thDroid writes the profile, copies the DLL beside
  FF7, applies the active mods' FFNx settings, starts the game, and removes all of that again when the game
  exits. A mod that needs .NET code can't run on it, and Play says so. **Play without mods** starts FF7 without a loader or any mod, and leaves
  the profile as it is.
- **Game preparation:** before the game starts, 7thDroid does what 7th Heaven's first Play does: it creates
  `direct/*` and `mods/Textures`, applies the 4 GB patch (keeping the original as `<exe>.7thdroid-bak`), and
  copies the selected controls preset to `ff7input.cfg` (a different file that was already there is kept once
  as `ff7input.cfg.7thdroid-bak`). For the 2026 Steam and GOG releases it copies the game's executables from
  `ff7/resources/ff7_1.02` into `ff7/workingdir`. Steam copies also get `steam_appid.txt` (3837340 for the
  2026 release, 39140 for the 2013 one). A 1998 install also gets the game's paths, graphics driver, sound
  and volume registry values. FFNx's own `hext` folder is deleted from the game folder at every start, as
  7th Heaven does: its patches target the stock game code and would overwrite mods that move it, such as
  Enhanced Stock UI's battle view.
- **FFNx settings:** the **Settings** tab's graphics, controls, speed hack and debug choices are written to
  `FFNx.toml` just before each launch, so they replace what the file had for those keys; everything else in
  it is kept. Graphics API **Auto** means Vulkan, 7thDroid's chosen default, instead of letting FFNx's own
  Auto choose. FFNx's Steam Compatibility is on when the game is started under Steam and off otherwise.
- **FFNx:** 7thDroid installs FFNx during first-run setup from the copy bundled in the AppImage (the
  newest stable release when the AppImage was built), so setup works offline. **Manage > Update FFNx**
  downloads the newest stable release when you want it; an FFNx older than 1.25 is also updated during
  **Update or repair** or before a launch. Your FFNx settings are kept, and the old `FFNx.toml` is saved
  beside the new one as `FFNx.toml.7thdroid-bak`.
- **Backups:** **Back up** saves your FF7 saves, settings, profiles, controls presets and FFNx settings, and, if you want, your mods, as one `.tar` file in Android's Documents folder (`Documents/7thDroid Backups`). That folder outlives uninstalling 7thDroid and reinstalling DroidDeck, and you can copy it to a PC.
  - 7thDroid also offers a backup before **Update or repair** and before uninstalling, and offers to restore one after a fresh install.
  - **Restore a backup** puts everything back into the current install, keeping its game and mod-library locations. Saves from a different FF7 release are left out unless you ask for them, since they don't always carry over.
  - FFNx settings restored before FFNx is installed apply from the launch after it is installed.
  - Each backup is read back right after it is saved, and again before a restore changes anything, so a damaged or incomplete one (from a full card, say) is caught instead of half-restored.
  - Backups are never deleted automatically; remove old ones in Android's Documents folder.
- **Logs:** **Show the last log** opens the latest install log, including one left by a failed install. **Save logs** (on the **Logs** tab, even before anything is installed) gathers, in one `.zip` in `Documents/7thDroid Logs`:
  - DroidDeck's three newest session logs (desktop, Steam and app sessions alike), and its recent tool and store logs;
  - 7thDroid's install logs (the last three runs), launch logs (the last two launches) and its window's log;
  - 7th Heaven's `applog.txt`, its settings and its installer log;
  - `FFNx.log`, `FFNx.toml` and `AppLoader.log` from the game folder;
  - an `info.txt` with the versions and setup.

  Every file goes through the same redaction as DroidDeck's own Share logs. It removes tokens, passwords, Steam Guard codes, account names, emails, Steam IDs, device serials and network addresses, and leaves out binary files. Still, look through it before you share it.
- **Steam achievements (Steam copies only):** start **7thDroid** from Steam's library and play from there.
  FFNx's Steam Compatibility is turned on and FF7's Steam app (39140 or 3837340) is passed to the Steam API,
  so the overlay and achievements work. The 7thDroid tile on DroidDeck's Desktop page is outside Steam, so
  games started from it have neither. Steam Cloud doesn't sync these saves, because they're kept in
  7thDroid's prefix.

## Installing

### The easy way: from the DroidDeck app

1. In DroidDeck, open **Desktop > Add an app > GitHub**.
2. Enter `chucklesb/7thDroid`. DroidDeck downloads the newest 7thDroid AppImage from this repository's
   releases and adds a **7thDroid** tile to the Desktop page.
3. Open the tile. 7thDroid opens full screen; choose **Install**. It first shows its warning, then asks
   its questions one page at a time: which copy of FF7 to use. A file browser opens in Android's
   Downloads folder when you need to point it at an installer or disc images. While it works, the **Log** tab shows the install log as it is written. A long install can be cancelled from its progress page; it asks first and removes the partial work from that attempt.
4. When it's done, the app has four tabs: **Play**, **Manage**, **Settings** and **Logs**. Each task returns
   to the tabs when it finishes.

To update 7thDroid itself, update the tile from the Desktop page when a new release is out; your install is
kept. An install from before the workshop folder was renamed from `C:\7th Heaven` to `C:\7thDroid` is
moved when 7thDroid next opens. Then run **Manage > Update or repair** once, which also updates the copy
that Steam's entry runs.

Uninstalling removes 7thDroid's prefix (the workshop, the mods, the FF7 saves made with it, and the game copy),
its Steam entry and its downloads. Your original FF7 game files are never touched. It
offers to back up first, and its backups are kept.

[docs/USING.md](docs/USING.md) describes every page of the app, and [docs/LOADER.md](docs/LOADER.md) the mod loader.

## Troubleshooting

To report a problem, choose **Save logs** on the **Logs** tab or on an error page, and attach the `.zip` it
saves in `Documents/7thDroid Logs`. For a graphics or FFNx problem, turn on
**Settings > Debug > Detailed FFNx logs** before playing; that adds the renderer's diagnostics to
`FFNx.log`.

- **The Steam entry doesn't start.** It is a Linux script. If Steam tries to run it with Proton, open its Properties → Compatibility and turn off the forced compatibility tool.
- **The Steam entry wasn't added.** Steam has to be closed while it is written. Choose **Manage > Add to Steam**, and 7thDroid asks you to close Steam.
- **FF7 says "Steam must be running".** Steam Compatibility was left on in `FFNx.toml`. Play once from 7thDroid: it sets it to match how the game is started.
- **Achievements don't unlock.** They need a Steam copy of FF7, 7thDroid started from Steam's library, and Steam online.
- **"Could not find file '…\FFNx_steam_api.dll'" when launching the game.** The game folder has an FFNx older than 1.25. Run **Manage > Update FFNx** or **Update or repair**, and 7thDroid updates it.
- **Mods don't load.** Please report it, with the saved logs.
- **An earlier 7thDroid installed into Steam's FF7 prefix.** That prefix is left as it is. If vanilla FF7 misbehaves, delete `~/.local/share/Steam/steamapps/compatdata/39140` (or `3837340`) and Steam recreates it the next time the game starts.
- **Paths to DroidDeck's helpers changed.** Each one can be overridden: `DROIDDECK_BIN` (the folder with DroidDeck's helper scripts), `DROIDDECK_PROTON_RUN`, `DROIDDECK_PROTON_EXTRA`, `DROIDDECK_INNOEXTRACT`, `DROIDDECK_MSITOOLS`, `DROIDDECK_STEAM_SHORTCUTS`, `DROIDDECK_APPS_DIR` (where earlier versions' tiles are removed from) and `STEAM_ROOT`.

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
`squashfs-tools`, `p7zip`, `curl` and [Nix](https://nixos.org) (which builds the mod loader), and produces an
artefact in `dist/`.

The app is `lib/app.py`. It owns the tabs and starts `7thdroid.sh` tasks, which attach to its window
through `lib/ui.sh`, so their questions and progress appear in the same window. The script's task options are
only how the app and the tests drive it; there is no supported command line. `lib/manager/` is the
manager core — 7th Heaven's settings, library and profile writers, catalogs and their cache,
downloads, installation, `.iro` archives and `mod.xml` — and runs without a display;
`tests/test_manager.py`, `tests/test_install.py` and `tests/test_settings.py` cover it. The window is
`lib/ui_gtk.py`, on DroidDeck's own `python3` and GTK 3; `lib/ui.sh` talks to it one request at a time.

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
tiles work on the same install.

Release notes: a normal release uses its `## [X.Y.Z]` section of `CHANGELOG.md` ([Keep a
Changelog](https://keepachangelog.com/) format), and the workflow stops if that section is missing. A
pre-release lists the commit subjects since the last normal release, leaving out merges and `VERSION`
bumps.

## License

GPL-3.0. See [LICENSE](LICENSE).

7thDroid bundles 7th Heaven's controls presets, language files and variable table in
`assets/7th-heaven/`, which are distributed under the Microsoft Public License (MS-PL); see `assets/7th-heaven/LICENSE.txt`. They are a separate component and
not part of 7thDroid's GPL-3.0 code.

7thDroid's icon combines two marks: its 7 is drawn after 7th Heaven's logo (MS-PL, see the license
above), and its D with the blue dot after DroidDeck's logo (GPL-3.0).

The AppImage also bundles FFNx, the FINAL FANTASY VII graphics and audio driver, under GPL-3.0 (the
same licence as 7thDroid). FFNx's `COPYING.TXT` ships in each variant folder, and the AppImage's
`assets/ffnx/NOTICE.txt` names the exact source tag. The bundled copies leave out `FFNx.pdb`, the
release's debug symbols; every other file is as published.
