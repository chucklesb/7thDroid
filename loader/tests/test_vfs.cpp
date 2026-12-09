#include "fakes.h"
#include <dirent.h>

#include "text.h"

using namespace ld;
using t::S;

namespace {

// A game folder, a mod library and a profile that points at both.
struct World {
  t::TempDir tmp;
  t::HostFs fs{tmp.path};
  t::FakeMemory memory;
  t::FakeEnv env;
  t::TestLog log;
  Profile profile;
  Evaluator eval{env, log};
  Vfs* vfs = nullptr;
  VfsOptions options;

  World() {
    env.memory = &memory;
    options.spill_dir = S("C:\\game\\7thWorkshop\\IroSpill");
  }
  ~World() { destroy(vfs); }

  void put(const std::string& rel, const std::string& data) { tmp.put(rel, data); }
  void put_fixture(const std::string& rel, const std::string& fixture) {
    tmp.put(rel, t::read_file(t::fixtures_dir() + "/iro/" + fixture));
  }

  int build(const std::string& text, const char* cwd = "C:\\game") {
    std::string error;
    bool ok = t::parse_text(text, profile, &error);
    if (!ok) {
      printf("    profile: %s\n", error.c_str());
      t::failures++;
    }
    eval.prepare(profile.conds);
    vfs = make<Vfs>(fs, eval, log, profile, options);
    return vfs->build(S(cwd));
  }
};

std::string base_profile() {
  t::ProfileText p;
  p.add({"game", "C:\\game"}).add({"library", "C:\\mods"});
  p.add({"game-file", "data\\field\\x.lgp"}).add({"game-file", "FFNx.toml"});
  p.add({"monitor", "C:\\game\\data"}).add({"monitor", "C:\\game\\mods\\Textures"});
  return p.str();
}

std::string show(const Resolution& r) {
  switch (r.kind) {
    case Resolution::File: return "file " + t::to_std(r.real_path);
    case Resolution::Entry: return "entry " + t::to_std(r.candidate->file);
    default: return r.make_dir.empty() ? "none" : "mkdir " + t::to_std(r.make_dir);
  }
}

}  // namespace

TEST(vfs_folder_mod_resolution) {
  World w;
  w.put("game/data/field/x.lgp", "original");
  w.put("mods/Folder/always/field/x.lgp", "mod");
  w.put("mods/Folder/always/menu/a.dds", "mod");
  w.put("mods/Folder/always/FFNx.toml", "mod");
  t::ProfileText p;
  std::string text = base_profile();
  t::ProfileText extra;
  extra.add({"mod", "C:\\mods\\Folder"}).add({"extra-folder", "always"});
  CHECK_EQ(w.build(text + extra.str().substr(extra.str().find('\n') + 1)), 0);

  const char* want = "file C:\\mods\\Folder\\always\\field\\x.lgp";
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\data\\field\\x.lgp"))).c_str()), want);
  CHECK_STR(S(show(w.vfs->resolve(S("c:/GAME/Data/Field/X.LGP"))).c_str()), want);
  CHECK_STR(S(show(w.vfs->resolve(S("data\\field\\x.lgp"))).c_str()), want);
  CHECK_STR(S(show(w.vfs->resolve(S(".\\data\\..\\data\\field\\x.lgp"))).c_str()), want);
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\mods\\Textures\\menu\\a.dds"))).c_str()),
            "file C:\\mods\\Folder\\always\\menu\\a.dds");
  // a file in the game folder itself: the key is relative to the game folder
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\FFNx.toml"))).c_str()),
            "file C:\\mods\\Folder\\always\\FFNx.toml");
  // under the monitored folder `data`, the key is relative to it: a mod file `menu\a.dds` is not
  // `data\menu\a.dds` for the game folder rule, but it is for the monitor
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\data\\menu\\a.dds"))).c_str()),
            "file C:\\mods\\Folder\\always\\menu\\a.dds");
}

