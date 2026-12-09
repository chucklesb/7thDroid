// Basic types and containers for the loader core.
//
// The core builds in two places: on Linux for the host tests, and as part of the 32-bit Windows
// DLL, which links no C or C++ runtime and sees no standard C++ headers. So the core uses only
// freestanding C headers, and this file supplies the few containers it needs. Memory comes from
// ld::alloc / ld::release, which the platform defines.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace ld {

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using i16 = int16_t;
using i32 = int32_t;
using i64 = int64_t;
using wchar = char16_t;  // one UTF-16 code unit

// Platform hooks. `alloc` returns zero-filled memory; on failure the platform's fatal handler runs.
void* alloc(size_t bytes);
void release(void* p);

}  // namespace ld

// Placement new. The Windows build has no <new> (LD_FREESTANDING), so it is declared here.
#ifdef LD_FREESTANDING
inline void* operator new(size_t, void* where) noexcept { return where; }
inline void operator delete(void*, void*) noexcept {}
#else
#include <new>
#endif

namespace ld {

template <class T> struct Plain { using type = T; };
template <class T> struct Plain<T&> { using type = T; };
template <class T> struct Plain<T&&> { using type = T; };

template <class T> constexpr T&& forward(typename Plain<T>::type& v) noexcept {
  return static_cast<T&&>(v);
}
template <class T> constexpr typename Plain<T>::type&& move(T&& v) noexcept {
  return static_cast<typename Plain<T>::type&&>(v);
}
template <class T> void swap(T& a, T& b) {
  T t = move(a);
  a = move(b);
  b = move(t);
}
template <class T> constexpr const T& min_of(const T& a, const T& b) { return b < a ? b : a; }
template <class T> constexpr const T& max_of(const T& a, const T& b) { return a < b ? b : a; }

// Heap objects without <new>: construct with make<T>(...), free with destroy(p).
template <class T, class... A>
T* make(A&&... args) {
  return new (alloc(sizeof(T))) T(forward<A>(args)...);
}
template <class T>
void destroy(T* p) {
  if (!p) return;
  p->~T();
  release(p);
}

// Not owned bytes.
struct Bytes {
  const u8* data = nullptr;
  size_t size = 0;
};

// A growable array. T is moved with ld::move, so it need not be trivially copyable.
template <class T>
class Vec {
 public:
  Vec() = default;
  Vec(const Vec&) = delete;
  Vec& operator=(const Vec&) = delete;
  Vec(Vec&& o) noexcept : data_(o.data_), size_(o.size_), cap_(o.cap_) {
    o.data_ = nullptr;
    o.size_ = o.cap_ = 0;
  }
  Vec& operator=(Vec&& o) noexcept {
    if (this != &o) {
      clear();
      release(data_);
      data_ = o.data_;
      size_ = o.size_;
      cap_ = o.cap_;
      o.data_ = nullptr;
      o.size_ = o.cap_ = 0;
    }
    return *this;
  }
  ~Vec() {
    clear();
    release(data_);
  }

  size_t size() const { return size_; }
  bool empty() const { return size_ == 0; }
  T* data() { return data_; }
  const T* data() const { return data_; }
  T& operator[](size_t i) { return data_[i]; }
  const T& operator[](size_t i) const { return data_[i]; }
  T& back() { return data_[size_ - 1]; }
  const T& back() const { return data_[size_ - 1]; }
  T* begin() { return data_; }
  T* end() { return data_ + size_; }
  const T* begin() const { return data_; }
  const T* end() const { return data_ + size_; }

  void reserve(size_t n) {
    if (n <= cap_) return;
    size_t cap = cap_ ? cap_ : 4;
    while (cap < n) cap *= 2;
    T* fresh = static_cast<T*>(alloc(cap * sizeof(T)));
    for (size_t i = 0; i < size_; i++) {
      new (fresh + i) T(move(data_[i]));
      data_[i].~T();
    }
    release(data_);
    data_ = fresh;
    cap_ = cap;
  }
  T& push(T v) {
    reserve(size_ + 1);
    new (data_ + size_) T(move(v));
    return data_[size_++];
  }
  // Appends a default-constructed element and returns it.
  T& add() {
    reserve(size_ + 1);
    new (data_ + size_) T();
    return data_[size_++];
  }
  void pop() {
    data_[--size_].~T();
  }
  void clear() {
    for (size_t i = 0; i < size_; i++) data_[i].~T();
    size_ = 0;
  }
  // Grows with default elements or shrinks.
  void resize(size_t n) {
    if (n < size_) {
      for (size_t i = n; i < size_; i++) data_[i].~T();
      size_ = n;
      return;
    }
    reserve(n);
    while (size_ < n) {
      new (data_ + size_) T();
      size_++;
    }
  }

