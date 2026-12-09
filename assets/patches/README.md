# 1998 patch diffs

Binary diffs that turn the executables on a 1998 FINAL FANTASY VII disc into the 1.02 English
`ff7.exe` and `FF7Config.exe`. A diff contains only what differs between two builds; applying it needs the
user's own original file, so the patched files themselves are not distributed.

`manifest.json` lists every diff with the SHA-1 of the file it applies to (`from`) and of the file it
makes (`to`). `lib/manager/game_install.py` picks the entry whose `from` matches an executable in the
game folder, applies the diff (`lib/manager/binpatch.py`), and writes the result only if it has the `to`
hash. A file that matches no entry is left as it is.

| File | Original | Result |
|---|---|---|
| `ff7.exe` | English 1.00 (US and Europe discs), 5,820,416 bytes, SHA-1 `4eecaf14...` | English 1.02, SHA-1 `14182208...` |
| `ff7.exe` | French 1.00, 5,832,192 bytes, SHA-1 `478e219d...` | English 1.02 (the same file) |
| `ff7.exe` | German 1.00, 5,825,536 bytes, SHA-1 `37a1cd4c...` | English 1.02 (the same file) |
| `ff7.exe` | Spanish 1.00, 5,830,144 bytes, SHA-1 `7af5eeff...` | English 1.02 (the same file) |
| `FF7Config.exe` | English 1.00, SHA-1 `3f643aab...` | English 1.02, SHA-1 `9a04444d...` |
| `FF7Config.exe` | French 1.00, SHA-1 `5e48e136...` | English 1.02 (the same file) |
| `FF7Config.exe` | German 1.00, SHA-1 `a3816570...` | English 1.02 (the same file) |
| `FF7Config.exe` | Spanish 1.00, SHA-1 `041d0a92...` | English 1.02 (the same file) |

The result is the official 1.02 `ff7.exe` with the 4 GB flag set and the PE checksum filled in (the file
7th Heaven's patch folder carries); the game and the loader see the same code.

French, German and Spanish discs are converted to English file names and run the English executable, so
their entries lead to the English 1.02 files.

`tools/make_patch.py` adds an entry; see `docs/BUILDING.md`.
