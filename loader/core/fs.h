// The file system as the core sees it. The Windows layer implements it with the original
// (unhooked) kernel32 calls; the tests implement it on top of POSIX.
#pragma once

#include "base.h"

namespace ld {

// An open file, read-only.
class FileHandle {
 public:
  virtual u64 size() const = 0;
  // Reads exactly N bytes at OFFSET; false if that is not possible.
  virtual bool read(u64 offset, void* out, size_t n) = 0;

 protected:
  ~FileHandle() = default;
};

struct FileEntry {
  Str path;  // relative to the listed folder, `\` separators, original case
  u64 size = 0;
};

class FileSystem {
 public:
  // Opens PATH for reading; null if it cannot be opened. Close it with `close`.
  virtual FileHandle* open(const Str& path) = 0;
  virtual void close(FileHandle* file) = 0;
  // Lists every file below DIR (recursively). False if DIR does not exist.
  virtual bool list_tree(const Str& dir, Vec<FileEntry>& out) = 0;
  virtual bool is_dir(const Str& path) = 0;
  // Creates DIR and its parents. True if it exists afterwards.
  virtual bool make_dir(const Str& dir) = 0;
  // Writes (or appends to) a file, creating its folder. False on failure.
  virtual bool write_file(const Str& path, const u8* data, size_t n, bool append) = 0;
  virtual void remove_file(const Str& path) = 0;

 protected:
  ~FileSystem() = default;
};

// Receives decoded bytes in order.
class Sink {
 public:
  virtual bool write(const u8* data, size_t n) = 0;

 protected:
  ~Sink() = default;
};

}  // namespace ld
