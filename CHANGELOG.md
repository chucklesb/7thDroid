# Changelog

All notable changes to 7thDroid are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0-beta.6] - 2026-12-24

### Highlights

This release fixes a crash during battles, makes the speed hack work, and makes mod updates easier to
find and install.

### New

- The Downloads tab lists available mod updates, with **Update** for each mod and **Update all**.
- Downloads show their current speed.
- **Reset settings to defaults**, at the bottom of Settings. Your mods, saves and game language are
  kept.
- Settings now have short descriptions.
- Long pages can be scrolled by dragging the scrollbar, and the right stick scrolls faster the longer
  you hold it.
- Tapping the 7thDroid icon returns to the Play tab.

### Changed

- **B** returns to the Play tab before asking to exit.
- 7thDroid tells you about waiting mod updates each time it starts.
- Installed and cancelled downloads are cleared from the list when you close 7thDroid.
- Analog controls are on by default.
- Vertical sync is no longer a setting; it is always off.
- Mods can no longer change the game's display or window settings.
- When using a controller, the selected switch or drop-down is outlined instead of its whole row.
- Canary builds show a red icon in the app.

### Fixed

- A crash that could occur during battles when playing with mods.
- Updating from 7thDroid 0.2.0 or earlier keeps your mods, profiles and settings. In beta.5, the app asked
  you to set it up again instead.
- The speed hack had no effect. How fast the game runs still depends on your device.
- Misplaced numbers on the battle screen with some mods, such as Enhanced Stock UI.
- Mod sizes in the catalogs were shown about 1,000 times too small.
- Launch logs under Steam were filled with repeated, harmless messages.

## [0.3.0-beta.5] - 2026-12-23

### Highlights

This release tells you when mod updates are available, gives the app a simpler look, and makes your logs
easier to find. It also fixes a crash in the app and several mods that could not be downloaded.

### New

- A message tells you when mod updates are available, and mods with an update are marked in your list.
- Mod catalogs refresh by themselves in the background, about once a day. You can keep playing and
  installing mods meanwhile.
- Mod preview pictures are saved on your device, so they appear sooner and also work offline.
- **View logs** lists the logs of your recent launches and tasks by date.
- **Clear logs** removes 7thDroid's own logs.
- The Steam entry is added to both of DroidDeck's Steam versions, if you have signed in to them.

### Changed

- **Quit** asks before closing the app.
- **B** and **Back** return to the page you came from.
- Launches, installs and backups show their progress and log together on one page.
- The first-run setup is shorter: FFNx, the game's graphics and audio driver, is installed together
  with the game.
- The Steam entry always opens the 7thDroid tile you used last, so it stays up to date.
- The 7thDroid icon replaces the title at the top of the app, and the theme is now chosen from a list.
- The game always uses Vulkan. The settings for the graphics API, display and on-screen information are
  gone; DroidDeck can show the frame rate itself.
- The Cheats settings are gone. The speed hack is always available in the game, up to 10x.
- 7thDroid now includes the official FFNx release instead of a modified one.
- Installs made with 7thDroid 0.2.0 or earlier are no longer converted to the new format. If you are
  updating from one of those versions, use beta.6 or later, which keeps your mods, profiles and settings.

### Fixed

- A crash in the app that could occur some time after closing a list of choices.
- Controller buttons pressed in the game also controlled 7thDroid in the background.
- Mods with spaces in their download links could not be downloaded.
- The **Catalog page** link was sometimes missing from an installed mod's page.
- Some mod preview pictures did not load.
- Fort Condor's English graphics were missing from French, German and Spanish copies of the 1998 release.
- Keys on the on-screen keyboard stayed highlighted after a tap.

## [0.3.0-beta.4] - 2026-12-15

### Highlights

This release fixes missing textures in some mods.

### Fixed

- Some large mod textures were not loaded, so the game's original low-resolution graphics appeared
  instead. This affected mods such as Cosmos Limit Break and could also crash the game.

## [0.3.0-beta.3] - 2026-12-14

### Highlights

This release fixes animations that ran too fast, and shows the game in the right shape on both portrait
and landscape screens.

### Changed

- The game's window is sized to fit your screen automatically. The Resolution and Window mode settings
  are gone.
- The on-screen frame rate and debug information also work in portrait.
- FFNx, the game's graphics and audio driver, is now updated together with 7thDroid. **Update FFNx** is
  gone from the Manage tab.
- FFNx's settings file is created again at each launch from 7thDroid's settings and your active mods.
  Changes made to the file by hand are not kept.

### Fixed

- Animations could keep running too fast after using a mod that changes the frame rate, even with the mod
  turned off.

## [0.3.0-beta.2] - 2026-12-12

### Highlights

This release adds a download list for mods and an on-screen keyboard, and makes long lists quicker to
browse.

### New

- A Downloads tab, where you can pause, resume, cancel, retry and reorder mod downloads. Unfinished
  downloads are kept when you close the app.
- **Install with required mods** adds a mod together with the other mods it needs.
- An on-screen keyboard for text fields, for touch and controller.
- Before starting the game, 7thDroid warns you if a mod is missing something it needs or conflicts with
  another mod, and offers to pause running downloads.

### Changed

- Search, filter and sort share one line in Catalogs, and results appear as you type.
- The list of mods loads more as you scroll, without a button.
- Pages keep moving after a flick, and the right stick scrolls faster.
- On narrow screens, the tabs become a single button that opens a list.
- Catalogs are refreshed from **Catalogs > Subscriptions**.

### Fixed

- The game could stay hidden behind 7thDroid when started through Steam.

