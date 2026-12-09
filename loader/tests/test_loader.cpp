#include "fakes.h"
#include "text.h"

using namespace ld;
using t::S;

namespace {

struct Rig {
  t::TempDir tmp;
  t::HostFs fs{tmp.path};
  t::FakeMemory memory;
  t::FakeEnv env;
  t::TestLog log;
  t::FakePlatform platform;
  Loader loader{fs, env, memory, log, platform};
  StartupReport report;

  Rig() { env.memory = &memory; }

  bool start(const std::string& text, const char* cwd = "C:\\game") {
    Str error;
    bool ok = loader.read_profile(reinterpret_cast<const u8*>(text.data()), text.size(), error);
    if (!ok) {
      printf("    profile: %s\n", t::to_std(error).c_str());
      t::failures++;
      return false;
    }
    report = loader.startup(S(cwd));
    return true;
  }
};

std::string head() {
  t::ProfileText p;
  p.add({"log", "C:\\game\\log.txt", "1"});
  p.add({"game", "C:\\game"}).add({"library", "C:\\mods"});
  p.add({"monitor", "C:\\game\\data"});
  return p.str();
}

}  // namespace

TEST(startup_runs_in_the_4_6_1_order) {
  Rig r;
  r.tmp.put("mods/A/hext/p.hext", "T\n1000=0A\n");
  r.tmp.put("mods/A/Jobs.dll", "MZ");
  r.tmp.put("mods/B/hext/p.hext", "T\n1000=0B\n");
  r.tmp.put("mods/B/sub/Other.dll", "MZ");
  r.tmp.put("mods/B/f/menu/x.dds", "x");
  std::string text = head() +
      "mod\tC:\\\\mods\\\\A\nload-library\tJobs.dll\n"
      "mod\tC:\\\\mods\\\\B\nextra-folder\tf\nload-library\t.\\\\sub/Other.dll\n";
  CHECK(r.start(text));
  CHECK_EQ(r.report.mods, 2);
  CHECK_EQ(r.report.loaded, 2);
  CHECK_EQ(r.report.failed, 0);
  CHECK_EQ(r.report.libraries, 2);
  CHECK_EQ(r.report.patches, 2);
  // libraries load in profile order, before any patch is applied
  CHECK_EQ(r.platform.loaded.size(), 2);
  CHECK_STR(S(r.platform.loaded[0].c_str()), "C:\\mods\\A\\Jobs.dll");
  CHECK_STR(S(r.platform.loaded[1].c_str()), "C:\\mods\\B\\sub\\Other.dll");
  // patches go last mod first, so the first mod's bytes win
  CHECK_EQ(r.memory.writes.size(), 2);
  CHECK_STR(S(r.memory.writes[0].c_str()), "1000:0b");
  CHECK_STR(S(r.memory.writes[1].c_str()), "1000:0a");
  CHECK_EQ(r.memory.bytes[0x1000], 0x0A);
  size_t lib = 0, patch = 0;
  for (size_t i = 0; i < r.log.lines.size(); i++) {
    if (r.log.lines[i].find("Loading library DLL") == 0 && !lib) lib = i + 1;
    if (r.log.lines[i].find("Loading hext patches") != std::string::npos) patch = i + 1;
  }
  CHECK(lib && patch && lib < patch);
  CHECK(r.loader.vfs()->map(S("menu\\x.dds")) != nullptr);
}

TEST(startup_extracts_archived_libraries_and_patches) {
  Rig r;
  r.tmp.put("mods/arch.iro", t::read_file(t::fixtures_dir() + "/iro/stored.iro"));
  std::string text = head() + "mod\tC:\\\\mods\\\\arch.iro\nload-library\treadme.txt\n";
  CHECK(r.start(text));
  CHECK_EQ(r.platform.loaded.size(), 1);
  CHECK_STR(S(r.platform.loaded[0].c_str()), "C:\\game\\7thWorkshop\\LoadLibTemp\\readme.txt");
  CHECK(t::read_file(r.tmp.path + "/game/7thWorkshop/LoadLibTemp/readme.txt") == "hello\n");
}

TEST(startup_refuses_libraries_that_escape) {
  Rig r;
  r.tmp.put("mods/arch.iro", t::read_file(t::fixtures_dir() + "/iro/stored.iro"));
  std::string text = head() + "mod\tC:\\\\mods\\\\arch.iro\nload-library\t..\\\\..\\\\evil.dll\n"
                              "load-library\tC:\\\\evil.dll\nload-library\tmissing.dll\n";
  CHECK(r.start(text));
  CHECK_EQ(r.platform.loaded.size(), 0);
  CHECK_EQ(r.report.library_failures, 3);
}