 private:
  T* data_ = nullptr;
  size_t size_ = 0;
  size_t cap_ = 0;
};

// Text. Paths and names are UTF-16 (Windows' own form); the profile file is UTF-8 and is
// converted on read.
class Str {
 public:
  Str() = default;
  Str(const wchar* s, size_t n) { append(s, n); }
  explicit Str(const wchar* z) { append(z); }
  Str(const Str& o) { append(o.data(), o.size()); }
  Str& operator=(const Str& o) {
    if (this != &o) {
      chars_.clear();
      append(o.data(), o.size());
    }
    return *this;
  }
  Str(Str&&) noexcept = default;
  Str& operator=(Str&&) noexcept = default;

  static Str ascii(const char* z) {
    Str s;
    for (; *z; z++) s.chars_.push(static_cast<wchar>(static_cast<u8>(*z)));
    return s;
  }

  size_t size() const { return chars_.size(); }
  bool empty() const { return chars_.empty(); }
  const wchar* data() const { return chars_.data(); }
  wchar operator[](size_t i) const { return chars_[i]; }
  wchar& operator[](size_t i) { return chars_[i]; }
  void push(wchar c) { chars_.push(c); }
  void append(const wchar* s, size_t n) {
    chars_.reserve(chars_.size() + n);
    for (size_t i = 0; i < n; i++) chars_.push(s[i]);
  }
  void append(const wchar* z) {
    size_t n = 0;
    while (z[n]) n++;
    append(z, n);
  }
  void append(const Str& s) { append(s.data(), s.size()); }
  void append_ascii(const char* z) {
    for (; *z; z++) chars_.push(static_cast<wchar>(static_cast<u8>(*z)));
  }
  void clear() { chars_.clear(); }
  void truncate(size_t n) {
    if (n < chars_.size()) chars_.resize(n);
  }
  Str substr(size_t from, size_t count = static_cast<size_t>(-1)) const {
    if (from > size()) from = size();
    if (count > size() - from) count = size() - from;
    return Str(data() + from, count);
  }

  friend bool operator==(const Str& a, const Str& b) {
    if (a.size() != b.size()) return false;
    for (size_t i = 0; i < a.size(); i++)
      if (a[i] != b[i]) return false;
    return true;
  }
  friend bool operator!=(const Str& a, const Str& b) { return !(a == b); }

 private:
  Vec<wchar> chars_;
};

// A growable byte buffer.
class Buffer {
 public:
  Buffer() = default;
  explicit Buffer(size_t n) { resize(n); }
  Buffer(const Buffer&) = delete;
  Buffer& operator=(const Buffer&) = delete;
  Buffer(Buffer&& o) noexcept : data_(o.data_), size_(o.size_), cap_(o.cap_) {
    o.data_ = nullptr;
    o.size_ = o.cap_ = 0;
  }
  Buffer& operator=(Buffer&& o) noexcept {
    if (this != &o) {
      release(data_);
      data_ = o.data_;
      size_ = o.size_;
      cap_ = o.cap_;
      o.data_ = nullptr;
      o.size_ = o.cap_ = 0;
    }
    return *this;
  }
  ~Buffer() { release(data_); }

  size_t size() const { return size_; }
  u8* data() { return data_; }
  const u8* data() const { return data_; }
  // New bytes are zero.
  void resize(size_t n) {
    reserve(n);
    if (n < size_) __builtin_memset(data_ + n, 0, size_ - n);
    size_ = n;
  }
  void reserve(size_t n) {
    if (n <= cap_) return;
    size_t cap = cap_ ? cap_ : 64;
    while (cap < n) cap *= 2;
    u8* fresh = static_cast<u8*>(alloc(cap));
    if (size_) __builtin_memcpy(fresh, data_, size_);
    release(data_);
    data_ = fresh;
    cap_ = cap;
  }
  void append(const void* p, size_t n) {
    reserve(size_ + n);
    if (n) __builtin_memcpy(data_ + size_, p, n);
    size_ += n;
  }
  void push(u8 b) { append(&b, 1); }

