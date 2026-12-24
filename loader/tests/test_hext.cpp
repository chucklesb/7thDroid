#include "fakes.h"

using namespace ld;
using t::S;

namespace {
bool run(const std::string& text, t::FakeMemory& mem, std::string* failed = nullptr) {
  HextFile f;
  hext_parse(reinterpret_cast<const u8*>(text.data()), text.size(), f);
  Str why;
  bool ok = hext_apply(f, mem, why);
  if (ok && f.bad) {
    ok = false;
    why = f.bad_text;
  }
  if (failed) *failed = t::to_std(why);
  return ok;
}
}  // namespace

TEST(hext_basic_writes) {
  t::FakeMemory m;
  CHECK(run("Title line\n"
            "# a comment\n"
            "{ another comment }\n"
            "{{ a block\n"
            "401000=90 90\n"
            "end }}\n"
            "\n"
            "{{ one line }}\n"
            "402000=AA,BB\tCC\n"
            "403000=FF:4\n"
            "404000+10=01\n"
            "405000-10=02\n",
            m));
  CHECK_EQ(m.writes.size(), 4);
  CHECK_STR(S(m.writes[0].c_str()), "402000:aa bb cc");
  CHECK_STR(S(m.writes[1].c_str()), "403000:ff ff ff ff");
  CHECK_STR(S(m.writes[2].c_str()), "404010:01");
  CHECK_STR(S(m.writes[3].c_str()), "404ff0:02");
}

TEST(hext_offsets_and_deref) {
  t::FakeMemory m;
  m.set32(0x500010, 0x600000);
  CHECK(run("T\n"
            "+100\n"
            "1000=11\n"
            "-100\n"
            "1000=22\n"
            "+0\n"
            "510000+10=33\n"
            "+10\n"
            "500000^=44\n"        // reads at 0x500010 (+offset), writes at value + offset
            "500000^+8=55\n",
            m));
  CHECK_EQ(m.writes.size(), 5);
  CHECK_STR(S(m.writes[0].c_str()), "1100:11");
  CHECK_STR(S(m.writes[1].c_str()), "f00:22");
  CHECK_STR(S(m.writes[2].c_str()), "510010:33");
  CHECK_STR(S(m.writes[3].c_str()), "600010:44");
  CHECK_STR(S(m.writes[4].c_str()), "600018:55");
}

TEST(hext_deref_reads_after_earlier_writes) {
  t::FakeMemory m;
  CHECK(run("T\n"
            "700000=00 00 80 00\n"   // writes the pointer
            "700000^=EE\n",          // then follows it
            m));
  CHECK_STR(S(m.writes.back().c_str()), "800000:ee");
}

TEST(hext_protect_does_not_write) {
  t::FakeMemory m;
  CHECK(run("T\n401000:20\n", m));
  CHECK_EQ(m.writes.size(), 0);
  CHECK_EQ(m.unprotected.size(), 1);
  CHECK_EQ(m.unprotected[0].first, 0x401000);
  CHECK_EQ(m.unprotected[0].second, 0x20);
}

TEST(hext_error_stops_the_file_but_keeps_earlier_writes) {
  t::FakeMemory m;
  std::string failed;
  CHECK(!run("T\n1000=01\n2000=zz\n3000=03\n", m, &failed));
  CHECK_EQ(m.writes.size(), 1);
  CHECK_STR(S(failed.c_str()), "2000=zz");
}

TEST(hext_bad_instructions) {
  const char* bad[] = {"1000=01,,02", "1000=", "1000=100", "xyz=01", "1000+=01", "=01", "+zz", "-",
                       "1000=01=02", "1+2+3=01", "1000:zz", "1000=01:zz", "123456789=01", "1000=FF:1000001"};
  for (const char* b : bad) {
    t::FakeMemory m;
    std::string text = std::string("T\n") + b + "\n";
    if (run(text, m)) {
      printf("    accepted: %s\n", b);
      t::failures++;
    }
  }
}

TEST(hext_unreadable_deref_fails) {
  t::FakeMemory m;
  std::string failed;
  CHECK(!run("T\n900000^=01\n", m, &failed));
  CHECK_EQ(m.writes.size(), 0);
}

TEST(hext_ignores_unknown_lines) {
  t::FakeMemory m;
  CHECK(run("T\nsome words\nDelay 5\n1000=01\n", m));
  CHECK_EQ(m.writes.size(), 1);
}

TEST(hext_delay) {
  struct Case { const char* text; bool has, ok; int ms; } cases[] = {
      {"T\nDelay 500\n1000=01\n", true, true, 500},
      {"T\ndelay=250\n1000=01\n", true, true, 250},
      {"Delay 1000\n1000=01\n", true, true, 1000},
      {"T\nDelay soon\n1000=01\n", true, false, 0},
      {"T\n1000=01\n", false, false, 0},
  };
  for (const Case& c : cases) {
    HextFile f;
    hext_parse(reinterpret_cast<const u8*>(c.text), strlen(c.text), f);
    CHECK_EQ(f.has_delay, c.has);
    CHECK_EQ(f.delay_ok, c.ok);
    CHECK_EQ(f.delay_ms, c.ms);
  }
}

TEST(hext_patched_pages_stay_writable) {
  // PAGE_EXECUTE_READ and PAGE_EXECUTE become PAGE_EXECUTE_READWRITE: a mod may write to its patched
  // code while the game runs (Enhanced Stock UI does at 6E1864, on entering a battle).
  CHECK_EQ(patched_protection(0x20), 0x40u);
  CHECK_EQ(patched_protection(0x10), 0x40u);
  CHECK_EQ(patched_protection(0x02), 0x04u);  // PAGE_READONLY
  // already writable: unchanged
  for (u32 p : {0x04u, 0x08u, 0x40u, 0x80u}) CHECK_EQ(patched_protection(p), p);
}

TEST(hext_crlf_and_trailing_spaces) {
  t::FakeMemory m;
  CHECK(run("T\r\n  1000 = 01 02  \r\n", m));
  CHECK_EQ(m.writes.size(), 1);
  CHECK_STR(S(m.writes[0].c_str()), "1000:01 02");
}
