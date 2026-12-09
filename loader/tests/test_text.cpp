#include "harness.h"
#include "text.h"

using namespace ld;
using t::S;

TEST(utf8_round_trip) {
  const char* samples[] = {"", "plain", "ünï", "日本語", "\xF0\x9F\x98\x80 emoji"};
  for (const char* s : samples) {
    Str wide;
    CHECK(utf8_to_str(s, strlen(s), wide));
    Buffer back;
    str_to_utf8(wide, back);
    CHECK_EQ(back.size(), strlen(s));
    CHECK(back.size() == 0 || memcmp(back.data(), s, back.size()) == 0);
  }
  Str wide;
  CHECK(utf8_to_str("\xF0\x9F\x98\x80", 4, wide));
  CHECK_EQ(wide.size(), 2);  // a surrogate pair
}

TEST(utf8_rejects_bad_input) {
  const char* bad[] = {"\xC0\x80", "\x80", "\xE0\x80\x80", "\xED\xA0\x80", "\xF8\x88\x80\x80\x80",
                       "\xC3", "\xE2\x82", "\xF4\x90\x80\x80"};
  for (const char* s : bad) {
    Str wide;
    CHECK(!utf8_to_str(s, strlen(s), wide));
  }
}

TEST(normalize_path_cases) {
  Str cwd = S("C:\\FINAL FANTASY VII");
  CHECK_STR(normalize_path(S("C:\\a\\b"), cwd), "C:\\a\\b");
  CHECK_STR(normalize_path(S("C:/a//b/"), cwd), "C:\\a\\b");
  CHECK_STR(normalize_path(S("c:\\a\\.\\b\\..\\c"), cwd), "c:\\a\\c");
  CHECK_STR(normalize_path(S("data\\x.lgp"), cwd), "C:\\FINAL FANTASY VII\\data\\x.lgp");
  CHECK_STR(normalize_path(S(".\\data\\..\\x"), cwd), "C:\\FINAL FANTASY VII\\x");
  CHECK_STR(normalize_path(S("..\\x"), cwd), "C:\\x");
  CHECK_STR(normalize_path(S("\\windows\\x"), cwd), "C:\\windows\\x");
  CHECK_STR(normalize_path(S("C:\\.."), cwd), "C:\\");
  CHECK_STR(normalize_path(S("C:\\a\\..\\..\\.."), cwd), "C:\\");
  CHECK_STR(normalize_path(S(""), cwd), "C:\\FINAL FANTASY VII");
  CHECK_STR(normalize_path(S("D:\\x"), S("C:\\g")), "D:\\x");
}

TEST(relative_to_cases) {
  Str out;
  CHECK(relative_to(S("C:\\Game\\data\\x"), S("c:\\game"), out));
  CHECK_STR(out, "data\\x");
  CHECK(relative_to(S("C:\\Game\\data\\x"), S("C:\\Game\\"), out));
  CHECK_STR(out, "data\\x");
  CHECK(!relative_to(S("C:\\Game2\\x"), S("C:\\Game"), out));
  CHECK(!relative_to(S("C:\\Game"), S("C:\\Game"), out));
  CHECK(!relative_to(S("C:\\Gam"), S("C:\\Game"), out));
}

TEST(number_parsing) {
  u64 v;
  CHECK(parse_number(S("10"), v) && v == 10);
  CHECK(parse_number(S("01"), v) && v == 1);
  CHECK(parse_number(S("0x10"), v) && v == 16);
  CHECK(parse_number(S("0XdC08Eb"), v) && v == 0xDC08EB);
  CHECK(parse_number(S("0"), v) && v == 0);
  CHECK(!parse_number(S(""), v));
  CHECK(!parse_number(S("0x"), v));
  CHECK(!parse_number(S("1a"), v));
  CHECK(!parse_number(S("-1"), v));
  CHECK(!parse_number(S("99999999999999999999999"), v));
  CHECK(parse_number(S("18446744073709551615"), v) && v == 0xFFFFFFFFFFFFFFFFull);
  CHECK(!parse_number(S("18446744073709551616"), v));
  CHECK(parse_number(S("0xFFFFFFFFFFFFFFFF"), v));
  CHECK(!parse_number(S("0x10000000000000000"), v));
}

TEST(folding) {
  CHECK(equal_folded(S("Data\\FIELD"), S("data\\field")));
  CHECK(!equal_folded(S("a"), S("b")));
  CHECK(fold(0xC9) == 0xE9);
  CHECK(fold(0xD7) == 0xD7);
  CHECK(starts_with_folded(S("ABC"), S("ab")));
  CHECK(ends_with_folded(S("mod.IRO"), ".iro"));
  CHECK(!ends_with_folded(S("iro"), ".iro"));
}

TEST(split_and_trim) {
  Vec<Str> parts;
  split(S("a:b::c"), ':', parts);
  CHECK_EQ(parts.size(), 4);
  CHECK_STR(parts[2], "");
  CHECK_STR(trimmed(S("  \t x y \t")), "x y");
}

TEST(str_index) {
  StrIndex idx;
  CHECK_EQ(idx.intern(S("a")), 0);
  CHECK_EQ(idx.intern(S("b")), 1);
  CHECK_EQ(idx.intern(S("a")), 0);
  for (int i = 0; i < 1000; i++) {
    std::string k = "key" + std::to_string(i);
    idx.intern(S(k));
  }
  CHECK_EQ(idx.size(), 1002);
  CHECK(idx.find(S("key500")) != StrIndex::npos);
  CHECK(idx.find(S("nope")) == StrIndex::npos);
  CHECK_STR(idx.key(1), "b");
}
