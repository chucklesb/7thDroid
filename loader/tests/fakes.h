// Host implementations of the core's interfaces, for tests.
#pragma once

#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <map>
#include <string>
#include <vector>

#include "cond.h"
#include "env.h"
#include "fs.h"
#include "hext.h"
#include "harness.h"
#include "loader.h"

namespace t {

// Windows paths on a POSIX tree: `C:\a\b` is `<root>/a/b`. Names are compared as written.
class HostFs final : public ld::FileSystem {
 public:
  explicit HostFs(std::string root) : root_(std::move(root)) {}

  std::string map(const ld::Str& path) const {
    std::string s = to_std(path);
    if (s.size() >= 2 && s[1] == ':') s = s.substr(2);
    for (char& c : s)
      if (c == '\\') c = '/';
    return root_ + s;
  }

  struct File final : ld::FileHandle {
    int fd = -1;
    uint64_t length = 0;
    uint64_t size() const override { return length; }
    bool read(uint64_t offset, void* out, size_t n) override {
      if (offset + n > length) return false;
      size_t done = 0;
      while (done < n) {
        ssize_t r = pread(fd, static_cast<char*>(out) + done, n - done, offset + done);
        if (r <= 0) return false;
        done += static_cast<size_t>(r);
      }
      return true;
    }
  };

  ld::FileHandle* open(const ld::Str& path) override {
    int fd = ::open(map(path).c_str(), O_RDONLY);
    if (fd < 0) return nullptr;
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode)) {
      ::close(fd);
      return nullptr;
    }
    File* f = new File;
    f->fd = fd;
    f->length = static_cast<uint64_t>(st.st_size);
    opened++;
    return f;
  }
  void close(ld::FileHandle* h) override {
    File* f = static_cast<File*>(h);
    ::close(f->fd);
    delete f;
    opened--;
  }
  bool is_dir(const ld::Str& path) override {
    struct stat st;
    return stat(map(path).c_str(), &st) == 0 && S_ISDIR(st.st_mode);
  }
  bool list_tree(const ld::Str& dir, ld::Vec<ld::FileEntry>& out) override {
    if (!is_dir(dir)) return false;
    walk(map(dir), "", out);
    return true;
  }
  bool make_dir(const ld::Str& dir) override { return mkdirs(map(dir)); }
  bool write_file(const ld::Str& path, const uint8_t* data, size_t n, bool append) override {
    std::string p = map(path);
    size_t slash = p.rfind('/');
    if (slash != std::string::npos) mkdirs(p.substr(0, slash));
    FILE* f = fopen(p.c_str(), append ? "ab" : "wb");
    if (!f) return false;
    bool ok = n == 0 || fwrite(data, 1, n, f) == n;
    fclose(f);
    return ok;
  }
  void remove_file(const ld::Str& path) override { unlink(map(path).c_str()); }

  int opened = 0;  // handles still open

 private:
  static bool mkdirs(const std::string& p) {
    struct stat st;
    if (stat(p.c_str(), &st) == 0) return S_ISDIR(st.st_mode);
    size_t slash = p.rfind('/');
    if (slash != std::string::npos && slash > 0) mkdirs(p.substr(0, slash));
    return mkdir(p.c_str(), 0755) == 0;
  }
  void walk(const std::string& dir, const std::string& rel, ld::Vec<ld::FileEntry>& out) {
    DIR* d = opendir(dir.c_str());
    if (!d) return;
    std::vector<std::string> names;
    while (dirent* e = readdir(d)) {
      std::string n = e->d_name;
      if (n != "." && n != "..") names.push_back(n);
    }
    closedir(d);
    std::sort(names.begin(), names.end());
    for (const std::string& n : names) {
      std::string full = dir + "/" + n;
      struct stat st;
      if (stat(full.c_str(), &st) != 0) continue;
      std::string r = rel.empty() ? n : rel + "\\" + n;
      if (S_ISDIR(st.st_mode)) {
        walk(full, r, out);
      } else {
        ld::FileEntry& fe = out.add();
        fe.path = S(r);
        fe.size = static_cast<uint64_t>(st.st_size);
      }
    }
  }
  std::string root_;
};

// Game memory as a sparse byte map; also the Memory the patches write to.
class FakeMemory final : public ld::Memory {
 public:
  std::map<uint32_t, uint8_t> bytes;
  std::vector<std::string> writes;  // "addr:hex hex ..." per write
  std::vector<std::pair<uint32_t, size_t>> unprotected;

