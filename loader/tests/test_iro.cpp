#include "fakes.h"
#include "text.h"

using namespace ld;
using t::S;

namespace {

struct Collect final : Sink {
  std::string data;
  bool write(const u8* p, size_t n) override {
    data.append(reinterpret_cast<const char*>(p), n);
    return true;
  }
};

struct Refuse final : Sink {
  bool write(const u8*, size_t) override { return false; }
};

// Fixture archives live in one folder; HostFs maps C:\ to it.
struct Rig {
  std::string dir = t::fixtures_dir() + "/iro";
  t::HostFs fs{dir};
};

std::vector<std::vector<std::string>> manifest(const std::string& dir) {
  std::vector<std::vector<std::string>> rows;
  std::string text = t::read_file(dir + "/manifest.txt");
  size_t at = 0;
  while (at < text.size()) {
    size_t end = text.find('\n', at);
    std::string line = text.substr(at, end - at);
    at = end + 1;
    std::vector<std::string> cols;
    size_t c = 0;
    while (true) {
      size_t tab = line.find('\t', c);
      cols.push_back(line.substr(c, tab - c));
      if (tab == std::string::npos) break;
      c = tab + 1;
    }
    rows.push_back(cols);
  }
  return rows;
}

// UTF-8 file names in the manifest, widened for the archive's lookups.
Str wide(const std::string& s) {
  Str out;
  utf8_to_str(s.data(), s.size(), out);
  return out;
}

}  // namespace

TEST(iro_every_entry_decodes_to_the_expected_bytes) {
  Rig r;
  int checked = 0;
  for (auto& row : manifest(r.dir)) {
    IroArchive arc;
    Str why;
    if (!arc.open(r.fs, S("C:\\" + row[0]), why)) {
      printf("    cannot open %s: %s\n", row[0].c_str(), t::to_std(why).c_str());
      t::failures++;
      continue;
    }
    u32 id = arc.find(wide(row[1]));
    if (id == StrIndex::npos) {
      printf("    %s: no entry %s\n", row[0].c_str(), row[1].c_str());
      t::failures++;
      continue;
    }
    std::string expected = t::read_file(r.dir + "/expected/" + row[2]);
    u64 size = 0;
    CHECK(arc.decoded_size(id, size));
    CHECK_EQ(size, expected.size());
    Collect out;
    bool ok = arc.decode(id, out);
    if (!ok || out.data != expected) {
      printf("    %s / %s (%s): decode %s, %zu bytes, want %zu\n", row[0].c_str(), row[1].c_str(),
             row[3].c_str(), ok ? "ok" : "failed", out.data.size(), expected.size());
      t::failures++;
    }
    checked++;
  }
  CHECK_EQ(checked, 56);
}

TEST(iro_stored_entries_read_in_place) {
  Rig r;
  IroArchive arc;
  Str why;
  CHECK(arc.open(r.fs, S("C:\\stored.iro"), why));
  u32 id = arc.find(S("text.tex"));
  std::string expected;
  for (auto& row : manifest(r.dir))
    if (row[0] == "stored.iro" && row[1] == "text.tex") expected = t::read_file(r.dir + "/expected/" + row[2]);
  char buf[50];
  CHECK(arc.read_stored(id, 100, buf, sizeof buf));
  CHECK(memcmp(buf, expected.data() + 100, sizeof buf) == 0);
  CHECK(!arc.read_stored(id, expected.size() - 10, buf, 11));
  CHECK(arc.read_stored(id, expected.size() - 10, buf, 10));
  IroArchive lz;
  CHECK(lz.open(r.fs, S("C:\\lzma.iro"), why));
  CHECK(!lz.read_stored(lz.find(S("text.tex")), 0, buf, 10));  // compressed: not readable in place
}

TEST(iro_names_match_without_case) {
  Rig r;
  IroArchive arc;
  Str why;
  CHECK(arc.open(r.fs, S("C:\\stored.iro"), why));
  CHECK(arc.find(S("SUB\\DIR\\name.dds")) != StrIndex::npos);
  CHECK(arc.find(wide("ÜNÏ\\Ç.PNG")) != StrIndex::npos);
  CHECK(arc.find(S("sub/dir/name.dds")) == StrIndex::npos);
  CHECK(arc.find(S("missing")) == StrIndex::npos);
  CHECK_EQ(arc.count(), 8);
}

TEST(iro_damaged_archives_are_refused) {
  struct { const char* file; const char* why; } cases[] = {
      {"bad-signature.iro", "signature"}, {"bad-version.iro", "version"},
      {"truncated.iro", "truncated"},     {"short.iro", "too short"},
      {"rude-flags.iro", "invalid flags"}};
  Rig r;
  for (auto& c : cases) {
    IroArchive arc;
    Str why;
    bool ok = arc.open(r.fs, S(std::string("C:\\") + c.file), why);
    if (ok || t::to_std(why).find(c.why) == std::string::npos) {
      printf("    %s: ok=%d why=\"%s\" wanted \"%s\"\n", c.file, ok, t::to_std(why).c_str(), c.why);
      t::failures++;
    }
    CHECK(!arc.is_open());
  }
  IroArchive missing;
  Str why;
  CHECK(!missing.open(r.fs, S("C:\\nope.iro"), why));
  CHECK_EQ(r.fs.opened, 0);  // nothing is left open after a failure
}

TEST(iro_damaged_entries_fail_when_read) {
  Rig r;
  Str why;
  IroArchive cut;
  CHECK(cut.open(r.fs, S("C:\\short-lzma.iro"), why));
  Collect out;
  CHECK(!cut.decode(cut.find(S("x.bin")), out));
  IroArchive beyond;
  CHECK(beyond.open(r.fs, S("C:\\beyond.iro"), why));
  u64 size;
  Collect out2;
  CHECK(!beyond.decoded_size(beyond.find(S("y.bin")), size));
  CHECK(!beyond.decode(beyond.find(S("y.bin")), out2));
  char buf[4];
  CHECK(!beyond.read_stored(beyond.find(S("y.bin")), 0, buf, 4));
}

TEST(iro_lzma_match_across_the_window_end_after_the_last_input) {
  Rig r;
  Str why;
  IroArchive arc;
  CHECK(arc.open(r.fs, S("C:\\ring-end.iro"), why));
  std::string expected = t::read_file(r.dir + "/ring-end.bin");
  Collect out;
  CHECK(arc.decode(arc.find(S("ring-end.bin")), out));
  CHECK_EQ(out.data.size(), expected.size());
  CHECK(out.data == expected);
}

TEST(iro_a_refusing_sink_stops_decoding) {
  Rig r;
  Str why;
  IroArchive arc;
  CHECK(arc.open(r.fs, S("C:\\lzma.iro"), why));
  Refuse no;
  CHECK(!arc.decode(arc.find(S("big.lgp")), no));
  IroArchive lzs;
  CHECK(lzs.open(r.fs, S("C:\\lzs.iro"), why));
  Refuse no2;
  CHECK(!lzs.decode(lzs.find(S("text.tex")), no2));
}

TEST(lzs_decoder_handles_truncated_and_empty_input) {
  Collect out;
  CHECK(lzs_decode(nullptr, 0, out));
  CHECK_EQ(out.data.size(), 0);
  const u8 literal_then_cut[] = {0x01, 'A', 0x00};  // one literal, then a match flag with no data
  Collect out2;
  CHECK(lzs_decode(literal_then_cut, sizeof literal_then_cut, out2));
  CHECK(out2.data == "A");
}

TEST(iro_handles_nothing_open) {
  IroArchive arc;
  CHECK(!arc.is_open());
  arc.close();
  arc.close();
}