TEST(startup_continues_after_a_library_fails) {
  Rig r;
  r.tmp.put("mods/A/one.dll", "MZ");
  r.tmp.put("mods/A/two.dll", "MZ");
  r.tmp.put("mods/A/hext/p.hext", "T\n1000=01\n");
  r.platform.fail_paths = {"one.dll"};
  std::string text = head() + "mod\tC:\\\\mods\\\\A\nload-library\tone.dll\nload-library\ttwo.dll\n";
  CHECK(r.start(text));
  CHECK_EQ(r.report.libraries, 1);
  CHECK_EQ(r.report.library_failures, 1);
  CHECK_EQ(r.report.patches, 1);  // the rest of startup still ran
  CHECK(r.log.has("failed to load, error 126"));
}

TEST(startup_skips_a_failed_archive_but_keeps_the_rest) {
  Rig r;
  r.tmp.put("mods/bad.iro", "garbage that is not an archive");
  r.tmp.put("mods/Good/hext/p.hext", "T\n2000=02\n");
  r.tmp.put("mods/Good/lib.dll", "MZ");
  std::string text = head() + "mod\tC:\\\\mods\\\\bad.iro\nload-library\tx.dll\n"
                              "mod\tC:\\\\mods\\\\Good\nload-library\tlib.dll\n";
  CHECK(r.start(text));
  CHECK_EQ(r.report.failed, 1);
  CHECK_EQ(r.report.loaded, 1);
  CHECK_EQ(r.platform.loaded.size(), 1);
  CHECK_EQ(r.report.patches, 1);
  CHECK(r.log.has("(skipped)"));
}

TEST(startup_hext_sources_and_order_within_a_mod) {
  Rig r;
  r.tmp.put("mods/M/hext/a.hext", "T\n3000=01\n");           // base
  r.tmp.put("mods/M/c/hext/a.hext", "T\n3000=02\n");         // conditional folder
  r.tmp.put("mods/M/e/hext/a.hext", "T\n3000=03\n");         // extra folder
  r.tmp.put("mods/M/e/hext/b.hext", "T\n3001=04\n");
  std::string text = head() +
      "mod\tC:\\\\mods\\\\M\nextra-folder\te\nconditional-folder\tc\ncondition\t*\tand()\n";
  CHECK(r.start(text));
  // name a.hext: conditional folders, extra folders, then the base; then b.hext
  CHECK_EQ(r.memory.writes.size(), 4);
  CHECK_STR(S(r.memory.writes[0].c_str()), "3000:02");
  CHECK_STR(S(r.memory.writes[1].c_str()), "3000:03");
  CHECK_STR(S(r.memory.writes[2].c_str()), "3000:01");
  CHECK_STR(S(r.memory.writes[3].c_str()), "3001:04");
}

TEST(startup_delayed_and_broken_patches) {
  Rig r;
  r.tmp.put("mods/M/hext/late.hext", "T\nDelay 750\n4000=01\n");
  r.tmp.put("mods/M/hext/broken.hext", "T\n4001=01\n4002=zz\n4003=01\n");
  r.tmp.put("mods/M/hext/baddelay.hext", "T\nDelay later\n4004=01\n");
  std::string text = head() + "mod\tC:\\\\mods\\\\M\n";
  CHECK(r.start(text));
  CHECK_EQ(r.platform.later.size(), 1);
  CHECK_EQ(r.platform.later[0].delay, 750);
  CHECK_STR(S(r.platform.later[0].name.c_str()), "late.hext");
  CHECK_EQ(r.report.patch_failures, 2);
  CHECK_EQ(r.memory.writes.size(), 1);  // the instruction before the bad one was applied
  CHECK(r.log.has("Error applying patch: 4002=zz"));
}

TEST(startup_conditions_with_bad_specs_do_not_stop_it) {
  Rig r;
  r.tmp.put("mods/M/c/menu/x.dds", "x");
  std::string text = head() +
      "mod\tC:\\\\mods\\\\M\nconditional-folder\tc\ncondition\t*\tvar(Bogus:1;1)\n";
  CHECK(r.start(text));
  CHECK_EQ(r.report.loaded, 1);
  CHECK(r.loader.vfs()->map(S("menu\\x.dds")) == nullptr);
  CHECK(r.log.has("always false"));
}

TEST(startup_with_no_mods) {
  Rig r;
  CHECK(r.start(head()));
  CHECK_EQ(r.report.mods, 0);
  CHECK_EQ(r.report.failed, 0);
  CHECK_EQ(r.platform.loaded.size(), 0);
}

TEST(startup_log_can_be_off) {
  Rig r;
  r.log.on = false;
  r.tmp.put("mods/M/f/a.txt", "x");
  CHECK(r.start(head() + "mod\tC:\\\\mods\\\\M\nextra-folder\tf\n"));
  CHECK_EQ(r.log.lines.size(), 0);
}

TEST(bad_profile_is_reported) {
  Rig r;
  Str error;
  const char* text = "7thdroid-profile 9\n";
  CHECK(!r.loader.read_profile(reinterpret_cast<const u8*>(text), strlen(text), error));
  CHECK(!error.empty());
  CHECK(r.loader.vfs() == nullptr);
}
