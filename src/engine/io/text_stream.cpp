// text_stream.cpp (0x4150f0..0x4158ff): the out-of-line named_object destructor, small file helpers, the
// stream root's own slots and the text stream's open/close and write slots. The text stream's read slots
// follow in the next object (0x415900.., not migrated): text_stream::r_tstr (0x415880) calls 0x415900 forward.
// Migrated from slices s00414960 (0x4150f0..0x415290) and s00415320 (0x415320..0x415880).
#include <windows.h>
#include <shlobj.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#define RGL_NAMED_OBJECT_DTOR_OUT_OF_LINE   // this object holds the out-of-line copy of ~named_object
#include "engine/core/rgl_string.h"
#include "engine/math/rgl_math.h"
#include "engine/io/stream.h"
#include "engine/resource/resource.h"
#include "engine/io/text_stream.h"
#include "engine/core/tstring.h"
// rgl::string (rgl_string.h) declares members whose definitions are tstring's (game/tstring.cpp); the objects are the same 16 bytes, so the
// calls go through the defining class
#define TS(x) (*(tstring*)&(x))

__int64 file_length(FILE* f);                                   // 0x42cbc0 (game/ui/gui_manager.cpp; rgl_string.h calls it mb_file_size)

// @ 0x4150f0
named_object::~named_object() {}

// Not in the original (see game/data/head_rec.h MB_ZERO_TAIL): operator new for the screen records, zeroing above the head.
void* __cdecl mb_new_zero_tail(size_t n)
{
    char* p = (char*)::operator new(n);
    if (p && n > 0x2c) memset(p + 0x2c, 0, n - 0x2c);
    return p;
}

// @ 0x415100
void mb_snprintf(char* buf, size_t n, const char* fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    _vsnprintf(buf, n, fmt, ap);
}

// @ 0x415120
bool mb_file_exists(const char* path)
{
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(path, &fd);
    if (h == INVALID_HANDLE_VALUE)
        return false;
    FindClose(h);
    return true;
}

// @ 0x415160
FILE* mb_open_user_file(const char* name, const char* mode)
{
    char path[260];
    char folder[260];
    SHGetFolderPathA(0, CSIDL_APPDATA, 0, 0, folder);
    sprintf(path, "%s\\Mount&Blade", folder);
    CreateDirectoryA(path, 0);
    sprintf(path, "%s\\Mount&Blade\\%s", folder, name);
    return fopen(path, mode);
}

// @ 0x4151e0
void rgl::string::read_from(FILE* f, tstring::size_type n)
{
    reserve(n + 1);
    size_t got = fread(buf, 1, n, f);
    buf[got] = 0;
    len = (unsigned)got;
}

// @ 0x415220
void stream_base::reset()
{
    TS(buf).clear();
    TS(buf).rewind();
}

// @ 0x415240
void stream_base::rewind() { TS(buf).rewind(); }

// @ 0x415250
bool stream_base::at_end() { return buf.pos >= buf.len; }

// @ 0x415270
void stream_base::set_autoflush(char f) { autoflush = f; }

// @ 0x415280
char stream_base::get_autoflush() { return autoflush; }

// 0x408020 (shared by ICF with the other empty `return 0` functions)
int stream_base::flush() { return 0; }

// @ 0x415290
bool text_file::open_read(const char* path)
{
    TS(name).assign(path);
    fp = fopen(path, "rb");
    if (fp)
        failed = 0;
    else
        failed = 1;
    if (!failed) {
        size_t n = (size_t)file_length(fp);
        buf.read_from(fp, (unsigned)n);
        fclose(fp);
    }
    return !failed;
}

// 0x54a83c " ", 0x54a840 "0 ", 0x54a844 "1 ", 0x54a848 "%f ", 0x54a84c "format broken"

// @ 0x415320
int text_file::open_write(const char* path)
{
    TS(name).assign(path);
    is_open = 0;
    fp = fopen(path, "wb");
    if (fp) {
        failed = 0;
        is_open = 1;
    } else
        failed = 1;
    return failed ? -1 : 0;
}

// @ 0x415370
int text_file::close()
{
    int r = 1;
    if (is_open) {
        r = flush();
        if (r == 0)
            r = fclose(fp);
        failed = 1;
        is_open = 0;
    }
    return r;
}

