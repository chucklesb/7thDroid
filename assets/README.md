# Bundled data

- `controls/` holds the six controls presets (`*.cfg`). They are from
  [7th Heaven](https://github.com/tsunamods-codes/7th-Heaven) 4.6.1.
- `game-data/Condor_Tran/` holds the two English Fort Condor palette textures (`ehelp_pal.tga`,
  `ehelp1_pal.tga`). They are from 7th Heaven 4.6.1 and are added to `condor.lgp` when a French, German
  or Spanish install is converted to English. They are read from here and not copied into the prefix.
- `variables/variables.json` is the table of friendly names for game-memory variables that the profile
  builder uses to resolve the names in mod conditions. The names and the selection of entries are from
  7th Heaven. The addresses and bit masks are FF7's memory layout, documented by these sources, which
  the file lists in its `sources` field:
  - [7th Heaven](https://github.com/tsunamods-codes/7th-Heaven): the table and its variable names.
  - [Qhimm wiki](https://wiki.ffrtt.ru/): FF7's savemap and memory-address documentation.
  - [FFNx](https://github.com/julianxhokaxhiu/FFNx): documents some of the addresses, for example
    `0xCC15D0`, the current field id, in `src/ff7_data.h`.

The files from 7th Heaven are distributed under the Microsoft Public License (MS-PL), whose text is in
`LICENSE-7TH-HEAVEN.txt`. That notice covers the controls presets, the Condor_Tran textures and the
variable table. They are a separate component and not part of 7thDroid's GPL-3.0 code.

The rest of this folder is 7thDroid's own: `patches/` (see its README), `loader/`, `ffnx/`,
`settings.xml.in`, `WARNING.txt`, `timeout.exe` and the icon.
