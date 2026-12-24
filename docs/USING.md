# Using 7thDroid

## Installing

1. In DroidDeck, open **Desktop > Add an app > GitHub**.
2. Enter `chucklesb/7thDroid`. DroidDeck downloads the newest 7thDroid AppImage from the repository's
   releases and adds a **7thDroid** tile to the Desktop page.
3. Open the tile. 7thDroid opens full screen and starts its first-run setup (see [First run](#first-run)).
   Installing the game first shows 7thDroid's warning, then asks its questions one page at a time. A
   file browser opens in Android's Downloads folder when you need to point it at an installer or disc
   images. While it works, the **Log** tab shows the install log as it is written.
4. When it's done, the app has five tabs: **Play**, **Downloads**, **Manage**, **Settings** and **Logs**. Each task
   returns to the tabs when it finishes.

7thDroid asks all its questions first; once it starts preparing the prefix, it runs without stopping
(only a GOG or CD installer that has to run shows its own windows). A long install can be cancelled
from its progress page (see [Long operations](#long-operations)).

### What the install does

1. **Finds your copy of FINAL FANTASY VII.** It looks in these places:
   - Steam: the 2013 release (app 39140) and the 2026 release (app 3837340), in any Steam library.
   - The GOG release (1698970154), installed with DroidDeck's own GOG store, with Heroic (AppImage,
     Flatpak or Nix), or with Lutris (native or Flatpak).

   If none is found, you give it a path to one of these:
   - an installed game folder;
   - a GOG installer (`setup_final_fantasy_vii_*.exe`);
   - the 1998 CD-ROM release, as `.cue`/`.bin`, cdrdao `.toc`/`.toc.bin`, Alcohol `.mds`/`.mdf` or `.iso`
     disc images, or folders copied from the discs. Picking one image finds the other discs in its
     folder, and a missing one is asked for; a complete set is assembled straight from the discs.
     Copied folders with no play discs still run the original `setup.exe`.
2. **Prepares a Proton prefix of its own**, made by
   [DroidDeck-Proton](https://github.com/Droid-Deck/DroidDeck-Proton).
   - It copies the game (3–4 GB) into the prefix and uses the copy (`C:\FINAL FANTASY VII`), so the
     original game files are never changed. The copy is part of the prefix, so uninstalling removes it.
   - No other prefix is touched, including the one Steam made for FF7, so vanilla FF7 from Steam keeps
     working as before.
   - If DroidDeck-Proton isn't your default Proton, 7thDroid sets it for its own prefix only, the same
     way picking a game's Proton in the DroidDeck app does.
   - It makes Wine prefer the `dinput.dll` in the game folder, which is 7thDroid's mod loader while
     the game runs with mods (see [LOADER.md](LOADER.md)).
3. **Sets up `C:\7thDroid`** in that prefix with the controls presets bundled with 7thDroid, then points its
   settings at your game. No .NET runtime is needed.
4. **Installs FFNx** into the game folder, from the copy bundled in the AppImage, so it needs no
   network. If that fails, the game is still installed, and setup and **Play** try again.
5. **For a Steam copy of FF7, adds 7thDroid to Steam** as a non-Steam game. A game played from that
   entry has Steam's overlay and achievements. If Steam is running during the install, add it later
   with **Manage > Add to Steam**.

Installers run with the FEX settings DroidDeck uses for .NET programs, including full x87 precision.
Without that, the GOG installer stops with "File not fpund". 7thDroid passes these settings through
`droiddeck-proton-run --verb run`, so your FEX preset in the DroidDeck app doesn't override them. Your
preset is left unchanged, and it still applies when you play.

### Updating and uninstalling

To update 7thDroid itself, update the tile from the Desktop page when a new release is out; your
install is kept. Then run **Manage > Update or repair** once. Steam's **7thDroid** entry needs no
update of its own: it opens the tile.

An install made by 7thDroid 0.2.0 or earlier, which used 7th Heaven itself, is brought along the first time the new
version opens. Your mods, profiles and settings move from `C:\7th Heaven` to `C:\7thDroid`, and Steam's
**7th Heaven** entry becomes **7thDroid**.

Uninstalling removes 7thDroid's prefix (the workshop, the mods, the FF7 saves made with it, and the game
copy), its Steam entry and its downloads. Your original FF7 game files are never touched. It offers to
back up first, and its backups are kept.

## Moving around

The header holds the tabs: Play, Downloads, Manage, Settings and Logs. When they do not fit the window
(portrait, say) they collapse into one pill that names the current tab; tap it, or press up from the
top of a page and then **A**, to open the list of tabs with a check on the current one. **LB/RB** switch
tabs either way. Touch works throughout: drag anywhere on a page to scroll it (a flick
keeps it coasting; touch it to stop) and tap a row to open it. While the scrollbar shows, for about two
seconds after a page moved, drag its handle to cross a long page quickly; anywhere close to it will do. With a controller, the D-pad or left
stick moves between items, **A** selects, **B** cancels or goes back, **LB/RB** or **L2/R2** switch
tabs, and the right stick scrolls, faster the longer it is held all the way over: twice as fast after two
seconds, up to eight times after eight. **Quit** or **B** on the Play tab asks before exiting.
While FINAL FANTASY VII runs the controller belongs to the game: 7thDroid ignores it until the game has
exited and every button and stick is released. The window follows the session's shape, landscape or
portrait, at any resolution.

A resting finger stops a coasting page only if DroidDeck passes the touch on at once. Under DroidDeck's
in-game menu > Controller > Mouse and touch, set **Touch and hold** to **Hold left button**; with
**Right click** (the default) a touch is held back until the finger moves, lifts or turns into a
right-click, so only a tap or a drag stops the page.

Controller navigation is the same every time:

- Up and down move one row; left and right move between the controls side by side on a row. At the
  first or last item the selection stays put, and the page scrolls to its top or bottom.
- A page opened for the first time selects its first control. Coming back to a page, a tab or a list
  selects the item you left, at the same scroll position, until the app closes.
- **B** and the **← Back** button return to the page you came from: a catalog page opened from an
  installed mod goes back to that mod, and one opened from Catalogs goes back to Catalogs. A link that
  lands on a tab, like **View downloads**, goes back too. Switching tabs starts over at that tab: from there
  **B** goes to the Play tab, and on the Play tab it asks before exiting.
- Tapping the 7thDroid icon at the top left goes straight to the Play tab from any page. It does nothing
  while an install or another task runs.
- Closing a choice list returns to the row that opened it, with the page where it was.
- After the right stick scrolls the selection away, the next D-pad press selects the first item on
  screen going down, or the last going up, without moving the page.
- The blue selection outline shows while you use the controller and hides after a touch; the first
  press after a touch only brings it back.

### Text entry and the keyboard

Press **A** on a text field, or tap it, to open 7thDroid's own keyboard at the bottom of the window:
a dark, Steam-style QWERTY layout. The page shrinks so the field stays in view. With the controller,
the D-pad or left stick moves the highlight, **A** types the highlighted key, **X** is Backspace,
**Y** is Space, **R2** is Enter (it submits the field and closes the keyboard), **L3** switches
Caps lock, **LB**/**RB** move the text cursor, and **B** closes the keyboard without submitting.
Hold **L2** while typing for uppercase letters and the shifted symbol on a number or punctuation key;
the keyboard's own **Shift** key does the same for one character, and **Caps** keeps it on for letters.

Every key also works by touch, and Backspace and the arrow keys repeat while held. A key lights up
only while it is held down. The controller's highlight hides after a touch, and the first controller
press after that only brings it back. Each text field
has a small **✕** at its right end, shown only while it has text; tap it to clear the field. The
D-pad never opens the keyboard, so moving past a field leaves it as it is.

## First run

The first time 7thDroid opens it shows **Set up 7thDroid**, a three-step checklist:

1. **FINAL FANTASY VII** — choose your copy or the 1998 discs. This is the only step that blocks
   everything else.
2. **FFNx** — installed with the game, from the copy bundled in the AppImage, so this step is normally
   done already. It has a button only when FFNx is missing or couldn't be installed. The page names
   the bundled version.
3. **Steam shortcut** — optional. It adds 7thDroid to Steam's library; **Not now** skips it and can
   be undone with **Manage > Add to Steam**.

The mod catalogs are not a step: they download by themselves once the game is installed (see
[Catalogs](#catalogs)), so setup finishes with the network off.

The page resumes at the first unfinished step after the app is closed. **Later** leaves setup without
blocking Play and puts a **Finish setup** row on the Play tab. The game and FFNx steps can be
cancelled like any other install.

## Play

**Play with mods** starts FINAL FANTASY VII with the current profile through 7thDroid's own mod loader,
a single `dinput.dll` (see [LOADER.md](LOADER.md)): 7thDroid writes the profile, copies the DLL beside
FF7, writes `FFNx.toml` for this launch (including the active mods' FFNx settings), starts the game, and removes all of that again when the
game exits. A mod that needs .NET code can't run on it, and Play says so. **Play without mods** starts
FF7 without a loader or any mod, and leaves the profile as it is. The game covers the app with its own
window, and the app comes back when the game exits.

Saves made in a game played from 7thDroid are kept in 7thDroid's prefix, separate from vanilla FF7
started from Steam.

### In-game shortcuts

These work in every game started from 7thDroid, and all of them are off when the game starts. On a
controller, press **L3** first, then the button while the game waits for it.

| | Controller | Keyboard |
|---|---|---|
| Game speed up or down, 1× at a time, up to 10× | L3, then R1 or L1 | CTRL+↑ or CTRL+↓ |
| Speed change on or off | L3, then L2 or R2 | CTRL+← or CTRL+→ |
| Random battles on or off | L3, then ○ | CTRL+B |
| Auto-attack on or off | L3, then △ | CTRL+A |
| Skip movies | L3, then □ | CTRL+S |
| Soft reset | L3, then Select+Start | CTRL+R |

The speed applies to fields, battles, the world map and minigames. Movies and menus always run at normal speed.
How fast the game really gets depends on the device: at 60 FPS, 2× means drawing 120 frames a second.

### Game preparation

Before the game starts, 7thDroid does what 7th Heaven's first Play does:

- It creates `direct/*` and `mods/Textures`.
- It applies the 4 GB patch, keeping the original as `<exe>.7thdroid-bak`.
- It copies the selected controls preset to `ff7input.cfg`. A different file that was already there is
  kept once as `ff7input.cfg.7thdroid-bak`.
- For the 2026 Steam and GOG releases, it copies the game's executables from `ff7/resources/ff7_1.02`
  into `ff7/workingdir`, and any movies the 2026 release keeps under `data/lang-*/movies`.
- Steam copies get `steam_appid.txt` (3837340 for the 2026 release, 39140 for the 2013 one).
- A 1998 install gets the game's paths, graphics driver, sound and volume registry values, and its
  known 1.02 disc check patched to pass, so it does not need a disc. A labelled `FF7DISC1` drive
  remains as a fallback for an executable 7thDroid does not recognise.
- FFNx's own `hext` folder is deleted from the game folder at every start, as 7th Heaven does. Its
  patches target the stock game code and would overwrite mods that move it, such as Enhanced Stock
  UI's battle view.

This writes into the game folder, as 7th Heaven does on Windows; the game folder is 7thDroid's copy, so
Steam's, GOG's or another launcher's folder is never changed. Disc folders you supply are never written
to either: 7thDroid maps them as CD drives through small folders of links under
`~/.local/share/7thdroid/cd/`.

### The 1998 release

The installer assembles a 1998 game from images (`.cue`/`.bin`, cdrdao `.toc`/`.toc.bin`, Alcohol
`.mds`/`.mdf` or `.iso`) or copied folders of the Install Disc and play discs, movies included, and
always into 7thDroid's prefix (`C:\FINAL FANTASY VII`), like the other releases. Picking one image is
enough: the other discs in its folder are found, and a missing one is asked for. The stock executables
are kept in `7H2.0-BACKUP`, and 7thDroid turns them into the 1.02 English `ff7.exe` and `FF7Config.exe`
with small binary diffs (`assets/patches`; see [BUILDING.md](BUILDING.md#the-1998-patch-diffs)). A diff
applies only to the exact original file it was made from and is checked afterwards, so a modified or
unknown executable is left as it is. French, German and Spanish discs are converted to English file
names, so the English executable and mods work with them. The patch table knows the English (US and
Europe), French, German and Spanish originals. The mod loader itself also runs the 1.02 French, German
and Spanish executables, for a game folder that already has one.

### Steam achievements

For Steam copies only: start **7thDroid** from Steam's library and play from there. FFNx's Steam
Compatibility is turned on and FF7's Steam app (39140 or 3837340) is passed to the Steam API, so the
overlay and achievements work, and the game's window comes to the front of 7thDroid's by itself. The
7thDroid tile on DroidDeck's Desktop page is outside Steam, so games started from it have neither.
Steam Cloud doesn't sync these saves, because they're kept in 7thDroid's prefix.

The entry opens the 7thDroid tile you opened most recently, which matters only with more than one (a
release and a Canary, say). If that tile has been removed, it opens another one.

### Installed mods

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

### Profiles

**Profiles** lists the profiles, marks the current one, and lets you switch, create an empty profile
and delete a profile. Play loads the current one. The current profile can't be deleted.

### Catalogs

**Catalogs** starts with the search field, with a funnel (**Filter**) and a sort button beside it, then
**Subscriptions**, which adds and removes catalogs and has **Refresh all catalogs**. Then comes the
list of mods, which shows the first sixty at once and adds the rest by itself.

The mods' preview pictures are downloaded in the background too and kept on the device, so a mod's page
shows its picture at once, also offline. Pictures that no catalog or installed mod uses any more are
deleted after a refresh.

When a catalog has newer versions of your mods, 7thDroid says so in a short message at the bottom of the
window, each time it starts and when a refresh finds another one. The Downloads tab lists them with
**Update** for each and **Update all**, and **Installed mods** on the Play tab shows how many there are and
which mods they are for; **Update** on a mod's page there, or on its catalog page, downloads it too. The **Updates** setting on a mod's
catalog page changes this for that mod: **Install automatically** downloads the update without asking,
and **Ignore updates** never mentions it.

The catalogs refresh in the background: when 7thDroid opens, if they were last fetched over a day ago
or the last try failed, after an install or a restore, and when you add a catalog. You can keep using
7thDroid and play while they do. A catalog that can't be reached keeps its last good copy, and the
Catalogs page says which one failed. With nothing downloaded yet, the page offers **Try again**.

The list follows the search as you type, after a short pause; the ✕ in the field clears it and shows
every mod again. Search matches names, authors, tags, categories and languages. The funnel opens
**Filter**, which narrows by category, game language, installed state or update available, and turns
blue while a filter is on; the sort button opens **Sort**, which orders by name, author, release date,
category or size, ascending or descending, and its arrow shows the direction.
A mod's page puts its preview (animated previews play) beside a summary, any requirement
warnings and **Install**/**Update**; then come its description, release notes, details and links.
**Install**/**Update** adds the mod to the download queue and stays on the page, where the button
becomes **Queued · View downloads** and then shows the progress. When the mod needs other mods that
are in a catalog but not installed, **Install with required mods** queues those first and then the
mod; a requirement that is in no catalog stays a warning. Downloads come from HTTP or Google Drive
links; Mega links are not supported yet.

### Downloads

The **Downloads** tab lists the queue, one mod at a time in the order shown. Each item shows its
version, what it is doing and, while it downloads, a progress bar with the download speed.

Under the queue, **Available updates** lists the mods with a newer version in a catalog. **Update** queues
one, **Update all** every one of them, and **Details** opens the mod's catalog page. An update without a
direct download link only has **Details**.

| State | Buttons |
| --- | --- |
| Queued | **Pause**, **Cancel**, **▲**/**▼** |
| Downloading | **Pause**, **Cancel** |
| Installing | none: the install step is short and cannot be interrupted |
| Paused | **Resume**, **Cancel**, **▲**/**▼** |
| Failed | **Retry**, **Clear** |
| Cancelled | **Retry**, **Clear** |
| Installed | none; **Clear finished** removes these and cancelled items |

**Pause** keeps the partly downloaded file and **Resume** carries on from where it stopped; **Cancel**
deletes the file; **Retry** after a failure resumes from the file, after a cancel it starts again.
**▲**/**▼** only set which mod goes first; they never refuse a move because of requirements. The queue
is saved, so it survives closing the app: a download that was running is paused when the app comes
back, and queued items carry on. Quitting pauses the running download and continues it next time.
Installed and cancelled items leave the list when the app closes; failed ones stay until you retry or
clear them. An automatic update you cancelled is not started again by itself; the mod's next version is.

Mods are checked for missing requirements when they are installed and when you press **Play with
mods**, never when you reorder the queue. While mods are queued, downloading or installing, the
installer, **Restore a backup** and **Uninstall** wait; paused, failed and finished items do not hold anything up. Importing a mod waits
only while a mod is being installed.

Mods that are still downloading do not stop you from playing. **Play with mods** asks first when
downloads are queued or running (**Play anyway**, **Pause downloads and play** or **Cancel**) and also
lists active mods whose required mods are missing, inactive, outside the allowed versions or in
conflict; none of this blocks the game. While a mod is being installed, **Play with mods** asks you to
try again in a moment. **Play without mods** never asks.

Installed mods land in the library as `<ModID>_<Name>_<Version>.iro` or a folder and get a profile
entry. Local `.iro`, `.zip`, `.7z` and folder mods can be installed too. Updates use a catalog `.irop`
patch when one is available and fall back to the full version; each mod's update policy (**Updates** on
its catalog page) can be Notify, Install automatically, or Ignore. An interrupted or unreadable
download leaves the library unchanged. A catalog's `DownloadSize` is only a hint (catalogs often leave
it stale), so the downloaded archive is what gets verified.

## Long operations

Every task, a game launch included, shows its log as it is written, with the steps in bold. (The long launch
details are only in the saved log.) Scroll up to
read back; scroll to the end to follow it again. An install or update also has a **Cancel installation**
button; **B** and Escape ask the same question. **Stop** ends the task and the programs it started. Partial files from that attempt are
removed, and a first install also removes the prefix it made. An earlier install is left as it was, so
the next install starts from a clean state.

## Manage

- **Update or repair** runs the installer again over the install, refreshing 7thDroid's files and
  settings. A game already in the prefix is kept as it is; uninstall first to replace it, including to
  assemble the 1998 discs from scratch. It also reinstalls the FFNx bundled in the AppImage when the
  game folder's FFNx is missing, older than 1.25, or a different build (for example one
  from another FFNx release). The same check runs before a launch.
  FFNx is never downloaded: the bundled copy works offline. Installing FFNx leaves its own default
  `FFNx.toml`; 7thDroid's settings are written into it at the next launch.
- **Add to Steam** adds 7thDroid to Steam's library (Steam copies of FF7). DroidDeck can run two Steam
  clients, an arm64 one and an x86_64 one, each with its own library. 7thDroid is added to every client
  that has been signed in once, so it is there whichever one DroidDeck uses. Uninstalling removes it from
  both.
- **Back up**, **Restore a backup** and **Uninstall** (see [Backups](#backups) and
  [Updating and uninstalling](#updating-and-uninstalling)).

### Backups

**Back up** saves your FF7 saves, settings, profiles, controls presets, and, if you
want, your mods, as one `.tar` file in Android's Documents folder (`Documents/7thDroid Backups`). That
folder outlives uninstalling 7thDroid and reinstalling DroidDeck, and you can copy it to a PC.

- 7thDroid also offers a backup before **Update or repair** and before uninstalling, and offers to
  restore one after a fresh install.
- **Restore a backup** puts everything back into the current install, keeping its game and mod-library
  locations. Saves from a different FF7 release are left out unless you ask for them, since they don't
  always carry over.
- Each backup is read back right after it is saved, and again before a restore changes anything, so a
  damaged or incomplete one (from a full card, say) is caught instead of half-restored.
- Backups are never deleted automatically; remove old ones in Android's Documents folder.

## Settings

| Section | |
|---|---|
| General | Activate newly installed mods, import mods copied into the library, warn when a mod contains code, auto sort, auto update, ignore compatibility restrictions, the game language (2026 Steam, GOG and Windows Store releases), and the theme (dark or light). |
| Controls | Analog controls (on by default), auto run, inverting the camera (with analog controls only), and **Key bindings**. |
| Graphics | Internal resolution, aspect ratio, antialiasing, vertical uncrop, anisotropic filtering, advanced lighting, NTSC-J gamut and field text box sizing. |
| Debug | 7thDroid version in the header (shown by default in a Canary build only), and **Detailed logs** for problem reports. |

FINAL FANTASY VII always runs in a window on the primary display, whatever a mod asks for, so there is no
display, window mode or resolution setting. The window
has the picture's shape, set by the aspect ratio setting (4:3, 16:9 or 16:10), and is as large as fits the
screen DroidDeck gives the game, which is DroidDeck's session resolution; "Stretch to fill" uses the whole
screen. A window is the one mode DroidDeck leaves alone, so a portrait session shows the picture at its own
shape instead of stretched over the screen. To change how sharp the picture is, change the resolution in
DroidDeck's session settings; the game follows it at the next launch. The game always uses
Vulkan. For an FPS counter and performance figures, use DroidDeck's own. The launch log records the window
size and the screen size the game was given.

Turning auto-activation off, or leaving the code warning on, means a mod copied into the library is
listed but not enabled.

`FFNx.toml` is written from scratch just before each launch: FFNx's own default file, then the graphics,
controls and debug choices above, then the active mods' FFNx settings. Nothing is read back from the
previous file, so edits to it don't last, and a mod's setting never outlives the mod. The renderer is
always Vulkan, vertical sync is always off (DroidDeck decides how frames reach the screen), the speed
steps are fixed, and FFNx's own FPS, version and debug lines are always off, whatever a mod asks for.
FFNx's Steam Compatibility is on when the game is started under Steam and off otherwise. A 1998 install
also gets its music folder (`music/vgmstream`, used when it holds `.ogg` files).

**Reset settings to defaults**, at the bottom, asks first, then puts everything on the page back to how
7thDroid came and selects the default key bindings. Your mods and their options (including each mod's own
update setting), profiles, saves, catalogs, custom key bindings and the game language stay as they are.

**Key bindings** picks one of the controls presets and shows each action's keyboard key and controller
button. Tap an action, then press the new key or button, or pick one from a list. An input that another
action already used is cleared there. The built-in presets are never changed: your first edit saves a
**Custom** copy. FINAL FANTASY VII's controls file has no mouse buttons.

## Logs

**View logs** lists the runs 7thDroid has logs for, newest first, each with its date and time: installs
and other setup tasks (FFNx install, uninstall, backup, restore), launches and saved bundles. Each task
keeps its last three runs, including the one a failed run leaves behind. Each task's log starts with
**Task details**: the task, the 7thDroid and DroidDeck versions, the system, how 7thDroid was started, the
DroidDeck session, the free space and, for tasks that act on an install, the FF7 copy and prefix it started
from, followed by the Proton the prefix runs with. Pick a run to see its files
below the list, and tap a file to read it (a long file shows its last 1 MiB). A launch's log starts with
**Launch details**: the 7thDroid and DroidDeck versions, how 7thDroid was started (Steam, the desktop or an
app tile), the session's graphics driver and frame generation setting, the screen, Proton, the FF7 install,
the profile's active mods with their versions, the settings that differ from their defaults, the FFNx
version and the settings in the `FFNx.toml` the game got. The mods are numbered in load order, and
every 7thDroid setting is listed, with a mark on those changed from the default. The same facts are saved
as `launch-info.json`, which is for tools: it is in the saved bundle but not in this list.

A launch also lists the game's `FFNx.log`, `AppLoader.log` and loader log, and the small files of the
DroidDeck session it ran in (versions, graphics report, session log, events, and the start and end of
DroidDeck's `app.log`). The game overwrites its logs at every start, so 7thDroid copies them when a launch ends and
again before the next one starts, and keeps the last three launches' copies, as it keeps the last three
launch logs. The newest run also lists 7thDroid's log, which holds the output of this session's
tasks and the window's own messages. It is emptied each time the app starts. With **Detailed logs** on, the
app also writes `ui-trace.jsonl` beside it: one line for every page it shows and every press, with the
page, the selected control and the scroll position, so a report shows how you got to a problem. It is
started afresh with each session too.

**Clear logs** removes 7thDroid's own logs in one step, after a page that lists what goes and how much room
it takes: the task logs, the launch details, the game and DroidDeck logs 7thDroid kept for earlier
launches, and 7thDroid's log and UI trace. There is no way to clear a single run. The game's own logs,
DroidDeck's logs and the bundles you saved in `Documents/7thDroid Logs` stay where they are. Save logs first
if you want to keep what is there.

**Save logs** works before anything is installed. It gathers, in one `.zip` in
`Documents/7thDroid Logs`:

- DroidDeck's three newest session logs (desktop, Steam and app sessions alike), and its recent tool and
  store logs;
- 7thDroid's task logs (install, FFNx install, uninstall, backup, restore, Steam shortcut, launch and save
  logs; the last three runs of each), each launch's details, the
  game and DroidDeck files kept for the last three launches, its window's log and, with Detailed logs, its
  UI trace;
- the workshop's `settings.xml`;
- `FFNx.log`, `FFNx.toml`, `AppLoader.log` and the loader's `log.txt` from the game folder;
- an `info.txt` with the versions, the DroidDeck session and the setup (the same facts the task logs start with).

Every file goes through the same redaction as DroidDeck's own Share logs. It removes tokens, passwords,
Steam Guard codes, account names, emails, Steam IDs, device serials and network addresses, and leaves
out binary files. Still, look through it before you share it.

## Troubleshooting

To report a problem, choose **Save logs** on the **Logs** tab or on an error page, and attach the `.zip`
it saves in `Documents/7thDroid Logs`. For a problem in the game, turn on
**Settings > Debug > Detailed logs** and play again before you save the logs. Detailed logs add FFNx's
movie, music, sound, file and controller traces and its extra renderer start-up detail to `FFNx.log`, the
mod loader's log (`log.txt`, which lists the mods, every `hext` patch applied and every file redirected), the
whole environment and the game's full command to the launch log, and 7thDroid's UI trace (the pages and
presses of the session). They slow the game a little and make the logs larger, so turn them off again
afterwards.

- **The Steam entry doesn't start.** It is a Linux script. If Steam tries to run it with Proton, open
  its Properties → Compatibility and turn off the forced compatibility tool.
- **The Steam entry wasn't added.** Steam has to be closed while it is written. Choose
  **Manage > Add to Steam**, and 7thDroid asks you to close Steam. Both clients have to be closed.
- **FF7 says "Steam must be running".** Steam Compatibility was left on in `FFNx.toml`. Play once from
  7thDroid: it sets it to match how the game is started.
- **Achievements don't unlock.** They need a Steam copy of FF7, 7thDroid started from Steam's library,
  and Steam online.
- **"Could not find file '…\FFNx_steam_api.dll'" when launching the game.** The game folder has an FFNx
  older than 1.25. Run **Manage > Update or repair**, and 7thDroid replaces it with the bundled one.
- **FF7 does not start on DroidDeck 0.8.0.** The x86-64 DroidDeck-Proton build cannot start 32-bit
  FINAL FANTASY VII (FEX has no 32-bit Vulkan there, so the game exits in `bgfx::Dxgi::init`). 7thDroid
  picks the ARM64 build, installs it when only the x86-64 one is present, and switches an install made
  with the x86-64 build on the next Play.
- **Mods don't load.** Please report it, with the saved logs.
- **An earlier 7thDroid installed into Steam's FF7 prefix.** That prefix is left as it is. If vanilla
  FF7 misbehaves, delete `~/.local/share/Steam/steamapps/compatdata/39140` (or `3837340`) and Steam
  recreates it the next time the game starts.
- **Paths to DroidDeck's helpers changed.** Each one can be overridden: `DROIDDECK_BIN` (the folder with
  DroidDeck's helper scripts), `DROIDDECK_PROTON_RUN`, `DROIDDECK_PROTON_EXTRA`,
  `DROIDDECK_INNOEXTRACT`, `DROIDDECK_MSITOOLS`, `DROIDDECK_STEAM_SHORTCUTS` and `STEAM_ROOT`.
