"""Generate real encoded inputs and expose luminance buffers to the QR scanner."""

from pathlib import Path
from app.raster import lib, ffi, opened, pixels, encoded


class Image:
    Exif = dict

    class Resampling:
        NEAREST = 0

    def __init__(self, mode, size, data):
        self.mode = mode
        self.size = size
        self.width, self.height = size
        self.data = data
        self.orientation = 1

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    @classmethod
    def new(cls, mode, size, color=0):
        rgb = {
            "white": (255, 255, 255),
            "orange": (255, 165, 0),
            "blue": (0, 0, 255),
            "black": (0, 0, 0),
            "red": (255, 0, 0),
        }
        sample = (
            bytes([color] * len(mode))
            if isinstance(color, int)
            else bytes((*rgb[color], 255)[: len(mode)])
        )
        return cls(mode, size, sample * (size[0] * size[1]))

    def save(self, path, format=None, exif=None, append_images=(), **options):
        ext = (format or Path(path).suffix[1:]).lower().replace("jpeg", "jpg")
        raw = self.data + b"".join(i.data for i in append_images)
        buf = ffi.from_buffer(raw)
        ptr = lib.vips_image_new_from_memory(
            buf,
            len(raw),
            self.width,
            self.height * (1 + len(append_images)),
            len(self.mode),
            0,
        )
        assert ptr
        try:
            if exif:
                lib.vips_image_set_int(ptr, b"orientation", exif[274])
            if append_images:
                lib.vips_image_set_int(ptr, b"page-height", self.height)
            data = encoded(ptr, ("." + ext).encode())
            if append_images:
                assert b"ANIM" in data
        finally:
            lib.g_object_unref(ptr)
        if hasattr(path, "write"):
            path.write(data)
        else:
            Path(path).write_bytes(data)

    @classmethod
    def open(cls, fp):
        raw = fp.getvalue()
        with opened(raw) as (ptr, fmt, w, h):
            obj = cls(
                {1: "L", 3: "RGB", 4: "RGBA"}[lib.vips_image_get_bands(ptr)],
                (w, h),
                None,
            )
            obj.orientation = lib.vips_image_get_orientation(ptr)
            obj.format = fmt
            obj.raw = raw
            return obj

    def getexif(self):
        return {} if b"Exif\x00\x00" not in self.raw else {274: self.orientation}

    def getpixel(self, xy):
        i = (xy[1] * self.width + xy[0]) * 3
        return tuple(pixels(self.raw)[2][i : i + 3])

    def convert(self, mode):
        return Image(mode, self.size, pixels(self.raw, mode == "L")[2])

    def putdata(self, data):
        self.data = bytes(data)

    def view(self):
        return memoryview(self.data).cast("B", shape=[self.height, self.width])

    def resize(self, size, method):
        w, h = size
        assert self.mode == "L" and method == 0
        xs = [int((x + 0.5) * self.width / w) for x in range(w)]
        return Image(
            "L",
            size,
            bytes(
                self.data[int((y + 0.5) * self.height / h) * self.width + x]
                for y in range(h)
                for x in xs
            ),
        )

    @staticmethod
    def difference(a, b):
        assert a.size == b.size
        return Image(
            "RGB",
            a.size,
            bytes(abs(x - y) for x, y in zip(a.data, b.data, strict=True)),
        )

    def getextrema(self):
        return [(min(self.data[i::3]), max(self.data[i::3])) for i in range(3)]

    def get_flattened_data(self):
        return zip(*[iter(self.data)] * 3)
