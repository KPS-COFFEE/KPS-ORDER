"""libvips bridge for the frozen b528f14 accounting attachment endpoint only.

The certified historical accounting module must stay byte-for-byte identical.
Its local import expects Image and ImageOps. Support precisely its JPEG output
path with native libvips validation, rotation and metadata removal.
"""
from app.raster import opened, transcode


class Image:
    class DecompressionBombError(ValueError):
        pass

    @classmethod
    def open(cls, source):
        return cls(source.getvalue())

    def __init__(self, data):
        self.data = data
        self.rotate = False
        with opened(data, limit=100_000_000) as (_, fmt, w, h):
            self.format, self.width, self.height = fmt, w, h

    def verify(self):
        if self.width * self.height > 25_000_000:
            raise self.DecompressionBombError("Oversize accounting attachment")
        transcode(self.data, (64, 64), 80, expected=self.format)

    def convert(self, mode):
        if mode != "RGB":
            raise ValueError("Expected RGB accounting attachment")
        return self

    def save(self, output, format, quality):
        if format != "JPEG":
            raise ValueError("Expected JPEG accounting attachment")
        side = max(self.width, self.height)
        output.write(transcode(self.data, (side, side), quality, rotate=self.rotate))


class ImageOps:
    @staticmethod
    def exif_transpose(image):
        transformed = Image(image.data)
        transformed.rotate = True
        return transformed
