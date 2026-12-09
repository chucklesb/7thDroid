// Shared declarations of the Windows layer. Everything here runs inside the game process, so the
// layer is thin: it supplies the core's interfaces (files, memory, clock, log, DLL loading) and
// the hooks, and leaves the decisions to the core.
#pragma once

#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#define NOMINMAX
#include <windows.h>

#include "base.h"
#include "env.h"
#include "fs.h"
#include "hext.h"
#include "loader.h"

namespace win {

using namespace ld;

// A NUL-terminated UTF-16 copy of a core string, for Win32 calls.
class Z {
 public:
  explicit Z(const Str& s) {
    chars_.reserve(s.size() + 1);
    for (size_t i = 0; i < s.size(); i++) chars_.push(s[i]);
    chars_.push(0);
  }
  const wchar_t* c() const { return reinterpret_cast<const wchar_t*>(chars_.data()); }

 private:
  Vec<wchar> chars_;
};

inline Str to_str(const wchar_t* z) { return Str(reinterpret_cast<const wchar*>(z)); }
Str from_utf8(const char* s, size_t n);
// UTF-8 bytes of S, appended to OUT.
void to_utf8(const Str& s, Buffer& out);

// The kernel32 and user32 functions the loader hooks. Until a function is hooked the pointer is
// the function itself; afterwards it is the trampoline that runs the original. The loader's own
// file access always goes through these, never through the hooked entry points.
struct Real {
  HANDLE(WINAPI* CreateFileW)(LPCWSTR, DWORD, DWORD, LPSECURITY_ATTRIBUTES, DWORD, DWORD, HANDLE);
  HANDLE(WINAPI* CreateFile2)(LPCWSTR, DWORD, DWORD, DWORD, void*);
  BOOL(WINAPI* ReadFile)(HANDLE, LPVOID, DWORD, LPDWORD, LPOVERLAPPED);
  DWORD(WINAPI* SetFilePointer)(HANDLE, LONG, PLONG, DWORD);
  BOOL(WINAPI* SetFilePointerEx)(HANDLE, LARGE_INTEGER, PLARGE_INTEGER, DWORD);
  DWORD(WINAPI* GetFileSize)(HANDLE, LPDWORD);
  BOOL(WINAPI* GetFileSizeEx)(HANDLE, PLARGE_INTEGER);
  DWORD(WINAPI* GetFileType)(HANDLE);
  BOOL(WINAPI* GetFileInformationByHandle)(HANDLE, LPBY_HANDLE_FILE_INFORMATION);
  BOOL(WINAPI* DuplicateHandle)(HANDLE, HANDLE, HANDLE, LPHANDLE, DWORD, BOOL, DWORD);
  BOOL(WINAPI* CloseHandle)(HANDLE);
  HANDLE(WINAPI* FindFirstFileW)(LPCWSTR, LPWIN32_FIND_DATAW);
  HANDLE(WINAPI* FindFirstFileExW)(LPCWSTR, FINDEX_INFO_LEVELS, LPVOID, FINDEX_SEARCH_OPS, LPVOID, DWORD);
  BOOL(WINAPI* FindNextFileW)(HANDLE, LPWIN32_FIND_DATAW);
  BOOL(WINAPI* FindClose)(HANDLE);
  BOOL(WINAPI* GetFileAttributesExW)(LPCWSTR, GET_FILEEX_INFO_LEVELS, LPVOID);
  void(WINAPI* PostQuitMessage)(int);
};
extern Real real;
// Points `real` at the unhooked functions.
void init_real();

// A log file the loader appends to. Thread-safe.
class LogFile {
 public:
  bool open(const Str& path, bool truncate);
  bool is_open() const { return file_ != INVALID_HANDLE_VALUE; }
  // Writes TEXT and a line end; STAMP adds a date and time in front.
  void write(const Str& text, bool stamp);
  void write(const char* text, bool stamp);

 private:
  HANDLE file_ = INVALID_HANDLE_VALUE;
  CRITICAL_SECTION lock_;
  bool lock_ready_ = false;
};

// The core's file system on the original Win32 calls.
class WinFs final : public FileSystem {
 public:
  FileHandle* open(const Str& path) override;
  void close(FileHandle* file) override;
  bool list_tree(const Str& dir, Vec<FileEntry>& out) override;
  bool is_dir(const Str& path) override;
  bool make_dir(const Str& dir) override;
  bool write_file(const Str& path, const u8* data, size_t n, bool append) override;
  void remove_file(const Str& path) override;
};

class WinEnv final : public Env {
 public:
  bool read_memory(u32 addr, void* out, size_t n) override;
  LocalTime local_time() override;
  u32 random(u32 n) override;
  i64 seconds() override;

 private:
  u32 state_ = 0;
};

class WinMemory final : public Memory {
 public:
  bool read32(u32 addr, u32& out) override;
  bool write(u32 addr, const u8* data, size_t n) override;
  bool make_writable(u32 addr, size_t n) override;
};

// The debug log named by the profile (`log.txt`). Closed until `open` succeeds.
class DebugLog final : public Log {
 public:
  bool open(const Str& path, bool detailed);
  bool enabled() const override { return file_.is_open(); }
  bool detailed() const override { return detailed_ && file_.is_open(); }
  void line(const Str& text) override { file_.write(text, false); }

 private:
  LogFile file_;
  bool detailed_ = false;
};

class WinPlatform final : public Platform {
 public:
  explicit WinPlatform(Log& log) : log_(log) {}
  bool load_library(const Str& path, u32& error) override;
  void apply_later(HextFile* file, i32 delay_ms, Str name) override;

 private:
  Log& log_;
};

// loader log (`AppLoader.log`)
extern LogFile apploader_log;
void note(const char* text);
void note(const char* prefix, const Str& detail);

// hooks.cpp
struct HookContext {
  Vfs* vfs;
  DebugLog* log;
  FileSystem* fs;
  const Str* game;
  DWORD main_thread;
};
// Creates and enables every file hook. False if the hook library could not be set up.
bool install_file_hooks(const HookContext& context);
// Disables the hooks and drops the index and every fake handle.
void remove_file_hooks();

// dllmain.cpp
void run_startup();
// Removes the hooks and releases the index; the game is quitting.
void run_shutdown();

}  // namespace win