TEST(vfs_paths_that_are_not_game_files) {
  World w;
  w.put("mods/Folder/always/x.lgp", "mod");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\Folder\nextra-folder\talways\n";
  CHECK_EQ(w.build(text), 0);
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\windows\\x.lgp"))).c_str()), "none");
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game2\\x.lgp"))).c_str()), "none");
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\gam"))).c_str()), "none");
  CHECK_STR(S(show(w.vfs->resolve(S("\\\\?\\C:\\game\\x.lgp"))).c_str()), "none");
  CHECK_STR(S(show(w.vfs->resolve(S("D:\\game\\x.lgp"))).c_str()), "none");
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\x.lgp"))).c_str()),
            "file C:\\mods\\Folder\\always\\x.lgp");
  // a relative path that is not under the working directory but names a game file
  Str normalized;
  CHECK(w.vfs->is_game_path(S("data\\field\\x.lgp"), normalized));
}

TEST(vfs_relative_game_file_with_another_working_directory) {
  World w;
  w.put("mods/Folder/always/field/x.lgp", "mod");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\Folder\nextra-folder\talways\n";
  CHECK_EQ(w.build(text, "C:\\elsewhere"), 0);
  Str normalized;
  CHECK(w.vfs->is_game_path(S("data\\field\\x.lgp"), normalized));
  CHECK_STR(normalized, "C:\\game\\data\\field\\x.lgp");
  CHECK(!w.vfs->is_game_path(S("data\\other.lgp"), normalized));
  CHECK_STR(S(show(w.vfs->resolve(S("data\\field\\x.lgp"))).c_str()),
            "file C:\\mods\\Folder\\always\\field\\x.lgp");
}

TEST(vfs_first_mod_wins_and_conditions_fall_through) {
  World w;
  w.put("mods/A/cond/menu/b.dds", "a");
  w.put("mods/A/plain/menu/b.dds", "a2");
  w.put("mods/B/f/menu/b.dds", "b");
  t::ProfileText p;
  p.add({"mod", "C:\\mods\\A"}).add({"conditional-folder", "cond"});
  p.add({"condition", "menu\\b.dds", "var(Byte:0x100;1)"});
  p.add({"extra-folder", "plain"});
  p.add({"mod", "C:\\mods\\B"}).add({"extra-folder", "f"});
  std::string text = base_profile() + p.str().substr(p.str().find('\n') + 1);
  CHECK_EQ(w.build(text), 0);
  const char* path = "C:\\game\\data\\menu\\b.dds";
  // inactive: the conditional folder is skipped and A's own extra folder is next
  w.memory.set(0x100, {0});
  CHECK_STR(S(show(w.vfs->resolve(S(path))).c_str()), "file C:\\mods\\A\\plain\\menu\\b.dds");
  w.memory.set(0x100, {1});
  CHECK_STR(S(show(w.vfs->resolve(S(path))).c_str()), "file C:\\mods\\A\\cond\\menu\\b.dds");
  // unreadable memory counts as inactive
  w.memory.bytes.erase(0x100);
  CHECK_STR(S(show(w.vfs->resolve(S(path))).c_str()), "file C:\\mods\\A\\plain\\menu\\b.dds");
  CHECK(w.log.has("Folder cond file menu\\b.dds has become"));
}

TEST(vfs_old_style_condition_applies_to_every_file) {
  World w;
  w.put("mods/A/cond/one.dds", "1");
  w.put("mods/A/cond/two.dds", "2");
  t::ProfileText p;
  p.add({"mod", "C:\\mods\\A"}).add({"conditional-folder", "cond"});
  p.add({"condition", "*", "var(Byte:0x7;5)"});
  std::string text = base_profile() + p.str().substr(p.str().find('\n') + 1);
  CHECK_EQ(w.build(text), 0);
  w.memory.set(0x7, {5});
  CHECK(w.vfs->map(S("one.dds")) != nullptr);
  CHECK(w.vfs->map(S("TWO.dds")) != nullptr);
  w.memory.set(0x7, {6});
  CHECK(w.vfs->map(S("one.dds")) == nullptr);
}

