# shellcheck shell=bash
# FINAL FANTASY VII from a path the user gives: an installed folder, a GOG installer, or the 1998 CD-ROM
# release as disc images or copied disc folders.
#
# manual_source sets SOURCE_KIND and, depending on it:
#   folder      GAME_DIR, GAME_EXE
#   gog-setup   GOG_SETUP (and GAME_DIR once unpacked)
#   cd          CD_DISCS (folders, disc 1 first)

FF7_CD_LABELS=(FF7DISC1 FF7DISC2 FF7DISC3)

is_iso() { [[ ${1,,} == *.iso ]]; }
is_image() {
  [[ ${1,,} == *.iso || ${1,,} == *.cue || ${1,,} == *.bin || ${1,,} == *.toc
     || ${1,,} == *.mds || ${1,,} == *.mdf ]]
}
is_exe() { [[ ${1,,} == *.exe ]]; }

# cd_scan PATHS... - find_discs over PATHS: CD_INSTALL, CD_PLAY and CD_MISSING. Returns 0 when the
# Install Disc and all three play discs are there.
cd_scan() {
  local json
  json=$(python "$LIB_DIR/manager/game_install.py" find "$@" 2>/dev/null) || return 1
  CD_INSTALL=$(printf '%s\n' "$json" | python -c 'import json,sys; print(json.load(sys.stdin).get("install") or "")' 2>/dev/null) || return 1
  mapfile -t CD_PLAY < <(printf '%s\n' "$json" | python -c 'import json,sys; [print(p) for p in json.load(sys.stdin).get("play", [])]' 2>/dev/null)
  mapfile -t CD_MISSING < <(printf '%s\n' "$json" | python -c 'import json,sys; [print(p) for p in json.load(sys.stdin).get("missing", [])]' 2>/dev/null)
  [ -n "$CD_INSTALL" ] && [ ${#CD_PLAY[@]} -gt 0 ] && [ ${#CD_MISSING[@]} -eq 0 ]
}

# try_cd_assemble PATHS... - detect the 1998 Install Disc and play discs and switch to the
# deterministic assembler. Returns 1 when the paths are not a complete disc set.
try_cd_assemble() {
  cd_scan "$@" || return 1
  SOURCE_KIND=cd-assemble
  return 0
}

# disc_name LABEL -> how a disc is named in a question.
disc_name() {
  case $1 in
    FF7INSTALL) printf 'the Install Disc' ;;
    FF7DISC*) printf 'Disc %s' "${1#FF7DISC}" ;;
    *) printf '%s' "$1" ;;
  esac
}

