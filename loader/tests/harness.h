// A very small test harness: TEST(name) { CHECK(...); } and a main in main.cpp.
#pragma once

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <string>
#include <vector>

#include "base.h"

namespace t {

struct Case {
  const char* name;
  void (*fn)();
  Case* next;
};
Case*& head();
struct Register {
  Register(const char* name, void (*fn)()) {
    Case* c = new Case{name, fn, nullptr};
    Case** tail = &head();
    while (*tail) tail = &(*tail)->next;
    *tail = c;
  }
};
extern int failures;

inline std::string to_std(const ld::Str& s) {
  std::string out;
  for (size_t i = 0; i < s.size(); i++) {
    unsigned c = s[i];
    if (c < 0x80) out.push_back(static_cast<char>(c));
    else {
      char buf[12];
      snprintf(buf, sizeof buf, "\\u%04x", c);
      out += buf;
    }
  }
  return out;
}

inline const std::string& to_std(const std::string& s) { return s; }

inline ld::Str S(const char* z) { return ld::Str::ascii(z); }
inline ld::Str S(const std::string& s) { return ld::Str::ascii(s.c_str()); }

}  // namespace t

#define TEST(name)                                  \
  static void test_##name();                        \
  static t::Register reg_##name(#name, test_##name); \
  static void test_##name()

#define CHECK(cond)                                                          \
  do {                                                                       \
    if (!(cond)) {                                                           \
      printf("    FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);             \
      t::failures++;                                                         \
    }                                                                        \
  } while (0)

#define CHECK_STR(actual, expected)                                          \
  do {                                                                       \
    std::string a_ = t::to_std(actual), e_ = (expected);                     \
    if (a_ != e_) {                                                          \
      printf("    FAIL %s:%d: got \"%s\", want \"%s\"\n", __FILE__, __LINE__, \
             a_.c_str(), e_.c_str());                                        \
      t::failures++;                                                         \
    }                                                                        \
  } while (0)

#define CHECK_EQ(actual, expected)                                           \
  do {                                                                       \
    long long a_ = (long long)(actual), e_ = (long long)(expected);          \
    if (a_ != e_) {                                                          \
      printf("    FAIL %s:%d: %s is %lld, want %lld\n", __FILE__, __LINE__,   \
             #actual, a_, e_);                                               \
      t::failures++;                                                         \
    }                                                                        \
  } while (0)
