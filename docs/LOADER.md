# The mod loader

`dinput.dll` is 7thDroid's own mod loader for FINAL FANTASY VII. It is one 32-bit Windows DLL written
in C++ with no .NET and no C runtime; its only import is `KERNEL32.dll`. It reads a text profile that
7thDroid writes, so no .NET runtime is installed in the prefix and nothing of 7th Heaven's own loader is
needed.

## How Play uses it

The AppImage contains the DLL. `SEVENTHDROID_LOADER_DLL` names a different one; from a source checkout
Play looks for `assets/loader/dinput.dll`. Build the DLL as described in [BUILDING.md](BUILDING.md).

A mod that needs .NET code (`LoadAssembly` in its `mod.xml`) cannot run on this loader. Play refuses
to start with it active and names the mod and the file; the mod's page says so too. A mod that asks for
helper programs (`LoadPrograms`) still runs, with a warning, because 7thDroid does not start them.
Plugins (`LoadPlugin`) are ignored: the mod runs without them.

Before the game starts, Play copies `dinput.dll` into the game folder and writes `.7thdroid-profile`
next to it. The game runs with `WINEDLLOVERRIDES=dinput=n,b`, which makes Wine load the copy in the
game folder first. The DLL forwards `DirectInputCreateA` to the system `dinput.dll`, so the game's input
keeps working. After the game exits, Play removes both files, and warns when `AppLoader.log` does
not end its start-up with `startup complete` (the loader refused the executable or stopped early, so the
mods were not loaded) or reports skipped mods or failed libraries or patches.

## What it does

When the game starts, the loader:

1. Checks that the executable is a 1.02 build it knows (the word at `0x401004` and the bytes at
   `WinMain`): English, French, German or Spanish. `WinMain` sits at `0x67DB30` in the English build,
   `0x67DAD0` in the French and Spanish ones and `0x67DB00` in the German one. Any other executable,
   such as a 1.00 build or the 2013 re-release's, is left alone and the loader says why in
   `AppLoader.log`.
2. Hooks `WinMain` and, inside it, reads and deletes the profile.
3. Opens each mod and loads its native libraries (`LoadLibrary`), in mod order, before the patches.
4. Applies each mod's `hext` patches, last mod first, so the first mod's bytes win.
   Patched code stays writable, as with 7th Heaven, because some patches change it while the game runs.
5. Builds a table of the files the mods replace and hooks the file functions in `kernel32`, so that
   when the game opens a file a mod provides, it reads the mod's file instead. Archives are read in
   place, and directory listings include mod-only names.
6. Writes `startup complete: N mods` to `AppLoader.log` in the game folder.

A `.iro` archive that fails to open or has damaged data skips only that mod; the loader
logs it and carries on. When a file cannot be read from a mod, the game falls back to its own copy.

Conditions on folders (`ApplyTo` and the expressions behind them) are evaluated against the game's
memory when the game opens a file, as 7th Heaven does.

Which folders of a mod are active at all (`ActiveWhen`) is decided before the game starts, in
`lib/manager/runtime.py`. Conditions there can also ask for one of FFNx's settings as `ffnx_<key>`, for example
`ffnx_aspect_ratio = 2`, so Play writes `FFNx.toml` first.

## Logs

`AppLoader.log` in the game folder has the start-up lines and any problem found while loading. With
**Settings > Debug > Detailed logs** (or `--runtime-debug`), Play also asks for a detailed log (`log.txt` in
the game folder) that lists the mods, every `hext` patch applied and every file redirected.

## The profile file

`.7thdroid-profile` is UTF-8 with LF line ends. The first line is `7thdroid-profile 1`; every other
line is one record: a keyword, then fields separated by single tabs. In a field, `\t`, `\n`, `\r` and
`\\` stand for tab, line feed, carriage return and backslash; any other backslash sequence is an
error. A keyword or version the loader does not know is an error too, so a profile from a newer
7thDroid is never half understood.

```
log <path> <0|1>                   optional: debug log file, detailed flag
game <windows path>                the game folder
library <windows path>             the mod library (shown in the log only)
game-file <relative path>          repeated: a file in the game folder
monitor <windows path>             repeated: a game sub-folder searched first
mod <folder or .iro path>          repeated, in load order; the records below belong to it
  extra-folder <folder>            repeated
  conditional-folder <folder>      repeated; its `condition` records follow
    condition <apply-to|*> <expr>  repeated; `*` is the folder's own condition
  load-library <path>              repeated, already filtered to active folders
```

A condition expression is `and(e,...)`, `or(e,...)`, `not(e)` or `var(spec;values)`. Inside `var(...)`
a backslash makes the next character literal, which is how `( ) , ; \` appear in a spec or in values.
`and()` is true and `or()` is false.

If the profile is missing or invalid, the loader logs why and the game starts unmodified.

## Layout of the source

```
loader/core/         portable C++: profile, conditions, hext, .iro/LZMA/LZS readers, the file index,
                     start-up sequence. No Windows headers; tested on Linux.
loader/win/          the Windows layer: the DLL entry, the entry hook, the kernel32 file hooks and the
                     small runtime the DLL needs instead of a C library.
loader/tests/        host tests
loader/tools/        `iro_dump`, which `make iro-check` compares with `lib/manager/iro.py`
loader/third_party/  MinHook (BSD-2-Clause; see its `LICENSE.txt`)
```