# ask_missing_discs ISOS_VAR DIRS... - ask for the discs cd_scan found missing and add the picked
# images to ISOS_VAR, scanning their folders too. Asks for nothing else; a --yes run has no one to
# ask and stops with the list.
ask_missing_discs() {
  local -n __isos=$1
  local dirs=("${@:2}") label names reply
  local picked=()
  while [ ${#CD_MISSING[@]} -gt 0 ]; do
    names=''
    for label in "${CD_MISSING[@]}"; do names+=${names:+, }$(disc_name "$label"); done
    [ "$ASSUME_YES" != 1 ] || die "The 1998 discs are incomplete: $names. Give all four with --source."
    can_ask
    ui_paths reply "Choose the missing 1998 disc image(s): $names" files \
      "Disc images | *.cue *.CUE *.bin *.BIN *.toc *.TOC *.mds *.MDS *.mdf *.MDF *.iso *.ISO"
    mapfile -t picked <<< "$reply"
    [ -n "${picked[0]:-}" ] || die "No disc image was given."
    __isos+=("${picked[@]}")
    cd_scan "${dirs[@]}" "${__isos[@]}" || true
  done
}

# The 1998 game lives in 7thDroid's own prefix, like every other release, so uninstalling takes it
# with the prefix and the next install starts from an empty folder.
default_1998_dir() { game_copy_dir "$DEDICATED"; }

# game_install_complete DIR - an assembled 1998 game with every file the installer needs. ff7.exe
# alone proves nothing: it is one of the first files a run copies.
game_install_complete() {
  [ -d "${1:-}" ] || return 1
  python "$LIB_DIR/manager/game_install.py" check --target "$1" >/dev/null 2>&1
}

assemble_1998() {
  local target=$1 args result resources disc
  step "Assembling FINAL FANTASY VII (1998)"
  info "Installing from the four PC discs into $target."
  resources="$(seventh_dir "${COMPATDATA:-$DEDICATED}")/Resources/Languages"
  if [ "$DRY_RUN" = 1 ]; then
    info "Would assemble the 1998 game from $CD_INSTALL and ${#CD_PLAY[@]} play disc(s)."
    GAME_DIR=$target GAME_EXE=$target/ff7.exe SOURCE_KIND=folder FF7_VERSION=Original98
    return 0
  fi
  # Assemble beside the target and move it into place only when it is complete. A cancelled or
  # killed run then cannot leave a half game that the next install takes for a finished one
  # (ff7.exe is copied first, so the old file alone proves nothing).
  ASSEMBLY_TARGET=$target ASSEMBLY_PART=$target.part
  [ -e "$target" ] && ASSEMBLY_TARGET_EXISTED=1 || ASSEMBLY_TARGET_EXISTED=0
  rm -rf -- "$ASSEMBLY_PART"
  args=(--target "$ASSEMBLY_PART" --install "$CD_INSTALL")
  for disc in "${CD_PLAY[@]}"; do args+=(--play "$disc"); done
  [ -d "$resources" ] && args+=(--resources "$resources")
  result=$(python "$LIB_DIR/manager/game_install.py" install "${args[@]}") \
    || die "Could not assemble the 1998 game. See $LOG_FILE."
  printf '%s\n' "$result" | python -c 'import json,sys
r=json.load(sys.stdin)
print("Assembled %d files and %d movies (%d required data files)." % (
    r["files"], len(r["movies"]), r["required"]))
print("Stock executables: " + r["backup"])'
  rm -rf -- "$target"
  mv -- "$ASSEMBLY_PART" "$target" || die "Could not move the assembled game to $target."
  ASSEMBLY_PART=''
  GAME_DIR=$target
  GAME_EXE=$target/ff7.exe
  SOURCE_KIND=folder
  FF7_VERSION=Original98
  ok "FINAL FANTASY VII (1998) assembled."
}

# apply_1998_patch GAME COMPATDATA - the 1.02 English executables from the diffs in assets/patches. A
# game assembled from discs has them already; a 1998 folder that was installed some other way gets
# them here. The originals go to 7H2.0-BACKUP.
apply_1998_patch() {
  local game=$1 compat=$2 resources result
  [ "$DRY_RUN" != 1 ] || return 0
  # The discs were assembled before 7th Heaven's translated Fort Condor graphics were there.
  resources="$(seventh_dir "$compat")/Resources/Languages"
  if [ -n "${CD_INSTALL:-}" ] && [ -d "$resources" ]; then
    python "$LIB_DIR/manager/game_install.py" condor --target "$game" --resources "$resources" >/dev/null \
      || warn "Could not add the English Fort Condor graphics."
  fi
  result=$(python "$LIB_DIR/manager/game_install.py" patch --target "$game") \
    || { warn "Could not apply the 1.02 English files."; return 0; }
  python3 -I -c '
import json, sys
r = json.loads(sys.argv[1])
if r["patched"]:
    print("Patched to 1.02: " + ", ".join(r["patched"]))
if r["unknown"]:
    print("Not a build 7thDroid has a 1.02 patch for, left as it is: " + ", ".join(r["unknown"]))
' "$result" | while IFS= read -r line; do info "$line"; done
}

# A folder holding a 1998 disc: its root has the installer, or a play disc's FF7 folder.
is_cd_install() {
  compgen -G "$1/[Ss][Ee][Tt][Uu][Pp].[Ee][Xx][Ee]" >/dev/null \
    || compgen -G "$1/[Ii][Nn][Ss][Tt][Aa][Ll][Ll].[Ee][Xx][Ee]" >/dev/null
}
is_cd_play() { compgen -G "$1/[Ff][Ff]7*/" >/dev/null; }
is_cd_folder() { is_cd_install "$1" || is_cd_play "$1"; }

# A play disc carries ff7/movies. Used to tell a folder of extracted discs from an installed
# 2026 game, whose ff7/ folder has workingdir but no movies.
is_cd_play_disc() {
  compgen -G "$1/[Ff][Ff]7/[Mm][Oo][Vv][Ii][Ee][Ss]" >/dev/null
}

# has_disc_children DIR - DIR holds an extracted Install Disc or play disc as a child folder.
has_disc_children() {
  local entry
  for entry in "$1"/*/; do
    [ -d "${entry%/}" ] || continue
    if is_cd_install "${entry%/}" || is_cd_play_disc "${entry%/}"; then return 0; fi
  done
  return 1
}

# pick_source ARRAY - the same choices as a typed path, with a file picker that starts in Downloads.
pick_source() {
  local -n __paths=$1
  local kind reply
  choose kind "Where is your copy of FINAL FANTASY VII?" \
    "An installed game folder (copied from a PC or another launcher)" \
    "A GOG installer (setup_final_fantasy_vii_....exe)" \
    "1998 CD-ROM disc images (.cue, .bin, .toc, .mds, .mdf or .iso)" \
    "Folders copied from the 1998 CD-ROMs"
  case $kind in
    0) ui_paths reply "Choose the folder that holds FF7's .exe" folder ;;
    1) ui_paths reply "Choose the GOG installer" file "GOG installer | *.exe *.EXE" ;;
    2) ui_paths reply "Choose a 1998 disc image; the other discs in its folder are found for you" files \
         "Disc images | *.cue *.CUE *.bin *.BIN *.toc *.TOC *.mds *.MDS *.mdf *.MDF *.iso *.ISO" ;;
    3) ui_paths reply "Choose the disc folders (select all discs)" folders ;;
  esac
  mapfile -t __paths <<< "$reply"
  [ -n "${__paths[0]:-}" ] || __paths=()
}

manual_source() {
  local paths=("$@") path exe isos=() dirs=()
  while [ ${#paths[@]} -eq 0 ]; do
    [ "$ASSUME_YES" != 1 ] || die "No installed copy of FINAL FANTASY VII was found. Give one with --source."
    can_ask
    pick_source paths
  done

  for path in "${paths[@]}"; do
    path=${path/#\~/$HOME}
    [ -e "$path" ] || die "$path does not exist."
    path=$(readlink -f "$path")
    if [ -d "$path" ]; then
      # The Install Disc has ff7.exe at its root too; its setup.exe tells it apart from an
      # installed game folder.
      if is_cd_install "$path"; then
        dirs+=("$path")
        continue
      fi
      local image entry
      if has_disc_children "$path"; then
        while IFS= read -r image; do isos+=("$image"); done < <(find "$path" -maxdepth 1 -type f \( -iname '*.iso' -o -iname '*.cue' -o -iname '*.bin' -o -iname '*.toc' -o -iname '*.mds' -o -iname '*.mdf' \) | sort)
        for entry in "$path"/*/; do
          [ -d "${entry%/}" ] || continue
          if is_cd_install "${entry%/}" || is_cd_play_disc "${entry%/}"; then
            dirs+=("${entry%/}")
          fi
        done
        continue
      fi
      if exe=$(find_game_exe "$path") && [ -n "$exe" ]; then
        SOURCE_KIND=folder GAME_EXE=$exe GAME_DIR=${exe%/*}
        return
      fi
      if is_cd_folder "$path"; then
        dirs+=("$path")
        continue
      fi
      while IFS= read -r image; do isos+=("$image"); done < <(find "$path" -maxdepth 1 -type f \( -iname '*.iso' -o -iname '*.cue' -o -iname '*.bin' -o -iname '*.toc' -o -iname '*.mds' -o -iname '*.mdf' \) | sort)
      [ ${#isos[@]} -gt 0 ] || die "$path has no FF7 executable, disc images or disc contents."
    elif is_image "$path"; then
      isos+=("$path")
    elif is_exe "$path"; then
      SOURCE_KIND=gog-setup GOG_SETUP=$path
      return
    else
      die "$path is not a folder, a disc image or an installer."
    fi
  done

  if [ ${#isos[@]} -gt 0 ] || [ ${#dirs[@]} -gt 0 ]; then
    if try_cd_assemble "${dirs[@]}" "${isos[@]}"; then
      return
    fi
    if [ ${#isos[@]} -gt 0 ] && { [ -n "$CD_INSTALL" ] || [ ${#CD_PLAY[@]} -gt 0 ]; }; then
      # One image was picked: ask only for the discs it did not bring along.
      ask_missing_discs isos "${dirs[@]}"
      try_cd_assemble "${dirs[@]}" "${isos[@]}" && return
      die "The 1998 disc images could not be assembled."
    fi
    if [ ${#isos[@]} -gt 0 ]; then
      # No FF7 disc label at all: an image 7thDroid cannot identify still goes through its installer.
      [ "$HAVE_7Z" = 1 ] || die "Unpacking .iso files needs DroidDeck's 7z ($MSITOOLS_DIR/7z). Extract the discs to folders and give those instead."
    fi
    local i=1 iso dest
    for iso in "${isos[@]}"; do
      dest=$DATA_DIR/cd/disc$i
      if [ -d "$dest" ] && [ "$(cat "$dest/.$APP_ID-source" 2>/dev/null)" = "$iso" ]; then
        info "Disc $i already unpacked."
      else
        info "Unpacking ${iso##*/} (disc $i)"
        DISC_UNPACK=$dest
        run rm -rf "$dest"
        run mkdir -p "$dest"
        if ! run sevenzip x -y -o"$dest" "$iso" >/dev/null; then
          remove_path "$DISC_UNPACK"; DISC_UNPACK=''
          die "Could not unpack $iso."
        fi
        [ "$DRY_RUN" = 1 ] || printf '%s\n' "$iso" > "$dest/.$APP_ID-source"
        DISC_UNPACK=''
      fi
      dirs+=("$dest")
      i=$((i + 1))
    done
  fi
  [ ${#dirs[@]} -le 3 ] || die "FF7 has three discs; ${#dirs[@]} were given."
  SOURCE_KIND=cd CD_DISCS=("${dirs[@]}")
}

# The GOG installer is InnoSetup: innoextract unpacks it without Wine, and so without the FEX x87
# problem. Running it is the fallback; that needs the prefix, so it happens in install_pending_game.
unpack_gog_setup() {
  local exe
  ask GAME_DIR "Folder to put the game in" "${GAME_DIR:-$HOME/Games/FINAL FANTASY VII}"
  [ -n "$GAME_DIR" ] || die "No folder given."
  GAME_DIR=${GAME_DIR/#\~/$HOME}
  if exe=$(find_game_exe "$GAME_DIR" 2>/dev/null) && [ -n "$exe" ]; then
    info "The game is already in $GAME_DIR."
    GAME_EXE=$exe
    SOURCE_KIND=folder
    return 0
  fi
  [ "$HAVE_INNOEXTRACT" = 1 ] || return 1
  local staging=$GAME_DIR.$APP_ID-unpack
  GOG_STAGING=$staging
  info "Unpacking ${GOG_SETUP##*/} with innoextract"
  run rm -rf "$staging"
  run mkdir -p "$staging"
  if ! run "$INNOEXTRACT" --gog --exclude-temp --silent --progress -d "$staging" "$GOG_SETUP"; then
    warn "innoextract could not unpack this installer; it will be run instead."
    run rm -rf "$staging"
    GOG_STAGING=''
    return 1
  fi
  if [ "$DRY_RUN" = 1 ]; then
    GOG_STAGING=''
    GAME_EXE=$GAME_DIR/FFVII.exe
  else
    move_unpacked_game "$staging" || return 1
    GOG_STAGING=''
  fi
  SOURCE_KIND=folder
  ok "Unpacked to $GAME_DIR"
}

# move_unpacked_game STAGING - innoextract strips {app}, so the game lands at the top of STAGING, while
# GOG's own support files (goggame-*.ico, webcache.zip) land in app/. Like DroidDeck's GOG store, the
# two are merged into GAME_DIR, and the folders for other Windows locations (tmp, ...) are left out.
move_unpacked_game() {
  local staging=$1 exe root entry
  exe=$(find_game_exe "$staging")
  if [ -z "$exe" ]; then
    warn "The unpacked files have no FF7 executable; the installer will be run instead."
    debug "Unpacked files:"$'\n'"$(cd "$staging" && find . -maxdepth 2 | sort | head -n 60)"
    debug "Installer contents:"$'\n'"$("$INNOEXTRACT" --list "$GOG_SETUP" 2>&1 | head -n 40)"
    rm -rf -- "$staging"
    return 1
  fi
  root=$staging
  [[ $exe == "$staging/app/"* ]] && root=$staging/app
  mkdir -p "$GAME_DIR" || die "Could not create $GAME_DIR."
  for entry in "$root"/* "$root"/.[!.]*; do
    [ -e "$entry" ] || continue
    if [ "$root" = "$staging" ]; then
      case ${entry##*/} in app|tmp|commonappdata|userappdata|localappdata) continue ;; esac
    fi
    rm -rf -- "${GAME_DIR:?}/${entry##*/}"
    mv -- "$entry" "$GAME_DIR/" || die "Could not move the game into $GAME_DIR."
  done
  if [ "$root" = "$staging" ] && [ -d "$staging/app" ]; then
    for entry in "$staging"/app/* "$staging"/app/.[!.]*; do
      [ -e "$entry" ] && [ ! -e "$GAME_DIR/${entry##*/}" ] && mv -- "$entry" "$GAME_DIR/"
    done
  fi
  rm -rf -- "$staging"
  GAME_EXE=$(find_game_exe "$GAME_DIR")
  [ -n "$GAME_EXE" ] || die "The game was unpacked, but no FF7 executable is in $GAME_DIR."
}

# Wine CD drives for the discs: d:, e:, f:, each with the label FF7 checks for.
map_cd_drives() {
  local compatdata=$1 i letters=(d e f) disc drive entry
  CD_DRIVES=()
  for i in "${!CD_DISCS[@]}"; do
    disc=${CD_DISCS[$i]}
    drive=$disc
    # A folder the user gave is never written to: the drive is a folder of links to its contents,
    # which can carry the label. Discs 7thDroid unpacked itself get the label directly.
    if [[ $disc != "$DATA_DIR/cd/"* ]]; then
      drive=$DATA_DIR/cd/drive$((i + 1))
      if [ "$DRY_RUN" != 1 ]; then
        rm -rf -- "$drive"
        mkdir -p "$drive"
        for entry in "$disc"/* "$disc"/.[!.]*; do
          [ -e "$entry" ] || continue
          case ${entry##*/} in .windows-label|.windows-serial) continue ;; esac
          ln -s "$entry" "$drive/${entry##*/}"
        done
      fi
      CD_DISCS[$i]=$drive
    fi
    run ln -sfn "$drive" "$compatdata/pfx/dosdevices/${letters[$i]}:"
    [ "$DRY_RUN" = 1 ] || {
      printf '%s\n' "${FF7_CD_LABELS[$i]}" > "$drive/.windows-label"
      printf '%s\n' "4400000$i" > "$drive/.windows-serial"
    }
    CD_DRIVES+=("${letters[$i]}:")
  done
}

