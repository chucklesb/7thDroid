// `.iro` archives: a directory of files, stored or compressed with LZS or LZMA.
#pragma once

#include "base.h"
#include "fs.h"

namespace ld {

struct IroEntry {
  Str name;  // original case, `\` separators
  u32 flags = 0;
  i64 offset = 0;
  i32 length = 0;  // stored length (compressed size for compressed entries)
  // Decoded size, 0 until known. Stored and LZMA entries know it from the directory or header;
  // LZS entries learn it the first time they are decoded.
  u64 decoded = 0;
  bool decoded_known = false;
};

enum class Packing : u8 { Stored, Lzs, Lzma, Unknown };

class IroArchive {
 public:
  IroArchive() = default;
  IroArchive(const IroArchive&) = delete;
  IroArchive& operator=(const IroArchive&) = delete;
  ~IroArchive() { close(); }

  // Opens and reads the directory. On failure ERROR says why and the archive stays closed.
  bool open(FileSystem& fs, const Str& path, Str& error);
  void close();
  bool is_open() const { return file_ != nullptr; }
  const Str& path() const { return path_; }

  size_t count() const { return entries_.size(); }
  IroEntry& entry(u32 i) { return entries_[i]; }
  const IroEntry& entry(u32 i) const { return entries_[i]; }
  // The entry called NAME (compared without regard to case), or StrIndex::npos.
  u32 find(const Str& name) const { return names_.find(folded(name)); }
  static Packing packing(const IroEntry& e);

  // The size the game sees. False if the entry is damaged.
  bool decoded_size(u32 i, u64& size);
  // Streams the decoded entry to SINK. False if the data is damaged or the sink refuses.
  bool decode(u32 i, Sink& sink);
  // Reads stored bytes (no decoding) at POS inside the entry. False if out of range.
  bool read_stored(u32 i, u64 pos, void* out, size_t n);

 private:
  bool decode_lzs(const IroEntry& e, Sink& sink);
  bool decode_lzma(const IroEntry& e, Sink& sink);

  FileSystem* fs_ = nullptr;
  FileHandle* file_ = nullptr;
  Str path_;
  Vec<IroEntry> entries_;
  StrIndex names_;  // folded name -> index into entries_
};

// The LZS decoder alone, for tests: decodes IN to SINK.
bool lzs_decode(const u8* in, size_t n, Sink& sink);

}  // namespace ld
