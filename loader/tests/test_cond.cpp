#include "fakes.h"

using namespace ld;
using t::S;

namespace {

struct Rig {
  t::FakeMemory memory;
  t::FakeEnv env;
  t::TestLog log;
  Vec<Cond> pool;
  Evaluator eval;
  Rig() : eval(env, log) { env.memory = &memory; }

  u32 var(const char* spec, const char* values) {
    u32 id = static_cast<u32>(pool.size());
    Cond& c = pool.add();
    c.kind = Cond::Var;
    c.spec = S(spec);
    c.values = S(values);
    return id;
  }
  u32 group(Cond::Kind kind, std::initializer_list<u32> kids) {
    u32 id = static_cast<u32>(pool.size());
    Cond& c = pool.add();
    c.kind = kind;
    for (u32 k : kids) c.children.push(k);
    return id;
  }
  bool run(u32 root) { return eval.eval(pool, root); }
  int prepare() { return eval.prepare(pool); }
};

}  // namespace

TEST(memory_variables) {
  Rig r;
  r.memory.set(0x1000, {0xB5});
  r.memory.set(0x1010, {0xFE, 0xFF});          // short -2
  r.memory.set32(0x1020, 0x12345678u);
  u32 a = r.var("Byte:0x1000", "181");
  u32 b = r.var("byte:0x1000:0x0F", "5");
  u32 c = r.var("Short:0x1010", "-2");
  u32 d = r.var("Short:0x1010:0xFF", "254");
  u32 e = r.var("Int:0x1020", "0x12345678");
  u32 f = r.var("Int:0x1020:0xFFFF", "0x5678,1");
  u32 g = r.var("Byte:0x1000", "0..180");
  u32 h = r.var("Byte:0x1000", "100..200");
  u32 i = r.var("Byte:0x1000", "01..02");
  u32 j = r.var("Byte:0x1000", "1, 2 , 181");
  CHECK_EQ(r.prepare(), 0);
  CHECK(r.run(a));
  CHECK(r.run(b));
  CHECK(r.run(c));
  CHECK(r.run(d));
  CHECK(r.run(e));
  CHECK(r.run(f));
  CHECK(!r.run(g));
  CHECK(r.run(h));
  CHECK(!r.run(i));
  CHECK(r.run(j));
}

TEST(unreadable_memory_is_false) {
  Rig r;
  u32 a = r.var("Byte:0x5000", "0");
  u32 n = r.group(Cond::Not, {a});
  CHECK_EQ(r.prepare(), 0);
  CHECK(!r.run(a));
  CHECK(r.run(n));  // not(false); the read failure itself is not a crash
}

TEST(invalid_specs_are_false_and_logged) {
  Rig r;
  const char* bad[][2] = {{"Nope:1", "1"},        {"Byte", "1"},          {"Byte:zz", "1"},
                          {"Byte:0x1:zz", "1"},   {"Byte:0x100000000", "1"}, {"Sys:Week", "1"},
                          {"Counter:a", "1"},     {"Counter:a:0", "1"},   {"Random::5", "1"},
                          {"FFString:0x1", "a"},  {"FFString:0x1:0", "a"}, {"Byte:0x1", "a"},
                          {"Byte:0x1", "1.."},    {"Byte:0x1", "..2"},    {"Byte:0x1", ""}};
  Vec<u32> ids;
  for (auto& b : bad) ids.push(r.var(b[0], b[1]));
  CHECK_EQ(r.prepare(), 15);
  r.memory.set(0x1, {1});
  for (size_t i = 0; i < ids.size(); i++) CHECK(!r.run(ids[i]));
  CHECK(r.log.has("always false"));
}

TEST(groups_and_short_circuit) {
  Rig r;
  r.memory.set(0x10, {1});
  u32 yes = r.var("Byte:0x10", "1");
  u32 no = r.var("Byte:0x10", "2");
  CHECK_EQ(r.prepare(), 0);
  CHECK(r.run(r.group(Cond::And, {})));
  CHECK(!r.run(r.group(Cond::Or, {})));
  CHECK(r.run(r.group(Cond::And, {yes, yes})));
  CHECK(!r.run(r.group(Cond::And, {yes, no})));
  CHECK(r.run(r.group(Cond::Or, {no, yes})));
  CHECK(!r.run(r.group(Cond::Or, {no, no})));
  CHECK(r.run(r.group(Cond::Not, {no})));
  CHECK(!r.run(StrIndex::npos));
  // short circuit: an and() stops at the first false, so the counter after it is not advanced
  u32 counter = r.var("CounterAdv:c:10", "1");
  CHECK_EQ(r.prepare(), 0);
  u32 stop = r.group(Cond::And, {no, counter});
  CHECK(!r.run(stop));
  u32 peek = r.var("Counter:c:10", "0");
  CHECK_EQ(r.prepare(), 0);
  CHECK(r.run(peek));
}

