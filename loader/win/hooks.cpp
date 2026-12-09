// The file hooks: inline hooks on the kernel32 file calls (MinHook), a table of fake handles for
// archive entries, and the merged directory listing. Every decision comes from the core's Vfs;
// this file only turns its answers into Win32 behaviour.
//
// Rules the handlers follow:
//  * a thread-local guard makes the loader's own file calls reach the originals;
//  * a handler that cannot or should not act runs the original function;
//  * a failed open of a mod file falls back to the game's own file, and is logged;
//  * GetLastError is left as the game had it unless the call reports an error.
#include "MinHook.h"
#include "text.h"
#include "win.h"

namespace win {

namespace {

// ---------------------------------------------------------------- state

struct FakeFile {
  u32 refs = 1;
  EntryStream* stream = nullptr;
  u64 pos = 0;
  u32 id = 0;
};

struct FakeRef {
  HANDLE handle;
  FakeFile* file;
};

struct VName {
  Str name;
  bool dir = false;
  u64 size = 0;
};

struct Search {
  HANDLE handle = INVALID_HANDLE_VALUE;
  bool real_done = false;
  Vec<VName> pending;
  size_t next = 0;
  StrIndex seen;
};

CRITICAL_SECTION g_lock;
bool g_lock_ready = false;
DWORD g_tls = TLS_OUT_OF_INDEXES;
HookContext g_ctx = {};
Vfs* g_vfs = nullptr;  // null once the loader has shut down
// Globals with destructors would need the C runtime's exit handling, which this DLL does not
// have, so the tables live behind a pointer.
struct State {
  Vec<FakeRef> fakes;
  Vec<Search*> searches;
};
State* g_state = nullptr;
volatile LONG g_fake_count = 0;
volatile LONG g_search_count = 0;
u32 g_next_id = 1;

struct Lock {
  Lock() { EnterCriticalSection(&g_lock); }
  ~Lock() { LeaveCriticalSection(&g_lock); }
};

// True while this thread is inside one of our handlers. TlsGetValue resets the last error, so the
// game's value is put back.
bool guarded() {
  DWORD e = GetLastError();
  bool g = TlsGetValue(g_tls) != nullptr;
  SetLastError(e);
  return g;
}

struct Guard {
  Guard() { TlsSetValue(g_tls, reinterpret_cast<LPVOID>(1)); }
  ~Guard() { TlsSetValue(g_tls, nullptr); }
};

// Puts the game's last error back on the way out of a handler that succeeded.
struct KeepError {
  DWORD value = GetLastError();
  ~KeepError() { SetLastError(value); }
};

bool active() { return g_vfs != nullptr; }

FakeFile* find_fake(HANDLE h) {
  for (size_t i = 0; i < g_state->fakes.size(); i++)
    if (g_state->fakes[i].handle == h) return g_state->fakes[i].file;
  return nullptr;
}

// Drops the mapping for H. Releases the stream when it was the last one. Lock held.
bool drop_fake(HANDLE h) {
  for (size_t i = 0; i < g_state->fakes.size(); i++) {
    if (g_state->fakes[i].handle != h) continue;
    FakeFile* f = g_state->fakes[i].file;
    g_state->fakes[i] = g_state->fakes.back();
    g_state->fakes.pop();
    InterlockedDecrement(&g_fake_count);
    if (--f->refs == 0) {
      if (g_vfs && f->stream) g_vfs->close_entry(f->stream);
      destroy(f);
    }
    return true;
  }
  return false;
}

void add_fake(HANDLE h, FakeFile* f) {
  FakeRef r = {h, f};
  g_state->fakes.push(r);
  InterlockedIncrement(&g_fake_count);
}

Search* find_search(HANDLE h) {
  for (size_t i = 0; i < g_state->searches.size(); i++)
    if (g_state->searches[i]->handle == h) return g_state->searches[i];
  return nullptr;
}

void dlog(const char* head, const Str& a, const char* mid = nullptr, const Str* b = nullptr,
          const char* tail = nullptr) {
  if (!g_ctx.log->detailed()) return;
  Str line = Str::ascii(head);
  line.append(a);
  if (mid) line.append_ascii(mid);
  if (b) line.append(*b);
  if (tail) line.append_ascii(tail);
  g_ctx.log->line(line);
}

void elog(const char* head, const Str& a, DWORD error) {
  if (!g_ctx.log->enabled()) return;
  Str line = Str::ascii(head);
  line.append(a);
  line.append_ascii(" (error ");
  append_dec(line, error);
  line.push(')');
  g_ctx.log->line(line);
}

// ---------------------------------------------------------------- opening

struct Cf2Params {
  DWORD size;
  DWORD attributes;
  DWORD file_flags;
  DWORD qos_flags;
  LPSECURITY_ATTRIBUTES security;
  HANDLE template_file;
};

// Handles an open of a game file that a mod replaces. True if RESULT is the answer (valid or not);
// false to let the original run.
bool open_mapped(LPCWSTR name, DWORD access, DWORD share, LPSECURITY_ATTRIBUTES sa, DWORD disp, DWORD flags,
                 HANDLE tmpl, HANDLE& result) {
  Resolution r;
  EntryStream* stream = nullptr;
  Str archive, entry_name;
  Str requested = to_str(name);
  {
    Lock lock;
    if (!g_vfs) return false;
    r = g_vfs->resolve(requested);
    if (!r.game_path) return false;
    if (r.kind == Resolution::Entry) {
      stream = g_vfs->open_entry(*r.candidate);
      archive = g_vfs->mod_base(r.candidate->mod);
      entry_name = r.candidate->file;
    }
  }
  dlog(">> CreateFileW for ", requested, "...");
  switch (r.kind) {
    case Resolution::None:
      if (!r.make_dir.empty()) g_ctx.fs->make_dir(r.make_dir);
      return false;
    case Resolution::File: {
      Z z(r.real_path);
      HANDLE h = real.CreateFileW(z.c(), access, share, sa, disp, flags, tmpl);
      if (h == INVALID_HANDLE_VALUE) {
        elog("Mod file could not be opened, the game's own file is used: ", r.real_path, GetLastError());
        return false;
      }
      if (g_ctx.log->detailed()) {
        Str line = Str::ascii(">> CreateFileW remapping ");
        line.append(requested);
        line.append_ascii(" to ");
        line.append(r.real_path);
        line.append_ascii(" [ Matched: '");
        line.append(r.key);
        line.append_ascii("' ]");
        g_ctx.log->line(line);
      }
      result = h;
      return true;
    }
    case Resolution::Entry: {
      if (!stream) {
        elog("Archive entry could not be read, the game's own file is used: ", r.key, 0);
        return false;
      }
      Z z(archive);
      HANDLE h = real.CreateFileW(z.c(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                  nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
      if (h == INVALID_HANDLE_VALUE) {
        DWORD e = GetLastError();
        Lock lock;
        if (g_vfs) g_vfs->close_entry(stream);
        elog("Archive could not be reopened, the game's own file is used: ", archive, e);
        return false;
      }
      FakeFile* f = make<FakeFile>();
      f->stream = stream;
      {
        Lock lock;
        f->id = g_next_id++;
        add_fake(h, f);
      }
      if (g_ctx.log->detailed()) {
        Str line = Str::ascii(">> CreateFileW remapping ");
        line.append(requested);
        line.append_ascii(" to ");
        line.append(entry_name);
        line.append_ascii(" [ Matched: '");
        line.append(r.key);
        line.append_ascii("' ]");
        g_ctx.log->line(line);
        Str second = Str::ascii(">> Creating dummy file handle ");
        append_dec(second, static_cast<i64>(reinterpret_cast<uintptr_t>(h)));
        second.append_ascii(" to access [IrosArchive ");
        second.append(archive);
        second.append_ascii("]");
        second.append(entry_name);
        g_ctx.log->line(second);
      }
      result = h;
      return true;
    }
  }
  return false;
}

HANDLE WINAPI hk_CreateFileW(LPCWSTR name, DWORD access, DWORD share, LPSECURITY_ATTRIBUTES sa, DWORD disp,
                             DWORD flags, HANDLE tmpl) {
  if (!active() || !name || !*name || guarded()) return real.CreateFileW(name, access, share, sa, disp, flags, tmpl);
  HANDLE result = INVALID_HANDLE_VALUE;
  bool handled;
  DWORD keep = GetLastError();
  {
    Guard guard;
    handled = open_mapped(name, access, share, sa, disp, flags, tmpl, result);
  }
  if (handled) {
    if (result != INVALID_HANDLE_VALUE) SetLastError(keep);
    return result;
  }
  SetLastError(keep);
  return real.CreateFileW(name, access, share, sa, disp, flags, tmpl);
}

HANDLE WINAPI hk_CreateFile2(LPCWSTR name, DWORD access, DWORD share, DWORD disp, void* params) {
  if (!active() || !name || !*name || guarded()) return real.CreateFile2(name, access, share, disp, params);
  Cf2Params* p = static_cast<Cf2Params*>(params);
  HANDLE result = INVALID_HANDLE_VALUE;
  bool handled;
  DWORD keep = GetLastError();
  {
    Guard guard;
    handled = open_mapped(name, access, share, p ? p->security : nullptr, disp,
                          p ? (p->attributes | p->file_flags) : 0, p ? p->template_file : nullptr, result);
  }
  if (handled) {
    if (result != INVALID_HANDLE_VALUE) SetLastError(keep);
    return result;
  }
  SetLastError(keep);
  return real.CreateFile2(name, access, share, disp, params);
}

// ---------------------------------------------------------------- reading

BOOL WINAPI hk_ReadFile(HANDLE h, LPVOID buffer, DWORD n, LPDWORD read, LPOVERLAPPED ov) {
  if (g_fake_count == 0) return real.ReadFile(h, buffer, n, read, ov);
  {
    Lock lock;
    FakeFile* f = g_vfs ? find_fake(h) : nullptr;
    if (f) {
      KeepError keep;
      i64 got = g_vfs->read_entry(f->stream, f->pos, buffer, n);
      if (got < 0) {
        if (read) *read = 0;
        keep.value = ERROR_READ_FAULT;
        return FALSE;
      }
      f->pos += static_cast<u64>(got);
      if (read) *read = static_cast<DWORD>(got);
      return TRUE;
    }
  }
  return real.ReadFile(h, buffer, n, read, ov);
}

BOOL WINAPI hk_SetFilePointerEx(HANDLE h, LARGE_INTEGER distance, PLARGE_INTEGER out, DWORD method) {
  if (g_fake_count == 0) return real.SetFilePointerEx(h, distance, out, method);
  {
    Lock lock;
    FakeFile* f = g_vfs ? find_fake(h) : nullptr;
    if (f) {
      i64 base = method == FILE_BEGIN ? 0 : method == FILE_CURRENT ? static_cast<i64>(f->pos)
                                                                    : static_cast<i64>(f->stream->size());
      i64 target = base + distance.QuadPart;
      if (target < 0 || (method > FILE_END)) {
        SetLastError(method > FILE_END ? ERROR_INVALID_PARAMETER : ERROR_NEGATIVE_SEEK);
        return FALSE;
      }
      f->pos = static_cast<u64>(target);
      if (out) out->QuadPart = target;
      return TRUE;
    }
  }
  return real.SetFilePointerEx(h, distance, out, method);
}

DWORD WINAPI hk_SetFilePointer(HANDLE h, LONG low, PLONG high, DWORD method) {
  if (g_fake_count == 0) return real.SetFilePointer(h, low, high, method);
  {
    Lock lock;
    FakeFile* f = g_vfs ? find_fake(h) : nullptr;
    if (f) {
      i64 base = method == FILE_BEGIN ? 0 : method == FILE_CURRENT ? static_cast<i64>(f->pos)
                                                                    : static_cast<i64>(f->stream->size());
      i64 delta = high ? ((static_cast<i64>(*high) << 32) | static_cast<u32>(low)) : static_cast<i64>(low);
      i64 target = base + delta;
      if (target < 0 || method > FILE_END) {
        SetLastError(method > FILE_END ? ERROR_INVALID_PARAMETER : ERROR_NEGATIVE_SEEK);
        return INVALID_SET_FILE_POINTER;
      }
      f->pos = static_cast<u64>(target);
      if (high) *high = static_cast<LONG>(target >> 32);
      SetLastError(NO_ERROR);
      return static_cast<DWORD>(target);
    }
  }
  return real.SetFilePointer(h, low, high, method);
}

DWORD WINAPI hk_GetFileSize(HANDLE h, LPDWORD high) {
  if (g_fake_count == 0) return real.GetFileSize(h, high);
  {
    Lock lock;
    FakeFile* f = g_vfs ? find_fake(h) : nullptr;
    if (f) {
      u64 size = f->stream->size();
      if (high) *high = static_cast<DWORD>(size >> 32);
      SetLastError(NO_ERROR);
      return static_cast<DWORD>(size);
    }
  }
  return real.GetFileSize(h, high);
}

BOOL WINAPI hk_GetFileSizeEx(HANDLE h, PLARGE_INTEGER out) {
  if (g_fake_count == 0) return real.GetFileSizeEx(h, out);
  {
    Lock lock;
    FakeFile* f = g_vfs ? find_fake(h) : nullptr;
    if (f && out) {
      out->QuadPart = static_cast<LONGLONG>(f->stream->size());
      return TRUE;
    }
  }
  return real.GetFileSizeEx(h, out);
}

DWORD WINAPI hk_GetFileType(HANDLE h) {
  if (g_fake_count == 0) return real.GetFileType(h);
  {
    Lock lock;
    if (g_vfs && find_fake(h)) return FILE_TYPE_DISK;
  }
  return real.GetFileType(h);
}

BOOL WINAPI hk_GetFileInformationByHandle(HANDLE h, LPBY_HANDLE_FILE_INFORMATION info) {
  BOOL ok = real.GetFileInformationByHandle(h, info);
  if (g_fake_count == 0 || !ok || !info) return ok;
  Lock lock;
  FakeFile* f = g_vfs ? find_fake(h) : nullptr;
  if (!f) return ok;
  KeepError keep;
  // The handle is the archive's, so the real call described the archive. Describe the entry.
  u64 size = f->stream->size();
  info->dwFileAttributes = FILE_ATTRIBUTE_ARCHIVE;
  memset(&info->ftCreationTime, 0, sizeof(FILETIME));
  memset(&info->ftLastAccessTime, 0, sizeof(FILETIME));
  memset(&info->ftLastWriteTime, 0, sizeof(FILETIME));
  info->nFileSizeHigh = static_cast<DWORD>(size >> 32);
  info->nFileSizeLow = static_cast<DWORD>(size);
  info->nNumberOfLinks = 1;
  info->nFileIndexHigh = 0;
  info->nFileIndexLow = f->id;
  if (g_ctx.log->detailed()) {
    Str line = Str::ascii(">> Overriding GetFileInformationByHandle for dummy file ");
    append_dec(line, static_cast<i64>(reinterpret_cast<uintptr_t>(h)));
    g_ctx.log->line(line);
  }
  return TRUE;
}

BOOL WINAPI hk_DuplicateHandle(HANDLE from_process, HANDLE source, HANDLE to_process, LPHANDLE target, DWORD access,
                               BOOL inherit, DWORD options) {
  BOOL ok = real.DuplicateHandle(from_process, source, to_process, target, access, inherit, options);
  if (g_fake_count == 0 || !ok || !target) return ok;
  if (GetProcessId(from_process) != GetCurrentProcessId() || GetProcessId(to_process) != GetCurrentProcessId())
    return ok;
  KeepError keep;
  Lock lock;
  FakeFile* f = g_vfs ? find_fake(source) : nullptr;
  if (!f) return ok;
  f->refs++;
  add_fake(*target, f);
  if (options & DUPLICATE_CLOSE_SOURCE) drop_fake(source);
  return ok;
}

BOOL WINAPI hk_CloseHandle(HANDLE h) {
  if (g_fake_count != 0) {
    Lock lock;
    if (g_vfs && drop_fake(h) && g_ctx.log->detailed()) {
      Str line = Str::ascii(">> HCloseHandle dummy handle ");
      append_dec(line, static_cast<i64>(reinterpret_cast<uintptr_t>(h)));
      g_ctx.log->line(line);
    }
  }
  return real.CloseHandle(h);
}

// ---------------------------------------------------------------- attributes

BOOL WINAPI hk_GetFileAttributesExW(LPCWSTR name, GET_FILEEX_INFO_LEVELS level, LPVOID info) {
  if (!active() || !name || !*name || guarded() || !info || level != GetFileExInfoStandard)
    return real.GetFileAttributesExW(name, level, info);
  DWORD keep = GetLastError();
  Guard guard;
  Resolution r;
  u64 size = 0;
  {
    Lock lock;
    if (!g_vfs) {
      SetLastError(keep);
      return real.GetFileAttributesExW(name, level, info);
    }
    r = g_vfs->resolve(to_str(name));
    if (r.kind == Resolution::Entry && !g_vfs->candidate_size(*r.candidate, size)) r.kind = Resolution::None;
  }
  if (r.kind == Resolution::File) {
    Z z(r.real_path);
    if (real.GetFileAttributesExW(z.c(), level, info)) {
      SetLastError(keep);
      return TRUE;
    }
  } else if (r.kind == Resolution::Entry) {
    WIN32_FILE_ATTRIBUTE_DATA* d = static_cast<WIN32_FILE_ATTRIBUTE_DATA*>(info);
    memset(d, 0, sizeof(*d));
    d->dwFileAttributes = FILE_ATTRIBUTE_ARCHIVE;
    d->nFileSizeHigh = static_cast<DWORD>(size >> 32);
    d->nFileSizeLow = static_cast<DWORD>(size);
    SetLastError(keep);
    return TRUE;
  }
  SetLastError(keep);
  return real.GetFileAttributesExW(name, level, info);
}

// ---------------------------------------------------------------- directory listings

bool is_wildcard_all(const Str& s) {
  return (s.size() == 1 && s[0] == '*') || (s.size() == 3 && s[0] == '*' && s[1] == '.' && s[2] == '*');
}

// The names mods add to the directory DIR. Lock held.
void collect_virtual(const Str& dir, Vec<VName>& out) {
  Vec<Str> prefixes;
  g_vfs->key_prefixes(dir, prefixes);
  StrIndex have;
  for (size_t p = 0; p < prefixes.size(); p++) {
    Vec<Str> folders, files;
    g_vfs->list_children(prefixes[p], folders, files);
    for (int pass = 0; pass < 2; pass++) {
      Vec<Str>& names = pass == 0 ? folders : files;
      for (size_t i = 0; i < names.size(); i++) {
        if (have.find(folded(names[i])) != StrIndex::npos) continue;
        have.intern(folded(names[i]));
        VName v;
        v.name = names[i];
        v.dir = pass == 0;
        if (!v.dir) {
          Str key = prefixes[p];
          if (!key.empty()) key.push('\\');
          key.append(names[i]);
          const Candidate* c = g_vfs->map(key);
          u64 size;
          if (c && g_vfs->candidate_size(*c, size)) v.size = size;
        }
        out.push(ld::move(v));
      }
    }
  }
}

void fill_virtual(const VName& v, WIN32_FIND_DATAW* data) {
  memset(data, 0, sizeof(*data));
  data->dwFileAttributes = v.dir ? FILE_ATTRIBUTE_DIRECTORY : FILE_ATTRIBUTE_ARCHIVE;
  data->nFileSizeHigh = static_cast<DWORD>(v.size >> 32);
  data->nFileSizeLow = static_cast<DWORD>(v.size);
  size_t n = v.name.size() < MAX_PATH - 1 ? v.name.size() : MAX_PATH - 1;
  for (size_t i = 0; i < n; i++) data->cFileName[i] = v.name[i];
}

struct FindArgs {
  bool extended;
  FINDEX_INFO_LEVELS level;
  FINDEX_SEARCH_OPS op;
  LPVOID filter;
  DWORD flags;
};

HANDLE real_find(LPCWSTR name, LPWIN32_FIND_DATAW data, const FindArgs& a) {
  return a.extended ? real.FindFirstFileExW(name, a.level, data, a.op, a.filter, a.flags)
                    : real.FindFirstFileW(name, data);
}

HANDLE do_find_first(LPCWSTR name, LPWIN32_FIND_DATAW data, const FindArgs& a) {
  bool plain = !a.extended || ((a.level == FindExInfoStandard || a.level == FindExInfoBasic) && a.op == FindExSearchNameMatch);
  if (!active() || !name || !*name || !data || !plain || guarded()) return real_find(name, data, a);
  DWORD keep = GetLastError();
  Guard guard;
  Vec<VName> virt;
  {
    Lock lock;
    Str normalized;
    if (g_vfs) {
      Str requested = to_str(name);
      if (g_vfs->is_game_path(requested, normalized)) {
        size_t cut = normalized.size();
        while (cut > 0 && normalized[cut - 1] != '\\') cut--;
        if (cut > 1 && is_wildcard_all(normalized.substr(cut))) collect_virtual(normalized.substr(0, cut - 1), virt);
      }
    }
  }
  if (virt.empty()) {
    SetLastError(keep);
    return real_find(name, data, a);
  }
  SetLastError(keep);
  HANDLE h = real_find(name, data, a);
  Search* s = make<Search>();
  if (h != INVALID_HANDLE_VALUE) {
    s->seen.intern(folded(to_str(data->cFileName)));
  } else {
    DWORD e = GetLastError();
    if (e != ERROR_FILE_NOT_FOUND && e != ERROR_PATH_NOT_FOUND) {
      destroy(s);
      SetLastError(e);
      return INVALID_HANDLE_VALUE;
    }
    // The directory exists only through mods. A search on the game folder carries the handle.
    Str carrier = *g_ctx.game;
    carrier.append_ascii("\\*");
    Z z(carrier);
    WIN32_FIND_DATAW scratch;
    h = real.FindFirstFileW(z.c(), &scratch);
    if (h == INVALID_HANDLE_VALUE) {
      destroy(s);
      SetLastError(e);
      return INVALID_HANDLE_VALUE;
    }
    s->real_done = true;
    VName dot, dotdot;
    dot.name = Str::ascii(".");
    dot.dir = true;
    dotdot.name = Str::ascii("..");
    dotdot.dir = true;
    s->pending.push(ld::move(dot));
    s->pending.push(ld::move(dotdot));
    fill_virtual(s->pending[0], data);
    s->next = 1;
  }
  for (size_t i = 0; i < virt.size(); i++) s->pending.push(ld::move(virt[i]));
  s->handle = h;
  {
    Lock lock;
    g_state->searches.push(s);
    InterlockedIncrement(&g_search_count);
  }
  SetLastError(keep);
  return h;
}

HANDLE WINAPI hk_FindFirstFileW(LPCWSTR name, LPWIN32_FIND_DATAW data) {
  FindArgs a = {false, FindExInfoStandard, FindExSearchNameMatch, nullptr, 0};
  return do_find_first(name, data, a);
}

HANDLE WINAPI hk_FindFirstFileExW(LPCWSTR name, FINDEX_INFO_LEVELS level, LPVOID data, FINDEX_SEARCH_OPS op,
                                  LPVOID filter, DWORD flags) {
  FindArgs a = {true, level, op, filter, flags};
  return do_find_first(name, static_cast<LPWIN32_FIND_DATAW>(data), a);
}

BOOL WINAPI hk_FindNextFileW(HANDLE h, LPWIN32_FIND_DATAW data) {
  if (g_search_count == 0) return real.FindNextFileW(h, data);
  Lock lock;
  Search* s = g_vfs ? find_search(h) : nullptr;
  if (!s) return real.FindNextFileW(h, data);
  if (!s->real_done) {
    if (real.FindNextFileW(h, data)) {
      s->seen.intern(folded(to_str(data->cFileName)));
      return TRUE;
    }
    DWORD e = GetLastError();
    if (e != ERROR_NO_MORE_FILES) {
      SetLastError(e);
      return FALSE;
    }
    s->real_done = true;
  }
  while (s->next < s->pending.size()) {
    const VName& v = s->pending[s->next++];
    if (s->seen.find(folded(v.name)) != StrIndex::npos) continue;
    fill_virtual(v, data);
    return TRUE;
  }
  SetLastError(ERROR_NO_MORE_FILES);
  return FALSE;
}

BOOL WINAPI hk_FindClose(HANDLE h) {
  if (g_search_count != 0) {
    Lock lock;
    for (size_t i = 0; i < g_state->searches.size(); i++) {
      if (g_state->searches[i]->handle != h) continue;
      destroy(g_state->searches[i]);
      g_state->searches[i] = g_state->searches.back();
      g_state->searches.pop();
      InterlockedDecrement(&g_search_count);
      break;
    }
  }
  return real.FindClose(h);
}

// ---------------------------------------------------------------- exit

void WINAPI hk_PostQuitMessage(int code) {
  if (GetCurrentThreadId() == g_ctx.main_thread && active()) {
    note("game is quitting; removing hooks");
    run_shutdown();
  }
  real.PostQuitMessage(code);
}

}  // namespace

// ---------------------------------------------------------------- install and remove

bool install_file_hooks(const HookContext& context) {
  g_ctx = context;
  if (!g_lock_ready) {
    g_state = make<State>();
    InitializeCriticalSection(&g_lock);
    g_lock_ready = true;
    g_tls = TlsAlloc();
  }
  if (g_tls == TLS_OUT_OF_INDEXES) {
    note("hooks not installed: no thread-local slot");
    return false;
  }
  g_vfs = context.vfs;
  MH_STATUS st = MH_Initialize();
  if (st != MH_OK && st != MH_ERROR_ALREADY_INITIALIZED) {
    note("hooks not installed: MinHook failed to start");
    return false;
  }
  int failed = 0;
#define HOOK(fn)                                                                         \
  do {                                                                                   \
    if (real.fn) {                                                                       \
      void* target = reinterpret_cast<void*>(real.fn);                                   \
      if (MH_CreateHook(target, reinterpret_cast<void*>(hk_##fn),                        \
                        reinterpret_cast<void**>(&real.fn)) != MH_OK) {                  \
        note("hook not created: " #fn);                                                  \
        failed++;                                                                        \
      }                                                                                  \
    }                                                                                    \
  } while (0)
  HOOK(CreateFileW);
  HOOK(CreateFile2);
  HOOK(ReadFile);
  HOOK(SetFilePointer);
  HOOK(SetFilePointerEx);
  HOOK(GetFileSize);
  HOOK(GetFileSizeEx);
  HOOK(GetFileType);
  HOOK(GetFileInformationByHandle);
  HOOK(DuplicateHandle);
  HOOK(CloseHandle);
  HOOK(FindFirstFileW);
  HOOK(FindFirstFileExW);
  HOOK(FindNextFileW);
  HOOK(FindClose);
  HOOK(GetFileAttributesExW);
  HOOK(PostQuitMessage);
#undef HOOK
  if (MH_EnableHook(MH_ALL_HOOKS) != MH_OK) {
    note("hooks not installed: MinHook could not enable them");
    g_vfs = nullptr;
    return false;
  }
  if (failed) note("some hooks are missing; the others are active");
  return true;
}

void remove_file_hooks() {
  MH_DisableHook(MH_ALL_HOOKS);
  if (!g_lock_ready || !g_state) return;
  Lock lock;
  // Streams belong to the index; release them while it still exists.
  while (!g_state->fakes.empty()) {
    FakeFile* f = g_state->fakes.back().file;
    g_state->fakes.pop();
    if (--f->refs == 0) {
      if (g_vfs && f->stream) g_vfs->close_entry(f->stream);
      destroy(f);
    }
  }
  g_fake_count = 0;
  while (!g_state->searches.empty()) {
    destroy(g_state->searches.back());
    g_state->searches.pop();
  }
  g_search_count = 0;
  g_vfs = nullptr;
}

}  // namespace win
