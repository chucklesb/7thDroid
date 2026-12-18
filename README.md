# 7thDroid

> [!WARNING]
> **THIS SOFTWARE IS EXPERIMENTAL.** It is provided "as is", without warranty of any kind, express or
> implied. The authors and contributors accept no liability for any damage, data loss, lost saves or
> other problems arising from its use. It changes files on your device, downloads and runs third-party
> software (DroidDeck-Proton, FFNx and the mods you choose), and has had very little testing. Back up
> anything you care about first, and use it at your own risk. See the [license](LICENSE) for the full
> terms.
>
> 7thDroid is not affiliated with or endorsed by Square Enix, Valve, GOG, the Tsunamods / 7th Heaven
> team or the DroidDeck project.

A mod manager for FINAL FANTASY VII on [DroidDeck](https://github.com/Droid-Deck/DroidDeck), the Android app
that runs Steam and Windows games with Valve's ARM64 Proton and FEX.

7thDroid installs FF7 into a Proton prefix of its own, sets up [FFNx](https://github.com/julianxhokaxhiu/FFNx),
browses and installs [7th Heaven](https://github.com/tsunamods-codes/7th-Heaven) mods from their catalogs,
and plays the game with them. It loads mods with its own mod loader, a single `dinput.dll`, and uses 7th
Heaven's library, profile and settings formats, but it never installs or opens 7th Heaven itself. Your
original game files are never changed.

7thDroid was inspired by [7thDeck](https://github.com/dotaxis/7thDeck) (now deprecated in favour of
[MateriaForge](https://github.com/dotaxis/MateriaForge-rs)) and started in a fork of its repository, but it
is a separate program written for DroidDeck and shares no code with it.

## Requirements

- DroidDeck 0.6.9 or newer, with Steam set up (open it once and let it finish downloading). On
  DroidDeck 0.8.0, 7thDroid uses the ARM64 DroidDeck-Proton build; the x86-64 build cannot run FF7.
- DroidDeck-Proton. If it is missing, 7thDroid offers to install it (about 4 GB).
- A copy of FINAL FANTASY VII: the Steam 2013 or 2026 release, the GOG release (installed, or its
  installer), or the 1998 CD-ROM release as disc images or copied folders.

## Quick start

1. In DroidDeck, open **Desktop > Add an app > GitHub** and enter `chucklesb/7thDroid`. DroidDeck adds a
   **7thDroid** tile to the Desktop page.
2. Open the tile. The first-run setup asks for your copy of FF7 and installs it with FFNx. The mod
   catalogs download by themselves.
3. Install mods from **Play > Catalogs**, then choose **Play with mods**.

To update, update the tile from the Desktop page when a new release is out; your install is kept.

Mods that need .NET code (`LoadAssembly`), helper programs (`LoadPrograms`) or plugins (`LoadPlugin`)
are not supported. Play refuses a .NET mod, and runs a mod with helper programs or plugins without
them.

## Documentation

- [Using 7thDroid](docs/USING.md): installing, every page of the app, backups, logs and
  troubleshooting.
- [The mod loader](docs/LOADER.md): how mods are loaded into the game.
- [Building and testing](docs/BUILDING.md): tests, the AppImage and releases.

To report a problem, choose **Save logs** on the **Logs** tab or on an error page and attach the
`.zip` it saves in `Documents/7thDroid Logs`.

## License

GPL-3.0. See [LICENSE](LICENSE).

7thDroid bundles 7th Heaven's controls presets (`assets/controls/`), the Fort Condor textures
(`assets/game-data/Condor_Tran/`) and the variable table (`assets/variables/`), which are distributed
under the Microsoft Public License (MS-PL); see `assets/LICENSE-7TH-HEAVEN.txt` and `assets/README.md`.
They are a separate component and not part of 7thDroid's GPL-3.0 code.

7thDroid's icon combines two marks: its 7 is drawn after 7th Heaven's logo (MS-PL, see the license
above), and its D with the blue dot after DroidDeck's logo (GPL-3.0).

The AppImage also bundles FFNx, the FINAL FANTASY VII graphics and audio driver, under GPL-3.0 (the
same licence as 7thDroid). It is upstream's newest stable release built with the patches in
`packaging/ffnx/patches/`. FFNx's `COPYING.TXT` ships in each variant folder, and the AppImage's
`assets/ffnx/NOTICE.txt` names the upstream source tag and the patches. The bundled copies leave out
`FFNx.pdb`, the debug symbols; every other file is as built.
