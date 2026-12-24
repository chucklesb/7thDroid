// The core's interfaces on Win32: files, memory, the clock, logs and DLL loading.
#include "win.h"

namespace win {

Real real;
LogFile apploader_log;

namespace {

template <class F>
void bind(HMODULE module, const char* name, F& slot) {
  slot = reinterpret_cast<F>(GetProcAddress(module, name));
}

}  // namespace

void init_real() {
  HMODULE k = GetModuleHandleW(L"kernel32.dll");
  bind(k, "CreateFileW", real.CreateFileW);
  bind(k, "CreateFile2", real.CreateFile2);
  bind(k, "ReadFile", real.ReadFile);
  bind(k, "SetFilePointer", real.SetFilePointer);
  bind(k, "SetFilePointerEx", real.SetFilePointerEx);
  bind(k, "GetFileSize", real.GetFileSize);
  bind(k, "GetFileSizeEx", real.GetFileSizeEx);
  bind(k, "GetFileType", real.GetFileType);
  bind(k, "GetFileInformationByHandle", real.GetFileInformationByHandle);
  bind(k, "DuplicateHandle", real.DuplicateHandle);
  bind(k, "CloseHandle", real.CloseHandle);
  bind(k, "FindFirstFileW", real.FindFirstFileW);
  bind(k, "FindFirstFileExW", real.FindFirstFileExW);
  bind(k, "FindNextFileW", real.FindNextFileW);
  bind(k, "FindClose", real.FindClose);
  bind(k, "GetFileAttributesExW", real.GetFileAttributesExW);
  HMODULE u = GetModuleHandleW(L"user32.dll");
  if (!u) u = LoadLibraryW(L"user32.dll");
  if (u) bind(u, "PostQuitMessage", real.PostQuitMessage);
}

Str from_utf8(const char* s, size_t n) {
  Str out;
  if (n == 0) return out;
  int need = MultiByteToWideChar(CP_UTF8, 0, s, static_cast<int>(n), nullptr, 0);
  if (need <= 0) return out;
  Vec<wchar> tmp;
  tmp.resize(static_cast<size_t>(need));
  MultiByteToWideChar(CP_UTF8, 0, s, static_cast<int>(n), reinterpret_cast<wchar_t*>(tmp.data()), need);
  out.append(tmp.data(), tmp.size());
  return out;
}

void to_utf8(const Str& s, Buffer& out) {
  if (s.empty()) return;
  int need = WideCharToMultiByte(CP_UTF8, 0, reinterpret_cast<const wchar_t*>(s.data()),
                                 static_cast<int>(s.size()), nullptr, 0, nullptr, nullptr);
  if (need <= 0) return;
  size_t at = out.size();
  out.resize(at + static_cast<size_t>(need));
  WideCharToMultiByte(CP_UTF8, 0, reinterpret_cast<const wchar_t*>(s.data()), static_cast<int>(s.size()),
                      reinterpret_cast<char*>(out.data() + at), need, nullptr, nullptr);
}

// ---------------------------------------------------------------- logs

bool LogFile::open(const Str& path, bool truncate) {
  if (!lock_ready_) {
    InitializeCriticalSection(&lock_);
    lock_ready_ = true;
  }
  Z z(path);
  // Truncating needs write access; each write then seeks to the end itself.
  file_ = real.CreateFileW(z.c(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr,
                           truncate ? CREATE_ALWAYS : OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
  return file_ != INVALID_HANDLE_VALUE;
}

void LogFile::write(const Str& text, bool stamp) {
  if (file_ == INVALID_HANDLE_VALUE) return;
  Str line;
  if (stamp) {
    SYSTEMTIME t;
    GetLocalTime(&t);
    append_dec(line, t.wYear);
    line.push('-');
    if (t.wMonth < 10) line.push('0');
    append_dec(line, t.wMonth);
    line.push('-');
    if (t.wDay < 10) line.push('0');
    append_dec(line, t.wDay);
    line.push(' ');
    if (t.wHour < 10) line.push('0');
    append_dec(line, t.wHour);
    line.push(':');
    if (t.wMinute < 10) line.push('0');
    append_dec(line, t.wMinute);
    line.push(':');
    if (t.wSecond < 10) line.push('0');
    append_dec(line, t.wSecond);
    line.push('.');
    if (t.wMilliseconds < 100) line.push('0');
    if (t.wMilliseconds < 10) line.push('0');
    append_dec(line, t.wMilliseconds);
    line.append_ascii(" INFO  ");
  }
  line.append(text);
  line.push('\n');
  Buffer bytes;
  to_utf8(line, bytes);
  EnterCriticalSection(&lock_);
  LARGE_INTEGER zero;
  zero.QuadPart = 0;
  real.SetFilePointerEx(file_, zero, nullptr, FILE_END);
  DWORD done;
  WriteFile(file_, bytes.data(), static_cast<DWORD>(bytes.size()), &done, nullptr);
  LeaveCriticalSection(&lock_);
}

void LogFile::write(const char* text, bool stamp) { write(Str::ascii(text), stamp); }

void note(const char* text) { apploader_log.write(text, true); }

void note(const char* prefix, const Str& detail) {
  Str line = Str::ascii(prefix);
  line.append(detail);
  apploader_log.write(line, true);
}

bool DebugLog::open(const Str& path, bool detailed) {
  detailed_ = detailed;
  return file_.open(path, true);
}

// ---------------------------------------------------------------- files

namespace {

class WinFile final : public FileHandle {
 public:
  HANDLE handle = INVALID_HANDLE_VALUE;
  u64 length = 0;

  u64 size() const override { return length; }

  bool read(u64 offset, void* out, size_t n) override {
    if (offset > length || n > length - offset) return false;
    u8* p = static_cast<u8*>(out);
    while (n > 0) {
      DWORD chunk = n > (64u << 20) ? (64u << 20) : static_cast<DWORD>(n);
      OVERLAPPED ov = {};
      ov.Offset = static_cast<DWORD>(offset);
      ov.OffsetHigh = static_cast<DWORD>(offset >> 32);
      DWORD got = 0;
      if (!real.ReadFile(handle, p, chunk, &got, &ov) || got == 0) return false;
      p += got;
      offset += got;
      n -= got;
    }
    return true;
  }
};

Str join_path(const Str& dir, const Str& name) {
  Str s = dir;
  if (!s.empty() && s[s.size() - 1] != '\\') s.push('\\');
  s.append(name);
  return s;
}

void walk(const Str& dir, const Str& rel, Vec<FileEntry>& out, int depth) {
  if (depth > 32) return;
  Str pattern = join_path(dir, rel);
  pattern.append_ascii("*");
  Z z(pattern);
  WIN32_FIND_DATAW fd;
  HANDLE h = real.FindFirstFileW(z.c(), &fd);
  if (h == INVALID_HANDLE_VALUE) return;
  do {
    Str name = to_str(fd.cFileName);
    if ((name.size() == 1 && name[0] == '.') || (name.size() == 2 && name[0] == '.' && name[1] == '.')) continue;
    Str inner = rel;
    inner.append(name);
    if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
      inner.push('\\');
      walk(dir, inner, out, depth + 1);
    } else {
      FileEntry e;
      e.path = inner;
      e.size = (static_cast<u64>(fd.nFileSizeHigh) << 32) | fd.nFileSizeLow;
      out.push(ld::move(e));
    }
  } while (real.FindNextFileW(h, &fd));
  real.FindClose(h);
}

}  // namespace

FileHandle* WinFs::open(const Str& path) {
  Z z(path);
  HANDLE h = real.CreateFileW(z.c(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                              nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
  if (h == INVALID_HANDLE_VALUE) return nullptr;
  LARGE_INTEGER size;
  if (!real.GetFileSizeEx(h, &size)) {
    real.CloseHandle(h);
    return nullptr;
  }
  WinFile* f = make<WinFile>();
  f->handle = h;
  f->length = static_cast<u64>(size.QuadPart);
  return f;
}

void WinFs::close(FileHandle* file) {
  WinFile* f = static_cast<WinFile*>(file);
  real.CloseHandle(f->handle);
  destroy(f);
}

bool WinFs::list_tree(const Str& dir, Vec<FileEntry>& out) {
  if (!is_dir(dir)) return false;
  walk(dir, Str(), out, 0);
  return true;
}

bool WinFs::is_dir(const Str& path) {
  Z z(path);
  DWORD a = GetFileAttributesW(z.c());
  return a != INVALID_FILE_ATTRIBUTES && (a & FILE_ATTRIBUTE_DIRECTORY);
}

bool WinFs::make_dir(const Str& dir) {
  for (size_t i = 3; i <= dir.size(); i++) {
    if (i == dir.size() || dir[i] == '\\') {
      Z z(dir.substr(0, i));
      CreateDirectoryW(z.c(), nullptr);
    }
  }
  return is_dir(dir);
}

bool WinFs::write_file(const Str& path, const u8* data, size_t n, bool append) {
  size_t cut = path.size();
  while (cut > 0 && path[cut - 1] != '\\') cut--;
  if (cut > 1) make_dir(path.substr(0, cut - 1));
  Z z(path);
  HANDLE h = real.CreateFileW(z.c(), append ? FILE_APPEND_DATA : GENERIC_WRITE, FILE_SHARE_READ, nullptr,
                              append ? OPEN_ALWAYS : CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
  if (h == INVALID_HANDLE_VALUE) return false;
  bool ok = true;
  while (ok && n > 0) {
    DWORD chunk = n > (64u << 20) ? (64u << 20) : static_cast<DWORD>(n);
    DWORD done = 0;
    ok = WriteFile(h, data, chunk, &done, nullptr) && done == chunk;
    data += chunk;
    n -= chunk;
  }
  real.CloseHandle(h);
  return ok;
}

void WinFs::remove_file(const Str& path) {
  Z z(path);
  DeleteFileW(z.c());
}

// ---------------------------------------------------------------- environment

bool WinEnv::read_memory(u32 addr, void* out, size_t n) {
  SIZE_T got = 0;
  return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<LPCVOID>(static_cast<uintptr_t>(addr)), out, n,
                           &got) && got == n;
}

LocalTime WinEnv::local_time() {
  SYSTEMTIME t;
  GetLocalTime(&t);
  return LocalTime{t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond};
}

u32 WinEnv::random(u32 n) {
  if (state_ == 0) {
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    state_ = GetTickCount() ^ static_cast<u32>(c.LowPart) ^ GetCurrentProcessId() * 2654435761u;
    if (state_ == 0) state_ = 0x9E3779B9u;
  }
  state_ ^= state_ << 13;
  state_ ^= state_ >> 17;
  state_ ^= state_ << 5;
  return n ? state_ % n : 0;
}

i64 WinEnv::seconds() { return static_cast<i64>(GetTickCount64() / 1000); }

bool WinMemory::read32(u32 addr, u32& out) {
  SIZE_T got = 0;
  return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<LPCVOID>(static_cast<uintptr_t>(addr)), &out, 4,
                           &got) && got == 4;
}

bool WinMemory::write(u32 addr, const u8* data, size_t n) {
  void* p = reinterpret_cast<void*>(static_cast<uintptr_t>(addr));
  DWORD old = 0;
  if (!VirtualProtect(p, n, PAGE_EXECUTE_READWRITE, &old)) return false;
  memcpy(p, data, n);
  DWORD ignored;
  VirtualProtect(p, n, patched_protection(old), &ignored);
  FlushInstructionCache(GetCurrentProcess(), p, n);
  return true;
}

bool WinMemory::make_writable(u32 addr, size_t n) {
  DWORD old;
  return VirtualProtect(reinterpret_cast<void*>(static_cast<uintptr_t>(addr)), n, PAGE_EXECUTE_READWRITE, &old);
}

// ---------------------------------------------------------------- platform

bool WinPlatform::load_library(const Str& path, u32& error) {
  Z z(path);
  HMODULE m = LoadLibraryExW(z.c(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
  if (!m) error = GetLastError();
  return m != nullptr;
}

namespace {

struct DelayedPatch {
  HextFile* file;
  i32 delay_ms;
  Str name;
  Log* log;
};

DWORD WINAPI run_delayed(LPVOID param) {
  DelayedPatch* job = static_cast<DelayedPatch*>(param);
  Sleep(static_cast<DWORD>(job->delay_ms));
  WinMemory memory;
  Str failed;
  bool ok = hext_apply(*job->file, memory, failed);
  if (job->log->enabled()) {
    Str line = Str::ascii(ok ? "Delayed patch applied: " : "Delayed patch failed: ");
    line.append(job->name);
    if (!ok) {
      line.append_ascii(" at ");
      line.append(failed);
    }
    job->log->line(line);
  }
  destroy(job->file);
  destroy(job);
  return 0;
}

}  // namespace

void WinPlatform::apply_later(HextFile* file, i32 delay_ms, Str name) {
  DelayedPatch* job = make<DelayedPatch>();
  job->file = file;
  job->delay_ms = delay_ms;
  job->name = ld::move(name);
  job->log = &log_;
  HANDLE t = CreateThread(nullptr, 0, run_delayed, job, 0, nullptr);
  if (t) {
    real.CloseHandle(t);
  } else {
    destroy(job->file);
    destroy(job);
  }
}

}  // namespace win
