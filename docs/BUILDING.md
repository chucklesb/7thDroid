# Building and testing 7thDroid

7thDroid is a set of Bash and Python files, and the release artifact is an AppImage that runs on
DroidDeck's own Python 3 and GTK 3. It bundles no Linux interpreter, libraries or programs. The only
binaries are the small `assets/timeout.exe` and the mod loader, which is built with Nix (see below) and
is not committed. `assets/controls/`, `assets/game-data/Condor_Tran/` and `assets/variables/` hold files from 7th Heaven
and other sources (MS-PL; see `assets/README.md` and `assets/LICENSE-7TH-HEAVEN.txt`).

## Requirements

On the build machine:

- Linux with Bash and Python 3.
- `git`, so the build can stamp the source date.
- `curl`, for the pinned AppImage runtime.
- Network access: the build downloads the pinned AppImage runtime. FFNx comes from the release
  workflow's artifact or a local folder (see "FFNx in the AppImage"); the build does not download it.
- `mksquashfs` and `unsquashfs` from `squashfs-tools`.
- `p7zip` (`7z`) for the second unpacking check.
- A DroidDeck checkout for the test suite. It supplies the helper scripts that choose Proton and
  write Steam shortcuts; stubs replace running Wine and downloading DroidDeck-Proton.

The checkout's shell scripts must use LF line endings. A CRLF checkout builds an AppImage that
fails on the device with `$'\r': command not found`; normalize the files or build from a copy with
LF endings.

With Nix, `nix develop path:.` provides all of these. To check that nothing comes from the host, run a
command with the host's environment left out, keeping only the variables it needs:

```bash
nix develop path:. --ignore-environment -k HOME -k FFNX_BUILD_DIR -c packaging/build-appimage.sh
nix develop path:. --ignore-environment -k HOME -k DROIDDECK_SRC -c bash tests/test_install.sh
```

## Tests

From the repository root:

```bash
DROIDDECK_SRC=../DroidDeck bash tests/test_install.sh
DROIDDECK_SRC=../DroidDeck python3 -m unittest discover -s tests
```

### What to run when

- **While working:** the unit tests (`python3 -m unittest discover -s tests`, about 35 seconds with the
  window tests).
- **Also the installer tests** when a change touches `7thdroid.sh`, `lib/*.sh`, the install, backup,
  uninstall or launch code, or the tests themselves (about 40 seconds on 16 cores, 75 on 4).
- **Everything else is CI's job:** a push to `master`, a pull request and a release run the lint, unit,
  installer and mod loader tests.

New tests should cover what could lose data, break an install or a launch, or leak something into the
logs. A UI bug fix does not need a permanent test of its own; check it on the device.

The window tests need GTK 3 for Python and run only under `xvfb-run`, so they never open windows on the
desktop; otherwise they are skipped. `nix develop path:.` gives a shell with GTK 3 for Python, `xvfb-run`
and `shellcheck`:

```bash
nix develop path:. -c sh -c 'DROIDDECK_SRC=../DroidDeck xvfb-run -a python3 -m unittest discover -s tests'
```

With GTK installed some other way:

```bash
DROIDDECK_SRC=../DroidDeck xvfb-run -a python3 -m unittest discover -s tests
```

`tests/test_ui_nav.py` drives the app's window in-process on a fixture profile, pressing controller
buttons. It smoke-tests navigation (d-pad, B, a popup, the on-screen keyboard) and covers what the
window must get right: pad input while the game runs, when Play is allowed, the download queue, Clear
logs and background catalog refreshes. Selection placement, scrolling and layout are checked on the
device. It takes about 15 seconds.

`tests/test_install.sh` is the end-to-end suite: it runs the installer, Play, backups, restores,
Steam entries, GOG paths and the 1998 assembly against fixture trees. Its sections are in
`tests/install/`, each with a fixture home of its own, so they run in parallel (about 40 seconds on
16 cores, 75 on 4). Run one at a time, or only some:

```bash
bash tests/test_install.sh --serial          # in order, output as it happens: for debugging
bash tests/test_install.sh --list            # the sections
bash tests/test_install.sh backup 'cancel'   # sections whose title matches
bash tests/test_install.sh -j 4              # four at a time
```

Run one suite at a time on a machine: a section starts a process named `steam`, which a second run
would see. The runner refuses to start while another is going.

The Python suites cover the manager core, catalogs, downloads, the loader's profile, FFNx, the 1998
installer and its binary diffs, LGP archives and disc readers.

The tests workflow (`.github/workflows/tests.yml`) runs every job in this Nix shell with the host's environment
left out. It also lints the shell scripts:

```bash
shellcheck -x 7thdroid.sh packaging/AppRun tests/test_install.sh tests/install/*.sh tests/stubs/droiddeck-proton-run tests/stubs/innoextract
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

Play looks for the loader DLL at `assets/loader/dinput.dll` (not in git; copy `result/dinput.dll` there for a source checkout, and again whenever `loader/` changes), or at the
path in `SEVENTHDROID_LOADER_DLL`. The AppImage build never uses that copy: it builds the loader itself.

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

- takes the patched FFNx build (`FFNX_BUILD_DIR`, `FFNX_DIR` or `FFNX_OFFLINE`, below) and extracts both
  FF7 variants into the git-ignored `assets/ffnx/` without `FFNx.pdb`;
- copies `7thdroid.sh`, `lib/`, `assets/`, `README.md`, `LICENSE` and `VERSION` into the AppDir;
- adds the mod loader as `assets/loader/dinput.dll`, built from `loader/` with `nix build path:.#dinput`
  every time, so Nix is needed unless `LOADER_DLL` names a DLL (the only override; a copy in
  `assets/loader/` is ignored, so the image cannot carry an outdated loader);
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

