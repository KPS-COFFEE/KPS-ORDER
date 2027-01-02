"""Bounded, in-memory JPEG/PNG/WebP processing with the pinned libvips wheel."""

from contextlib import contextmanager
from pathlib import Path
import _libvips
from cffi import FFI

ffi = FFI()
ffi.cdef("""
int vips_init(const char *);
void vips_cache_set_max(int);
void vips_concurrency_set(int);
void vips_error_clear(void);
void g_free(void *);
void g_object_unref(void *);
int vips_jpegload_buffer(void *, size_t, void **, ...);
int vips_pngload_buffer(void *, size_t, void **, ...);
int vips_webpload_buffer(void *, size_t, void **, ...);
int vips_image_get_width(void *);
int vips_image_get_height(void *);
int vips_image_get_bands(void *);
int vips_image_get_orientation(void *);
void vips_image_set_int(void*, const char*, int);
int vips_thumbnail_buffer(void *, size_t, void **, int, ...);
int vips_image_write_to_buffer(void *, const char *, void **, size_t *, ...);
void *vips_image_write_to_memory(void *, size_t *);
void *vips_image_new_from_memory(const void *, size_t, int, int, int, int);
int vips_image_get_format(void *);
int vips_colourspace(void *, void **, int, ...);
int vips_extract_band(void *, void **, int, ...);
""")
libs = Path(_libvips.__file__).parent / "pyvips_binary.libs"
lib = ffi.dlopen(str(next(libs.glob("libvips*.so*"))))
if lib.vips_init(b"kps-order"):
    raise RuntimeError("libvips initialization failed")
lib.vips_cache_set_max(0)
lib.vips_concurrency_set(1)
NULL = ffi.NULL


def _check(status):
    if status:
        lib.vips_error_clear()
        raise ValueError("Invalid or incomplete image")


def _int(value):
    return ffi.cast("int", value)


def _codec(data):
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG", lib.vips_jpegload_buffer
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG", lib.vips_pngload_buffer
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "WEBP", lib.vips_webpload_buffer
    raise ValueError("Unsupported image")


@contextmanager
def opened(data, limit=25_000_000, expected=None):
    fmt, loader = _codec(data)
    if expected and fmt != expected:
        raise ValueError("Wrong image type")
    ptr = ffi.new("void **")
    buf = ffi.from_buffer(data)
    _check(loader(buf, len(data), ptr, ffi.new("char[]", b"fail_on"), _int(2), NULL))
    image = ptr[0]
    try:
        w = lib.vips_image_get_width(image)
        h = lib.vips_image_get_height(image)
        if w <= 0 or h <= 0 or w * h > limit:
            raise ValueError("Image exceeds pixel limit")
        yield image, fmt, w, h
    finally:
        lib.g_object_unref(image)


def _bytes(ptr, size):
    if not ptr:
        _check(1)
    try:
        return bytes(ffi.buffer(ptr, size))
    finally:
        lib.g_free(ptr)


def encoded(image, suffix):
    dest, length = ffi.new("void **"), ffi.new("size_t *")
    _check(lib.vips_image_write_to_buffer(image, suffix, dest, length, NULL))
    return _bytes(dest[0], length[0])


def pixels(data, grey=False):
    with opened(data) as (image, _, w, h):
        converted = ffi.new("void **")
        _check(lib.vips_colourspace(image, converted, 1 if grey else 22, NULL))
        try:
            out = ffi.new("void **")
            _check(
                lib.vips_extract_band(
                    converted[0],
                    out,
                    0,
                    ffi.new("char[]", b"n"),
                    _int(1 if grey else 3),
                    NULL,
                )
            )
            try:
                size = ffi.new("size_t *")
                raw = _bytes(lib.vips_image_write_to_memory(out[0], size), size[0])
                if len(raw) != w * h * (1 if grey else 3):
                    raise ValueError("Unexpected pixel layout")
                return w, h, raw
            finally:
                lib.g_object_unref(out[0])
        finally:
            lib.g_object_unref(converted[0])


def transcode(
    data,
    bounds,
    quality,
    *,
    expected=None,
    limit=25_000_000,
    max_side=None,
    webp=False,
    rotate=True,
):
    with opened(data, limit, expected) as (_, fmt, w, h):
        if max_side and max(w, h) > max_side:
            raise ValueError("Image exceeds dimension limit")
    out = ffi.new("void **")
    buf = ffi.from_buffer(data)
    # VIPS_SIZE_DOWN and VIPS_FAIL_ON_ERROR. Load only the first frame.
    _check(
        lib.vips_thumbnail_buffer(
            buf,
            len(data),
            out,
            bounds[0],
            ffi.new("char[]", b"height"),
            _int(bounds[1]),
            ffi.new("char[]", b"size"),
            _int(2),
            ffi.new("char[]", b"no_rotate"),
            _int(not rotate),
            ffi.new("char[]", b"fail_on"),
            _int(2),
            NULL,
        )
    )
    try:
        suffix = ".webp" if webp else ".jpg"
        return encoded(out[0], f"{suffix}[Q={quality},strip]".encode())
    finally:
        lib.g_object_unref(out[0])
