// The profile file 7thDroid writes for the loader (see docs/LOADER.md for the format).
#pragma once

#include "base.h"
#include "cond.h"

namespace ld {

struct CondFolder {
  Str folder;
  // One condition per ApplyTo; the key `*` in the file is stored as an empty apply-to.
  Vec<Str> apply_to;
  Vec<u32> roots;  // indices into Profile::conds
};

struct ProfileMod {
  Str base;  // a folder, or an .iro file
  Vec<Str> extra_folders;
  Vec<CondFolder> conditionals;
  Vec<Str> libraries;
};

struct Profile {
  bool has_log = false;
  Str log_path;
  bool detailed = false;
  Str game;     // the game folder
  Str library;  // the mod library, for the log only
  Vec<Str> game_files;  // relative to `game`
  Vec<Str> monitors;
  Vec<ProfileMod> mods;
  Vec<Cond> conds;
};

// Parses the file's bytes. On failure returns false and sets ERROR to a line-numbered reason.
bool parse_profile(const u8* data, size_t size, Profile& out, Str& error);

}  // namespace ld
