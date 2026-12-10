# Building and testing 7thDroid

7thDroid is a set of Bash and Python files, and the release artifact is an AppImage that runs on
DroidDeck's own Python 3 and GTK 3. It bundles no Linux interpreter, libraries or programs. The only
binaries are the small `assets/timeout.exe` and the mod loader, which is built with Nix (see below) and
is not committed. `assets/7th-heaven/` holds 7th Heaven's controls presets, language files and variable
table (MS-PL; see the license there).

## Requirements

On the build machine:

- Linux with Bash and Python 3.
- `git`, so the build can stamp the source date.
- `curl`, for the pinned AppImage runtime.
- Network access: the build downloads the pinned AppImage runtime and FFNx's latest stable release.
- `mksquashfs` and `unsquashfs` from `squashfs-tools`.
- `p7zip` (`7z`) for the second unpacking check.
- A DroidDeck checkout for the test suite. It supplies the helper scripts that choose Proton and
  write Steam shortcuts; stubs replace running Wine and downloading DroidDeck-Proton.

The checkout's shell scripts must use LF line endings. A CRLF checkout builds an AppImage that
fails on the device with `$'\r': command not found`; normalize the files or build from a copy with
LF endings.

## Tests

From the repository root:

```bash
DROIDDECK_SRC=../DroidDeck bash tests/test_install.sh
DROIDDECK_SRC=../DroidDeck python3 -m unittest discover -s tests
```

The window tests need GTK 3 for Python and a display. Without them they are skipped. On a headless
machine:

```bash
DROIDDECK_SRC=../DroidDeck xvfb-run -a python3 -m unittest discover -s tests
```

`tests/test_ui_nav.py` drives the app's window in-process on a fixture profile, pressing controller
buttons and checking where the selection and the scroll position go: first visits, both ends of a
list, popups, page memory, the right stick and the reorder arrows. It takes a few seconds.

`tests/test_install.sh` is the end-to-end suite: it runs the installer, Play, backups, restores,
Steam entries, GOG paths and the 1998 assembly against fixture trees. The Python suites cover the
manager core, catalogs, downloads, the loader's profile, FFNx, the 1998 installer and its binary diffs, LGP
archives and disc readers.

The release workflow also lints the shell scripts:

```bash
shellcheck -x 7thdroid.sh packaging/AppRun tests/test_install.sh tests/stubs/droiddeck-proton-run tests/stubs/innoextract
shellcheck -s sh packaging/build-appimage.sh
```

## Layout of the source

The app is `lib/app.py`. It owns the tabs and starts `7thdroid.sh` tasks, which attach to its window
through `lib/ui.sh`, so their questions and progress appear in the same window. The script's task
options are only how the app and the tests drive it; there is no supported command line.

`lib/manager/` is the manager core: 7th Heaven's settings, library and profile writers, catalogs and
their cache, downloads, installation, `.iro` archives and `mod.xml`. It runs without a display;
`tests/test_manager.py`, `tests/test_install.py` and `tests/test_settings.py` cover it. The window is
`lib/ui_gtk.py`, on DroidDeck's own `python3` and GTK 3; `lib/ui.sh` talks to it one request at a time.
The mod loader's source is in `loader/` (see [LOADER.md](LOADER.md#layout-of-the-source)).

## The mod loader

