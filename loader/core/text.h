// Text conversion, path normalisation and number parsing.
#pragma once

#include "base.h"

namespace ld {

// UTF-8 to UTF-16. Returns false on malformed input (OUT is then unspecified).
bool utf8_to_str(const char* p, size_t n, Str& out);
// UTF-16 to UTF-8, appended to OUT. Lone surrogates become U+FFFD.
void str_to_utf8(const Str& s, Buffer& out);

// Normalises a Windows path the way the loader compares them: `/` becomes `\`, runs of
// separators collapse, `.` and `..` components go, and a path without a drive is resolved against
// CWD (a full path such as `C:\game`). A root-relative path (`\x`) takes CWD's drive. The result
// has no trailing separator, except a bare root (`C:\`).
Str normalize_path(const Str& path, const Str& cwd);

// The part of NORMALIZED after PREFIX (a folder, ignoring case) and its separator, or false when
// NORMALIZED is not inside PREFIX. `C:\g` and `C:\g\data\x` give `data\x`.
bool relative_to(const Str& normalized, const Str& prefix, Str& out);

// Parses a decimal number, or hex with a `0x` prefix (so `01` is decimal 1). False when the text
// is empty, has other characters, or overflows 64 bits.
bool parse_number(const Str& s, u64& out);
bool parse_number_ascii(const char* s, size_t n, u64& out);
// Parses hex digits without a prefix.
bool parse_hex(const char* s, size_t n, u64& out);

// Removes leading and trailing spaces and tabs.
Str trimmed(const Str& s);
// Splits S at SEP into at most any number of parts.
void split(const Str& s, wchar sep, Vec<Str>& out);

}  // namespace ld