TEST(sys_variables) {
  Rig r;
  r.env.time = {2026, 12, 8, 13, 30, 45};
  CHECK_EQ(r.prepare(), 0);
  struct { const char* spec; const char* values; } cases[] = {
      {"Sys:Day", "8"}, {"Sys:Month", "12"}, {"Sys:Year", "2026"},
      {"Sys:Hour", "13"}, {"Sys:minute", "30"}, {"Sys:SECOND", "40..50"}};
  for (auto& c : cases) {
    Rig q;
    q.env.time = r.env.time;
    u32 id = q.var(c.spec, c.values);
    CHECK_EQ(q.prepare(), 0);
    CHECK(q.run(id));
  }
}

TEST(counters) {
  Rig r;
  u32 adv = r.var("CounterAdv:n:3", "1");
  u32 peek = r.var("Counter:N:3", "2");
  CHECK_EQ(r.prepare(), 0);
  CHECK(r.run(adv));     // 1 % 3
  CHECK(!r.run(peek));
  CHECK(!r.run(adv));    // 2
  CHECK(r.run(peek));    // shared by name, case-insensitive
  CHECK(!r.run(adv));    // 3 % 3 = 0
  CHECK(r.run(adv));     // 4 % 3 = 1
  Rig q;
  q.env.randoms = {2, 0};
  u32 rnd = q.var("CounterRnd:k:5", "2");
  u32 get = q.var("Counter:k:5", "2");
  CHECK_EQ(q.prepare(), 0);
  CHECK(q.run(rnd));
  CHECK(q.run(get));
  CHECK(!q.run(rnd));  // drew 0
  CHECK(!q.run(get));
}

TEST(random_variables) {
  Rig r;
  r.env.randoms = {3, 4, 5};
  u32 a = r.var("Random:x:10", "3");
  u32 b = r.var("Random:x:10", "4");
  CHECK_EQ(r.prepare(), 0);
  CHECK(r.run(a));   // each evaluation draws again
  CHECK(r.run(b));
  CHECK(!r.run(a));  // drew 5

  Rig once;
  once.env.randoms = {7, 1};
  u32 o = once.var("RandomVarOnce:v:10", "7");
  CHECK_EQ(once.prepare(), 0);
  CHECK(once.run(o));
  CHECK(once.run(o));  // remembered; the second draw is never used
  CHECK_EQ(once.env.next_random, 1);
}

TEST(random_var_locks_until_a_hit) {
  Rig r;
  r.env.randoms = {3, 7};
  u32 v = r.var("RandomVar:r:10:5", "3");
  CHECK_EQ(r.prepare(), 0);
  r.env.now = 1000;
  CHECK(r.run(v));      // drawn 3, a hit unlocks it
  r.env.now = 1002;
  CHECK(r.run(v));      // not yet 5 seconds old: still 3, a hit unlocks it again
  r.env.now = 1010;
  CHECK(!r.run(v));     // unlocked and old enough: redrawn, 7
  r.env.now = 5000;
  CHECK(!r.run(v));     // a miss leaves it locked: still 7
  CHECK_EQ(r.env.next_random, 2);
}

TEST(ff_strings) {
  Rig r;
  const unsigned char text[] = {0x23, 0x24, 0x25, 0x00, 0x30, 0xFF, 0x41};  // "CDE P" then terminator
  for (size_t i = 0; i < sizeof text; i++) r.memory.bytes[0x2000 + i] = text[i];
  u32 hit = r.var("FFString:0x2000:7", "cde p|other");
  u32 miss = r.var("FFString:0x2000:7", "CDE");
  CHECK_EQ(r.prepare(), 0);
  CHECK(r.run(hit));
  CHECK(!r.run(miss));
  CHECK_STR(decode_ff_text(text, sizeof text), "CDE P");
  CHECK(r.log.has("became CDE P"));
}

TEST(became_is_logged_on_change_only) {
  Rig r;
  r.memory.set(0x10, {0});
  u32 v = r.var("Byte:0x10", "1");
  CHECK_EQ(r.prepare(), 0);
  r.run(v);  // 0: the first read of zero is not a change
  CHECK_EQ(r.log.count("became"), 0);
  r.memory.set(0x10, {1});
  r.run(v);
  r.run(v);
  CHECK_EQ(r.log.count("became 1"), 1);
}
