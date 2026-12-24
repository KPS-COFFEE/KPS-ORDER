"""Paginated table and flow layout for KPS PDF exports."""

from html import unescape
from .pdf_canvas import Canvas, colors, stringWidth


class ParagraphStyle:
    spaceBefore = spaceAfter = 0
    alignment = 0
    def __init__(self, name, parent=None, **attrs):
        self.textColor = colors.black
        if parent:
            self.__dict__.update(vars(parent))
        self.__dict__.update(attrs)
        self.name = name


class Flowable:
    width = height = 0

    def drawOn(self, cv, x, y):
        self.canv = cv
        cv.saveState()
        cv.offset = x, y
        self.draw()
        cv.restoreState()


class Paragraph(Flowable):
    def __init__(self, content, style):
        self.content = unescape(content)
        self.style = style

    def wrap(self, width, height):
        self.lines = []
        for para in self.content.split("\n"):
            line = ""
            for word in para.split():
                joined = (line + " " + word).strip()
                if (
                    stringWidth(joined, self.style.fontName, self.style.fontSize)
                    <= width
                ):
                    line = joined
                    continue
                if line:
                    self.lines.append(line)
                line = ""
                for ch in word:
                    if (
                        line
                        and stringWidth(
                            line + ch, self.style.fontName, self.style.fontSize
                        )
                        > width
                    ):
                        self.lines.append(line)
                        line = ""
                    line += ch
            self.lines.append(line)
        self.width = width
        self.height = len(self.lines) * self.style.leading
        return width, self.height

    def draw(self):
        self.canv.setFont(self.style.fontName, self.style.fontSize)
        self.canv.setFillColor(self.style.textColor)
        for i, line in enumerate(self.lines):
            self.canv.drawString(
                0, self.height - (i + 1) * self.style.leading + 4, line
            )


class Spacer:
    def __init__(self, width, height):
        self.height = height


class PageBreak:
    pass


class Image:
    def __init__(self, path, width, height, kind):
        self.path, self.width, self.height = path, width, height


class TableStyle(list):
    pass


class Table:
    def __init__(self, rows, colWidths, repeatRows=0, style=None, **options):
        self.rows, self.widths, self.repeat = rows, colWidths, repeatRows
        self.setStyle(style or [])

    def setStyle(self, commands):
        self.styles = [[{} for _ in row] for row in self.rows]
        self.spans = {}
        self.hidden = set()
        for key, (x, y), (end, last), *args in commands:
            n, m = len(self.rows), len(self.widths)
            x, y, end, last = (
                x % m if x < 0 else x,
                y % n if y < 0 else y,
                end % m,
                last % n,
            )
            if key == "SPAN":
                self.spans[y, x] = (last, end)
            for r in range(y, last + 1):
                for c in range(x, end + 1):
                    props = self.styles[r][c]
                    if key == "SPAN":
                        if (r, c) != (y, x):
                            self.hidden.add((r, c))
                    elif key == "ROWBACKGROUNDS":
                        props["BACKGROUND"] = args[0][(r - y) % len(args[0])]
                    elif key == "FONT":
                        props.update(zip(("FONTNAME", "FONTSIZE", "LEADING"), args))
                    elif key in ("BOX", "LINEBELOW", "GRID", "INNERGRID"):
                        props[key] = (args[0], args[1], (x, y, end, last))
                    else:
                        props[key] = args[0]

    @staticmethod
    def padding(s):
        return tuple(
            s.get(k + "PADDING", d)
            for k, d in [("LEFT", 6), ("RIGHT", 6), ("TOP", 3), ("BOTTOM", 3)]
        )

    def wrap(self, width, height):
        self.cells = {}
        self.heights = [0.0] * len(self.rows)
        for r, row in enumerate(self.rows):
            for c, item in enumerate(row):
                if (r, c) in self.hidden:
                    continue
                bottom, end = self.spans.get((r, c), (r, c))
                s = self.styles[r][c]
                l, right, t, b = self.padding(s)
                w = sum(self.widths[c : end + 1])
                if isinstance(item, Flowable):
                    _, h = item.wrap(max(w - l - right, 1), height)
                elif isinstance(item, Image):
                    h = item.height
                else:
                    h = len(str(item).split("\n")) * s.get("LEADING", 12)
                self.cells[r, c] = (item, s, w, h, bottom)
                if bottom == r:
                    self.heights[r] = max(self.heights[r], h + t + b)
        for (r, c), (last, end) in self.spans.items():
            _, s, _, h, _ = self.cells[r, c]
            self.heights[last] += max(
                0, h + sum(self.padding(s)[2:]) - sum(self.heights[r : last + 1])
            )
        return sum(self.widths), sum(self.heights)

    def paint(self, cv, r, x, top, offset=0, limit=None):
        """Draw a fragment at a line boundary, including backgrounds and rules."""
        for c, width in enumerate(self.widths):
            if (r, c) not in self.hidden:
                item, s, w, h, bottom = self.cells[r, c]
                rh = sum(self.heights[r : bottom + 1]) if limit is None else limit
                l, right, t, b = self.padding(s)
                if "BACKGROUND" in s:
                    cv.setFillColor(s["BACKGROUND"])
                    cv.rect(x, top - rh, w, rh, stroke=0, fill=1)
                for key in ("GRID", "INNERGRID", "LINEBELOW", "BOX"):
                    if key not in s:
                        continue
                    pen, ink, (start, first, end, last) = s[key]
                    cv.setStrokeColor(ink)
                    cv.setLineWidth(pen)
                    if key == "GRID":
                        cv.rect(x, top - rh, w, rh)
                    if key == "INNERGRID":
                        if c < end:
                            cv.line(x + w, top, x + w, top - rh)
                        if r < last:
                            cv.line(x, top - rh, x + w, top - rh)
                    if key == "LINEBELOW" and bottom == last:
                        cv.line(x, top - rh, x + w, top - rh)
                    if key == "BOX":
                        if c == start:
                            cv.line(x, top, x, top - rh)
                        if c == end:
                            cv.line(x + w, top, x + w, top - rh)
                        if r == first:
                            cv.line(x, top, x + w, top)
                        if r == last:
                            cv.line(x, top - rh, x + w, top - rh)
                down = t if s.get("VALIGN") == "TOP" else max(t, (rh - h) / 2)
                if isinstance(item, Flowable):
                    if limit is None:
                        item.drawOn(cv, x + l, top - down - h)
                    else:
                        leading = (
                            item.leading
                            if hasattr(item, "leading")
                            else item.style.leading
                        )
                        lines, old = item.lines, item.height
                        item.lines = lines[
                            round(offset / leading) : round(
                                (offset + rh - t - b) / leading
                            )
                        ]
                        item.height = len(item.lines) * leading
                        item.drawOn(cv, x + l, top - t - item.height)
                        item.lines, item.height = lines, old
                elif isinstance(item, Image):
                    cv.drawImage(item.path, x + l, top - down - h, w - l - right, h)
                elif item:
                    font, size = s["FONTNAME"], s.get("FONTSIZE", 10)
                    cv.setFont(font, size)
                    cv.setFillColor(s.get("TEXTCOLOR", colors.black))
                    for i, line in enumerate(str(item).split("\n")):
                        advance = stringWidth(line, font, size)
                        dx = {
                            "CENTER": (w - advance) / 2,
                            "RIGHT": w - right - advance,
                        }.get(s.get("ALIGN"), l)
                        cv.drawString(
                            x + dx, top - down - size - i * s.get("LEADING", 12), line
                        )
            x += width

    def drawOn(self, cv, x, y):
        top = y + sum(self.heights)
        for r, h in enumerate(self.heights):
            self.paint(cv, r, x, top)
            top -= h


