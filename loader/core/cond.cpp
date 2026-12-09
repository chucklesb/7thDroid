#include "cond.h"

#include "text.h"

namespace ld {

static bool ascii_equal(const Str& s, const char* z) {
  size_t i = 0;
  for (; z[i]; i++) {
    if (i >= s.size() || fold(s[i]) != static_cast<wchar>(z[i])) return false;
  }
  return i == s.size();
}

// Upstream's Parse: decimal (with an optional sign) or hex after a lower-case `0x`, then cast to int.
static bool parse_signed(const Str& in, i32& out) {
  Str s = trimmed(in);
  if (s.empty()) return false;
  bool negative = false;
  size_t at = 0;
  if (s[0] == '-' || s[0] == '+') {
    negative = s[0] == '-';
    at = 1;
  }
  Str rest = s.substr(at);
  u64 v;
  if (rest.size() >= 2 && rest[0] == '0' && rest[1] == 'x') {
    if (at) return false;
    char buf[20];
    size_t n = rest.size() - 2;
    if (n == 0 || n > 16) return false;
    for (size_t i = 0; i < n; i++) {
      if (rest[i + 2] > 0x7F) return false;
      buf[i] = static_cast<char>(rest[i + 2]);
    }
    if (!parse_hex(buf, n, v)) return false;
  } else {
    char buf[24];
    if (rest.empty() || rest.size() >= sizeof(buf)) return false;
    for (size_t i = 0; i < rest.size(); i++) {
      if (rest[i] < '0' || rest[i] > '9') return false;
      buf[i] = static_cast<char>(rest[i]);
    }
    if (!parse_number_ascii(buf, rest.size(), v)) return false;
    if (v > 0x7FFFFFFFFFFFFFFFull) return false;
  }
  i64 signed_value = negative ? -static_cast<i64>(v) : static_cast<i64>(v);
  out = static_cast<i32>(signed_value);
  return true;
}

static VarType type_from_name(const Str& s) {
  static const struct { const char* name; VarType type; } table[] = {
      {"byte", VarType::Byte},
      {"short", VarType::Short},
      {"int", VarType::Int},
      {"ffstring", VarType::FFString},
      {"sys", VarType::Sys},
      {"counter", VarType::Counter},
      {"counteradv", VarType::CounterAdv},
      {"counterrnd", VarType::CounterRnd},
      {"random", VarType::Random},
      {"randomvaronce", VarType::RandomVarOnce},
      {"randomvar", VarType::RandomVar},
  };
  for (const auto& e : table)
    if (ascii_equal(s, e.name)) return e.type;
  return VarType::Invalid;
}

static bool compile(Cond& c, Str& why) {
  Vec<Str> parts;
  split(c.spec, ':', parts);
  c.type = type_from_name(parts[0]);
  if (c.type == VarType::Invalid) {
    why = Str::ascii("unknown variable type");
    return false;
  }
  auto number = [&](size_t i, i32& out) { return i < parts.size() && parse_signed(parts[i], out); };
  switch (c.type) {
    case VarType::Byte:
    case VarType::Short:
    case VarType::Int:
    case VarType::FFString: {
      if (parts.size() < 2) {
        why = Str::ascii("missing address");
        return false;
      }
      u64 address;
      if (!parse_number(trimmed(parts[1]), address) || address > 0xFFFFFFFFull) {
        why = Str::ascii("bad address");
        return false;
      }
      c.address = static_cast<u32>(address);
      if (c.type == VarType::FFString) {
        if (!number(2, c.size) || c.size <= 0 || c.size > 4096) {
          why = Str::ascii("bad size");
          return false;
        }
      } else {
        c.mask = -1;
        if (parts.size() > 2 && !number(2, c.mask)) {
          why = Str::ascii("bad mask");
          return false;
        }
        if (c.mask == 0) c.mask = -1;
      }
      break;
    }
    case VarType::Sys: {
      static const char* const fields[] = {"day", "month", "year", "hour", "minute", "second"};
      c.sys_field = -1;
      if (parts.size() >= 2)
        for (int i = 0; i < 6; i++)
          if (ascii_equal(parts[1], fields[i])) c.sys_field = i;
      if (c.sys_field < 0) {
        why = Str::ascii("unknown Sys field");
        return false;
      }
      break;
    }
    default: {
      if (parts.size() < 2 || parts[1].empty()) {
        why = Str::ascii("missing name");
        return false;
      }
      c.name = folded(parts[1]);
      if (!number(2, c.size) || c.size <= 0) {
        why = Str::ascii("size must be above zero");
        return false;
      }
      c.ttl = 0;
      if (c.type == VarType::RandomVar && parts.size() > 3 && !number(3, c.ttl)) {
        why = Str::ascii("bad time to live");
        return false;
      }
      break;
    }
  }

  if (c.type == VarType::FFString) {
    Vec<Str> pieces;
    split(c.values, '|', pieces);
    for (size_t i = 0; i < pieces.size(); i++) c.strings.push(folded(pieces[i]));
    return true;
  }
  // Values: one range `a..b`, or a comma list. The two are not combined.
  bool dots = false;
  size_t dot_at = 0;
  for (size_t i = 0; i + 1 < c.values.size(); i++)
    if (c.values[i] == '.' && c.values[i + 1] == '.') {
      dots = true;
      dot_at = i;
      break;
    }
  if (dots) {
    c.is_range = true;
    Str a = c.values.substr(0, dot_at), b = c.values.substr(dot_at + 2);
    if (!parse_signed(a, c.lo) || !parse_signed(b, c.hi)) {
      why = Str::ascii("bad range");
      return false;
    }
    return true;
  }
  Vec<Str> pieces;
  split(c.values, ',', pieces);
  for (size_t i = 0; i < pieces.size(); i++) {
    i32 v;
    if (!parse_signed(pieces[i], v)) {
      why = Str::ascii("bad value list");
      return false;
    }
    c.list.push(v);
  }
  return true;
}

int Evaluator::prepare(Vec<Cond>& pool) {
  int bad = 0;
  for (size_t i = 0; i < pool.size(); i++) {
    Cond& c = pool[i];
    if (c.kind != Cond::Var) continue;
    Str why;
    if (!compile(c, why)) {
      c.type = VarType::Invalid;
      bad++;
      if (log_.enabled()) {
        Str line = Str::ascii("Condition ignored (always false): ");
        line.append(c.spec);
        line.append_ascii(" = ");
        line.append(c.values);
        line.append_ascii(": ");
        line.append(why);
        log_.line(line);
      }
    }
  }
  return bad;
}

Str decode_ff_text(const u8* p, size_t n) {
  Str out;
  for (size_t i = 0; i < n; i++) {
    if (p[i] == 0xFF) break;
    out.push(p[i] <= 94 ? static_cast<wchar>(0x20 + p[i]) : static_cast<wchar>(' '));
  }
  return out;
}

Evaluator::Counter& Evaluator::counter(const Str& name) {
  for (size_t i = 0; i < counters_.size(); i++)
    if (counters_[i].name == name) return counters_[i];
  Counter& c = counters_.add();
  c.name = name;
  return c;
}

Evaluator::Random* Evaluator::find_random(const Str& name) {
  for (size_t i = 0; i < randoms_.size(); i++)
    if (randoms_[i].name == name) return &randoms_[i];
  return nullptr;
}

bool Evaluator::compare(Cond& c, i32 v) {
  if (v != c.last_number && log_.enabled()) {
    Str line = Str::ascii("RuntimeVar ");
    line.append(c.spec);
    line.append_ascii(" became ");
    append_dec(line, v);
    log_.line(line);
  }
  c.last_number = v;
  bool hit = false;
  if (c.is_range) {
    hit = v >= c.lo && v <= c.hi;
  } else {
    for (size_t i = 0; i < c.list.size(); i++)
      if (c.list[i] == v) hit = true;
  }
  if (hit && c.type == VarType::RandomVar) {
    Random* r = find_random(c.name);
    if (r) r->locked = false;
  }
  return hit;
}

bool Evaluator::eval_var(Cond& c) {
  switch (c.type) {
    case VarType::Invalid:
      return false;
    case VarType::Byte: {
      u8 b;
      if (!env_.read_memory(c.address, &b, 1)) return false;
      return compare(c, static_cast<i32>(b) & c.mask);
    }
    case VarType::Short: {
      u8 b[2];
      if (!env_.read_memory(c.address, b, 2)) return false;
      i32 v = static_cast<i16>(static_cast<u16>(b[0] | (b[1] << 8)));
      return compare(c, v & c.mask);
    }
    case VarType::Int: {
      u8 b[4];
      if (!env_.read_memory(c.address, b, 4)) return false;
      i32 v = static_cast<i32>(static_cast<u32>(b[0]) | (static_cast<u32>(b[1]) << 8) |
                               (static_cast<u32>(b[2]) << 16) | (static_cast<u32>(b[3]) << 24));
      return compare(c, v & c.mask);
    }
    case VarType::FFString: {
      Buffer raw(static_cast<size_t>(c.size));
      if (!env_.read_memory(c.address, raw.data(), raw.size())) return false;
      Str text = trimmed(decode_ff_text(raw.data(), raw.size()));
      if (text != c.last_text && log_.enabled()) {
        Str line = Str::ascii("RuntimeVar ");
        line.append(c.spec);
        line.append_ascii(" became ");
        line.append(text);
        log_.line(line);
      }
      c.last_text = text;
      Str key = folded(text);
      for (size_t i = 0; i < c.strings.size(); i++)
        if (c.strings[i] == key) return true;
      return false;
    }
    case VarType::Sys: {
      LocalTime t = env_.local_time();
      i32 fields[6] = {t.day, t.month, t.year, t.hour, t.minute, t.second};
      return compare(c, fields[c.sys_field]);
    }
    case VarType::Counter:
      return compare(c, counter(c.name).value % c.size);
    case VarType::CounterAdv: {
      Counter& k = counter(c.name);
      k.value++;
      return compare(c, k.value % c.size);
    }
    case VarType::CounterRnd: {
      i32 v = draw(c.size);
      counter(c.name).value = v;
      return compare(c, v);
    }
    case VarType::Random:
      return compare(c, draw(c.size));
    case VarType::RandomVarOnce: {
      Random* r = find_random(c.name);
      if (!r) {
        r = &randoms_.add();
        r->name = c.name;
        r->value = draw(c.size);
        r->stamp = env_.seconds();
      }
      return compare(c, r->value);
    }
    case VarType::RandomVar: {
      Random* r = find_random(c.name);
      if (!r) {
        r = &randoms_.add();
        r->name = c.name;
        r->value = draw(c.size);
        r->stamp = env_.seconds();
        r->locked = true;
        return compare(c, r->value);
      }
      i64 now = env_.seconds();
      if (!r->locked && now > r->stamp + c.ttl) {
        r->stamp = now;
        r->value = draw(c.size);
      }
      r->locked = true;
      return compare(c, r->value);
    }
  }
  return false;
}

bool Evaluator::eval(Vec<Cond>& pool, u32 root) {
  if (root >= pool.size()) return false;
  Cond& c = pool[root];
  switch (c.kind) {
    case Cond::And:
      for (size_t i = 0; i < c.children.size(); i++)
        if (!eval(pool, c.children[i])) return false;
      return true;
    case Cond::Or:
      for (size_t i = 0; i < c.children.size(); i++)
        if (eval(pool, c.children[i])) return true;
      return false;
    case Cond::Not:
      return c.children.empty() ? false : !eval(pool, c.children[0]);
    case Cond::Var:
      return eval_var(c);
  }
  return false;
}

}  // namespace ld
