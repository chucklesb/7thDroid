# Using 7thDroid

The header holds the four tabs. Touch works throughout: drag anywhere on a page to scroll it and tap a
row to open it. With a controller, the D-pad or left stick moves between items, **A** selects, **B**
cancels or goes back, **LB/RB** or **L2/R2** switch tabs, and the right stick scrolls. **B** on a tab
asks before exiting. The window follows the session's shape, landscape or portrait, at any resolution.

Controller navigation is the same every time:

- Up and down move one row; left and right move between the controls side by side on a row. At the
  first or last item the selection stays put, and the page scrolls to its top or bottom.
- A page opened for the first time selects its first control. Coming back to a page, a tab or a list
  selects the item you left, at the same scroll position, until the app closes.
- Closing a choice list returns to the row that opened it, with the page where it was.
- After the right stick scrolls the selection away, the next D-pad press selects the first item on
  screen going down, or the last going up, without moving the page.
- The blue selection outline shows while you use the controller and hides after a touch; the first
  press after a touch only brings it back.

## First run

The first time 7thDroid opens it shows **Set up 7thDroid**, a four-step checklist:

1. **FINAL FANTASY VII** — choose your copy or the 1998 discs. This is the only step that blocks
   everything else.
2. **FFNx** — installed from the copy bundled in the AppImage, so it works with the network off.
   The page names the bundled version.
3. **Mod catalogs** — fetches the subscribed catalogs once. If the network is off, use **Retry** or
   continue; **Catalogs > Refresh catalogs** does it later.
4. **Steam shortcut** — optional. It adds 7thDroid to Steam's library; **Not now** skips it and can
   be undone with **Manage > Add to Steam**.

The page resumes at the first unfinished step after the app is closed. **Later** leaves setup without
blocking Play and puts a **Finish setup** row on the Play tab. The game and FFNx steps can be
cancelled like any other install.

## Play

**Play with mods** starts FINAL FANTASY VII with the current profile; **Play without mods** starts it
with none of them. The game covers the app with its own window, and the app comes back when the game
exits.

Each start first prepares the game folder: the 2026 and GOG releases' executables, the 4 GB patch, the
mod folders, the selected controls preset, and any movies the 2026 release keeps under
`data/lang-*/movies`. FFNx's `hext` folder is deleted from the game folder, as 7th Heaven does at every
start: those patches fit the stock game code and break mods that move it. A 1998 install also gets
its known 1.02 disc check patched to pass, so it does not need a disc; a labelled `FF7DISC1` drive
remains as a fallback for an executable 7thDroid does not recognise.

The installer assembles a 1998 game from images (`.cue`/`.bin`, cdrdao `.toc`/`.toc.bin`, Alcohol
`.mds`/`.mdf` or `.iso`) or copied folders of the Install Disc and play discs, movies included, and
always into 7thDroid's prefix (`C:\FINAL FANTASY VII`),
like the other releases. Picking one image is enough: the other discs in its folder are found, and a
missing one is asked for. Steam's, GOG's and other launchers' game folders are never changed. The stock
executables are kept in `7H2.0-BACKUP`, and
7thDroid turns them into the 1.02 English `ff7.exe` and `FF7Config.exe` with small binary diffs
(`assets/patches`; see [LOADER.md](LOADER.md)). A diff applies only to the exact original file it was made
from and is checked afterwards, so a modified or unknown executable is left as it is. French, German and
Spanish discs are converted to English file names, so the English executable and mods work with them.
The patch table knows the English (US and Europe), French, German and Spanish originals. The mod loader
itself also runs the 1.02 French, German and Spanish executables, for a game folder that already has one.