 private:
  u8* data_ = nullptr;
  size_t size_ = 0;
  size_t cap_ = 0;
};

// A set of strings that maps each to a small integer, compared as given (callers fold case first).
// Open addressing; keys are stored once, in `keys()`.
class StrIndex {
 public:
  static constexpr u32 npos = 0xFFFFFFFFu;

  size_t size() const { return keys_.size(); }
  const Str& key(u32 id) const { return keys_[id]; }

  u32 find(const wchar* s, size_t n) const {
    if (slots_.empty()) return npos;
    size_t mask = slots_.size() - 1;
    for (size_t i = hash(s, n) & mask;; i = (i + 1) & mask) {
      u32 slot = slots_[i];
      if (slot == 0) return npos;
      const Str& k = keys_[slot - 1];
      if (k.size() == n && same(k.data(), s, n)) return slot - 1;
    }
  }
  u32 find(const Str& s) const { return find(s.data(), s.size()); }

  // Returns the id of S, adding it when new.
  u32 intern(const Str& s) {
    u32 found = find(s);
    if (found != npos) return found;
    if ((keys_.size() + 1) * 2 > slots_.size()) grow();
    keys_.push(s);
    place(static_cast<u32>(keys_.size()));
    return static_cast<u32>(keys_.size() - 1);
  }

 private:
  static size_t hash(const wchar* s, size_t n) {
    u32 h = 2166136261u;
    for (size_t i = 0; i < n; i++) h = (h ^ s[i]) * 16777619u;
    return h;
  }
  static bool same(const wchar* a, const wchar* b, size_t n) {
    for (size_t i = 0; i < n; i++)
      if (a[i] != b[i]) return false;
    return true;
  }
  void place(u32 slot_value) {
    const Str& k = keys_[slot_value - 1];
    size_t mask = slots_.size() - 1;
    size_t i = hash(k.data(), k.size()) & mask;
    while (slots_[i] != 0) i = (i + 1) & mask;
    slots_[i] = slot_value;
  }
  void grow() {
    size_t cap = slots_.empty() ? 64 : slots_.size() * 2;
    slots_.clear();
    slots_.resize(cap);
    for (size_t i = 0; i < keys_.size(); i++) place(static_cast<u32>(i + 1));
  }

  Vec<Str> keys_;
  Vec<u32> slots_;  // 0 = empty, else key id + 1
};

// Case folding for path and name comparison: ASCII and Latin-1, which covers the files FF7 mods
// carry. Folding is the same on every platform, so an index built on Linux matches Windows.
inline wchar fold(wchar c) {
  if (c >= 'A' && c <= 'Z') return static_cast<wchar>(c + 32);
  if (c >= 0xC0 && c <= 0xDE && c != 0xD7) return static_cast<wchar>(c + 32);
  return c;
}

inline Str folded(const Str& s) {
  Str out;
  for (size_t i = 0; i < s.size(); i++) out.push(fold(s[i]));
  return out;
}

inline bool equal_folded(const Str& a, const Str& b) {
  if (a.size() != b.size()) return false;
  for (size_t i = 0; i < a.size(); i++)
    if (fold(a[i]) != fold(b[i])) return false;
  return true;
}

// True when A starts with PREFIX, ignoring case.
inline bool starts_with_folded(const Str& a, const Str& prefix) {
  if (prefix.size() > a.size()) return false;
  for (size_t i = 0; i < prefix.size(); i++)
    if (fold(a[i]) != fold(prefix[i])) return false;
  return true;
}

inline bool ends_with_folded(const Str& a, const char* ascii_suffix) {
  size_t n = 0;
  while (ascii_suffix[n]) n++;
  if (n > a.size()) return false;
  for (size_t i = 0; i < n; i++)
    if (fold(a[a.size() - n + i]) != fold(static_cast<wchar>(ascii_suffix[i]))) return false;
  return true;
}

}  // namespace ld