# Runs whatever installer the source still needs, now that the prefix exists.
install_pending_game() {
  local compatdata=$1 setup
  case $SOURCE_KIND in
    gog-setup)
      info "Running the GOG installer. Accept the defaults, or install anywhere you like."
      fex_run "$compatdata" "$GOG_SETUP" /DIR="$(winpath "$GAME_DIR")" \
        || warn "The installer reported an error."
      ;;
    cd)
      setup=$(find -L "${CD_DISCS[0]}" -maxdepth 1 -type f \( -iname 'setup.exe' -o -iname 'install.exe' \) | head -n1)
      [ -n "$setup" ] || die "Disc 1 has no setup.exe."
      info "Running the CD installer from drive d:. Choose a full install if it asks."
      fex_run "$compatdata" "$setup" || warn "The installer reported an error."
      GAME_DIR=$compatdata/pfx/drive_c
      ;;
    *) return 0 ;;
  esac
  [ "$DRY_RUN" = 1 ] && { GAME_EXE=$GAME_DIR/FFVII.exe; return; }
  GAME_EXE=$(find_game_exe "$GAME_DIR")
  [ -n "$GAME_EXE" ] || die "The installer finished, but no FF7 executable was found in $GAME_DIR."
  GAME_DIR=${GAME_EXE%/*}
  ok "FINAL FANTASY VII installed at $GAME_DIR"
}

game_copy_dir() { printf '%s\n' "$1/pfx/drive_c/FINAL FANTASY VII"; }

# copy_game COMPATDATA - the game is always used from 7thDroid's prefix: 7th Heaven and FFNx write
# into the game folder, and Steam's, GOG's or another launcher's copy must never be changed. A game
# already in the prefix (an assembled 1998 install, say) is used as it is; one outside is copied once.
copy_game() {
  local compatdata=$1 dest need free size where
  dest=$(game_copy_dir "$compatdata")
  case $GAME_DIR in "$compatdata"/*) GAME_COPY=1; return 0 ;; esac
  COPY_DEST=$dest
  [ -e "$dest" ] && COPY_DEST_EXISTED=1 || COPY_DEST_EXISTED=0
  if [ -n "$(find_game_exe "$dest" 2>/dev/null)" ]; then
    info "Using the copy of the game already in 7thDroid's prefix."
    GAME_EXE=$(find_game_exe "$dest")
    GAME_DIR=$dest
    GAME_COPY=1
    return 0
  fi
  need=$(du -sk "$GAME_DIR" 2>/dev/null | cut -f1)
  size=$(human_size "${need:-0}")
  where=$compatdata
  while [ ! -d "$where" ] && [ "$where" != / ]; do where=$(dirname "$where"); done
  free=$(df -Pk "$where" 2>/dev/null | awk 'NR == 2 { print $4 }')
  if [ -n "$free" ] && [ "$free" -lt $((${need:-0} + 512 * 1024)) ]; then
    die "There isn't room for a $size copy next to 7thDroid's prefix. Free some space and try again."
  fi
  step "Copying FINAL FANTASY VII"
  info "$size to $dest. This takes a few minutes."
  if [ "$DRY_RUN" != 1 ]; then
    COPY_PART=$dest.part
    rm -rf -- "$COPY_PART"
    mkdir -p "$COPY_PART"
    cp -a -- "$GAME_DIR/." "$COPY_PART/" || { rm -rf -- "$COPY_PART"; COPY_PART=''; die "Copying the game to $dest failed."; }
    rm -rf -- "$dest"
    mv -- "$COPY_PART" "$dest" || die "Could not move the copied game to $dest."
    COPY_PART=''
  fi
  GAME_EXE=$dest/${GAME_EXE#"$GAME_DIR"/}
  GAME_DIR=$dest
  GAME_COPY=1
  ok "Copied the game into 7thDroid's prefix."
}
