#include "hext.h"

#include "text.h"

namespace ld {

namespace {

// int.Parse(..., HexNumber): up to 8 hex digits, as a signed 32-bit value.
bool hex32(const Str& in, u32& out) {
  Str s = trimmed(in);
  if (s.empty() || s.size() > 8) return false;
  char buf[8];
  for (size_t i = 0; i < s.size(); i++) {
    if (s[i] > 0x7F) return false;
    buf[i] = static_cast<char>(s[i]);
  }
  u64 v;
  if (!parse_hex(buf, s.size(), v)) return false;
  out = static_cast<u32>(v);
  return true;
}

bool hex_byte(const Str& in, u8& out) {
  Str s = trimmed(in);
  if (s.empty() || s.size() > 2) return false;
  u32 v;
  if (!hex32(s, v)) return false;
  out = static_cast<u8>(v);
  return true;
}

bool contains(const Str& s, wchar c) {
  for (size_t i = 0; i < s.size(); i++)
    if (s[i] == c) return true;
  return false;
}

bool starts_ascii(const Str& s, const char* word) {
  size_t i = 0;
  for (; word[i]; i++)
    if (i >= s.size() || fold(s[i]) != fold(static_cast<wchar>(word[i]))) return false;
  return true;
}

bool contains_delay(const Str& s) {
  for (size_t i = 0; i + 5 <= s.size(); i++) {
    Str piece = s.substr(i, 5);
    if (starts_ascii(piece, "delay")) return true;
  }
  return false;
}

// `hex`, `hex+hex`, `hex-hex`, `hex^`, `hex^+hex`, `hex^-hex`
bool parse_address(const Str& spec_in, HextOp& op) {
  Str spec = trimmed(spec_in);
  size_t sign_at = StrIndex::npos;
  for (size_t i = 0; i < spec.size(); i++)
    if (spec[i] == '+' || spec[i] == '-') {
      if (sign_at != StrIndex::npos) return false;
      sign_at = i;
    }
  Str first = spec, second;
  if (sign_at != StrIndex::npos) {
    first = spec.substr(0, sign_at);
    second = spec.substr(sign_at + 1);
    op.has_second = true;
    op.subtract = spec[sign_at] == '-';
    if (!hex32(second, op.second)) return false;
  }
  first = trimmed(first);
  if (!first.empty() && first[first.size() - 1] == '^') {
    op.deref = true;
    first = first.substr(0, first.size() - 1);
  }
  return hex32(first, op.base);
}

bool parse_bytes(const Str& spec_in, Buffer& out) {
  Str spec = trimmed(spec_in);
  if (contains(spec, ':')) {
    Vec<Str> parts;
    split(spec, ':', parts);
    if (parts.size() != 2) return false;
    u8 b;
    u32 count;
    if (!hex_byte(parts[0], b) || !hex32(parts[1], count) || count > (16u << 20)) return false;
    for (u32 i = 0; i < count; i++) out.push(b);
    return true;
  }
  // Split on space, comma and tab; an empty field (two separators in a row) is an error.
  Str piece;
  bool any = false;
  for (size_t i = 0; i <= spec.size(); i++) {
    if (i == spec.size() || spec[i] == ' ' || spec[i] == ',' || spec[i] == '\t') {
      u8 b;
      if (!hex_byte(piece, b)) return false;
      out.push(b);
      any = true;
      piece.clear();
    } else {
      piece.push(spec[i]);
    }
  }
  return any;
}

}  // namespace

void hext_parse(const u8* data, size_t n, HextFile& out) {
  Str text;
  // Invalid UTF-8 is read byte by byte as Latin-1, as a text reader would not fail on it.
  if (!utf8_to_str(reinterpret_cast<const char*>(data), n, text)) {
    text.clear();
    for (size_t i = 0; i < n; i++) text.push(data[i]);
  }
  Vec<Str> lines;
  Str line;
  for (size_t i = 0; i < text.size(); i++) {
    if (text[i] == '\n') {
      lines.push(line);
      line.clear();
    } else if (text[i] != '\r') {
      line.push(text[i]);
    }
  }
  if (!line.empty()) lines.push(line);

  // The delay line is any line that starts with "Delay", the title included.
  for (size_t i = 0; i < lines.size(); i++) {
    Str t = trimmed(lines[i]);
    if (!starts_ascii(t, "delay")) continue;
    out.has_delay = true;
    Str rest = trimmed(t.substr(5));
    if (!rest.empty() && rest[0] == '=') rest = trimmed(rest.substr(1));
    u64 v;
    // int.TryParse: plain decimal digits, optionally signed
    bool negative = !rest.empty() && rest[0] == '-';
    Str digits = (negative || (!rest.empty() && rest[0] == '+')) ? rest.substr(1) : rest;
    if (!digits.empty() && digits.size() < 10 && parse_number(digits, v) && !contains(digits, 'x') &&
        !contains(digits, 'X') && v <= 0x7FFFFFFF) {
      out.delay_ok = true;
      out.delay_ms = negative ? -static_cast<i32>(v) : static_cast<i32>(v);
    }
    break;
  }

  bool in_block = false;
  for (size_t i = 1; i < lines.size(); i++) {
    Str t = trimmed(lines[i]);
    if (t.empty()) continue;
    if (in_block) {
      if (t.size() >= 2 && t[t.size() - 2] == '}' && t[t.size() - 1] == '}') in_block = false;
      continue;
    }
    if (t.size() >= 2 && t[0] == '{' && t[1] == '{') {
      // a block comment; one that closes on its own line ends there
      if (!(t.size() >= 4 && t[t.size() - 2] == '}' && t[t.size() - 1] == '}')) in_block = true;
      continue;
    }
    if (t[0] == '#' || t[0] == '{') continue;

    HextOp op;
    op.text = t;
    bool ok = true;
    if (t[0] == '+' || t[0] == '-') {
      u32 v;
      ok = hex32(t.substr(1), v);
      op.kind = HextOp::Offset;
      op.offset = t[0] == '-' ? -static_cast<i32>(v) : static_cast<i32>(v);
    } else if (contains(t, '=') && !contains_delay(t)) {
      size_t eq = 0;
      while (t[eq] != '=') eq++;
      Str rest = t.substr(eq + 1);
      op.kind = HextOp::Write;
      ok = !contains(rest, '=') && parse_address(t.substr(0, eq), op) && parse_bytes(rest, op.bytes);
    } else if (contains(t, ':')) {
      size_t colon = 0;
      while (t[colon] != ':') colon++;
      op.kind = HextOp::Protect;
      ok = parse_address(t.substr(0, colon), op) && hex32(t.substr(colon + 1), op.count) &&
           op.count <= (64u << 20);
    } else {
      continue;  // not an instruction (for example the Delay line)
    }
    if (!ok) {
      out.bad = true;
      out.bad_text = t;
      return;
    }
    out.ops.push(ld::move(op));
  }
}

u32 patched_protection(u32 before) {
  constexpr u32 kReadOnly = 0x02, kReadWrite = 0x04, kExecute = 0x10, kExecuteRead = 0x20,
                kExecuteReadWrite = 0x40;
  switch (before & 0xFF) {  // the higher bits are modifiers such as PAGE_GUARD
    case kReadOnly: return (before & ~0xFFu) | kReadWrite;
    case kExecute:
    case kExecuteRead: return (before & ~0xFFu) | kExecuteReadWrite;
    default: return before;
  }
}

bool hext_apply(const HextFile& file, Memory& memory, Str& failed) {
  i32 offset = 0;
  for (size_t i = 0; i < file.ops.size(); i++) {
    const HextOp& op = file.ops[i];
    if (op.kind == HextOp::Offset) {
      offset = op.offset;
      continue;
    }
    u32 base = op.base;
    if (op.deref) {
      u32 value;
      if (!memory.read32(base + static_cast<u32>(offset), value)) {
        failed = op.text;
        return false;
      }
      base = value;
    }
    if (op.has_second) base = op.subtract ? base - op.second : base + op.second;
    u32 addr = base + static_cast<u32>(offset);
    bool ok = op.kind == HextOp::Write ? memory.write(addr, op.bytes.data(), op.bytes.size())
                                       : memory.make_writable(addr, op.count);
    if (!ok) {
      failed = op.text;
      return false;
    }
  }
  return true;
}

}  // namespace ld
