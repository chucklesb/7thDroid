# Files from 7th Heaven

These files are from [7th Heaven](https://github.com/tsunamods-codes/7th-Heaven) 4.6.1 and are
distributed under the Microsoft Public License (MS-PL); see `LICENSE.txt` beside this file.

7thDroid's stable build installs the resources into `C:\7th Heaven` in its prefix instead of running
7th Heaven's installer; the canary build still uses that installer.

- `Resources/Controls` holds 7th Heaven's controls presets.
- `Resources/Languages` holds 7th Heaven's language files, used by the 1998 release.
- `Resources/7thHeaven.var` is 7th Heaven's base table of game-memory variables. The native mod loader's
  profile builder uses it to resolve the variable names in mod conditions.
- `AppProxy.runtimeconfig.json`, `AppProxy.dll`, `SharpCompress.dll`, `AppWrapper.dll`,
  `AppLoader.dll` (used as `dinput.dll`), `nethost.dll` and
  `System.Runtime.Serialization.Formatters.dll` are the legacy loader's files. Only
  `SEVENTHDROID_LOADER=legacy` installs and loads them; the native loader needs none of them.

7thDroid does not include 7th Heaven's own programs, its updater, or its 1.02 English patch: that patch is
Square Enix content and is not redistributed. `assets/patches` holds 7thDroid's own diffs instead.
