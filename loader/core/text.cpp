#include "text.h"

namespace ld {

bool utf8_to_str(const char* p, size_t n, Str& out) {
  out.clear();
  size_t i = 0;
  while (i < n) {
    u32 c = static_cast<u8>(p[i]);
    u32 extra;
    u32 min;
    if (c < 0x80) {
      extra = 0;
      min = 0;
    } else if ((c & 0xE0) == 0xC0) {
      c &= 0x1F;
      extra = 1;
      min = 0x80;
    } else if ((c & 0xF0) == 0xE0) {
      c &= 0x0F;
      extra = 2;
      min = 0x800;
    } else if ((c & 0xF8) == 0xF0) {
      c &= 0x07;
      extra = 3;
      min = 0x10000;
    } else {
      return false;
    }
    if (i + 1 + extra > n) return false;
    for (u32 k = 1; k <= extra; k++) {
      u32 d = static_cast<u8>(p[i + k]);
      if ((d & 0xC0) != 0x80) return false;
      c = (c << 6) | (d & 0x3F);
    }
    if (c < min || c > 0x10FFFF || (c >= 0xD800 && c <= 0xDFFF)) return false;
    i += 1 + extra;
    if (c >= 0x10000) {
      c -= 0x10000;
      out.push(static_cast<wchar>(0xD800 + (c >> 10)));
      out.push(static_cast<wchar>(0xDC00 + (c & 0x3FF)));
    } else {
      out.push(static_cast<wchar>(c));
    }
  }
  return true;
}

void str_to_utf8(const Str& s, Buffer& out) {
  for (size_t i = 0; i < s.size(); i++) {
    u32 c = s[i];
    if (c >= 0xD800 && c <= 0xDBFF && i + 1 < s.size() && s[i + 1] >= 0xDC00 &&
        s[i + 1] <= 0xDFFF) {
      c = 0x10000 + ((c - 0xD800) << 10) + (s[i + 1] - 0xDC00);
      i++;
    } else if (c >= 0xD800 && c <= 0xDFFF) {
      c = 0xFFFD;
    }
    if (c < 0x80) {
      out.push(static_cast<u8>(c));
    } else if (c < 0x800) {
      out.push(static_cast<u8>(0xC0 | (c >> 6)));
      out.push(static_cast<u8>(0x80 | (c & 0x3F)));
    } else if (c < 0x10000) {
      out.push(static_cast<u8>(0xE0 | (c >> 12)));
      out.push(static_cast<u8>(0x80 | ((c >> 6) & 0x3F)));
      out.push(static_cast<u8>(0x80 | (c & 0x3F)));
    } else {
      out.push(static_cast<u8>(0xF0 | (c >> 18)));
      out.push(static_cast<u8>(0x80 | ((c >> 12) & 0x3F)));
      out.push(static_cast<u8>(0x80 | ((c >> 6) & 0x3F)));
      out.push(static_cast<u8>(0x80 | (c & 0x3F)));
    }
  }
}

static bool is_letter(wchar c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'); }

Str normalize_path(const Str& path, const Str& cwd) {
  Str p;
  for (size_t i = 0; i < path.size(); i++) p.push(path[i] == '/' ? static_cast<wchar>('\\') : path[i]);

  Str root;  // "C:" or empty when there is no drive to speak of
  size_t start = 0;
  Vec<Str> parts;
  auto take_cwd = [&]() {
    // CWD's drive and components, as the base of a relative path.
    size_t at = 0;
    if (cwd.size() >= 2 && cwd[1] == ':' && is_letter(cwd[0])) {
      root = cwd.substr(0, 2);
      at = 2;
    }
    Str piece;
    for (size_t i = at; i <= cwd.size(); i++) {
      if (i == cwd.size() || cwd[i] == '\\' || cwd[i] == '/') {
        if (!piece.empty()) parts.push(piece);
        piece.clear();
      } else {
        piece.push(cwd[i]);
      }
    }
  };

  if (p.size() >= 2 && p[1] == ':' && is_letter(p[0])) {
    root = p.substr(0, 2);
    start = 2;
  } else if (!p.empty() && p[0] == '\\') {
    if (cwd.size() >= 2 && cwd[1] == ':' && is_letter(cwd[0])) root = cwd.substr(0, 2);
  } else {
    take_cwd();
  }

  Str piece;
  for (size_t i = start; i <= p.size(); i++) {
    if (i == p.size() || p[i] == '\\') {
      if (piece.size() == 1 && piece[0] == '.') {
        // current folder
      } else if (piece.size() == 2 && piece[0] == '.' && piece[1] == '.') {
        if (!parts.empty()) parts.pop();
      } else if (!piece.empty()) {
        parts.push(piece);
      }
      piece.clear();
    } else {
      piece.push(p[i]);
    }
  }

  Str out = root;
  if (parts.empty()) {
    out.push('\\');
    return out;
  }
  for (size_t i = 0; i < parts.size(); i++) {
    out.push('\\');
    out.append(parts[i]);
  }
  return out;
}

bool relative_to(const Str& normalized, const Str& prefix_in, Str& out) {
  size_t n = prefix_in.size();
  while (n > 0 && prefix_in[n - 1] == '\\') n--;
  if (normalized.size() <= n) return false;
  for (size_t i = 0; i < n; i++)
    if (fold(normalized[i]) != fold(prefix_in[i])) return false;
  if (normalized[n] != '\\') return false;
  out = normalized.substr(n + 1);
  return true;
}

bool parse_hex(const char* s, size_t n, u64& out) {
  if (n == 0 || n > 16) return false;
  u64 v = 0;
  for (size_t i = 0; i < n; i++) {
    char c = s[i];
    u32 d;
    if (c >= '0' && c <= '9') d = c - '0';
    else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
    else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
    else return false;
    v = (v << 4) | d;
  }
  out = v;
  return true;
}

bool parse_number_ascii(const char* s, size_t n, u64& out) {
  if (n >= 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) return parse_hex(s + 2, n - 2, out);
  if (n == 0) return false;
  u64 v = 0;
  for (size_t i = 0; i < n; i++) {
    if (s[i] < '0' || s[i] > '9') return false;
    u64 d = static_cast<u64>(s[i] - '0');
    if (v > (0xFFFFFFFFFFFFFFFFull - d) / 10) return false;
    v = v * 10 + d;
  }
  out = v;
  return true;
}

bool parse_number(const Str& s, u64& out) {
  char buf[40];
  if (s.size() == 0 || s.size() >= sizeof(buf)) return false;
  for (size_t i = 0; i < s.size(); i++) {
    if (s[i] > 0x7F) return false;
    buf[i] = static_cast<char>(s[i]);
  }
  return parse_number_ascii(buf, s.size(), out);
}

Str trimmed(const Str& s) {
  size_t a = 0, b = s.size();
  while (a < b && (s[a] == ' ' || s[a] == '\t')) a++;
  while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t')) b--;
  return s.substr(a, b - a);
}

void split(const Str& s, wchar sep, Vec<Str>& out) {
  Str piece;
  for (size_t i = 0; i <= s.size(); i++) {
    if (i == s.size() || s[i] == sep) {
      out.push(piece);
      piece.clear();
    } else {
      piece.push(s[i]);
    }
  }
}

}  // namespace ld