  void set(uint32_t addr, std::initializer_list<uint8_t> v) {
    for (uint8_t b : v) bytes[addr++] = b;
  }
  void set32(uint32_t addr, uint32_t v) {
    set(addr, {uint8_t(v), uint8_t(v >> 8), uint8_t(v >> 16), uint8_t(v >> 24)});
  }
  bool get(uint32_t addr, void* out, size_t n) const {
    for (size_t i = 0; i < n; i++) {
      auto it = bytes.find(addr + uint32_t(i));
      if (it == bytes.end()) return false;
      static_cast<uint8_t*>(out)[i] = it->second;
    }
    return true;
  }
  bool read32(uint32_t addr, uint32_t& out) override { return get(addr, &out, 4); }
  bool write(uint32_t addr, const uint8_t* data, size_t n) override {
    char head[24];
    snprintf(head, sizeof head, "%x:", addr);
    std::string w = head;
    for (size_t i = 0; i < n; i++) {
      bytes[addr + uint32_t(i)] = data[i];
      char b[4];
      snprintf(b, sizeof b, "%02x", data[i]);
      w += (i ? " " : "") + std::string(b);
    }
    writes.push_back(w);
    return true;
  }
  bool make_writable(uint32_t addr, size_t n) override {
    unprotected.push_back({addr, n});
    return true;
  }
};

class FakeEnv final : public ld::Env {
 public:
  FakeMemory* memory = nullptr;
  ld::LocalTime time{2026, 12, 8, 13, 30, 45};
  std::vector<uint32_t> randoms;  // consumed in order, then 0
  size_t next_random = 0;
  int64_t now = 1000;
  int reads = 0;

  bool read_memory(uint32_t addr, void* out, size_t n) override {
    reads++;
    return memory && memory->get(addr, out, n);
  }
  ld::LocalTime local_time() override { return time; }
  uint32_t random(uint32_t n) override {
    uint32_t v = next_random < randoms.size() ? randoms[next_random++] : 0;
    return v % n;
  }
  int64_t seconds() override { return now; }
};

class TestLog final : public ld::Log {
 public:
  bool on = true, detail = true;
  std::vector<std::string> lines;
  bool enabled() const override { return on; }
  bool detailed() const override { return on && detail; }
  void line(const ld::Str& text) override { lines.push_back(to_std(text)); }
  bool has(const std::string& part) const {
    for (const std::string& l : lines)
      if (l.find(part) != std::string::npos) return true;
    return false;
  }
  int count(const std::string& part) const {
    int n = 0;
    for (const std::string& l : lines)
      if (l.find(part) != std::string::npos) n++;
    return n;
  }
};

class FakePlatform final : public ld::Platform {
 public:
  std::vector<std::string> loaded;
  std::vector<std::string> fail_paths;  // substrings that make load_library fail
  struct Later {
    ld::HextFile* file;
    int delay;
    std::string name;
  };
  std::vector<Later> later;
  bool load_library(const ld::Str& path, uint32_t& error) override {
    std::string p = to_std(path);
    loaded.push_back(p);
    for (const std::string& f : fail_paths)
      if (p.find(f) != std::string::npos) {
        error = 126;
        return false;
      }
    return true;
  }
  void apply_later(ld::HextFile* file, int32_t delay, ld::Str name) override {
    later.push_back({file, delay, to_std(name)});
  }
  ~FakePlatform() {
    for (Later& l : later) ld::destroy(l.file);
  }
};

// A temp directory removed at the end.
struct TempDir {
  std::string path;
  TempDir() {
    char buf[] = "/tmp/ldtest-XXXXXX";
    path = mkdtemp(buf);
  }
  ~TempDir() {
    std::string cmd = "rm -rf '" + path + "'";
    if (system(cmd.c_str()) != 0) {}
  }
  void put(const std::string& rel, const std::string& data) const {
    std::string full = path + "/" + rel;
    for (size_t i = 1; i < full.size(); i++)
      if (full[i] == '/') mkdir(full.substr(0, i).c_str(), 0755);
    FILE* f = fopen(full.c_str(), "wb");
    if (f) {
      fwrite(data.data(), 1, data.size(), f);
      fclose(f);
    }
  }
};

}  // namespace t

namespace t {

inline std::string fixtures_dir() {
  const char* d = getenv("LD_FIXTURES");
  if (!d) {
    printf("    LD_FIXTURES is not set\n");
    failures++;
    return "";
  }
  return d;
}

inline std::string read_file(const std::string& path) {
  std::string out;
  FILE* f = fopen(path.c_str(), "rb");
  if (!f) return out;
  char buf[65536];
  size_t n;
  while ((n = fread(buf, 1, sizeof buf, f)) > 0) out.append(buf, n);
  fclose(f);
  return out;
}

// Builds profile text: add() writes one record, escaping backslashes and tabs in each field.
class ProfileText {
 public:
  ProfileText() { text_ = "7thdroid-profile 1\n"; }
  ProfileText& add(std::initializer_list<std::string> fields) {
    bool first = true;
    for (const std::string& f : fields) {
      if (!first) text_ += '\t';
      first = false;
      for (char c : f) {
        if (c == '\\') text_ += "\\\\";
        else if (c == '\t') text_ += "\\t";
        else if (c == '\n') text_ += "\\n";
        else text_ += c;
      }
    }
    text_ += '\n';
    return *this;
  }
  const std::string& str() const { return text_; }

 private:
  std::string text_;
};

inline bool parse_text(const std::string& text, ld::Profile& out, std::string* error = nullptr) {
  ld::Str why;
  bool ok = ld::parse_profile(reinterpret_cast<const uint8_t*>(text.data()), text.size(), out, why);
  if (error) *error = to_std(why);
  return ok;
}

}  // namespace t