TEST(vfs_condition_without_a_matching_apply_to_is_inactive_and_logged_once) {
  World w;
  w.put("mods/A/cond/one.dds", "1");
  t::ProfileText p;
  p.add({"mod", "C:\\mods\\A"}).add({"conditional-folder", "cond"});
  p.add({"condition", "other.dds", "and()"});
  std::string text = base_profile() + p.str().substr(p.str().find('\n') + 1);
  CHECK_EQ(w.build(text), 0);
  CHECK(w.vfs->map(S("one.dds")) == nullptr);
  CHECK(w.vfs->map(S("one.dds")) == nullptr);
  CHECK_EQ(w.log.count("has no condition for one.dds"), 1);
}

TEST(vfs_a_mod_without_folders_maps_everything) {
  World w;
  w.put("mods/Plain/mod.xml", "<ModInfo/>");
  w.put("mods/Plain/field/y.tex", "y");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\Plain\n";
  CHECK_EQ(w.build(text), 0);
  CHECK(w.vfs->map(S("mod.xml")) != nullptr);
  CHECK(w.vfs->map(S("Field\\Y.tex")) != nullptr);

  World x;
  x.put("mods/Fold/mod.xml", "<ModInfo/>");
  x.put("mods/Fold/f/y.tex", "y");
  std::string text2 = base_profile() + "mod\tC:\\\\mods\\\\Fold\nextra-folder\tf\n";
  CHECK_EQ(x.build(text2), 0);
  CHECK(x.vfs->map(S("mod.xml")) == nullptr);  // a mod with folders maps only its folders
  CHECK(x.vfs->map(S("y.tex")) != nullptr);
}

TEST(vfs_folder_names_from_mod_xml_are_cleaned) {
  CHECK_STR(clean_folder(S(".\\a/b\\")), "a\\b");
  CHECK_STR(clean_folder(S("\\a")), "a");
  CHECK_STR(clean_folder(S("")), "");
  World w;
  w.put("mods/M/a/b/z.tex", "z");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\M\nextra-folder\t.\\\\a/b\n";
  CHECK_EQ(w.build(text), 0);
  CHECK(w.vfs->map(S("z.tex")) != nullptr);
}

TEST(vfs_directory_creation_hint) {
  World w;
  w.put("mods/M/f/newdir/file.txt", "x");
  w.put("mods/M/f/newdir/deeper/file.txt", "x");
  w.put("game/existing/keep.txt", "k");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\M\nextra-folder\tf\n";
  CHECK_EQ(w.build(text), 0);
  Resolution r = w.vfs->resolve(S("C:\\game\\newdir"));
  CHECK_STR(S(show(r).c_str()), "mkdir C:\\game\\newdir");
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\newdir\\deeper"))).c_str()), "mkdir C:\\game\\newdir\\deeper");
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\nothing"))).c_str()), "none");
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\newdir.ext"))).c_str()), "none");
  w.put("game/newdir/there.txt", "t");
  CHECK_STR(S(show(w.vfs->resolve(S("C:\\game\\newdir"))).c_str()), "none");  // already exists
}