## [0.3.0-beta.1] - 2026-12-10

### Highlights

7thDroid is now a complete mod manager. You can find, install and arrange mods and play the game from one
app made for touch and controllers. 7th Heaven itself is no longer installed or opened.

### New

- Browse the 7th Heaven mod catalogs, with search, filters, previews and mod details, and install mods
  from them. You can also import mods from your device.
- Turn mods on and off, change their order and options, and save different sets of mods as profiles.
- Check for mod updates in Catalogs, and choose for each mod whether to be notified, update automatically
  or ignore updates.
- One full-screen app that works with touch, a controller or a keyboard, in portrait and landscape.
- A Settings tab for the game's language, controls and graphics, and the app's appearance.
- A guided first-run setup. FFNx, the game's graphics and audio driver, is included.
- The 1998 release can be installed directly from disc images or copied folders, including the French,
  German and Spanish versions, and plays without a disc.
- An installation can be cancelled while it is running.
- Error pages show what went wrong and offer **Save logs**.
- A new 7thDroid icon, with a red version for Canary builds.

### Changed

- 7thDroid loads mods with its own mod loader, so .NET is no longer needed.
- Mods that need .NET code are not supported, and mods that come with helper programs or plugins run
  without them.
- 7thDroid always plays from its own copy of the game. Your original game files are never changed.
- Steam has a single 7thDroid entry. Start 7thDroid from Steam to use Steam's features in the game.
- Saved logs are now a `.zip` file, which Android can open without extra apps.

### Fixed

- The game did not start with DroidDeck 0.8.0 when the wrong version of DroidDeck-Proton was chosen.

## [0.2.0] - 2026-11-11

### Added

- One menu for everything: launch 7th Heaven, launch it with Steam, update or repair, back up,
  restore, show the last log, save logs and uninstall. Every question comes before anything is
  installed.
- **Launch 7th Heaven with Steam** for Steam copies of FF7, so FF7's Steam API and achievements
  work. 7th Heaven's Steam entry is added automatically, and the menu offers it once you have played
  FF7 through 7th Heaven once.
- An installed Steam or GOG game can be copied into 7th Heaven's prefix (`C:\FINAL FANTASY VII`), so
  the original game files are never changed.
- **Back up and restore:** your FF7 saves, 7th Heaven's settings and profiles, FFNx settings and, if
  you want, your mods, as one file in `Documents/7thDroid Backups`. A backup is offered before
  **Update or repair** and before uninstalling, and a restore after a fresh install. Each backup is
  read back right after saving and again before a restore changes anything.
- **Save logs:** DroidDeck's, 7thDroid's, 7th Heaven's and FFNx's logs in one file in
  `Documents/7thDroid Logs`, with tokens, passwords, account names and IDs, emails, Steam IDs and
  network addresses removed.
- A launch log, and the last three install logs are kept.
- FFNx options set at each launch: Direct3D 11 instead of Auto, and Steam Compatibility on only when
  Steam starts 7th Heaven.
- Command-line tasks and options: `--backup`, `--restore`, `--save-logs`, `--update`, `--mods`,
  `--no-mods`, `--no-backup`, `--copy-game` and `--no-copy-game`.

### Changed

- 7th Heaven builds offered: stable and canary only, both on .NET 10.
- 7th Heaven is started from 7thDroid's menu. The DroidDeck app tile, KDE menu entry and shortcut
  choices of earlier versions are removed on update.
- FF7 releases are named as people know them (for example "Steam (2026 release)"), and sizes are
  shown in KB, MB or GB.

### Fixed

- An FFNx too old for 7th Heaven 4.6, which stopped FF7 with "Could not find file
  …FFNx_steam_api.dll", is updated automatically before a launch and during **Update or repair**,
  keeping your FFNx settings.
- A game copied into the prefix is reached through `C:`, so 7th Heaven finds `kernel.bin`.

### Removed

- `install.sh` and `menu.sh`; `7thdroid.sh` does both.

## [0.1.2] - 2026-10-29

### Fixed

- The folder chosen when unpacking a GOG installer, and the .NET check on ARM64 prefixes.

## [0.1.1] - 2026-10-29

### Fixed

- Asks for DroidDeck 0.6.7 or newer instead of failing to find DroidDeck-Proton.

## [0.1.0] - 2026-10-29

### Added

- 7thDroid, a 7th Heaven installer for DroidDeck, in place of 7thDeck in this repository. 7th Heaven
  gets its own DroidDeck-Proton prefix, whatever the FF7 source.
- The 7thDroid AppImage, with on-screen windows, a menu and uninstall.

[0.3.0-beta.6]: https://github.com/chucklesb/7thDroid/compare/v0.3.0-beta.5...v0.3.0-beta.6
[0.3.0-beta.5]: https://github.com/chucklesb/7thDroid/compare/v0.3.0-beta.4...v0.3.0-beta.5
[0.3.0-beta.4]: https://github.com/chucklesb/7thDroid/compare/v0.3.0-beta.3...v0.3.0-beta.4
[0.3.0-beta.3]: https://github.com/chucklesb/7thDroid/compare/v0.3.0-beta.2...v0.3.0-beta.3
[0.3.0-beta.2]: https://github.com/chucklesb/7thDroid/compare/v0.3.0-beta.1...v0.3.0-beta.2
[0.3.0-beta.1]: https://github.com/chucklesb/7thDroid/compare/v0.2.0...v0.3.0-beta.1
[0.2.0]: https://github.com/chucklesb/7thDroid/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/chucklesb/7thDroid/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/chucklesb/7thDroid/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/chucklesb/7thDroid/releases/tag/v0.1.0