// @ 0x4153a0
stream_base& text_stream::w_cstr(const char* s)
{
    { tstring t(s); TS(buf).append(t); }
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415410
stream_base& text_stream::w_tstr(const rgl::string* s)
{
    TS(buf).append(TS(*s));
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415470
stream_base& text_stream::w_byte(unsigned char* v)
{
    char tmp[128];
    _itoa(*v, tmp, 10);
    { tstring t(tmp); TS(buf).append(t); }
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415500
// (also slot 7, w_uint: ICF)
stream_base& text_stream::w_int(int* v)
{
    char tmp[128];
    _itoa(*v, tmp, 10);
    { tstring t(tmp); TS(buf).append(t); }
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415590
stream_base& text_stream::w_i64(__int64* v)
{
    tstring s;
    int digits[32];
    bool neg = false;
    __int64 x = *v;
    if (x < 0) {
        x = -x;
        neg = true;
    }
    int n = 0;
    if (x == 0) {
        digits[0] = 0;
        n = 1;
    } else {
        unsigned __int64 u = x;
        while (u > 0) {
            digits[n++] = (int)(u % 10);
            u /= 10;
        }
    }
    if (neg)
        s.push_back('-');
    while (n > 0) {
        s.push_back((char)(digits[n - 1] + '0'));
        n--;
    }
    w_tstr(&s);
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415670
stream_base& text_stream::w_u64(unsigned __int64* v)
{
    tstring s;
    int digits[32];
    int n = 0;
    unsigned __int64 u = *v;
    if (u == 0) {
        digits[0] = 0;
        n = 1;
    }
    while (u > 0) {
        digits[n++] = (int)(u % 10);
        u /= 10;
    }
    while (n > 0) {
        s.push_back((char)(digits[n - 1] + '0'));
        n--;
    }
    w_tstr(&s);
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415730
stream_base& text_stream::w_bool(char* v)
{
    if (*v)
        { tstring t("1 "); TS(buf).append(t); }
    else
        { tstring t("0 "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415790
stream_base& text_stream::w_float(float* v)
{
    char tmp[128];
    mb_snprintf(tmp, 128, "%f ", (double)*v);
    { tstring t(tmp); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415800
stream_base& text_stream::w_stream(stream_base* o)
{
    int len = o->buf.len;
    w_int(&len);
    { tstring t(" "); TS(buf).append(t); }
    TS(buf).append(TS(o->buf));
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415870
// (also slot 22, and every "return *this" slot of the other stream classes: ICF)
stream_base& text_stream::slot12(void* v) { return *this; }
stream_base& text_stream::slot22(void* v) { return *this; }   // folded with slot12
// the original's linker folded this with w_int (0x415500): the same code, its own body
stream_base& text_stream::w_uint(unsigned* v)
{
    char tmp[128];
    _itoa(*v, tmp, 10);
    { tstring t(tmp); TS(buf).append(t); }
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415880
stream_base& text_stream::r_tstr(rgl::string* v)
{
    tstring tmp;
    expect_token();
    if (state == 1) {
        TS(buf).get_string(tmp);
        if (!tmp.equals(TS(*v)))
            mb_error("format broken");
        state = 0;
        return *this;
    }
    TS(buf).get_string(TS(*v));
    return *this;
}

// ---- text_stream2 (vtable 0x54a890): the original's linker folded its slots with text_stream's; each class has its own copy ----
// @ 0x415290
bool text_stream2::open_read(const char* path)
{
    TS(name).assign(path);
    fp = fopen(path, "rb");
    if (fp)
        failed = 0;
    else
        failed = 1;
    if (!failed) {
        size_t n = (size_t)file_length(fp);
        buf.read_from(fp, (unsigned)n);
        fclose(fp);
    }
    return !failed;
}
// ---- the file streams that are not text: each has its own copies of the file operations (the linker folded them) ----
// @ 0x415290
bool bin_reader_base::open_read(const char* path)
{
    TS(name).assign(path);
    fp = fopen(path, "rb");
    if (fp)
        failed = 0;
    else
        failed = 1;
    if (!failed) {
        size_t n = (size_t)file_length(fp);
        buf.read_from(fp, (unsigned)n);
        fclose(fp);
    }
    return !failed;
}
// @ 0x415320
int file_writer_base::open_write(const char* path)
{
    TS(name).assign(path);
    is_open = 0;
    fp = fopen(path, "wb");
    if (fp) {
        failed = 0;
        is_open = 1;
    } else
        failed = 1;
    return failed ? -1 : 0;
}
// @ 0x415370
int file_writer_base::close()
{
    int r = 1;
    if (is_open) {
        r = flush();
        if (r == 0)
            r = fclose(fp);
        failed = 1;
        is_open = 0;
    }
    return r;
}
// @ 0x4153a0
stream_base& text_stream2::w_cstr(const char* s)
{
    { tstring t(s); TS(buf).append(t); }
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415410
stream_base& text_stream2::w_tstr(const rgl::string* s)
{
    TS(buf).append(TS(*s));
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415470
stream_base& text_stream2::w_byte(unsigned char* v)
{
    char tmp[128];
    _itoa(*v, tmp, 10);
    { tstring t(tmp); TS(buf).append(t); }
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415500
// (also slot 7, w_uint: ICF)
stream_base& text_stream2::w_int(int* v)
{
    char tmp[128];
    _itoa(*v, tmp, 10);
    { tstring t(tmp); TS(buf).append(t); }
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415590
stream_base& text_stream2::w_i64(__int64* v)
{
    tstring s;
    int digits[32];
    bool neg = false;
    __int64 x = *v;
    if (x < 0) {
        x = -x;
        neg = true;
    }
    int n = 0;
    if (x == 0) {
        digits[0] = 0;
        n = 1;
    } else {
        unsigned __int64 u = x;
        while (u > 0) {
            digits[n++] = (int)(u % 10);
            u /= 10;
        }
    }
    if (neg)
        s.push_back('-');
    while (n > 0) {
        s.push_back((char)(digits[n - 1] + '0'));
        n--;
    }
    w_tstr(&s);
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415670
stream_base& text_stream2::w_u64(unsigned __int64* v)
{
    tstring s;
    int digits[32];
    int n = 0;
    unsigned __int64 u = *v;
    if (u == 0) {
        digits[0] = 0;
        n = 1;
    }
    while (u > 0) {
        digits[n++] = (int)(u % 10);
        u /= 10;
    }
    while (n > 0) {
        s.push_back((char)(digits[n - 1] + '0'));
        n--;
    }
    w_tstr(&s);
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415730
stream_base& text_stream2::w_bool(char* v)
{
    if (*v)
        { tstring t("1 "); TS(buf).append(t); }
    else
        { tstring t("0 "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415790
stream_base& text_stream2::w_float(float* v)
{
    char tmp[128];
    mb_snprintf(tmp, 128, "%f ", (double)*v);
    { tstring t(tmp); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415800
stream_base& text_stream2::w_stream(stream_base* o)
{
    int len = o->buf.len;
    w_int(&len);
    { tstring t(" "); TS(buf).append(t); }
    TS(buf).append(TS(o->buf));
    if (autoflush)
        flush();
    return *this;
}
// @ 0x415870
// (also slot 22, and every "return *this" slot of the other stream classes: ICF)
stream_base& text_stream2::slot12(void* v) { return *this; }
stream_base& text_stream2::slot22(void* v) { return *this; }   // folded with slot12
// the original's linker folded this with w_int (0x415500): the same code, its own body
stream_base& text_stream2::w_uint(unsigned* v)
{
    char tmp[128];
    _itoa(*v, tmp, 10);
    { tstring t(tmp); TS(buf).append(t); }
    { tstring t(" "); TS(buf).append(t); }
    if (autoflush)
        flush();
    return *this;
}

// @ 0x415880
stream_base& text_stream2::r_tstr(rgl::string* v)
{
    tstring tmp;
    expect_token();
    if (state == 1) {
        TS(buf).get_string(tmp);
        if (!tmp.equals(TS(*v)))
            mb_error("format broken");
        state = 0;
        return *this;
    }
    TS(buf).get_string(TS(*v));
    return *this;
}