TEST(vfs_directory_listing) {
  World w;
  w.put("mods/M/f/data/menu/a.dds", "1");
  w.put("mods/M/f/data/menu/B.dds", "1");
  w.put("mods/M/f/data/menu/sub/c.dds", "1");
  w.put("mods/M/f/data/z.txt", "1");
  w.put("mods/M/f/other/q.txt", "1");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\M\nextra-folder\tf\n";
  CHECK_EQ(w.build(text), 0);
  Vec<Str> folders, files;
  w.vfs->list_children(S("data\\menu"), folders, files);
  CHECK_EQ(folders.size(), 1);
  CHECK_STR(folders[0], "sub");
  CHECK_EQ(files.size(), 2);
  CHECK_STR(files[0], "a.dds");
  CHECK_STR(files[1], "b.dds");
  folders.clear();
  files.clear();
  w.vfs->list_children(S(""), folders, files);
  CHECK_EQ(folders.size(), 2);  // data, other
  CHECK_EQ(files.size(), 0);
  Vec<Str> prefixes;
  w.vfs->key_prefixes(S("C:\\game\\data\\menu"), prefixes);
  CHECK_EQ(prefixes.size(), 2);
  CHECK_STR(prefixes[0], "menu");
  CHECK_STR(prefixes[1], "data\\menu");
}

TEST(vfs_failed_mods_are_skipped) {
  World w;
  w.put("mods/Good/f/ok.tex", "ok");
  w.put("mods/bad.iro", "this is not an archive at all");
  std::string text = base_profile() +
      "mod\tC:\\\\mods\\\\Missing\nextra-folder\tf\n"
      "mod\tC:\\\\mods\\\\bad.iro\n"
      "mod\tC:\\\\mods\\\\Good\nextra-folder\tf\nextra-folder\tnot-there\n";
  CHECK_EQ(w.build(text), 2);
  CHECK(!w.vfs->mod_ok(0));
  CHECK(!w.vfs->mod_ok(1));
  CHECK(w.vfs->mod_ok(2));
  CHECK(w.vfs->map(S("ok.tex")) != nullptr);
  CHECK(w.log.has("folder is missing"));
  CHECK(w.log.has("archive cannot be used"));
  CHECK(w.log.has("Mod folder missing, skipped"));
  CHECK_EQ(w.fs.opened, 0);  // the archive that failed to open is closed again
}

namespace {
std::string read_all(Vfs& v, EntryStream* s, size_t step) {
  std::string out;
  std::vector<char> buf(step);
  u64 pos = 0;
  for (;;) {
    i64 n = v.read_entry(s, pos, buf.data(), buf.size());
    if (n < 0) return "<error>";
    if (n == 0) break;
    out.append(buf.data(), static_cast<size_t>(n));
    pos += static_cast<u64>(n);
  }
  return out;
}

std::string expected_of(const std::string& archive, const std::string& name) {
  std::string dir = t::fixtures_dir() + "/iro";
  std::string text = t::read_file(dir + "/manifest.txt");
  size_t at = 0;
  while (at < text.size()) {
    size_t end = text.find('\n', at);
    std::string line = text.substr(at, end - at);
    at = end + 1;
    if (line.rfind(archive + "\t" + name + "\t", 0) == 0) {
      size_t a = line.find('\t'), b = line.find('\t', a + 1), c = line.find('\t', b + 1);
      return t::read_file(dir + "/expected/" + line.substr(b + 1, c - b - 1));
    }
  }
  return "<no expectation>";
}
}  // namespace

TEST(vfs_archive_entries_are_served_stored_cached_and_spilled) {
  World w;
  w.put_fixture("mods/arch.iro", "mixed.iro");
  w.options.cache_limit = 20000;
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\arch.iro\n";
  CHECK_EQ(w.build(text), 0);
  struct { const char* name; } names[] = {{"readme.txt"}, {"empty.bin"}, {"text.tex"}, {"noise.bin"},
                                          {"mixed.dat"}, {"big.lgp"}, {"Sub\\Dir\\Name.DDS"}};
  for (auto& n : names) {
    Resolution r = w.vfs->resolve(S(std::string("C:\\game\\data\\") + n.name));
    CHECK_EQ(r.kind, Resolution::Entry);
    EntryStream* s = w.vfs->open_entry(*r.candidate);
    if (!s) {
      printf("    cannot open %s\n", n.name);
      t::failures++;
      continue;
    }
    std::string want = expected_of("mixed.iro", n.name);
    CHECK_EQ(s->size(), want.size());
    CHECK(read_all(*w.vfs, s, 1000) == want);
    CHECK(read_all(*w.vfs, s, 7) == want || want.size() > 100000);
    char b[8];
    CHECK_EQ(w.vfs->read_entry(s, want.size(), b, 8), 0);
    CHECK_EQ(w.vfs->read_entry(s, want.size() + 100, b, 8), 0);
    w.vfs->close_entry(s);
  }
  // nothing is left in the spill folder, and only the archive's own handle is open
  CHECK_EQ(w.fs.opened, 1);
  Vec<FileEntry> left;
  w.fs.list_tree(S("C:\\game\\7thWorkshop\\IroSpill"), left);
  CHECK_EQ(left.size(), 0);
}

