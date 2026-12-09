# Files from 7th Heaven

These files are from [7th Heaven](https://github.com/tsunamods-codes/7th-Heaven) 4.6.1 and are
distributed under the Microsoft Public License (MS-PL); see `LICENSE.txt` beside this file.

7thDroid installs the resources into `C:\7thDroid` in its prefix instead of running 7th Heaven's
installer. An install from before the rename has them in `C:\7th Heaven`; 7thDroid moves that folder
on its next run.

- `Resources/Controls` holds 7th Heaven's controls presets.
- `Resources/Languages` holds 7th Heaven's language files, used by the 1998 release.
- `Resources/7thHeaven.var` is 7th Heaven's base table of game-memory variables. The profile builder
  uses it to resolve the variable names in mod conditions.

7thDroid does not include 7th Heaven's own programs, its updater, or its 1.02 English patch: that patch is
Square Enix content and is not redistributed. `assets/patches` holds 7thDroid's own diffs instead.