The mod loader (`dinput.dll`, see [LOADER.md](LOADER.md)) is built with [Nix](https://nixos.org),
which pins the compiler (clang and lld) and the mingw-w64 import libraries, so no Windows toolchain
or Wine is needed. From the repository root:

```bash
nix build path:.              # result/dinput.dll (and its objdump listing)
nix flake check path:.        # builds the DLL, checks its shape, runs the host tests
nix develop path:.            # a shell with the tools, for `make -C loader ...`
```

`path:.` makes Nix read the working tree, including files git does not track yet. The build fails if
the DLL has no entry point, does not forward `DirectInputCreateA` to the system `dinput.dll`, or
imports anything but `KERNEL32.dll`.

The portable core is tested on Linux without Nix, with a C++20 compiler and Python 3:

```bash
make -C loader test OUT=/tmp/loader-build      # unit tests under ASan and UBSan
make -C loader iro-check OUT=/tmp/loader-build # compares the .iro reader with lib/manager/iro.py
```

Play looks for the loader DLL at `assets/loader/dinput.dll` (not in git; copy `result/dinput.dll` there for a source checkout), or at the
path in `SEVENTHDROID_LOADER_DLL`.

## The 1998 patch diffs

`assets/patches` holds the binary diffs that turn a 1998 disc's `ff7.exe` and `FF7Config.exe` into the
1.02 English files, and `manifest.json`, which lists each diff with the SHA-1 of the file it applies to and
of the file it makes. To add one, run the developer tool with your own copies of both files:

```bash
python3 tools/make_patch.py ORIGINAL TARGET ID "what it is"
```

It writes `assets/patches/ID-<name>.bd`, checks that applying the diff gives back TARGET exactly, and
updates the manifest. Neither file is stored.

## The AppImage

```bash
packaging/build-appimage.sh
```

This builds `dist/7thDroid-<version>-aarch64.AppImage` from `VERSION`. A pre-release version such
as `0.2.0-beta.1` produces `dist/7thDroid-Canary-<version>-aarch64.AppImage` instead, named
**7thDroid Canary** and with a red icon.

The script:

- fetches FFNx's latest stable release, verifies both FF7 assets' SHA-256, and extracts them into
  the git-ignored `assets/ffnx/` without `FFNx.pdb`;
- copies `7thdroid.sh`, `lib/`, `assets/`, `README.md`, `LICENSE` and `VERSION` into the AppDir;
- adds the mod loader as `assets/loader/dinput.dll`, from `LOADER_DLL`, else from `assets/loader/dinput.dll`,
  else built with `nix build path:.#dinput` (so Nix is needed unless one of the first two exists);
- checks that the image contains no hard links and no ELF programs of its own;
- builds a SquashFS image with fixed owner and timestamps, so the same sources and bundled FFNx
  give the same bytes;
- downloads the pinned `runtime-aarch64` from the AppImage type2-runtime release and verifies its
  SHA-256;
- unpacks the result with `unsquashfs`, checks the FFNx bundle and that no PDB is present, runs
  `7thdroid.sh --help`, parses every Python file, and tries a second unpack with 7-Zip.

`build/` and `dist/` are ignored by git. The script replaces both.

The icons are drawn in `packaging/icons/` (`7thdroid.svg`, and `7thdroid-canary.svg` for a
pre-release). The PNGs the build uses, `assets/7thdroid.png` and `packaging/7thdroid-canary.png`, are
committed, so a build needs no SVG renderer; after changing an SVG, run `packaging/icons/render.sh`
(needs Inkscape) and commit the new PNGs.

### FFNx in the AppImage

`packaging/fetch-ffnx.py` resolves `releases/latest` (GitHub excludes drafts and pre-releases; the
script asserts both), downloads `FFNx-FF7_1998` and `FFNx-Steam`, verifies the API's SHA-256 digest,
and writes `assets/ffnx/version.json` and `NOTICE.txt`. `FFNx.pdb` is left out: it is 160 MB of debug
symbols. The two variant drivers are the same bytes under different names, so SquashFS stores them
once; the image grows by about 20 MB, not 133 MB.

- `FFNX_TAG=1.25.2` pins a version (a reproducible build or a rollback). Without it, every build
  uses the newest stable release.
- `FFNX_DIR=/path/to/tree` uses an already-prepared bundle and skips the network. The directory must
  have both variant folders, `version.json` and `NOTICE.txt`.
- `FFNX_OFFLINE=1` reuses `assets/ffnx` without resolving latest. It fails if the tree is incomplete.

The build records the resolved tag in `assets/ffnx/version.json` (and `dist/FFNx-version.json`), and
the release notes name the bundled version. The runtime installer uses this copy first; the network
is only used for **Manage > Update FFNx** or when the bundle is absent.

### Testing the AppImage on a device

Copy the AppImage to the device, then in DroidDeck choose **Desktop > Add an app > AppImage** and
pick the file. The tile starts the app. DroidDeck unpacks the AppImage; no AppImage runtime support
is needed. For a quick check without a tile, use the source tree inside a DroidDeck session; the
AppImage is an ARM64 ELF, and DroidDeck's AppImage import is the supported way to run it.

## Releases

Pushing a tag `vX.Y.Z` that matches the `VERSION` file runs `.github/workflows/release.yml`: it runs
the tests, builds `7thDroid-X.Y.Z-aarch64.AppImage` with `packaging/build-appimage.sh` (7thDroid's
scripts in a SquashFS image behind the [AppImage type2 runtime](https://github.com/AppImage/type2-runtime)
for aarch64, pinned by its SHA-256), and publishes it as a release, which is what DroidDeck's
**Add an app > GitHub** installs. Without a way to push tags, run the workflow by hand on `master`
instead (**Actions > Release > Run workflow**): it does the same and creates the tag `v<VERSION>`
itself. A pull request only tests and builds; its AppImage is kept as the run's artifact.

For a testing pre-release, set `VERSION` on a branch to a SemVer pre-release (for example
`0.3.0-beta.1`) and run the workflow by hand on that branch. To test several feature or fix branches
together, build them on a `canary` branch: start it from `master`, merge each branch in, and commit the
pre-release `VERSION` on top, so the feature branches themselves never carry it. For the next beta,
rebuild `canary` the same way and raise the number. It publishes a pre-release, which DroidDeck's
**Add an app > GitHub** passes over while a normal release is among the 15 newest. Install it by
downloading the AppImage and adding it with **Desktop > Add an app > AppImage**. Delete old
pre-releases once the normal release is out. `master` only publishes normal releases.

A pre-release is built as `7thDroid-Canary-<version>-aarch64.AppImage`, named **7thDroid Canary** and
with a red icon (`packaging/7thdroid-canary.png`), so its tile is told apart from the release's. Both
tiles work on the same install.

Release notes: a normal release uses its `## [X.Y.Z]` section of `CHANGELOG.md` ([Keep a
Changelog](https://keepachangelog.com/) format), and the workflow stops if that section is missing. A
pre-release lists the commit subjects since the most recent earlier release, pre-release or normal,
leaving out merges and `VERSION` bumps. "Most recent" is by version number, not by history: each
pre-release is built on a rebuilt `canary` branch, so the previous one is usually not an ancestor.
`packaging/release-notes.py` writes the notes; title the `VERSION` commit `release: <version>` so it
is left out. Both kinds end with the bundled FFNx version.
