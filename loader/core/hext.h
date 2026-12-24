// `hext` patches: text files of memory writes applied to the game process at start.
#pragma once

#include "base.h"
#include "env.h"

namespace ld {

// Game memory for patches. Patched pages stay writable, see patched_protection().
class Memory {
 public:
  virtual bool read32(u32 addr, u32& out) = 0;
  virtual bool write(u32 addr, const u8* data, size_t n) = 0;
  // Makes N bytes at ADDR readable, writable and executable (the `addr:count` instruction).
  virtual bool make_writable(u32 addr, size_t n) = 0;

 protected:
  ~Memory() = default;
};

struct HextOp {
  enum Kind : u8 { Offset, Write, Protect } kind = Offset;
  i32 offset = 0;       // Offset: the new base offset
  bool deref = false;   // address is `hex^...`: read a 32-bit value at hex + offset first
  u32 base = 0;
  bool has_second = false;
  bool subtract = false;
  u32 second = 0;
  Buffer bytes;         // Write
  u32 count = 0;        // Protect
  Str text;             // the instruction, for the log
};

struct HextFile {
  Vec<HextOp> ops;         // the instructions before the first bad one
  bool bad = false;        // an instruction could not be parsed
  Str bad_text;
  bool has_delay = false;  // the file wants to be applied after a pause
  bool delay_ok = false;   // ... and the pause parsed
  i32 delay_ms = 0;
};

// Parses a patch file. The first line is a title and is skipped.
void hext_parse(const u8* data, size_t n, HextFile& out);

// The page protection to leave after a patch, given the one before it (Windows PAGE_* values).
// Code and read-only pages stay writable, as 7th Heaven leaves them: some mods' patches change
// their own patched code while the game runs, which would crash on a read-only page.
u32 patched_protection(u32 before);

// Applies the ops in order. On the first one that fails, returns false and sets FAILED to its text.
bool hext_apply(const HextFile& file, Memory& memory, Str& failed);

}  // namespace ld