TEST(vfs_cache_holds_a_bounded_amount) {
  World w;
  w.put_fixture("mods/arch.iro", "lzma.iro");
  w.options.cache_limit = 12000;  // text.tex (7200) fits once; noise.bin (3000) and mixed.dat too
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\arch.iro\n";
  CHECK_EQ(w.build(text), 0);
  const char* names[] = {"text.tex", "noise.bin", "mixed.dat", "text.tex"};
  for (const char* n : names) {
    Resolution r = w.vfs->resolve(S(std::string("C:\\game\\data\\") + n));
    EntryStream* s = w.vfs->open_entry(*r.candidate);
    CHECK(s != nullptr);
    if (s) {
      CHECK(read_all(*w.vfs, s, 4096) == expected_of("lzma.iro", n));
      w.vfs->close_entry(s);
    }
  }
  // Two handles on one entry share one decode, and a third on an entry that cannot fit spills.
  Resolution a = w.vfs->resolve(S("C:\\game\\data\\text.tex"));
  EntryStream* s1 = w.vfs->open_entry(*a.candidate);
  EntryStream* s2 = w.vfs->open_entry(*a.candidate);
  Resolution big = w.vfs->resolve(S("C:\\game\\data\\big.lgp"));
  EntryStream* s3 = w.vfs->open_entry(*big.candidate);
  CHECK(s1 && s2 && s3);
  CHECK(read_all(*w.vfs, s3, 5000) == expected_of("lzma.iro", "big.lgp"));
  CHECK(read_all(*w.vfs, s1, 5000) == expected_of("lzma.iro", "text.tex"));
  CHECK(read_all(*w.vfs, s2, 5000) == expected_of("lzma.iro", "text.tex"));
  w.vfs->close_entry(s1);
  w.vfs->close_entry(s2);
  w.vfs->close_entry(s3);
  Vec<FileEntry> left;
  w.fs.list_tree(S("C:\\game\\7thWorkshop\\IroSpill"), left);
  CHECK_EQ(left.size(), 0);
}

TEST(vfs_damaged_entry_fails_to_open) {
  World w;
  w.put_fixture("mods/arch.iro", "short-lzma.iro");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\arch.iro\n";
  CHECK_EQ(w.build(text), 0);
  Resolution r = w.vfs->resolve(S("C:\\game\\data\\x.bin"));
  CHECK_EQ(r.kind, Resolution::Entry);
  CHECK(w.vfs->open_entry(*r.candidate) == nullptr);
  Vec<FileEntry> left;
  w.fs.list_tree(S("C:\\game\\7thWorkshop\\IroSpill"), left);
  CHECK_EQ(left.size(), 0);
}

TEST(vfs_archive_folders_need_a_separator) {
  World w;
  w.put_fixture("mods/arch.iro", "stored.iro");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\arch.iro\nextra-folder\tSub\n";
  CHECK_EQ(w.build(text), 0);
  CHECK(w.vfs->map(S("Dir\\Name.DDS")) != nullptr);
  CHECK(w.vfs->map(S("readme.txt")) == nullptr);
  CHECK(w.vfs->has_folder(S("dir")));  // the key is `Dir\Name.DDS`, below the extra folder
}

