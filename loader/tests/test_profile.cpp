#include "fakes.h"

using namespace ld;
using t::S;

TEST(golden_profile_parses) {
  std::string dir = t::fixtures_dir();
  std::string text = t::read_file(dir + "/golden.profile");
  CHECK(text.size() > 100);
  Profile p;
  std::string error;
  CHECK(t::parse_text(text, p, &error));
  if (!error.empty()) printf("    error: %s\n", error.c_str());
  CHECK_STR(p.game, "C:\\7thdroid-m2-game");
  CHECK_EQ(p.mods.size(), 2);
  CHECK_EQ(p.monitors.size() >= 2, 1);
  CHECK(p.game_files.size() > 0);
  CHECK_STR(p.mods[0].extra_folders[0], "always");
  CHECK_EQ(p.mods[0].extra_folders.size(), 1);
  CHECK_EQ(p.mods[0].conditionals.size(), 1);
  const CondFolder& cf = p.mods[0].conditionals[0];
  CHECK_STR(cf.folder, "conditional");
  CHECK_EQ(cf.apply_to.size(), 3);
  bool saw_old_style = false;
  for (size_t i = 0; i < cf.apply_to.size(); i++)
    if (cf.apply_to[i].empty()) saw_old_style = true;
  CHECK(saw_old_style);
  // field\foo.tex: and(var, not(var))
  for (size_t i = 0; i < cf.apply_to.size(); i++) {
    if (cf.apply_to[i] == S("field\\foo.tex")) {
      const Cond& root = p.conds[cf.roots[i]];
      CHECK_EQ(root.kind, Cond::And);
      CHECK_EQ(root.children.size(), 2);
      CHECK_EQ(p.conds[root.children[1]].kind, Cond::Not);
      const Cond& var = p.conds[root.children[0]];
      CHECK_STR(var.spec, "Byte:0xDC08EB");
      CHECK_STR(var.values, "1");
    }
  }
}

TEST(profile_fields_unescape) {
  t::ProfileText pt;
  pt.add({"log", "C:\\g\\log.txt", "1"});
  pt.add({"game", "C:\\FINAL FANTASY VII"});
  pt.add({"library", "C:\\7th Heaven\\mods"});
  pt.add({"mod", "C:\\mods\\tab\there"});
  Profile p;
  CHECK(t::parse_text(pt.str(), p));
  CHECK(p.has_log);
  CHECK(p.detailed);
  CHECK_STR(p.log_path, "C:\\g\\log.txt");
  CHECK_STR(p.mods[0].base, "C:\\mods\\tab\there");
}

TEST(condition_expressions) {
  t::ProfileText pt;
  pt.add({"game", "C:\\g"}).add({"library", "C:\\l"}).add({"mod", "C:\\m"});
  pt.add({"conditional-folder", "f"});
  pt.add({"condition", "a.tex", "or(and(),not(var(Byte:0x1\\;x;1\\,2)),var(FFString:0x2:8;a\\)b))"});
  Profile p;
  std::string error;
  CHECK(t::parse_text(pt.str(), p, &error));
  CHECK_STR(error, "");
  CHECK_EQ(p.conds.size() >= 5, 1);
  const Cond& root = p.conds[p.mods[0].conditionals[0].roots[0]];
  CHECK_EQ(root.kind, Cond::Or);
  CHECK_EQ(root.children.size(), 3);
  const Cond& notc = p.conds[root.children[1]];
  const Cond& var = p.conds[notc.children[0]];
  CHECK_STR(var.spec, "Byte:0x1;x");
  CHECK_STR(var.values, "1,2");
  CHECK_STR(p.conds[root.children[2]].values, "a)b");
}

TEST(bad_profiles) {
  t::ProfileText good;
  good.add({"game", "C:\\g"}).add({"library", "C:\\l"});
  Profile p0;
  CHECK(t::parse_text(good.str(), p0));

  struct Case {
    const char* name;
    std::string text;
    const char* mention;
  };
  std::string head = "7thdroid-profile 1\ngame\tC:\\\\g\nlibrary\tC:\\\\l\n";
  Case cases[] = {
      {"empty", "", "line feed"},
      {"version", "7thdroid-profile 2\n", "version 1"},
      {"no newline", "7thdroid-profile 1", "line feed"},
      {"crlf", "7thdroid-profile 1\r\n", "LF"},
      {"no game", "7thdroid-profile 1\nlibrary\tx\n", "needs game"},
      {"unknown", head + "bogus\tx\n", "line 4"},
      {"two games", head + "game\tx\n", "twice"},
      {"arity", head + "monitor\ta\tb\n", "monitor takes 1"},
      {"before mod", head + "extra-folder\tx\n", "before any mod"},
      {"cond before folder", head + "mod\tm\ncondition\t*\tand()\n", "before any conditional"},
      {"bad expr", head + "mod\tm\nconditional-folder\tf\ncondition\t*\tnope\n", "bad condition"},
      {"two conds", head + "mod\tm\nconditional-folder\tf\ncondition\t*\tand()\ncondition\t*\tor()\n", "two conditions"},
      {"bad escape", head + "monitor\tC:\\x\n", "backslash"},
      {"bad flag", "7thdroid-profile 1\nlog\tx\t2\n", "flag"},
      {"not utf8", head + "monitor\t\xFF\n", "UTF-8"},
      {"not one child", head + "mod\tm\nconditional-folder\tf\ncondition\t*\tnot(and(),and())\n", "bad condition"},
  };
  for (const Case& c : cases) {
    Profile p;
    std::string error;
    bool ok = t::parse_text(c.text, p, &error);
    if (ok || error.find(c.mention) == std::string::npos) {
      printf("    case %s: ok=%d error=\"%s\" wanted \"%s\"\n", c.name, ok, error.c_str(), c.mention);
      t::failures++;
    }
  }
}

TEST(deep_nesting_is_refused) {
  std::string expr;
  for (int i = 0; i < 200; i++) expr += "not(";
  expr += "and()";
  for (int i = 0; i < 200; i++) expr += ")";
  t::ProfileText pt;
  pt.add({"game", "C:\\g"}).add({"library", "C:\\l"}).add({"mod", "m"});
  pt.add({"conditional-folder", "f"}).add({"condition", "*", expr});
  Profile p;
  CHECK(!t::parse_text(pt.str(), p));
}
