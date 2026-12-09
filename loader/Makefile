# Host build of the loader core and its tests. The Windows DLL is built by Nix (../flake.nix).
#
#   make test            builds and runs the host tests (needs python3 for the fixtures)
#
# CXX and CC pick the compilers; SANITIZE=0 turns the sanitizers off.

CXX ?= c++
CC ?= cc
SANITIZE ?= 1
OUT ?= build
# Reference traces of the old loader (optional; the differential test skips without them).
TRACES ?= ../docs/internal/milestones/evidence/native-loader/traces

CORE_SRC := $(wildcard core/*.cpp)
TEST_SRC := $(wildcard tests/*.cpp)
LZMA_C := third_party/lzma/LzmaDec.c

CXXFLAGS += -std=c++20 -Wall -Wextra -Werror -O1 -g -fno-exceptions -fno-rtti -Icore \
            -Ithird_party/lzma -Itests
CFLAGS += -O1 -g -Ithird_party/lzma -w
ifeq ($(SANITIZE),1)
SAN := -fsanitize=address,undefined -fno-sanitize-recover=undefined
endif

$(OUT)/ld-tests: $(CORE_SRC) $(TEST_SRC) $(wildcard core/*.h tests/*.h) $(OUT)/LzmaDec.o
	@mkdir -p $(OUT)
	$(CXX) $(CXXFLAGS) $(SAN) $(CORE_SRC) $(TEST_SRC) $(OUT)/LzmaDec.o -o $@

$(OUT)/LzmaDec.o: $(LZMA_C)
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) $(SAN) -c $< -o $@

$(OUT)/fixtures/.done: tests/gen_fixtures.py tests/gen_trace_fixtures.py
	@mkdir -p $(OUT)/fixtures
	python3 tests/gen_fixtures.py $(OUT)/fixtures
	@if [ -d "$(TRACES)" ]; then python3 tests/gen_trace_fixtures.py "$(TRACES)" $(OUT)/fixtures/trace; fi
	@touch $@

test: $(OUT)/ld-tests $(OUT)/fixtures/.done
	LD_FIXTURES=$(abspath $(OUT)/fixtures) $(OUT)/ld-tests

# The core's .iro reader against lib/manager/iro.py over the fixtures and any extra paths
# (IRO_PATHS, archives or folders).
$(OUT)/iro_dump: tools/iro_dump.cpp $(CORE_SRC) $(wildcard core/*.h tests/*.h) $(OUT)/LzmaDec.o
	@mkdir -p $(OUT)
	$(CXX) $(CXXFLAGS) $(SAN) tools/iro_dump.cpp $(CORE_SRC) $(OUT)/LzmaDec.o -o $@

iro-check: $(OUT)/iro_dump $(OUT)/fixtures/.done
	python3 tools/compare_iro.py $(OUT)/iro_dump $(OUT)/fixtures/iro $(IRO_PATHS)

clean:
	rm -rf $(OUT)

.PHONY: test iro-check clean

# ---------------------------------------------------------------- the Windows DLL
#
# A static 32-bit DLL, built with clang for i686-w64-mingw32 against the mingw-w64 import
# libraries, linked by lld-link. Nothing from a C or C++ runtime is linked (win/runtime.cpp has the
# few functions the compiler needs). The flake sets the variables below; see ../flake.nix.
#
#   make dll CLANGXX=... CLANG=... RESOURCE_DIR=... LLD_LINK=... MINGW=... MINGW_INC=...

MINGW ?=
MINGW_INC ?= $(MINGW)/include
CLANGXX ?= clang++
CLANG ?= clang
LLD_LINK ?= lld-link
RESOURCE_DIR ?=

WIN_TARGET := --target=i686-w64-mingw32 $(if $(RESOURCE_DIR),-resource-dir $(RESOURCE_DIR)) \
              -ffreestanding -fno-exceptions -fno-rtti -fno-threadsafe-statics -fno-stack-protector \
              -fno-asynchronous-unwind-tables -fno-ident -nostdinc++ -O2 -Wall -Wextra -Werror \
              -isystem $(MINGW_INC) -DLD_FREESTANDING
WIN_CXXFLAGS := $(WIN_TARGET) -std=c++20 -Icore -Iwin -Ithird_party/minhook/include -Ithird_party/lzma
WIN_CFLAGS := --target=i686-w64-mingw32 $(if $(RESOURCE_DIR),-resource-dir $(RESOURCE_DIR)) -ffreestanding \
              -fno-stack-protector -fno-asynchronous-unwind-tables -fno-ident -O2 -w \
              -isystem $(MINGW_INC)

WIN_OBJ := $(patsubst %.cpp,$(OUT)/win/%.o,$(notdir $(wildcard core/*.cpp win/*.cpp))) \
           $(OUT)/win/LzmaDec.o \
           $(OUT)/win/minhook-hook.o $(OUT)/win/minhook-buffer.o $(OUT)/win/minhook-trampoline.o \
           $(OUT)/win/minhook-hde32.o

vpath %.cpp core win

$(OUT)/win/%.o: %.cpp $(wildcard core/*.h win/*.h)
	@mkdir -p $(OUT)/win
	$(CLANGXX) $(WIN_CXXFLAGS) -c $< -o $@

$(OUT)/win/LzmaDec.o: third_party/lzma/LzmaDec.c
	@mkdir -p $(OUT)/win
	$(CLANG) $(WIN_CFLAGS) -Ithird_party/lzma -c $< -o $@

$(OUT)/win/minhook-%.o: third_party/minhook/src/%.c
	@mkdir -p $(OUT)/win
	$(CLANG) $(WIN_CFLAGS) -c $< -o $@

$(OUT)/win/minhook-hde32.o: third_party/minhook/src/hde/hde32.c
	@mkdir -p $(OUT)/win
	$(CLANG) $(WIN_CFLAGS) -c $< -o $@

# The export forwards to the system DirectInput, which is what the game wanted from dinput.dll.
$(OUT)/dinput.dll: $(WIN_OBJ) Makefile
	$(LLD_LINK) /machine:x86 /dll /nodefaultlib /entry:DllMain@12 /subsystem:windows \
	  /safeseh:no /dynamicbase:no /nxcompat /opt:ref /release \
	  '/export:DirectInputCreateA=C:\Windows\System32\dinput.DirectInputCreateA,@1' \
	  /out:$@ $(WIN_OBJ) $(MINGW)/lib/libkernel32.a

dll: $(OUT)/dinput.dll

.PHONY: dll
