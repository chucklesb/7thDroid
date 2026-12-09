#include "vfs.h"

#include "text.h"

namespace ld {

Str clean_folder(const Str& in) {
  Str s;
  for (size_t i = 0; i < in.size(); i++) s.push(in[i] == '/' ? static_cast<wchar>('\\') : in[i]);
  size_t a = 0;
  for (;;) {
    if (a + 1 < s.size() && s[a] == '.' && s[a + 1] == '\\') a += 2;
    else if (a < s.size() && s[a] == '\\') a++;
    else break;
  }
  size_t b = s.size();
  while (b > a && s[b - 1] == '\\') b--;
  return s.substr(a, b - a);
}

struct Vfs::CacheItem {
  i32 archive = -1;
  u32 entry = 0;
  Buffer data;
  int refs = 0;
  u64 stamp = 0;
};

namespace {

struct BufferSink final : Sink {
  Buffer* out;
  explicit BufferSink(Buffer& b) : out(&b) {}
  bool write(const u8* p, size_t n) override {
    out->append(p, n);
    return true;
  }
};

struct FileSink final : Sink {
  FileSystem& fs;
  const Str& path;
  bool first = true;
  FileSink(FileSystem& f, const Str& p) : fs(f), path(p) {}
  bool write(const u8* p, size_t n) override {
    bool ok = fs.write_file(path, p, n, !first);
    first = false;
    return ok;
  }
};

Str join(const Str& a, const Str& b) {
  Str s = a;
  if (!s.empty() && !b.empty()) s.push('\\');
  s.append(b);
  return s;
}

bool is_rooted(const Str& p) {
  if (p.empty()) return false;
  if (p[0] == '\\' || p[0] == '/') return true;
  return p.size() >= 2 && p[1] == ':';
}

bool has_extension(const Str& key) {
  size_t slash = 0;
  for (size_t i = 0; i < key.size(); i++)
    if (key[i] == '\\') slash = i + 1;
  for (size_t i = slash; i < key.size(); i++)
    if (key[i] == '.') return true;
  return false;
}

}  // namespace

Vfs::~Vfs() {
  for (size_t i = 0; i < cache_.size(); i++) destroy(cache_[i]);
  for (size_t i = 0; i < archives_.size(); i++) destroy(archives_[i]);
}

void Vfs::report_once(const Str& line) {
  for (size_t i = 0; i < reported_.size(); i++)
    if (reported_[i] == line) return;
  reported_.push(line);
  if (log_.enabled()) log_.line(line);
}

void Vfs::add(u32 mod, i32 archive, u32 entry, u32 cfolder, const Str& key, Str file, u64 size) {
  Str k = folded(key);
  u32 id = keys_.intern(k);
  if (id == head_.size()) {
    head_.push(StrIndex::npos);
    tail_.push(StrIndex::npos);
    // Remember every folder prefix, for directory checks.
    for (size_t i = 0; i < k.size(); i++)
      if (k[i] == '\\') folders_.intern(k.substr(0, i));
  }
  u32 at = static_cast<u32>(candidates_.size());
  Candidate& c = candidates_.add();
  c.mod = mod;
  c.archive = archive;
  c.entry = entry;
  c.cfolder = cfolder;
  c.file = ld::move(file);
  c.size = size;
  if (tail_[id] == StrIndex::npos) head_[id] = at;
  else candidates_[tail_[id]].next = at;
  tail_[id] = at;
}

void Vfs::add_folder_mod_files(u32 mod, const Str& folder, u32 cfolder) {
  const Str& base = profile_.mods[mod].base;
  Vec<FileEntry> files;
  if (!fs_.list_tree(join(base, folder), files)) {
    if (log_.enabled()) {
      Str line = Str::ascii("Mod folder missing, skipped: ");
      line.append(join(base, folder));
      log_.line(line);
    }
    return;
  }
  for (size_t i = 0; i < files.size(); i++)
    add(mod, -1, 0, cfolder, files[i].path, join(folder, files[i].path), files[i].size);
}

void Vfs::add_archive_files(u32 mod, i32 archive, const Str& folder, u32 cfolder) {
  IroArchive& arc = *archives_[archive];
  Str prefix = folded(folder);
  if (!prefix.empty()) prefix.push('\\');
  bool any = false;
  for (size_t i = 0; i < arc.count(); i++) {
    const IroEntry& e = arc.entry(static_cast<u32>(i));
    if (!starts_with_folded(e.name, prefix)) continue;
    any = true;
    add(mod, archive, static_cast<u32>(i), cfolder, e.name.substr(prefix.size()), e.name,
        static_cast<u64>(e.length < 0 ? 0 : e.length));
  }
  if (!any && !folder.empty() && log_.enabled()) {
    Str line = Str::ascii("Mod folder missing, skipped: ");
    line.append(arc.path());
    line.append_ascii(" / ");
    line.append(folder);
    log_.line(line);
  }
}

int Vfs::build(const Str& cwd) {
  cwd_ = cwd;
  game_ = normalize_path(profile_.game, cwd);
  for (size_t i = 0; i < profile_.monitors.size(); i++)
    monitors_.push(normalize_path(profile_.monitors[i], cwd));
  for (size_t i = 0; i < profile_.game_files.size(); i++)
    game_files_.intern(folded(clean_folder(profile_.game_files[i])));

  int failed = 0;
  mods_.resize(profile_.mods.size());
  for (u32 m = 0; m < profile_.mods.size(); m++) {
    ProfileMod& mod = profile_.mods[m];
    ModState& st = mods_[m];
    if (ends_with_folded(mod.base, ".iro")) {
      IroArchive* arc = make<IroArchive>();
      Str why;
      if (!arc->open(fs_, mod.base, why)) {
        destroy(arc);
        failed++;
        if (log_.enabled()) {
          Str line = Str::ascii("Mod skipped, its archive cannot be used: ");
          line.append(mod.base);
          line.append_ascii(": ");
          line.append(why);
          log_.line(line);
        }
        continue;
      }
      st.archive = static_cast<i32>(archives_.size());
      archives_.push(arc);
      if (log_.detailed()) {
        Str line = Str::ascii("IrosArc: opened ");
        line.append(mod.base);
        line.append_ascii(", contains ");
        append_dec(line, static_cast<i64>(arc->count()));
        line.append_ascii(" files");
        log_.line(line);
      }
    } else if (!fs_.is_dir(mod.base)) {
      failed++;
      if (log_.enabled()) {
        Str line = Str::ascii("Mod skipped, its folder is missing: ");
        line.append(mod.base);
        log_.line(line);
      }
      continue;
    }
    st.ok = true;

    auto add_folder = [&](const Str& folder, u32 cfolder) {
      if (st.archive >= 0) add_archive_files(m, st.archive, folder, cfolder);
      else add_folder_mod_files(m, folder, cfolder);
    };
    for (u32 c = 0; c < mod.conditionals.size(); c++) {
      u32 ref = static_cast<u32>(cfolders_.size());
      cfolders_.push(CFolderRef{m, c});
      add_folder(clean_folder(mod.conditionals[c].folder), ref);
    }
    for (size_t e = 0; e < mod.extra_folders.size(); e++)
      add_folder(clean_folder(mod.extra_folders[e]), StrIndex::npos);
    if (mod.conditionals.empty() && mod.extra_folders.empty()) add_folder(Str(), StrIndex::npos);
  }
  return failed;
}

bool Vfs::cfolder_active(u32 cfolder, const Str& key) {
  const CFolderRef& ref = cfolders_[cfolder];
  const CondFolder& cf = profile_.mods[ref.mod].conditionals[ref.index];
  u32 root = StrIndex::npos;
  for (size_t i = 0; i < cf.apply_to.size(); i++)
    if (equal_folded(cf.apply_to[i], key)) root = cf.roots[i];
  if (root == StrIndex::npos)
    for (size_t i = 0; i < cf.apply_to.size(); i++)
      if (cf.apply_to[i].empty()) root = cf.roots[i];
  if (root == StrIndex::npos) {
    Str line = Str::ascii("Folder ");
    line.append(cf.folder);
    line.append_ascii(" has no condition for ");
    line.append(key);
    report_once(line);
    return false;
  }
  bool active = eval_.eval(profile_.conds, root);
  if (log_.detailed()) {
    Str line = Str::ascii("Folder ");
    line.append(cf.folder);
    line.append_ascii(" file ");
    line.append(key);
    line.append_ascii(active ? " has become ACTIVE" : " has become INACTIVE");
    log_.line(line);
  }
  return active;
}

const Candidate* Vfs::map(const Str& key) {
  u32 id = keys_.find(folded(key));
  if (id == StrIndex::npos) return nullptr;
  for (u32 at = head_[id]; at != StrIndex::npos; at = candidates_[at].next) {
    const Candidate& c = candidates_[at];
    if (c.cfolder == StrIndex::npos || cfolder_active(c.cfolder, key)) return &c;
  }
  return nullptr;
}

bool Vfs::is_game_path(const Str& path, Str& normalized) {
  normalized = normalize_path(path, cwd_);
  Str rel;
  if (relative_to(normalized, game_, rel)) return true;
  if (is_rooted(path)) return false;
  // A relative path when the working directory is not the game folder: use the list of game files.
  Str only = normalize_path(path, Str::ascii("C:\\"));
  Str under;
  if (!relative_to(only, Str::ascii("C:"), under)) return false;
  if (game_files_.find(folded(under)) == StrIndex::npos) return false;
  normalized = game_;
  normalized.push('\\');
  normalized.append(under);
  return true;
}

Resolution Vfs::resolve(const Str& path) {
  Resolution r;
  Str p;
  if (!is_game_path(path, p)) return r;
  r.game_path = true;
  r.key = p;  // until a key matches, the normalised path is what the caller logs
  auto take = [&](const Str& key) {
    const Candidate* c = map(key);
    if (!c) return false;
    r.key = key;
    r.candidate = c;
    if (c->archive >= 0) {
      r.kind = Resolution::Entry;
    } else {
      r.kind = Resolution::File;
      r.real_path = join(profile_.mods[c->mod].base, c->file);
    }
    return true;
  };
  Str key;
  for (size_t i = 0; i < monitors_.size(); i++)
    if (relative_to(p, monitors_[i], key) && take(key)) return r;
  if (relative_to(p, game_, key) && take(key)) return r;
  if (key.empty()) return r;
  if (!has_extension(key) && has_folder(key) && !fs_.is_dir(p)) r.make_dir = p;
  return r;
}

void Vfs::key_prefixes(const Str& dir, Vec<Str>& out) {
  Str rel;
  for (size_t i = 0; i < monitors_.size(); i++) {
    if (relative_to(dir, monitors_[i], rel)) out.push(rel);
    else if (equal_folded(dir, monitors_[i])) out.push(Str());
  }
  if (relative_to(dir, game_, rel)) out.push(rel);
  else if (equal_folded(dir, game_)) out.push(Str());
}

namespace {
bool less_folded(const Str& a, const Str& b) {
  size_t n = min_of(a.size(), b.size());
  for (size_t i = 0; i < n; i++) {
    wchar x = fold(a[i]), y = fold(b[i]);
    if (x != y) return x < y;
  }
  return a.size() < b.size();
}

void sort_names(Vec<Str>& v) {
  // insertion sort: listings are short
  for (size_t i = 1; i < v.size(); i++)
    for (size_t j = i; j > 0 && less_folded(v[j], v[j - 1]); j--) swap(v[j], v[j - 1]);
}
}  // namespace

void Vfs::list_children(const Str& prefix, Vec<Str>& folders, Vec<Str>& files) {
  Str want = folded(prefix);
  if (!want.empty()) want.push('\\');
  Vec<Str> seen_folder, seen_file;
  for (size_t id = 0; id < keys_.size(); id++) {
    const Str& k = keys_.key(static_cast<u32>(id));
    if (k.size() <= want.size() || !starts_with_folded(k, want)) continue;
    // Only keys that have a usable candidate matter; conditions are evaluated at open time.
    size_t cut = k.size();
    for (size_t i = want.size(); i < k.size(); i++)
      if (k[i] == '\\') {
        cut = i;
        break;
      }
    Str name = k.substr(want.size(), cut - want.size());
    bool is_folder = cut < k.size();
    Vec<Str>& list = is_folder ? seen_folder : seen_file;
    bool dup = false;
    for (size_t i = 0; i < list.size(); i++)
      if (list[i] == name) dup = true;
    if (!dup) list.push(name);
  }
  // A name that is both (a file and a folder) is listed as a folder.
  for (size_t i = 0; i < seen_file.size(); i++) {
    bool is_folder = false;
    for (size_t j = 0; j < seen_folder.size(); j++)
      if (seen_folder[j] == seen_file[i]) is_folder = true;
    if (!is_folder) files.push(seen_file[i]);
  }
  for (size_t i = 0; i < seen_folder.size(); i++) folders.push(seen_folder[i]);
  sort_names(folders);
  sort_names(files);
}

bool Vfs::candidate_size(const Candidate& c, u64& size) {
  if (c.archive < 0) {
    size = c.size;
    return true;
  }
  return archives_[c.archive]->decoded_size(c.entry, size);
}

// ---- archive entries ------------------------------------------------------------------

void Vfs::evict(u64 needed) {
  while (cache_bytes_ + needed > options_.cache_limit) {
    size_t victim = cache_.size();
    for (size_t i = 0; i < cache_.size(); i++)
      if (cache_[i]->refs == 0 && (victim == cache_.size() || cache_[i]->stamp < cache_[victim]->stamp))
        victim = i;
    if (victim == cache_.size()) return;
    cache_bytes_ -= cache_[victim]->data.size();
    destroy(cache_[victim]);
    cache_[victim] = cache_.back();
    cache_.pop();
  }
}

Vfs::CacheItem* Vfs::load_cached(IroArchive& arc, i32 archive_id, u32 entry, u64 size, bool& damaged) {
  damaged = false;
  for (size_t i = 0; i < cache_.size(); i++)
    if (cache_[i]->archive == archive_id && cache_[i]->entry == entry) return cache_[i];
  evict(size);
  if (cache_bytes_ + size > options_.cache_limit) return nullptr;
  CacheItem* item = make<CacheItem>();
  item->archive = archive_id;
  item->entry = entry;
  item->data.reserve(static_cast<size_t>(size));
  BufferSink sink(item->data);
  if (!arc.decode(entry, sink) || item->data.size() != size) {
    destroy(item);
    damaged = true;
    return nullptr;
  }
  cache_bytes_ += item->data.size();
  cache_.push(item);
  return item;
}

EntryStream* Vfs::open_entry(const Candidate& c) {
  if (c.archive < 0) return nullptr;
  IroArchive& arc = *archives_[c.archive];
  u64 size;
  if (!arc.decoded_size(c.entry, size)) return nullptr;
  EntryStream* s = make<EntryStream>();
  s->archive_ = &arc;
  s->entry_ = c.entry;
  s->size_ = size;
  if (IroArchive::packing(arc.entry(c.entry)) == Packing::Stored) {
    s->mode_ = EntryStream::Stored;
    return s;
  }
  if (size <= options_.cache_limit) {
    bool damaged;
    CacheItem* item = load_cached(arc, c.archive, c.entry, size, damaged);
    if (damaged) {
      destroy(s);
      return nullptr;
    }
    if (item) {
      item->refs++;
      item->stamp = ++tick_;
      s->mode_ = EntryStream::Cached;
      s->cache_ = item;
      return s;
    }
  }
  // Too large, or the cache is full of entries in use: decode to a file and serve from there.
  Str path = options_.spill_dir;
  path.push('\\');
  append_dec(path, ++spill_serial_);
  path.append_ascii(".tmp");
  FileSink sink(fs_, path);
  bool ok = arc.decode(c.entry, sink);
  if (ok && size == 0) ok = fs_.write_file(path, nullptr, 0, false);
  FileHandle* f = ok ? fs_.open(path) : nullptr;
  if (!f) {
    fs_.remove_file(path);
    destroy(s);
    return nullptr;
  }
  s->mode_ = EntryStream::Spilled;
  s->spill_ = f;
  s->spill_path_ = path;
  return s;
}

i64 Vfs::read_entry(EntryStream* s, u64 pos, void* out, size_t n) {
  if (pos >= s->size_) return 0;
  if (n > s->size_ - pos) n = static_cast<size_t>(s->size_ - pos);
  if (n == 0) return 0;
  switch (s->mode_) {
    case EntryStream::Stored:
      return s->archive_->read_stored(s->entry_, pos, out, n) ? static_cast<i64>(n) : -1;
    case EntryStream::Cached: {
      CacheItem* item = static_cast<CacheItem*>(s->cache_);
      item->stamp = ++tick_;
      __builtin_memcpy(out, item->data.data() + pos, n);
      return static_cast<i64>(n);
    }
    case EntryStream::Spilled:
      return s->spill_->read(pos, out, n) ? static_cast<i64>(n) : -1;
  }
  return -1;
}

void Vfs::close_entry(EntryStream* s) {
  if (!s) return;
  if (s->mode_ == EntryStream::Cached) {
    static_cast<CacheItem*>(s->cache_)->refs--;
  } else if (s->mode_ == EntryStream::Spilled) {
    fs_.close(s->spill_);
    fs_.remove_file(s->spill_path_);
  }
  destroy(s);
}

// ---- mod files that are not game files -------------------------------------------------

void Vfs::list_mod_files(size_t mod, const Str& folder_in, Vec<Str>& names) {
  if (!mods_[mod].ok) return;
  Str folder = clean_folder(folder_in);
  if (mods_[mod].archive >= 0) {
    IroArchive& arc = *archives_[mods_[mod].archive];
    Str prefix = folded(folder);
    if (!prefix.empty()) prefix.push('\\');
    for (size_t i = 0; i < arc.count(); i++)
      if (starts_with_folded(arc.entry(static_cast<u32>(i)).name, prefix))
        names.push(arc.entry(static_cast<u32>(i)).name);
    return;
  }
  Vec<FileEntry> files;
  if (!fs_.list_tree(join(profile_.mods[mod].base, folder), files)) return;
  for (size_t i = 0; i < files.size(); i++) names.push(join(folder, files[i].path));
}

bool Vfs::read_mod_file(size_t mod, const Str& rel_path, Buffer& out) {
  if (!mods_[mod].ok) return false;
  if (mods_[mod].archive >= 0) {
    IroArchive& arc = *archives_[mods_[mod].archive];
    u32 id = arc.find(rel_path);
    if (id == StrIndex::npos) return false;
    BufferSink sink(out);
    return arc.decode(id, sink);
  }
  FileHandle* f = fs_.open(join(profile_.mods[mod].base, rel_path));
  if (!f) return false;
  bool ok = true;
  u64 size = f->size();
  if (size > (256u << 20)) ok = false;
  if (ok && size) {
    out.resize(static_cast<size_t>(size));
    ok = f->read(0, out.data(), out.size());
  }
  fs_.close(f);
  return ok;
}

}  // namespace ld
