#include "profile.h"

#include "text.h"

namespace ld {

namespace {

constexpr int kMaxDepth = 64;

struct Fail {
  Str* error;
  size_t line = 0;
  bool operator()(const char* why) {
    error->clear();
    error->append_ascii("line ");
    append_line();
    error->append_ascii(": ");
    error->append_ascii(why);
    return false;
  }
  void append_line() {
    char buf[24];
    int n = 0;
    size_t v = line;
    do {
      buf[n++] = static_cast<char>('0' + v % 10);
      v /= 10;
    } while (v);
    while (n) error->push(static_cast<wchar>(buf[--n]));
  }
};

bool unescape(const Str& raw, Str& out) {
  out.clear();
  for (size_t i = 0; i < raw.size(); i++) {
    wchar c = raw[i];
    if (c != '\\') {
      out.push(c);
      continue;
    }
    if (i + 1 >= raw.size()) return false;
    wchar n = raw[++i];
    if (n == 't') out.push('\t');
    else if (n == 'n') out.push('\n');
    else if (n == 'r') out.push('\r');
    else if (n == '\\') out.push('\\');
    else return false;
  }
  return true;
}

struct ExprParser {
  const Str& text;
  Vec<Cond>& pool;
  size_t at = 0;

  wchar peek() const { return at < text.size() ? text[at] : 0; }
  bool starts(const char* word) const {
    size_t i = 0;
    for (; word[i]; i++)
      if (at + i >= text.size() || text[at + i] != static_cast<wchar>(word[i])) return false;
    return true;
  }

  // Parses one node and returns its pool index, or npos.
  u32 node(int depth) {
    if (depth > kMaxDepth) return StrIndex::npos;
    Cond::Kind kind;
    size_t len;
    if (starts("and(")) { kind = Cond::And; len = 4; }
    else if (starts("or(")) { kind = Cond::Or; len = 3; }
    else if (starts("not(")) { kind = Cond::Not; len = 4; }
    else if (starts("var(")) { kind = Cond::Var; len = 4; }
    else return StrIndex::npos;
    at += len;
    u32 id = static_cast<u32>(pool.size());
    pool.add().kind = kind;
    if (kind == Cond::Var) {
      Str spec, values;
      if (!string(';', spec) || peek() != ';') return StrIndex::npos;
      at++;
      if (!string(')', values) || peek() != ')') return StrIndex::npos;
      at++;
      pool[id].spec = spec;
      pool[id].values = values;
      return id;
    }
    Vec<u32> kids;
    if (peek() == ')') {
      at++;
    } else {
      for (;;) {
        u32 child = node(depth + 1);
        if (child == StrIndex::npos) return StrIndex::npos;
        kids.push(child);
        if (peek() == ',') {
          at++;
          continue;
        }
        if (peek() != ')') return StrIndex::npos;
        at++;
        break;
      }
    }
    if (kind == Cond::Not && kids.size() != 1) return StrIndex::npos;
    pool[id].children = ld::move(kids);
    return id;
  }

  // Reads text up to an unescaped STOP; a backslash makes the next character literal.
  bool string(wchar stop, Str& out) {
    while (at < text.size()) {
      wchar c = text[at];
      if (c == '\\') {
        if (at + 1 >= text.size()) return false;
        out.push(text[at + 1]);
        at += 2;
      } else if (c == stop) {
        return true;
      } else if (c == '(' || c == ')' || c == ',' || c == ';') {
        return false;
      } else {
        out.push(c);
        at++;
      }
    }
    return true;
  }
};

}  // namespace

bool parse_profile(const u8* data, size_t size, Profile& out, Str& error) {
  Fail fail{&error};
  Str text;
  if (!utf8_to_str(reinterpret_cast<const char*>(data), size, text)) {
    error = Str::ascii("a profile is UTF-8 text");
    return false;
  }
  for (size_t i = 0; i < text.size(); i++)
    if (text[i] == '\r') {
      error = Str::ascii("a profile uses LF line ends");
      return false;
    }
  if (text.empty() || text[text.size() - 1] != '\n') {
    error = Str::ascii("a profile ends with a line feed");
    return false;
  }
  text.truncate(text.size() - 1);

  Vec<Str> lines;
  split(text, '\n', lines);
  if (lines[0] != Str::ascii("7thdroid-profile 1")) {
    error = Str::ascii("not a version 1 profile");
    return false;
  }

  bool seen_log = false, seen_game = false, seen_library = false;
  ProfileMod* mod = nullptr;
  CondFolder* folder = nullptr;

  for (size_t n = 1; n < lines.size(); n++) {
    fail.line = n + 1;
    Vec<Str> raw;
    split(lines[n], '\t', raw);
    Vec<Str> f;
    for (size_t i = 0; i < raw.size(); i++) {
      if (!unescape(raw[i], f.add())) return fail("a field has a bad backslash sequence");
    }
    auto count = [&](size_t want) { return f.size() == want + 1; };
    const Str& k = f[0];

    if (k == Str::ascii("log")) {
      if (!count(2)) return fail("log takes 2 fields");
      if (seen_log) return fail("log appears twice");
      if (f[2] != Str::ascii("0") && f[2] != Str::ascii("1")) return fail("log's flag is 0 or 1");
      seen_log = out.has_log = true;
      out.log_path = f[1];
      out.detailed = f[2] == Str::ascii("1");
    } else if (k == Str::ascii("game") || k == Str::ascii("library")) {
      if (!count(1)) return fail("game and library take 1 field");
      bool is_game = k == Str::ascii("game");
      if (is_game ? seen_game : seen_library) return fail("a record appears twice");
      (is_game ? seen_game : seen_library) = true;
      (is_game ? out.game : out.library) = f[1];
    } else if (k == Str::ascii("game-file")) {
      if (!count(1)) return fail("game-file takes 1 field");
      out.game_files.push(f[1]);
    } else if (k == Str::ascii("monitor")) {
      if (!count(1)) return fail("monitor takes 1 field");
      out.monitors.push(f[1]);
    } else if (k == Str::ascii("mod")) {
      if (!count(1)) return fail("mod takes 1 field");
      mod = &out.mods.add();
      mod->base = f[1];
      folder = nullptr;
    } else if (k == Str::ascii("extra-folder") || k == Str::ascii("conditional-folder") ||
               k == Str::ascii("load-library")) {
      if (!count(1)) return fail("this record takes 1 field");
      if (!mod) return fail("this record comes before any mod");
      if (k == Str::ascii("extra-folder")) {
        mod->extra_folders.push(f[1]);
      } else if (k == Str::ascii("load-library")) {
        mod->libraries.push(f[1]);
      } else {
        folder = &mod->conditionals.add();
        folder->folder = f[1];
      }
    } else if (k == Str::ascii("condition")) {
      if (!count(2)) return fail("condition takes 2 fields");
      if (!folder) return fail("condition comes before any conditional-folder");
      Str apply = f[1] == Str::ascii("*") ? Str() : f[1];
      for (size_t i = 0; i < folder->apply_to.size(); i++)
        if (folder->apply_to[i] == apply) return fail("two conditions for one file");
      ExprParser parser{f[2], out.conds};
      u32 root = parser.node(0);
      if (root == StrIndex::npos || parser.at != f[2].size()) return fail("bad condition");
      folder->apply_to.push(apply);
      folder->roots.push(root);
    } else {
      return fail("unknown record");
    }
  }
  if (!seen_game || !seen_library) {
    error = Str::ascii("a profile needs game and library records");
    return false;
  }
  return true;
}

}  // namespace ld
