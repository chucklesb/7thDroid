// The override index: which mod file stands in for which game file.
//
// Built once from the profile, queried on every game-file open. Folder mods contribute files on
// disk, `.iro` mods contribute archive entries. See LOADER-SPECIFICATION.md section 4.
#pragma once

#include "base.h"
#include "cond.h"
#include "env.h"
#include "fs.h"
#include "iro.h"
#include "profile.h"

namespace ld {

struct Candidate {
  u32 next = StrIndex::npos;   // the next candidate for the same key
  u32 mod = 0;
  i32 archive = -1;            // index into Vfs archives, or -1 for a file on disk
  u32 entry = 0;               // archive entry
  u32 cfolder = StrIndex::npos;  // index into the conditional-folder table, or none
  Str file;                    // path inside the mod (folder mod: below its base), original case
  u64 size = 0;                // size on disk, or stored size for an archive entry
};

// Where a requested game path ends up.
struct Resolution {
  enum Kind { None, File, Entry } kind = None;
  Str key;             // the key that matched
  Str real_path;       // File: the mod's file
  const Candidate* candidate = nullptr;
  Str make_dir;        // when set, the caller creates this directory and passes the open through
  bool game_path = false;  // the path is inside the game folder (mapped or not)
};

// A mod's archive entry opened for the game: it answers reads like a file would.
class EntryStream {
 public:
  u64 size() const { return size_; }

 private:
  friend class Vfs;
  enum Mode { Stored, Cached, Spilled } mode_ = Stored;
  u64 size_ = 0;
  IroArchive* archive_ = nullptr;
  u32 entry_ = 0;
  void* cache_ = nullptr;  // Cached: the shared decoded buffer
  FileHandle* spill_ = nullptr;
  Str spill_path_;
};

struct VfsOptions {
  Str spill_dir;                  // where entries too large for the cache are decoded to
  u64 cache_limit = 32u << 20;    // bytes of decoded data kept for compressed entries
};

class Vfs {
 public:
  Vfs(FileSystem& fs, Evaluator& evaluator, Log& log, Profile& profile, VfsOptions options)
      : fs_(fs), eval_(evaluator), log_(log), profile_(profile), options_(ld::move(options)) {}
  Vfs(const Vfs&) = delete;
  Vfs& operator=(const Vfs&) = delete;
  ~Vfs();

  // Opens every mod's archive and indexes its files. A mod that cannot be opened is skipped and
  // logged. `cwd` is the process's working directory (the game folder). Returns the number of mods
  // that failed.
  int build(const Str& cwd);

  size_t mod_count() const { return mods_.size(); }
  bool mod_ok(size_t m) const { return mods_[m].ok; }
  size_t key_count() const { return keys_.size(); }

  // `MapFile`: the first candidate for KEY (relative path, any case) that is unconditional or
  // whose condition holds now.
  const Candidate* map(const Str& key);

  // Section 4.5: a path as the game passed it (any separators, maybe relative). Does not touch
  // the file system except through conditions' memory reads.
  Resolution resolve(const Str& path);

  // True when PATH names a game file: inside the game folder, or relative and listed.
  bool is_game_path(const Str& path, Str& normalized);

  // The names directly under PREFIX (a folder key), as section 5.3 collects them: folders that
  // have children first, then files, each sorted without regard to case, no duplicates.
  void list_children(const Str& prefix, Vec<Str>& folders, Vec<Str>& files);

  // Opens an archive candidate for reading. Null if the entry cannot be read.
  EntryStream* open_entry(const Candidate& c);
  i64 read_entry(EntryStream* s, u64 pos, void* out, size_t n);  // bytes read, 0 at end, -1 error
  void close_entry(EntryStream* s);

  // Mod files that are not game files: native libraries and `hext` patches.
  // Folders are relative to the mod; names come back relative to it.
  void list_mod_files(size_t mod, const Str& folder, Vec<Str>& names);
  bool read_mod_file(size_t mod, const Str& rel_path, Buffer& out);
  bool is_archive(size_t mod) const { return mods_[mod].archive >= 0; }
  const Str& mod_base(size_t mod) const { return profile_.mods[mod].base; }

  const Str& game() const { return game_; }
  // The key prefixes under which the game directory DIR (normalised) can hold mod files: first
  // relative to each monitored folder it is inside, then relative to the game folder.
  void key_prefixes(const Str& dir, Vec<Str>& out);
  // True if some mod file lives in or below the folder KEY.
  bool has_folder(const Str& key) const { return folders_.find(folded(key)) != StrIndex::npos; }
  // Size the game sees for a candidate (decodes an LZS entry the first time).
  bool candidate_size(const Candidate& c, u64& size);

 private:
  struct ModState {
    bool ok = false;
    i32 archive = -1;
  };
  struct CFolderRef {
    u32 mod;
    u32 index;
  };
  struct CacheItem;
  struct Sizing;

  void add(u32 mod, i32 archive, u32 entry, u32 cfolder, const Str& key, Str file, u64 size);
  void add_folder_mod_files(u32 mod, const Str& folder, u32 cfolder);
  void add_archive_files(u32 mod, i32 archive, const Str& folder, u32 cfolder);
  bool cfolder_active(u32 cfolder, const Str& key);
  // Null with DAMAGED false: no room in the cache; null with DAMAGED true: the entry is damaged.
  CacheItem* load_cached(IroArchive& arc, i32 archive_id, u32 entry, u64 size, bool& damaged);
  void evict(u64 needed);
  void report_once(const Str& line);

  FileSystem& fs_;
  Evaluator& eval_;
  Log& log_;
  Profile& profile_;
  VfsOptions options_;
  Str game_;
  Str cwd_;
  Vec<Str> monitors_;
  StrIndex game_files_;    // folded, relative to the game folder
  StrIndex keys_;          // folded keys
  Vec<u32> head_, tail_;   // per key: first and last candidate
  Vec<Candidate> candidates_;
  StrIndex folders_;       // folded folder prefixes of the keys
  Vec<ModState> mods_;
  Vec<IroArchive*> archives_;
  Vec<CFolderRef> cfolders_;
  Vec<CacheItem*> cache_;
  u64 cache_bytes_ = 0;
  u64 tick_ = 0;
  u32 spill_serial_ = 0;
  Vec<Str> reported_;  // one-time log lines already written
};

// Cleans a folder name from mod.xml: `/` to `\`, no leading `.\` or `\`, no trailing `\`.
Str clean_folder(const Str& folder);

}  // namespace ld
