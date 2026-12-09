#include "loader.h"

#include "text.h"

namespace ld {

namespace {

Str join(const Str& a, const Str& b) {
  Str s = a;
  if (!s.empty() && !b.empty() && s[s.size() - 1] != '\\') s.push('\\');
  s.append(b);
  return s;
}

void log_line(Log& log, const char* a, const Str& b) {
  if (!log.enabled()) return;
  Str line = Str::ascii(a);
  line.append(b);
  log.line(line);
}

// True if the path stays inside the folder it is joined to.
bool stays_inside(const Str& rel) {
  int depth = 0;
  Str piece;
  for (size_t i = 0; i <= rel.size(); i++) {
    if (i == rel.size() || rel[i] == '\\' || rel[i] == '/') {
      if (piece.size() == 2 && piece[0] == '.' && piece[1] == '.') {
        if (--depth < 0) return false;
      } else if (!piece.empty() && !(piece.size() == 1 && piece[0] == '.')) {
        depth++;
      }
      piece.clear();
    } else {
      piece.push(rel[i]);
    }
  }
  return !(rel.size() >= 2 && rel[1] == ':');
}

}  // namespace

Loader::~Loader() { destroy(vfs_); }

bool Loader::read_profile(const u8* data, size_t n, Str& error) {
  return parse_profile(data, n, profile_, error);
}

bool Loader::extract_library(size_t mod, const Str& rel_in, Str& path) {
  Str rel = clean_folder(rel_in);
  if (!stays_inside(rel)) return false;
  if (!vfs_->is_archive(mod)) {
    path = join(vfs_->mod_base(mod), rel);
    return true;
  }
  Buffer data;
  if (!vfs_->read_mod_file(mod, rel, data)) return false;
  path = join(join(game_, Str::ascii("7thWorkshop\\LoadLibTemp")), rel);
  // Write only when the content differs, so a DLL that is already loaded elsewhere is untouched.
  FileHandle* existing = fs_.open(path);
  if (existing) {
    bool same = existing->size() == data.size();
    if (same && data.size()) {
      Buffer have(data.size());
      same = existing->read(0, have.data(), have.size()) &&
             __builtin_memcmp(have.data(), data.data(), data.size()) == 0;
    }
    fs_.close(existing);
    if (same) return true;
  }
  return fs_.write_file(path, data.data(), data.size(), false);
}

void Loader::load_libraries(size_t m, StartupReport& report) {
  const ProfileMod& mod = profile_.mods[m];
  for (size_t i = 0; i < mod.libraries.size(); i++) {
    Str path;
    if (!extract_library(m, mod.libraries[i], path)) {
      report.library_failures++;
      log_line(log_, "Library DLL not found or not allowed: ", mod.libraries[i]);
      continue;
    }
    log_line(log_, "Loading library DLL ", path);
    u32 error = 0;
    if (platform_.load_library(path, error)) {
      report.libraries++;
    } else {
      report.library_failures++;
      if (log_.enabled()) {
        Str line = Str::ascii("Library DLL failed to load, error ");
        append_dec(line, error);
        line.append_ascii(": ");
        line.append(path);
        log_.line(line);
      }
    }
  }
}

void Loader::apply_patches(size_t m, StartupReport& report) {
  const ProfileMod& mod = profile_.mods[m];
  // Sources in the order upstream applies them: conditional folders, extra folders, the base.
  Vec<Str> sources;
  for (size_t i = 0; i < mod.conditionals.size(); i++)
    sources.push(join(clean_folder(mod.conditionals[i].folder), Str::ascii("hext")));
  for (size_t i = 0; i < mod.extra_folders.size(); i++)
    sources.push(join(clean_folder(mod.extra_folders[i]), Str::ascii("hext")));
  sources.push(Str::ascii("hext"));

  // The distinct patch names (relative to a hext folder), in the order upstream finds them: base,
  // conditional, extra.
  StrIndex seen;
  Vec<Str> names;
  for (size_t order = 0; order < sources.size(); order++) {
    size_t s = (order == 0) ? sources.size() - 1 : order - 1;
    Vec<Str> files;
    vfs_->list_mod_files(m, sources[s], files);
    Str prefix = sources[s];
    prefix.push('\\');
    for (size_t i = 0; i < files.size(); i++) {
      Str name = files[i].substr(prefix.size());
      if (seen.find(folded(name)) == StrIndex::npos) {
        seen.intern(folded(name));
        names.push(name);
      }
    }
  }
  for (size_t n = 0; n < names.size(); n++) {
    for (size_t s = 0; s < sources.size(); s++) {
      Str rel = join(sources[s], names[n]);
      Buffer data;
      if (!vfs_->read_mod_file(m, rel, data)) continue;
      if (log_.enabled()) {
        Str line = Str::ascii(">> Applying hext patch ");
        line.append(names[n]);
        line.append_ascii(" from mod ");
        line.append(vfs_->mod_base(m));
        log_.line(line);
      }
      HextFile* file = make<HextFile>();
      hext_parse(data.data(), data.size(), *file);
      if (file->has_delay) {
        if (file->delay_ok) {
          report.patches++;
          platform_.apply_later(file, file->delay_ms, names[n]);
        } else {
          report.patch_failures++;
          log_line(log_, "Error applying patch: the Delay value is not a number: ", names[n]);
          destroy(file);
        }
        continue;
      }
      Str failed;
      bool ok = hext_apply(*file, memory_, failed);
      if (ok && file->bad) {
        ok = false;
        failed = file->bad_text;
      }
      if (ok) {
        report.patches++;
      } else {
        report.patch_failures++;
        log_line(log_, "Error applying patch: ", failed);
      }
      destroy(file);
    }
  }
}

StartupReport Loader::startup(const Str& cwd) {
  StartupReport report;
  report.mods = static_cast<int>(profile_.mods.size());
  game_ = normalize_path(profile_.game, cwd);
  if (log_.enabled()) {
    log_line(log_, "FF7Path: ", profile_.game);
    log_line(log_, "ModPath: ", profile_.library);
    for (size_t i = 0; i < profile_.monitors.size(); i++)
      log_line(log_, "Monitored path: ", profile_.monitors[i]);
  }

  int bad_conditions = eval_.prepare(profile_.conds);
  (void)bad_conditions;

  VfsOptions options;
  options.spill_dir = join(game_, Str::ascii("7thWorkshop\\IroSpill"));
  destroy(vfs_);
  vfs_ = make<Vfs>(fs_, eval_, log_, profile_, ld::move(options));
  report.failed = vfs_->build(cwd);
  report.loaded = report.mods - report.failed;

  for (size_t m = 0; m < profile_.mods.size(); m++) {
    if (log_.enabled()) {
      Str line = Str::ascii("Mod ");
      append_dec(line, static_cast<i64>(m + 1));
      line.append_ascii(": ");
      line.append(profile_.mods[m].base);
      line.append_ascii(vfs_->mod_ok(m) ? "" : " (skipped)");
      log_.line(line);
    }
  }
  for (size_t m = 0; m < profile_.mods.size(); m++)
    if (vfs_->mod_ok(m)) load_libraries(m, report);

  if (log_.enabled()) log_.line(Str::ascii("\nLoading hext patches:"));
  for (size_t m = profile_.mods.size(); m-- > 0;)
    if (vfs_->mod_ok(m)) apply_patches(m, report);
  return report;
}

}  // namespace ld
