#include "iro.h"

#include "text.h"

extern "C" {
#include "LzmaDec.h"
}

namespace ld {

namespace {

constexpr u32 kSignature = 0x534F5249;
constexpr size_t kChunk = 1 << 16;
constexpr u64 kMaxDictionary = 256u << 20;  // refuse dictionaries a 32-bit process cannot afford
constexpr u64 kMaxLzsInput = 256u << 20;

u32 le32(const u8* p) {
  return static_cast<u32>(p[0]) | (static_cast<u32>(p[1]) << 8) | (static_cast<u32>(p[2]) << 16) |
         (static_cast<u32>(p[3]) << 24);
}
u64 le64(const u8* p) { return le32(p) | (static_cast<u64>(le32(p + 4)) << 32); }

// A window over the file that refills from the file when a read runs past it.
class Window {
 public:
  explicit Window(FileHandle& f) : file_(f) {}
  // Makes bytes [at, at + n) available and returns a pointer to them, or null.
  const u8* get(u64 at, size_t n) {
    if (at + n > file_.size()) return nullptr;
    if (!(at >= base_ && at + n <= base_ + buf_.size())) {
      size_t want = max_of<size_t>(n, kChunk * 4);
      u64 left = file_.size() - at;
      if (want > left) want = static_cast<size_t>(left);
      buf_.resize(want);
      if (!file_.read(at, buf_.data(), want)) {
        buf_.resize(0);
        return nullptr;
      }
      base_ = at;
    }
    return buf_.data() + (at - base_);
  }

