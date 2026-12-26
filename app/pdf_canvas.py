"""PDF primitives for the existing KPS report templates (points, lower-left origin)."""

from dataclasses import dataclass
from pathlib import Path
import struct
import sys
import pydyf
from fontTools.ttLib import TTFont as FontReader
from .raster import opened

A4 = (210 * 72 / 25.4, 297 * 72 / 25.4)
A3 = (A4[1], A4[0] * 2)
canvas = pdfmetrics = sys.modules[__name__]


def landscape(size):
    return max(size), min(size)


class colors:
    white = (1, 1, 1)
    black = (0, 0, 0)

    @staticmethod
    def HexColor(text):
        return tuple(n / 255 for n in bytes.fromhex(text.lstrip("#")))


@dataclass
class TTFont:
    name: str
    path: str


_fonts = {}


def getRegisteredFontNames():
    return tuple(_fonts)


def registerFont(font):
    with FontReader(font.path) as reader:
        scale = 1000 / reader["head"].unitsPerEm
        metrics = reader["hmtx"].metrics
        cmap = {
            chr(code): (reader.getGlyphID(name), metrics[name][0] * scale)
            for code, name in reader.getBestCmap().items()
        }
        missing = (0, metrics[".notdef"][0] * scale)
        head = reader["head"]
        bbox = [round(n * scale) for n in (head.xMin, head.yMin, head.xMax, head.yMax)]
        _fonts[font.name] = (
            Path(font.path).read_bytes(),
            cmap,
            missing,
            bbox,
            reader["name"].getDebugName(6) or font.name,
        )


def stringWidth(text, font, size):
    _, cmap, missing, _, _ = _fonts[font]
    return sum(cmap.get(c, missing)[1] for c in text) * size / 1000


def _ref(pdf, obj):
    pdf.add_object(obj)
    return obj.reference


def _stream(pdf, data):
    return _ref(pdf, pydyf.Stream([data], compress=True))


def _embed(pdf, name, codes):
    """Use document-local CIDs so Unicode extraction also preserves missing glyphs."""
    raw, cmap, missing, bbox, psname = _fonts[name]
    base = "/" + psname
    file = _ref(pdf, pydyf.Stream([raw], {"Length1": len(raw)}, compress=True))
    desc = _ref(
        pdf,
        pydyf.Dictionary(
            {
                "Type": "/FontDescriptor",
                "FontName": base,
                "Flags": 4,
                "StemV": 80,
                "FontBBox": pydyf.Array(bbox),
                "Ascent": bbox[3],
                "Descent": bbox[1],
                "CapHeight": bbox[3],
                "ItalicAngle": 0,
                "FontFile2": file,
            }
        ),
    )
    metrics = [cmap.get(ch, missing) for ch in codes]
    mapping = b"\0\0" + b"".join(struct.pack(">H", gid) for gid, _ in metrics)
    cid = _ref(
        pdf,
        pydyf.Dictionary(
            {
                "Type": "/Font",
                "Subtype": "/CIDFontType2",
                "BaseFont": base,
                "CIDSystemInfo": pydyf.Dictionary(
                    {"Registry": "(Adobe)", "Ordering": "(Identity)", "Supplement": 0}
                ),
                "FontDescriptor": desc,
                "CIDToGIDMap": _stream(pdf, mapping),
                "W": pydyf.Array([1, pydyf.Array([round(w, 3) for _, w in metrics])]),
            }
        ),
    )
    lines = [
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def",
        "1 begincodespacerange <0000> <FFFF> endcodespacerange",
    ]
    entries = [
        f"<{idx:04X}> <{ch.encode('utf-16-be').hex()}>" for ch, idx in codes.items()
    ]
    for start in range(0, len(entries), 100):
        part = entries[start : start + 100]
        lines.extend([f"{len(part)} beginbfchar", *part, "endbfchar"])
    lines.append("endcmap CMapName currentdict /CMap defineresource pop end end")
    return _ref(
        pdf,
        pydyf.Dictionary(
            {
                "Type": "/Font",
                "Subtype": "/Type0",
                "BaseFont": base,
                "Encoding": "/Identity-H",
                "DescendantFonts": pydyf.Array([cid]),
                "ToUnicode": _stream(pdf, "\n".join(lines).encode()),
            }
        ),
    )


def nums(*values):
    return " ".join(f"{v:.5f}" for v in values)