**Installed mods** shows the current profile and everything in it: the active mods numbered in load
order, then the inactive ones, each with its version and category, and mods whose files are missing.
The **▲** and **▼** buttons on an active mod move it one place up or down the load order, past
inactive mods; with a controller, press right on the row to reach them, and the selection stays on the
mod as it moves. Open a mod for its page: its name, then its preview picture (from the mod itself, or
from the catalog) beside a summary, its place in the load order, **Enable**/**Disable**, **Configure**
and **Readme**, then its description and details, with **Remove** last (from the profile and the
library, with the files). Options that a mod groups under headings appear in
sections. Enabling a mod activates its required mods, disables mods it forbids, refuses when an active
mod forbids it, and checks version ranges and the selected game language. A mod with a readme gets a
**Readme** viewer. Code mods list the DLLs, assemblies, plugins or programs they can run and ask before
being enabled. **Import a mod** and **Sort by category** sit under **Tools** after the list; **Sort by
category** reorders the profile the way 7th Heaven does, and a move that would break a mod's
`OrderConstraints` is refused with the reason. Removing a mod whose files are locked queues the files
and retries later.

**Profiles** lists the profiles, marks the current one, and lets you switch, create an empty profile
and delete a profile. Play loads the current one. The current profile can't be deleted.

**Catalogs** starts with the search field, then **Filter** and **Sort** and the list of mods; the
**Sources** section after the list holds **Subscriptions**, which adds and removes catalogs, and
**Refresh catalogs**. A refresh fetches each catalog once and keeps the last good copy when one fails.
Search matches names, authors, tags, categories and languages. **Filter** narrows by category, game
language, installed state or update available; **Sort** orders by name, author, release date, category
or size. A mod's page puts its preview (animated previews play) beside a summary, any requirement
warnings and **Install**/**Update**; then come its description, release notes, details and links.
**Install**/**Update** downloads from its HTTP or Google Drive link with a progress bar and a cancel
button while the rest of the app stays usable; a cancelled download removes its partial file. The
button is disabled once the download is being installed, because that step is short and not
interruptible. Mega links are not supported yet.

Installed mods land in the library as `<ModID>_<Name>_<Version>.iro` or a folder and get a profile
entry. Local `.iro`, `.zip`, `.7z` and folder mods can be installed too. Updates use a catalog `.irop`
patch when one is available and fall back to the full version; each mod's update policy (**Updates** on
its catalog page) can be Notify, Install automatically, or Ignore. An interrupted or unreadable download leaves the library unchanged. A
catalog's `DownloadSize` is only a hint (catalogs often leave it stale), so the downloaded archive is
what gets verified.

## Long operations

An install or update shows its progress and a **Cancel installation** button; **B** and Escape ask the
same question. **Stop** ends the task and the programs it started. Partial files from that attempt are
removed, and a first install also removes the prefix it made. An earlier install is left as it was, so
the next install starts from a clean state.

## Manage

- **Update or repair** runs the installer again over the install, refreshing 7thDroid's files and
  settings. A game already in the prefix is kept as it is; uninstall first to replace it, including to
  assemble the 1998 discs from scratch.
- **Update FFNx** downloads the newest stable FFNx driver and installs it, keeping your FFNx settings.
  The copy bundled in the AppImage is used for setup and repairs; this is the explicit update path.
- **Add to Steam** adds 7thDroid to Steam's library (Steam copies of FF7).
- **Back up**, **Restore a backup** and **Uninstall**.

## Settings

| Section | |
|---|---|
| General | Activate newly installed mods, import mods copied into the library, warn when a mod contains code, auto sort, auto update, ignore compatibility restrictions, the game language (2026 Steam, GOG and Windows Store releases), and the dark or light theme. |
| Controls | Analogue controls, auto run, inverted camera controls, and **Key bindings**. |
| Graphics | Graphics API, display, resolution, internal resolution, FPS counter, window mode, aspect ratio, antialiasing, vertical uncrop, anisotropic filtering, vertical sync, advanced lighting, NTSC-J gamut and field text box sizing. |
| Cheats | Speed hack step and limit. Random battles, auto-attack, skip movies and soft reset are only switched in the game; the page shows their keys. |
| Debug | 7thDroid version in the header, debug info, driver version and graphics API overlays, and detailed FFNx logs for problem reports. |

Turning auto-activation off, or leaving the code warning on, means a mod copied into the library is
listed but not enabled.

**Key bindings** picks one of the controls presets and shows each action's keyboard key and controller
button. Tap an action, then press the new key or button, or pick one from a list. An input that another
action already used is cleared there. The built-in presets are never changed: your first edit saves a
**Custom** copy. FINAL FANTASY VII's controls file has no mouse buttons.

## Logs

**Show the last log** opens the latest install log, including the one a failed install leaves behind.
**Save logs** gathers DroidDeck's, 7thDroid's, 7th Heaven's and FFNx's logs into one redacted `.zip` in
`Documents/7thDroid Logs`; it works before anything is installed.