TEST(vfs_read_mod_files) {
  World w;
  w.put("mods/F/hext/a.hext", "T\n");
  w.put("mods/F/f/hext/b.hext", "T\n");
  w.put("mods/F/other.txt", "x");
  w.put_fixture("mods/arch.iro", "stored.iro");
  std::string text = base_profile() + "mod\tC:\\\\mods\\\\F\nextra-folder\tf\nmod\tC:\\\\mods\\\\arch.iro\n";
  CHECK_EQ(w.build(text), 0);
  Vec<Str> names;
  w.vfs->list_mod_files(0, S("hext"), names);
  CHECK_EQ(names.size(), 1);
  CHECK_STR(names[0], "hext\\a.hext");
  Buffer data;
  CHECK(w.vfs->read_mod_file(0, S("hext\\a.hext"), data));
  CHECK_EQ(data.size(), 2);
  Buffer nothing;
  CHECK(!w.vfs->read_mod_file(0, S("hext\\missing.hext"), nothing));
  names.clear();
  w.vfs->list_mod_files(1, S("sub\\dir"), names);
  CHECK_EQ(names.size(), 1);
  CHECK_STR(names[0], "Sub\\Dir\\Name.DDS");
  Buffer from_archive;
  CHECK(w.vfs->read_mod_file(1, S("sub\\dir\\name.dds"), from_archive));
  CHECK_EQ(from_archive.size(), 504);
}

// The traces of the old loader: every game-file open it logged must resolve the same way here.
TEST(vfs_matches_the_reference_traces) {
  std::string root = t::fixtures_dir() + "/trace";
  DIR* d = opendir(root.c_str());
  if (!d) {
    printf("    (no trace fixtures; skipped)\n");
    return;
  }
  std::vector<std::string> names;
  while (dirent* e = readdir(d))
    if (e->d_name[0] != '.') names.push_back(e->d_name);
  closedir(d);
  std::sort(names.begin(), names.end());
  for (const std::string& name : names) {
    std::string dir = root + "/" + name;
    t::HostFs fs(dir + "/tree");
    t::FakeEnv env;
    t::TestLog log;
    Profile profile;
    std::string error;
    CHECK(t::parse_text(t::read_file(dir + "/profile.txt"), profile, &error));
    Evaluator eval(env, log);
    eval.prepare(profile.conds);
    Vfs vfs(fs, eval, log, profile, VfsOptions());
    CHECK_EQ(vfs.build(profile.game), 0);

    std::string rows = t::read_file(dir + "/expected.tsv");
    int seen = 0, redirected = 0, wrong = 0;
    size_t at = 0;
    while (at < rows.size()) {
      size_t end = rows.find('\n', at);
      std::string line = rows.substr(at, end - at);
      at = end + 1;
      std::string f[4];
      size_t from = 0;
      for (int i = 0; i < 4; i++) {
        size_t tab = line.find('\t', from);
        f[i] = line.substr(from, tab == std::string::npos ? std::string::npos : tab - from);
        from = tab == std::string::npos ? line.size() : tab + 1;
      }
      Resolution r = vfs.resolve(S(f[0].c_str()));
      seen++;
      bool ok;
      if (f[1] == "R") {
        redirected++;
        ok = r.kind == Resolution::File && equal_folded(r.real_path, S(f[3].c_str())) &&
             equal_folded(r.key, S(f[2].c_str()));
      } else {
        ok = r.kind == Resolution::None;
      }
      if (!ok && wrong++ < 5)
        printf("    %s: %s -> %s (want %s %s)\n", name.c_str(), f[0].c_str(), show(r).c_str(),
               f[1].c_str(), f[3].c_str());
    }
    printf("    %s: %d opens, %d redirected\n", name.c_str(), seen, redirected);
    CHECK(seen > 1000);
    CHECK_EQ(wrong, 0);
  }
}