class Canvas:
    def __init__(self, stream, pagesize=A4, invariant=1):
        self.stream, self.size = stream, pagesize
        self.doc = pydyf.PDF()
        self.faces, self.images = {}, {}
        self.resources = pydyf.Dictionary()
        self.resources_ref = _ref(self.doc, self.resources)
        self._pageNumber = 0
        self._startPage()

    def _startPage(self):
        self._pageNumber += 1
        self.ops, self.stack = [], []
        self.font = None
        self.offset = (0, 0)

    def setPageSize(self, size):
        self.size = size

    def setTitle(self, title):
        self.doc.info["Title"] = pydyf.String(title)

    def setFont(self, name, size):
        self.font = (name, size)

    def saveState(self):
        self.stack.append((self.font, self.offset))
        self.ops.append("q")

    def restoreState(self):
        self.font, self.offset = self.stack.pop()
        self.ops.append("Q")

    def setFillColor(self, c):
        self.ops.append(nums(*c) + " rg")

    def setStrokeColor(self, c):
        self.ops.append(nums(*c) + " RG")

    def setFillColorRGB(self, *c):
        self.setFillColor(c)

    def setStrokeColorRGB(self, *c):
        self.setStrokeColor(c)

    def setLineWidth(self, w):
        self.ops.append(nums(w) + " w")

    def line(self, x, y, a, b):
        self.ops.append(f"{nums(x, y)} m {nums(a, b)} l S")

    def rect(self, x, y, w, h, stroke=1, fill=0):
        self.ops.append(
            nums(x, y, w, h)
            + " re "
            + ("B" if stroke and fill else "f" if fill else "S")
        )

    def roundRect(self, x, y, w, h, r, stroke=1, fill=0):
        r = min(r, w / 2, h / 2)
        k = r * 0.55228475
        a, b = x + w, y + h
        self.ops.extend(
            [
                nums(x + r, y) + " m",
                nums(a - r, y) + " l",
                nums(a - r + k, y, a, y + r - k, a, y + r) + " c",
                nums(a, b - r) + " l",
                nums(a, b - r + k, a - r + k, b, a - r, b) + " c",
                nums(x + r, b) + " l",
                nums(x + r - k, b, x, b - r + k, x, b - r) + " c",
                nums(x, y + r) + " l",
                nums(x, y + r - k, x + r - k, y, x + r, y) + " c",
                "h " + ("B" if stroke and fill else "f" if fill else "S"),
            ]
        )

    def drawString(self, x, y, text):
        if not text:
            return
        name, size = self.font
        key, codes = self.faces.setdefault(name, (f"F{len(self.faces)}", {}))
        encoded = "".join(
            f"{codes.setdefault(c, len(codes) + 1):04x}" for c in str(text)
        )
        dx, dy = self.offset
        self.ops.append(
            f"BT /{key} {nums(size)} Tf 1 0 0 1 {nums(x + dx, y + dy)} Tm <{encoded}> Tj ET"
        )

    def drawRightString(self, x, y, text):
        self.drawString(x - stringWidth(str(text), *self.font), y, text)

    def drawImage(
        self, path, x, y, width, height, preserveAspectRatio=True, anchor="c"
    ):
        if path not in self.images:
            raw = Path(path).read_bytes()
            with opened(raw, expected="JPEG") as (_, _, w, h):
                image = pydyf.Stream(
                    [raw],
                    {
                        "Type": "/XObject",
                        "Subtype": "/Image",
                        "Width": w,
                        "Height": h,
                        "ColorSpace": "/DeviceRGB",
                        "BitsPerComponent": 8,
                        "Filter": "/DCTDecode",
                    },
                )
                self.images[path] = (
                    f"Im{len(self.images)}",
                    _ref(self.doc, image),
                    w,
                    h,
                )
        key, _, w, h = self.images[path]
        scale = min(width / w, height / h)
        a, b = w * scale, h * scale
        self.ops.append(
            f"q {nums(a, 0, 0, b, x + (width - a) / 2, y + (height - b) / 2)} cm /{key} Do Q"
        )

    def showPage(self):
        content = _stream(self.doc, "\n".join(self.ops).encode())
        self.doc.add_page(
            pydyf.Dictionary(
                {
                    "Type": "/Page",
                    "Parent": self.doc.pages.reference,
                    "MediaBox": pydyf.Array([0, 0, *self.size]),
                    "Resources": self.resources_ref,
                    "Contents": content,
                }
            )
        )
        self._startPage()

    def save(self):
        if self.ops:
            self.showPage()
        self.resources["Font"] = pydyf.Dictionary(
            {
                key: _embed(self.doc, name, codes)
                for name, (key, codes) in self.faces.items()
            }
        )
        self.resources["XObject"] = pydyf.Dictionary(
            {k: ref for k, ref, _, _ in self.images.values()}
        )
        self.doc.write(self.stream)
