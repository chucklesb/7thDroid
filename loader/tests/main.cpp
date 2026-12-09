#include "harness.h"

namespace t {
Case*& head() {
  static Case* h = nullptr;
  return h;
}
int failures = 0;
}  // namespace t

namespace ld {
void* alloc(size_t bytes) {
  void* p = calloc(1, bytes ? bytes : 1);
  if (!p) {
    fprintf(stderr, "out of memory\n");
    abort();
  }
  return p;
}
void release(void* p) { free(p); }
}  // namespace ld

int main(int argc, char** argv) {
  int ran = 0, bad = 0;
  for (t::Case* c = t::head(); c; c = c->next) {
    if (argc > 1 && !strstr(c->name, argv[1])) continue;
    int before = t::failures;
    c->fn();
    ran++;
    if (t::failures != before) {
      bad++;
      printf("  not ok  %s\n", c->name);
    }
  }
  printf("%d tests, %d failed\n", ran, bad);
  return bad ? 1 : 0;
}