The AppImage bundles a patched FFNx: upstream's newest stable release plus the patches in
`packaging/ffnx/patches/` (the on-screen overlay is drawn in windowed mode too, which the portrait
window needs). No FFNx build is published anywhere else, and nothing is downloaded from upstream when
the AppImage is built or run.

The release workflow calls `.github/workflows/ffnx.yml` alongside the tests:

1. `packaging/fetch-ffnx.py --resolve` finds the newest stable upstream release (`releases/latest`,
   which excludes drafts and pre-releases; the tag must be `X.Y.Z`).
2. The workflow checks out that tag with its submodules and full history on a Windows runner and runs
   `packaging/ffnx/build.ps1`. It applies the patches (a patch that does not apply fails the build),
   builds with vcpkg and CMake, and writes `FFNx-FF7_1998-v<tag>.0.zip`, `FFNx-Steam-v<tag>.0.zip`,
   `build.json` and `SHA256SUMS`. The DLL's version is the plain `<tag>.0`, as in upstream's stable
   builds; the patched build is told apart by its hash and by `build.json`.
   It builds with the runner's newest MSVC toolset.
3. The built files are cached under a key made of upstream's resolved commit and the hash of
   `packaging/ffnx/`. When a run finds that key, it skips the checkout and the
   compile and only publishes the cached files as the artifact (the Windows runner still starts, which
   takes about a minute). The weekly and manual runs always build for real; a manual run has a
   "rebuild" option that can be turned off. A cache entry cannot be replaced, so a real build under an
   existing key leaves the stored files alone.
4. vcpkg's binary cache is a NuGet feed on the repository owner's GitHub Packages. The first run
   compiles every dependency and takes tens of minutes; later runs restore them.
5. The `build` job downloads that artifact and `packaging/build-appimage.sh` runs
   `packaging/fetch-ffnx.py --from-build`, which extracts both variants without `FFNx.pdb` (160 MB of
   debug symbols) and writes `assets/ffnx/version.json` and `NOTICE.txt`. The two drivers are the same
   bytes under different names, so SquashFS stores them once and the image grows by about 20 MB.

If the patches stop applying to a new upstream release, or it does not build, the workflow fails and
there is no fallback to an older or unpatched FFNx. `ffnx.yml` also runs weekly and on demand, so that
failure shows up before a release. To fix it, regenerate the patch against the new tag (and compare
upstream's `.github/workflows/main-*.yml` and `build.ps1` if the build itself changed).

`build-appimage.sh` takes its FFNx from one of:

- `FFNX_BUILD_DIR=/path` the output folder of `build.ps1` (what the workflow downloads).
- `FFNX_DIR=/path/to/tree` an already prepared bundle. The directory must have both variant folders,
  `version.json` (with `"patched": true`) and `NOTICE.txt`.
- `FFNX_OFFLINE=1` reuses `assets/ffnx` as it is. It fails if the tree is incomplete.

To build FFNx on a Windows PC, check out upstream at a stable tag with `git clone --recurse-submodules`
(vcpkg needs the full history) and run, with Visual Studio 2026 (C++ desktop workload) and Git installed:

    powershell -File packaging\ffnx\build.ps1 -Source C:\path\to\FFNx -OutDir C:\path\to\out

The script keeps vcpkg's downloads and cache in `.vcpkg-work` beside the output folder, registers
nothing user-wide, and stops FFNx's CMake from copying the build into any FF7 or FF8 install it finds.
Copy the output folder to the Linux machine and pass it as `FFNX_BUILD_DIR`.

The release notes name the bundled FFNx version and where its patches are.

### Testing the AppImage on a device

Copy the AppImage to the device, then in DroidDeck choose **Desktop > Add an app > AppImage** and
pick the file. The tile starts the app. DroidDeck unpacks the AppImage; no AppImage runtime support
is needed. For a quick check without a tile, use the source tree inside a DroidDeck session; the
AppImage is an ARM64 ELF, and DroidDeck's AppImage import is the supported way to run it.

## Releases

Pushing a tag `vX.Y.Z` that matches the `VERSION` file runs `.github/workflows/release.yml`: it runs
the tests (`.github/workflows/tests.yml`: lint, unit, installer and mod loader tests as parallel jobs), builds `7thDroid-X.Y.Z-aarch64.AppImage` with `packaging/build-appimage.sh` (7thDroid's
scripts in a SquashFS image behind the [AppImage type2 runtime](https://github.com/AppImage/type2-runtime)
for aarch64, pinned by its SHA-256), and publishes it as a release, which is what DroidDeck's
**Add an app > GitHub** installs. Without a way to push tags, run the workflow by hand on `master`
instead (**Actions > Release > Run workflow**): it does the same and creates the tag `v<VERSION>`
itself. A pull request only tests and builds; its AppImage is kept as the run's artifact. A push to
`master` runs the tests alone and publishes nothing.

For a testing pre-release, set `VERSION` on a branch to a SemVer pre-release (for example
`0.3.0-beta.1`) and run the workflow by hand on that branch. To test several feature or fix branches
together, build them on a `canary` branch: start it from `master`, merge each branch in, and commit the
pre-release `VERSION` on top, so the feature branches themselves never carry it. For the next beta,
rebuild `canary` the same way and raise the number. A canary build skips the tests when the same
content already passed on `master` or on that branch: the workflow looks for a marker saved after a
fully green run, keyed on a hash of the tracked files other than `VERSION` and `CHANGELOG.md` (and the
DroidDeck commit the installer tests read). Without a marker, or if the lookup fails, the tests run.
Tags, runs on `master` and pull requests always run them. It publishes a pre-release, which DroidDeck's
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
