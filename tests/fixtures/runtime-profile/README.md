# Runtime profile golden

`golden-folder-iro.txt` is the canonical text (`manager.runtime.canonical_text`) of a real
`.7thWrapperProfile` written by 7th Heaven 4.6.1 (the `cdff94e` stable release) with AppWrapper 4.6.1.0
on DroidDeck 0.7.1, decoded from the stream `GameLauncher.CreateRuntimeProfile` wrote. AppWrapper
deletes that file right after reading it, so it was captured from a scratch copy of 7th Heaven whose
`FF7Exe` pointed at a fake game folder. The fake `ff7_en.exe` was `C:\windows\system32\timeout.exe`, so
the loader never ran and the file stayed on disk.

The capture used a copy of 7th Heaven in `C:\7thdroid-m2-7h`, a scratch library in
`C:\7thdroid-m2-mods`, the fake game folder in `C:\7thdroid-m2-game`, and these settings paths:

- `LibraryLocation` = `C:\7thdroid-m2-mods`
- `FF7Exe` = `C:\7thdroid-m2-game\ff7_en.exe`
- `FF7InstalledVersion` = `Unknown` (so the exe-hash check is skipped for the timeout stub)
- `SelectedGameLanguage` = `en`

The profile is the `Default` one with two active mods, in this order:

1. **M2 Golden Folder** (folder mod): `ModFolder always` (active on English), `ModFolder optional`
   (inactive: `GoldenOption = 0`), one active `Conditional` folder with three per-file conditions
   (`And`, `Or`, nested `Not`/`RuntimeVar`), a `FFNxConfig` scalar flag with an option attribute, a
   `FFNxConfig` list flag, and one `Variable`.
2. **M2 Golden IRO** (`.iro` mod): no folders or conditionals, one `Variable`. Its `mod.xml` is
   read from inside the archive.

`settings.xml`, `library.xml`, `profile.xml` and `mods/` are the sanitized inputs used for the
capture. The test recreates the fake game folder from the golden's own `game_files`, builds the
profile with `manager.runtime` and compares `manager.runtime.canonical_text` of the result with
`golden-folder-iro.txt`.

Do not replace this file with output of the builder under test: its value is that 7th Heaven's own
manager decided it. Re-capture it if 7th Heaven's rules for building the profile change.
