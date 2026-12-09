// What the core needs from the outside world. Tests and the Windows layer each supply one.
#pragma once

#include "base.h"

namespace ld {

struct LocalTime {
  i32 year, month, day, hour, minute, second;
};

// Game memory, the clock and a random source. Not owned by the core.
class Env {
 public:
  // Reads N bytes at ADDR in the game's address space. False if the range cannot be read; the
  // core then treats the condition as false instead of crashing.
  virtual bool read_memory(u32 addr, void* out, size_t n) = 0;
  virtual LocalTime local_time() = 0;
  // A number in [0, n), n > 0.
  virtual u32 random(u32 n) = 0;
  // Seconds since some fixed point; only differences matter.
  virtual i64 seconds() = 0;

 protected:
  ~Env() = default;
};

// Receives log lines (UTF-16, no line end). `enabled` is false when no log was asked for, so the
// core can skip formatting.
class Log {
 public:
  virtual bool enabled() const = 0;
  virtual bool detailed() const = 0;
  virtual void line(const Str& text) = 0;

 protected:
  ~Log() = default;
};

// A log that discards everything.
class NullLog final : public Log {
 public:
  bool enabled() const override { return false; }
  bool detailed() const override { return false; }
  void line(const Str&) override {}
};

// Small helpers for building log lines without a formatting library.
inline void append_dec(Str& s, i64 v) {
  if (v < 0) {
    s.push('-');
    v = -v;
  }
  char buf[24];
  int n = 0;
  u64 u = static_cast<u64>(v);
  do {
    buf[n++] = static_cast<char>('0' + u % 10);
    u /= 10;
  } while (u);
  while (n) s.push(static_cast<wchar>(buf[--n]));
}

inline void append_hex(Str& s, u64 v, int min_digits = 1) {
  char buf[20];
  int n = 0;
  do {
    buf[n++] = "0123456789ABCDEF"[v & 15];
    v >>= 4;
  } while (v);
  while (n < min_digits) buf[n++] = '0';
  while (n) s.push(static_cast<wchar>(buf[--n]));
}

}  // namespace ld
