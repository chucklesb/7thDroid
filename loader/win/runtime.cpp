// What the compiler and the core expect from a C runtime. The DLL links none, so this supplies
// the few pieces it needs: block copies, the heap, 64-bit division and the pure-virtual stub.
#include "win.h"

extern "C" {

// `rep movs` and `rep stos` instead of loops: a loop here could be turned back into a call to the
// very function being defined.
void* memcpy(void* dst, const void* src, size_t n) {
  void* d = dst;
  asm volatile("rep movsb" : "+D"(d), "+S"(src), "+c"(n) : : "memory");
  return dst;
}

void* memset(void* dst, int value, size_t n) {
  void* d = dst;
  asm volatile("rep stosb" : "+D"(d), "+c"(n) : "a"(value) : "memory");
  return dst;
}

void* memmove(void* dst, const void* src, size_t n) {
  if (dst == src || n == 0) return dst;
  if (dst < src || static_cast<char*>(dst) >= static_cast<const char*>(src) + n) return memcpy(dst, src, n);
  void* d = static_cast<char*>(dst) + n - 1;
  const void* s = static_cast<const char*>(src) + n - 1;
  asm volatile("std\n\trep movsb\n\tcld" : "+D"(d), "+S"(s), "+c"(n) : : "memory");
  return dst;
}

__attribute__((no_builtin("memcmp"))) int memcmp(const void* a, const void* b, size_t n) {
  const unsigned char* x = static_cast<const unsigned char*>(a);
  const unsigned char* y = static_cast<const unsigned char*>(b);
  for (size_t i = 0; i < n; i++)
    if (x[i] != y[i]) return x[i] < y[i] ? -1 : 1;
  return 0;
}

void __cxa_pure_virtual() { ExitProcess(3); }

// 64-bit division, which 32-bit code needs the compiler's support library for. Shift and
// subtract; there is no division in here, so these cannot call themselves.
static unsigned long long divmod64(unsigned long long n, unsigned long long d, unsigned long long* rem) {
  if (d == 0) {
    if (rem) *rem = 0;
    return 0;
  }
  unsigned long long q = 0, r = 0;
  for (int i = 63; i >= 0; i--) {
    r = (r << 1) | ((n >> i) & 1);
    if (r >= d) {
      r -= d;
      q |= 1ull << i;
    }
  }
  if (rem) *rem = r;
  return q;
}

unsigned long long __udivdi3(unsigned long long a, unsigned long long b) { return divmod64(a, b, nullptr); }
unsigned long long __umoddi3(unsigned long long a, unsigned long long b) {
  unsigned long long r;
  divmod64(a, b, &r);
  return r;
}
long long __divdi3(long long a, long long b) {
  bool negative = (a < 0) != (b < 0);
  unsigned long long q = divmod64(a < 0 ? 0ull - static_cast<unsigned long long>(a) : static_cast<unsigned long long>(a),
                                  b < 0 ? 0ull - static_cast<unsigned long long>(b) : static_cast<unsigned long long>(b), nullptr);
  return negative ? static_cast<long long>(0ull - q) : static_cast<long long>(q);
}
long long __moddi3(long long a, long long b) {
  unsigned long long r;
  divmod64(a < 0 ? 0ull - static_cast<unsigned long long>(a) : static_cast<unsigned long long>(a),
           b < 0 ? 0ull - static_cast<unsigned long long>(b) : static_cast<unsigned long long>(b), &r);
  return a < 0 ? static_cast<long long>(0ull - r) : static_cast<long long>(r);
}

}  // extern "C"

namespace ld {

void* alloc(size_t bytes) {
  void* p = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, bytes ? bytes : 1);
  if (!p) {
    win::note("out of memory; the game cannot continue");
    ExitProcess(3);
  }
  return p;
}

void release(void* p) {
  if (p) HeapFree(GetProcessHeap(), 0, p);
}

}  // namespace ld