 private:
  FileHandle& file_;
  Buffer buf_;
  u64 base_ = 0;
};

void* lzma_alloc(ISzAllocPtr, size_t size) { return alloc(size ? size : 1); }
void lzma_free(ISzAllocPtr, void* address) { release(address); }
const ISzAlloc kAlloc = {lzma_alloc, lzma_free};

}  // namespace

Packing IroArchive::packing(const IroEntry& e) {
  switch (e.flags & 0xF) {
    case 0: return Packing::Stored;
    case 1: return Packing::Lzs;
    case 2: return Packing::Lzma;
    default: return Packing::Unknown;
  }
}

bool IroArchive::open(FileSystem& fs, const Str& path, Str& error) {
  close();
  FileHandle* f = fs.open(path);
  if (!f) {
    error = Str::ascii("cannot open the file");
    return false;
  }
  fs_ = &fs;
  file_ = f;
  path_ = path;

  auto fail = [&](const char* why) {
    error = Str::ascii(why);
    close();
    return false;
  };
  Window w(*file_);
  const u8* head = w.get(0, 16);
  if (!head) return fail("not an .iro file: too short");
  if (le32(head) != kSignature) return fail("not an .iro file: bad signature");
  u32 version = le32(head + 4);
  if (version < 0x10000 || version > 0x10002) return fail("unsupported .iro version");
  u64 dir = le32(head + 12);

  i32 count = 0;
  for (int hops = 0;; hops++) {
    const u8* p = w.get(dir, 4);
    if (!p) return fail("the directory is outside the file");
    count = static_cast<i32>(le32(p));
    if (count != -1) break;
    if (hops >= 8) return fail("the directory forwards too often");
    p = w.get(dir + 4, 8);
    if (!p) return fail("the directory forward is outside the file");
    dir = le64(p);
  }
  if (count < 0 || static_cast<u64>(count) > file_->size() / 20)
    return fail("the directory has a bad entry count");

  u64 at = dir + 4;
  size_t offset_size = version >= 0x10001 ? 8 : 4;
  for (i32 i = 0; i < count; i++) {
    const u8* p = w.get(at, 4);
    if (!p) return fail("the directory is truncated");
    size_t len = p[0] | (p[1] << 8);
    size_t name_len = p[2] | (p[3] << 8);
    if ((name_len & 1) != 0 || len < 4 + name_len + 4 + offset_size + 4)
      return fail("a directory entry has a bad length");
    p = w.get(at, len);
    if (!p) return fail("the directory is truncated");
    IroEntry e;
    for (size_t k = 0; k < name_len; k += 2)
      e.name.push(static_cast<wchar>(p[4 + k] | (p[5 + k] << 8)));
    const u8* q = p + 4 + name_len;
    e.flags = le32(q);
    q += 4;
    if (offset_size == 8) {
      e.offset = static_cast<i64>(le64(q));
    } else {
      e.offset = static_cast<i32>(le32(q));
    }
    q += offset_size;
    e.length = static_cast<i32>(le32(q));
    if ((e.flags & 0xFF0000) != 0) return fail("an entry has invalid flags");
    u32 id = names_.intern(folded(e.name));
    if (id == entries_.size()) {
      entries_.push(ld::move(e));
    } else {
      entries_[id] = ld::move(e);
    }
    at += len;
  }
  return true;
}

void IroArchive::close() {
  if (file_) fs_->close(file_);
  file_ = nullptr;
  fs_ = nullptr;
  entries_.clear();
  names_ = StrIndex();
  path_.clear();
}

bool IroArchive::decoded_size(u32 i, u64& size) {
  IroEntry& e = entries_[i];
  if (e.decoded_known) {
    size = e.decoded;
    return true;
  }
  u64 file_size = file_->size();
  if (e.offset < 0 || e.length < 0 || static_cast<u64>(e.offset) + e.length > file_size) return false;
  switch (packing(e)) {
    case Packing::Stored:
      e.decoded = static_cast<u64>(e.length);
      break;
    case Packing::Lzma: {
      u8 head[4];
      if (e.length < 8 || !file_->read(static_cast<u64>(e.offset), head, 4)) return false;
      e.decoded = le32(head);
      break;
    }
    case Packing::Lzs: {
      struct Count final : Sink {
        u64 n = 0;
        bool write(const u8*, size_t k) override {
          n += k;
          return true;
        }
      } count;
      if (!decode_lzs(e, count)) return false;
      e.decoded = count.n;
      break;
    }
    default:
      return false;
  }
  e.decoded_known = true;
  size = e.decoded;
  return true;
}

bool IroArchive::read_stored(u32 i, u64 pos, void* out, size_t n) {
  const IroEntry& e = entries_[i];
  if (packing(e) != Packing::Stored || e.offset < 0 || e.length < 0) return false;
  if (pos + n > static_cast<u64>(e.length)) return false;
  if (static_cast<u64>(e.offset) + static_cast<u64>(e.length) > file_->size()) return false;
  return file_->read(static_cast<u64>(e.offset) + pos, out, n);
}

bool IroArchive::decode(u32 i, Sink& sink) {
  const IroEntry& e = entries_[i];
  if (e.offset < 0 || e.length < 0 ||
      static_cast<u64>(e.offset) + static_cast<u64>(e.length) > file_->size())
    return false;
  switch (packing(e)) {
    case Packing::Stored: {
      Buffer chunk(kChunk);
      u64 done = 0;
      while (done < static_cast<u64>(e.length)) {
        size_t n = static_cast<size_t>(min_of<u64>(kChunk, static_cast<u64>(e.length) - done));
        if (!file_->read(static_cast<u64>(e.offset) + done, chunk.data(), n)) return false;
        if (!sink.write(chunk.data(), n)) return false;
        done += n;
      }
      return true;
    }
    case Packing::Lzs: return decode_lzs(e, sink);
    case Packing::Lzma: return decode_lzma(e, sink);
    default: return false;
  }
}

bool lzs_decode(const u8* in, size_t n, Sink& sink) {
  constexpr int N = 4096, F = 18, THRESHOLD = 2;
  Buffer ring(N);  // zero filled: the first N - F bytes are zero, as in the encoder
  u8* buffer = ring.data();
  Buffer out;
  int r = N - F;
  unsigned flags = 0;
  size_t i = 0;
  for (;;) {
    flags >>= 1;
    if ((flags & 256) == 0) {
      if (i >= n) break;
      flags = in[i++] | 0xFF00u;
    }
    if (flags & 1) {
      if (i >= n) break;
      u8 c = in[i++];
      out.push(c);
      buffer[r++] = c;
      r &= N - 1;
    } else {
      if (i + 1 >= n) break;
      int lo = in[i++], hi = in[i++];
      int pos = lo | ((hi & 0xF0) << 4);
      int count = (hi & 0x0F) + THRESHOLD;
      for (int k = 0; k <= count; k++) {
        u8 c = buffer[(pos + k) & (N - 1)];
        out.push(c);
        buffer[r++] = c;
        r &= N - 1;
      }
    }
    if (out.size() >= kChunk) {
      if (!sink.write(out.data(), out.size())) return false;
      out.resize(0);
    }
  }
  return out.size() == 0 || sink.write(out.data(), out.size());
}

bool IroArchive::decode_lzs(const IroEntry& e, Sink& sink) {
  if (e.length < 0 || static_cast<u64>(e.length) > kMaxLzsInput) return false;
  Buffer in(static_cast<size_t>(e.length));
  if (e.length && !file_->read(static_cast<u64>(e.offset), in.data(), in.size())) return false;
  return lzs_decode(in.data(), in.size(), sink);
}

bool IroArchive::decode_lzma(const IroEntry& e, Sink& sink) {
  // [u32 decoded size][u32 property length][properties][raw LZMA stream, no end marker]
  u8 head[8];
  if (e.length < 8 || !file_->read(static_cast<u64>(e.offset), head, 8)) return false;
  u64 total = le32(head);
  u32 prop_len = le32(head + 4);
  if (prop_len != LZMA_PROPS_SIZE || static_cast<u64>(e.length) < 8 + prop_len) return false;
  u8 props[LZMA_PROPS_SIZE];
  if (!file_->read(static_cast<u64>(e.offset) + 8, props, prop_len)) return false;
  u64 in_pos = static_cast<u64>(e.offset) + 8 + prop_len;
  u64 in_end = static_cast<u64>(e.offset) + static_cast<u64>(e.length);
  if (total == 0) return true;

  CLzmaDec d;
  LzmaDec_Construct(&d);
  if (LzmaDec_AllocateProbs(&d, props, prop_len, &kAlloc) != SZ_OK) return false;
  u64 dict = d.prop.dicSize;
  if (dict > kMaxDictionary) {
    LzmaDec_FreeProbs(&d, &kAlloc);
    return false;
  }
  size_t window = static_cast<size_t>(min_of<u64>(max_of<u64>(dict, 4096), total));
  if (window < 4096) window = 4096;
  Buffer dic(window);
  d.dic = dic.data();
  d.dicBufSize = window;
  LzmaDec_Init(&d);

  Buffer in(kChunk);
  size_t in_have = 0, in_used = 0;
  u64 produced = 0;
  bool ok = true;
  while (produced < total && ok) {
    // With all the input read, the decoder can still owe output: a match that runs past the
    // end of the window is finished after the window wraps, from state it already holds. So
    // call it again with no input; the checks below fail a stream that really ends early.
    if (in_used == in_have && in_pos < in_end) {
      size_t n = static_cast<size_t>(min_of<u64>(kChunk, in_end - in_pos));
      if (!file_->read(in_pos, in.data(), n)) {
        ok = false;
        break;
      }
      in_pos += n;
      in_have = n;
      in_used = 0;
    }
    size_t before = d.dicPos;
    size_t limit = d.dicBufSize;
    if (static_cast<u64>(limit - before) > total - produced)
      limit = before + static_cast<size_t>(total - produced);
    SizeT src_len = in_have - in_used;
    ELzmaStatus status;
    SRes res = LzmaDec_DecodeToDic(&d, limit, in.data() + in_used, &src_len, LZMA_FINISH_ANY, &status);
    in_used += src_len;
    size_t made = d.dicPos - before;
    if (made && !sink.write(d.dic + before, made)) {
      ok = false;
      break;
    }
    produced += made;
    if (d.dicPos == d.dicBufSize) d.dicPos = 0;
    if (res != SZ_OK) {
      ok = false;
      break;
    }
    if (status == LZMA_STATUS_NEEDS_MORE_INPUT && in_used == in_have && in_pos >= in_end &&
        produced < total)
      ok = false;
    if (made == 0 && src_len == 0 && status != LZMA_STATUS_NEEDS_MORE_INPUT) ok = false;
  }
  LzmaDec_FreeProbs(&d, &kAlloc);
  return ok && produced == total;
}

}  // namespace ld