LongTable = Table


class SimpleDocTemplate:
    def __init__(
        self,
        out,
        pagesize,
        leftMargin,
        rightMargin,
        topMargin,
        bottomMargin,
        title="",
        **options,
    ):
        self.cv = Canvas(out, pagesize)
        self.cv.setTitle(title)
        self.x, self.width = leftMargin, pagesize[0] - leftMargin - rightMargin
        self.top, self.bottom = pagesize[1] - topMargin - 6, bottomMargin + 6
        self.page = 0

    def next_page(self):
        if self.page:
            self.cv.showPage()
        self.page += 1
        self.y = self.top
        self.cv.saveState()
        self.banners[min(1, self.page - 1)](self.cv, self)
        self.cv.restoreState()

    def table(self, table):
        table.wrap(self.width, self.top - self.bottom)
        heads = table.repeat
        header = sum(table.heights[:heads])
        room = self.top - self.bottom - header
        if room <= 0:
            raise ValueError("Header exceeds page")

        def start():
            self.next_page()
            for i in range(heads):
                table.paint(self.cv, i, self.x, self.y)
                self.y -= table.heights[i]

        if self.y - self.bottom < header + min(
            room, sum(table.heights[heads : heads + 1])
        ):
            self.next_page()
        for i, h in enumerate(table.heights):
            if self.y - self.bottom < h and h <= room:
                start()
            if h <= room:
                table.paint(self.cv, i, self.x, self.y)
                self.y -= h
                continue
            cells = [v for (row, _), v in table.cells.items() if row == i]
            steps = {
                getattr(v[0], "leading", None) or v[0].style.leading for v in cells
            }
            if len(steps) != 1:
                raise ValueError("Mixed leading in oversized row")
            step = steps.pop()
            pad = max(sum(table.padding(v[1])[2:]) for v in cells)
            if room < step + pad:
                raise ValueError("Row cannot fit")
            offset = 0
            while offset < h - pad:
                part = min(
                    h - pad - offset, int((self.y - self.bottom - pad) // step) * step
                )
                if part <= 0:
                    start()
                    continue
                table.paint(self.cv, i, self.x, self.y, offset, part + pad)
                self.y -= part + pad
                offset += part

    def build(self, story, onFirstPage, onLaterPages):
        self.banners = (onFirstPage, onLaterPages)
        self.next_page()
        for item in story:
            if isinstance(item, PageBreak):
                self.next_page()
            elif isinstance(item, Spacer):
                self.y -= item.height
            elif isinstance(item, Table):
                self.table(item)
            else:
                _, h = item.wrap(self.width - 12, self.top - self.bottom)
                if self.y - h < self.bottom:
                    self.next_page()
                self.y -= h
                item.drawOn(self.cv, self.x + 6, self.y)
                self.y -= getattr(getattr(item, "style", None), "spaceAfter", 0)
        self.cv.save()
