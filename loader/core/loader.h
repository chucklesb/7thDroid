// Startup: everything the loader does between reading the profile and installing the file hooks,
// in 7th Heaven 4.6.1's order. The Windows layer provides the platform pieces.
#pragma once

#include "base.h"
#include "cond.h"
#include "env.h"
#include "fs.h"
#include "hext.h"
#include "profile.h"
#include "vfs.h"

namespace ld {

class Platform {
 public:
  // LoadLibrary with an absolute path. On failure sets ERROR to the system error code.
  virtual bool load_library(const Str& path, u32& error) = 0;
  // Hands over a patch that wants to be applied after DELAY_MS on another thread. The platform
  // owns FILE from here on and frees it with ld::destroy.
  virtual void apply_later(HextFile* file, i32 delay_ms, Str name) = 0;

 protected:
  ~Platform() = default;
};

struct StartupReport {
  int mods = 0;      // mods in the profile
  int loaded = 0;    // mods whose files are indexed
  int failed = 0;    // mods skipped
  int libraries = 0; // native DLLs loaded
  int library_failures = 0;
  int patches = 0;   // hext files applied (or scheduled)
  int patch_failures = 0;
};

class Loader {
 public:
  Loader(FileSystem& fs, Env& env, Memory& memory, Log& log, Platform& platform)
      : fs_(fs), memory_(memory), log_(log), platform_(platform), eval_(env, log) {}
  ~Loader();
  Loader(const Loader&) = delete;
  Loader& operator=(const Loader&) = delete;

  // Parses the profile. On failure ERROR says why and the loader does nothing else.
  bool read_profile(const u8* data, size_t n, Str& error);
  const Profile& profile() const { return profile_; }

  // Opens the mods, loads native libraries, applies `hext` patches and builds the index. CWD is the
  // game folder (the process's working directory).
  StartupReport startup(const Str& cwd);

  Vfs* vfs() { return vfs_; }
  // Closes the archives and drops the index (the game is quitting).
  void release_index() {
    destroy(vfs_);
    vfs_ = nullptr;
  }
  Evaluator& evaluator() { return eval_; }

 private:
  void load_libraries(size_t mod, StartupReport& report);
  void apply_patches(size_t mod, StartupReport& report);
  bool extract_library(size_t mod, const Str& rel, Str& path);

  FileSystem& fs_;
  Memory& memory_;
  Log& log_;
  Platform& platform_;
  Evaluator eval_;
  Profile profile_;
  Vfs* vfs_ = nullptr;
  Str game_;
};

}  // namespace ld
