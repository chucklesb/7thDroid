// Conditions: the `and/or/not/var` trees of conditional folders, and the runtime variables they read.
#pragma once

#include "base.h"
#include "env.h"

namespace ld {

enum class VarType : u8 {
  Invalid, Byte, Short, Int, FFString, Sys, Counter, CounterAdv, CounterRnd, Random,
  RandomVarOnce, RandomVar
};

struct Cond {
  enum Kind : u8 { And, Or, Not, Var };
  Kind kind = And;
  Vec<u32> children;  // indices into the profile's pool
  Str spec;           // Var: `Type:arg[:arg[:arg]]`
  Str values;         // Var: `1,2,3`, `a..b`, or `x|y` for FFString

  // Compiled form of a Var (see Evaluator::prepare).
  VarType type = VarType::Invalid;
  u32 address = 0;
  i32 mask = -1;      // memory types
  i32 size = 0;       // counters and random: modulus; FFString: byte count
  i32 ttl = 0;        // RandomVar
  i32 sys_field = 0;  // Sys: 0 day, 1 month, 2 year, 3 hour, 4 minute, 5 second
  Str name;           // counters and random variables, folded
  bool is_range = false;
  i32 lo = 0, hi = 0;
  Vec<i32> list;
  Vec<Str> strings;   // FFString values, folded
  i32 last_number = 0;
  Str last_text;
};

// Evaluates conditions against game memory. Counter and random state lives here and is shared by
// every condition, as in upstream.
class Evaluator {
 public:
  Evaluator(Env& env, Log& log) : env_(env), log_(log) {}

  // Parses the spec and values of every Var in POOL. A bad one is logged and later evaluates false.
  // Returns the number of bad ones.
  int prepare(Vec<Cond>& pool);

  // True if the tree at ROOT holds. A missing root (npos) is false.
  bool eval(Vec<Cond>& pool, u32 root);

 private:
  struct Random {
    Str name;
    i32 value = 0;
    bool locked = true;
    i64 stamp = 0;
  };
  struct Counter {
    Str name;
    i32 value = 0;
  };

  bool eval_var(Cond& c);
  bool compare(Cond& c, i32 v);
  Counter& counter(const Str& name);
  Random* find_random(const Str& name);
  i32 draw(i32 n) { return static_cast<i32>(env_.random(static_cast<u32>(n))); }

  Env& env_;
  Log& log_;
  Vec<Counter> counters_;
  Vec<Random> randoms_;
};

// Decodes FF7 text: bytes 0..94 are ' '..'~', 0xFF ends the string, anything else is a space.
Str decode_ff_text(const u8* p, size_t n);

}  // namespace ld
