// Entry: the DLL is installed as `dinput.dll` in the game folder, which the game loads for
// DirectInput. It forwards `DirectInputCreateA` to the system DLL (a linker option) and hooks the
// game's `WinMain`. The loader starts inside that hook, on the game's main thread, before the
// game's own start-up code runs.
#include "MinHook.h"
#include "text.h"
#include "win.h"

namespace win {

namespace {

// The 1.02 executables the entry hook is measured on. `WinMain` sits at a different address in
// each language build, and the word at 0x401004 (FFNx's version fingerprint) says which build runs.
// The 2026 Steam, GOG and Windows Store executables carry the English fingerprint and layout.
struct Build {
  const char* name;
  u32 fingerprint;
  u32 entry;
};
constexpr u32 kFingerprintAt = 0x401004;
const Build kBuilds[] = {
    {"English", 0x99CE0805, 0x67DB30},
    {"French", 0x99EBF805, 0x67DAD0},
    {"German", 0x99DBC805, 0x67DB00},
    {"Spanish", 0x99F65805, 0x67DAD0},
};
// What every build has at `WinMain`: push ebp; mov ebp, esp; mov eax, 0xAC74; call __chkstk.
const u8 kPrologue[9] = {0x55, 0x8B, 0xEC, 0xB8, 0x74, 0xAC, 0x00, 0x00, 0xE8};
const wchar_t* kProfileName = L".7thdroid-profile";

// Everything the loader owns once it runs. Allocated at start-up and never freed: the game's
// threads may still be inside a handler when it quits, and the process is ending anyway.
struct Runtime {
  WinFs fs;
  WinEnv env;
  WinMemory memory;
  DebugLog log;
  WinPlatform platform;
  Loader loader;
  Runtime() : platform(log), loader(fs, env, memory, log, platform) {}
};

Runtime* g_runtime = nullptr;
DWORD g_main_thread = 0;

typedef int(WINAPI* WinMainFn)(HINSTANCE, HINSTANCE, LPSTR, int);
WinMainFn g_real_winmain = nullptr;

Str current_directory() {
  wchar_t buf[1024];
  DWORD n = GetCurrentDirectoryW(1024, buf);
  if (n == 0 || n >= 1024) return Str();
  return Str(reinterpret_cast<const wchar*>(buf), n);
}

Str hex_text(u32 v) {
  Str s = Str::ascii("0x");
  append_hex(s, v, 8);
  return s;
}

// Checks the executable is a build the hook address was measured on and returns it in `build`.
bool entry_matches(const Build*& build, Str& found) {
  WinEnv env;
  u32 word = 0;
  if (!env.read_memory(kFingerprintAt, &word, 4)) {
    found = Str::ascii("address 0x401004 is not readable");
    return false;
  }
  build = nullptr;
  for (const Build& b : kBuilds) {
    if (b.fingerprint == word) build = &b;
  }
  if (!build) {
    found = Str::ascii("the word at 0x401004 is ");
    found.append(hex_text(word));
    found.append_ascii(" (this is not a 1.02 executable)");
    return false;
  }
  u8 bytes[9];
  if (!env.read_memory(build->entry, bytes, 9)) {
    found = Str::ascii("address ");
    found.append(hex_text(build->entry));
    found.append_ascii(" is not readable");
    return false;
  }
  if (memcmp(bytes, kPrologue, 9) != 0) {
    found = Str::ascii("the bytes at ");
    found.append(hex_text(build->entry));
    found.append_ascii(" are");
    for (int i = 0; i < 9; i++) {
      found.push(' ');
      append_hex(found, bytes[i], 2);
    }
    return false;
  }
  return true;
}

bool read_all(const Str& path, Buffer& out, DWORD& error) {
  Z z(path);
  HANDLE h = real.CreateFileW(z.c(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
  if (h == INVALID_HANDLE_VALUE) {
    error = GetLastError();
    return false;
  }
  LARGE_INTEGER size;
  bool ok = real.GetFileSizeEx(h, &size) && size.QuadPart >= 0 && size.QuadPart < (64 << 20);
  if (ok) {
    out.resize(static_cast<size_t>(size.QuadPart));
    DWORD got = 0;
    ok = out.size() == 0 || (real.ReadFile(h, out.data(), static_cast<DWORD>(out.size()), &got, nullptr) && got == out.size());
  }
  if (!ok) error = GetLastError();
  real.CloseHandle(h);
  return ok;
}

void banner(Runtime& rt, const Profile& p) {
  DebugLog& log = rt.log;
  if (!log.enabled()) return;
  log.line(Str::ascii("Starting wrapper now:"));
  wchar_t exe[MAX_PATH];
  DWORD n = GetModuleFileNameW(nullptr, exe, MAX_PATH);
  size_t from = n;
  while (from > 0 && exe[from - 1] != L'\\') from--;
  size_t to = n;
  if (to >= 4 && exe[to - 4] == L'.') to -= 4;
  Str line = Str::ascii(">> PName: ");
  line.append(Str(reinterpret_cast<const wchar*>(exe) + from, to - from));
  log.line(line);
  line = Str::ascii(">> PID: ");
  append_dec(line, GetCurrentProcessId());
  log.line(line);
  line = Str::ascii(">> FF7Path: ");
  line.append(p.game);
  log.line(line);
  line = Str::ascii(">> ModPath: ");
  line.append(p.library);
  log.line(line);
  log.line(Str::ascii(">> MonitorPaths:"));
  for (size_t i = 0; i < p.monitors.size(); i++) {
    line = Str::ascii("   - ");
    line.append(p.monitors[i]);
    log.line(line);
  }
}

int WINAPI hk_WinMain(HINSTANCE a, HINSTANCE b, LPSTR c, int d) {
  g_main_thread = GetCurrentThreadId();
  run_startup();
  note("AppLoader started successfully");
  return g_real_winmain(a, b, c, d);
}

}  // namespace

void run_startup() {
  init_real();  // user32 may have been unmapped when the DLL attached
  Runtime* rt = make<Runtime>();
  g_runtime = rt;
  Str cwd = current_directory();
  Str profile_path = cwd;
  profile_path.push('\\');
  profile_path.append(to_str(kProfileName));

  Buffer data;
  DWORD error = 0;
  if (!read_all(profile_path, data, error)) {
    Str detail = Str::ascii("not read, error ");
    append_dec(detail, error);
    detail.append_ascii("; the game starts unmodified: ");
    detail.append(profile_path);
    note("profile: ", detail);
    return;
  }
  rt->fs.remove_file(profile_path);  // the profile is for one run

  Str problem;
  if (!rt->loader.read_profile(data.data(), data.size(), problem)) {
    problem.append_ascii("; the game starts unmodified");
    note("profile: ", problem);
    return;
  }
  const Profile& profile = rt->loader.profile();
  if (profile.has_log) {
    if (rt->log.open(profile.log_path, profile.detailed)) {
      Str line = Str::ascii("Logging debug output to ");
      line.append(profile.log_path);
      rt->log.line(line);
    } else {
      note("debug log could not be opened: ", profile.log_path);
    }
  }
  banner(*rt, profile);

  StartupReport report = rt->loader.startup(cwd);

  HookContext context;
  context.vfs = rt->loader.vfs();
  context.log = &rt->log;
  context.fs = &rt->fs;
  context.game = &profile.game;
  context.main_thread = g_main_thread;
  if (!install_file_hooks(context)) {
    if (rt->log.enabled()) rt->log.line(Str::ascii("Hooks were not installed; the game runs unmodified."));
    return;
  }
  if (rt->log.enabled()) rt->log.line(Str::ascii("Listening for game actions..."));

  Str done = Str::ascii("startup complete: ");
  append_dec(done, report.loaded);
  done.append_ascii(report.loaded == 1 ? " mod" : " mods");
  if (report.failed) {
    done.append_ascii(", ");
    append_dec(done, report.failed);
    done.append_ascii(" skipped");
  }
  if (report.library_failures) {
    done.append_ascii(", ");
    append_dec(done, report.library_failures);
    done.append_ascii(" libraries failed");
  }
  if (report.patch_failures) {
    done.append_ascii(", ");
    append_dec(done, report.patch_failures);
    done.append_ascii(" patches failed");
  }
  note("", done);
}

void run_shutdown() {
  remove_file_hooks();
  if (g_runtime) {
    g_runtime->loader.release_index();
    if (g_runtime->log.enabled()) g_runtime->log.line(Str::ascii("Wrapper shut down."));
  }
}

namespace {

void attach() {
  init_real();
  Str cwd = current_directory();
  Str path = cwd;
  path.append_ascii("\\AppLoader.log");
  apploader_log.open(path, true);
  note("AppLoader init log");

  Str found;
  const Build* build = nullptr;
  if (!entry_matches(build, found)) {
    note("entry hook refused: ", found);
    return;
  }
  MH_STATUS st = MH_Initialize();
  if (st != MH_OK && st != MH_ERROR_ALREADY_INITIALIZED) {
    note("entry hook not installed: MinHook failed to start");
    return;
  }
  void* target = reinterpret_cast<void*>(static_cast<uintptr_t>(build->entry));
  if (MH_CreateHook(target, reinterpret_cast<void*>(hk_WinMain), reinterpret_cast<void**>(&g_real_winmain)) != MH_OK ||
      MH_EnableHook(target) != MH_OK) {
    note("entry hook not installed: MinHook refused address ", hex_text(build->entry));
    return;
  }
  Str ok = Str::ascii("entry hook installed at ");
  ok.append(hex_text(build->entry));
  ok.append_ascii(" (");
  ok.append_ascii(build->name);
  ok.append_ascii(" 1.02)");
  note("", ok);
}

}  // namespace

}  // namespace win

extern "C" BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID) {
  if (reason == DLL_PROCESS_ATTACH) {
    DisableThreadLibraryCalls(module);
    win::attach();
  }
  return TRUE;
}
