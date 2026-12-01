"""Read a CAD-exported GAD PDF into display-oriented layers.

Everything returned is in DISPLAY coordinates: PDF points, origin top-left,
y down, after the page's /Rotate is applied (what you see when the PDF is
opened). Pixel = point * scale for any image rendered by render().

Layers:
  lines    drawing text lines (reviewer annotations removed; AutoCAD SHX
           text annotations added, because some titles exist only as SHX
           vector glyphs whose text lives in those annotations)
  segments straight vector segments (x0, y0, x1, y1, width)
  rects    closed rectangles drawn as one path
  remarks  reviewer markup: FreeText/Text comments, circles, clouds, lines,
           highlights, stamps (everything that is not drawing content)

Only PyMuPDF is required.
"""
import re
import statistics
import pymupdf

SHX_TITLE = "AutoCAD SHX Text"
REMARK_TYPES = {"FreeText", "Text", "Circle", "Square", "Line", "PolyLine", "Polygon", "Ink",
                "Highlight", "Underline", "StrikeOut", "Squiggly", "Stamp", "Caret", "FileAttachment"}


def _is_shx(a):
    return a.type[1] == "Square" and (a.info.get("title") or "") == SHX_TITLE


def _r(rect, M):
    r = pymupdf.Rect(rect) * M
    r.normalize()
    return [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)]


class Sheet:
    def __init__(self, pdf_path, page_no=0):
        self.path = pdf_path
        self.doc = pymupdf.open(pdf_path)
        self.page = self.doc[page_no]
        self.page_no = page_no
        self.W, self.H = self.page.rect.width, self.page.rect.height
        self.M = self.page.rotation_matrix          # unrotated page space -> display space
        self.rot = self.page.rotation
        self._annots = list(self.page.annots() or [])
        self.lines = self._text_lines()
        self.median_size = statistics.median([l["size"] for l in self.lines if not l["hidden"]] or [10])
        self.segments, self.rects = self._vectors()
        self.remarks = self._remarks()

    # ------------------------------------------------------------------ text
    def _text_lines(self):
        clean = pymupdf.open(self.path)
        pg = clean[self.page_no]
        for a in list(pg.annots() or []):
            pg.delete_annot(a)                      # FreeText comments would otherwise be extracted as drawing text
        out = []
        for b in pg.get_text("dict")["blocks"]:
            if b["type"] != 0:
                continue
            for l in b["lines"]:
                t = "".join(s["text"] for s in l["spans"]).strip()
                if not t:
                    continue
                s0 = l["spans"][0]
                dx, dy = l["dir"]
                vx, vy = pymupdf.Point(dx, dy) * self.M - pymupdf.Point(0, 0) * self.M
                bb = _r(l["bbox"], self.M)
                out.append(dict(text=t, bbox=bb, size=round(s0["size"], 1), color="#%06x" % s0["color"],
                                font=s0["font"], bold=bool(s0["flags"] & 16) or "bold" in s0["font"].lower(),
                                vertical=abs(vx) < 0.5, dir=[round(vx, 2), round(vy, 2)],
                                hidden=s0["size"] < 0.5 or bb[2] - bb[0] < 0.5 and bb[3] - bb[1] < 0.5, source="text"))
        for a in self._annots:
            if not _is_shx(a):
                continue
            t = (a.info.get("content") or "").replace("%%U", "").replace("%%u", "").strip()
            if not t:
                continue
            bb = _r(a.rect, self.M)
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            vertical = h > w * 1.5 and len(t) > 2
            out.append(dict(text=t, bbox=bb, size=round((w if vertical else h) * 0.8, 1), color="#000000", font="SHX",
                            bold=False, vertical=vertical, dir=[0.0, -1.0] if vertical else [1.0, 0.0],
                            hidden=False, source="shx", underlined_hint="%%U" in (a.info.get("content") or "").upper()))
        for i, l in enumerate(out):
            l["id"] = f"t{i:05d}"
        return out

    # --------------------------------------------------------------- vectors
    def _vectors(self):
        segs, rects = [], []
        for g in self.page.get_drawings():
            w = g.get("width") or 0
            col = g.get("color")
            for it in g["items"]:
                k = it[0]
                if k == "l":
                    p, q = it[1] * self.M, it[2] * self.M
                    segs.append((p.x, p.y, q.x, q.y, w))
                elif k in ("re", "qu"):
                    r = (it[1].quad if k == "re" else it[1])
                    pts = [r.ul * self.M, r.ur * self.M, r.lr * self.M, r.ll * self.M]
                    for a, b in zip(pts, pts[1:] + pts[:1]):
                        segs.append((a.x, a.y, b.x, b.y, w))
                    xs, ys = [p.x for p in pts], [p.y for p in pts]
                    rects.append([min(xs), min(ys), max(xs), max(ys)])
        return segs, rects

    def axis_segments(self, min_len, tol=1.0):
        """Horizontal and vertical segments at least min_len long, collinear touching pieces merged."""
        hs, vs = {}, {}
        for x0, y0, x1, y1, _ in self.segments:
            dx, dy = abs(x1 - x0), abs(y1 - y0)
            ln = dx + dy
            if ln < 2.0:
                continue
            t = max(tol, 0.003 * ln)                 # CAD plots are often skewed by a fraction of a degree
            if dy <= t and dx > t:
                hs.setdefault(round((y0 + y1) / 2), []).append((min(x0, x1), max(x0, x1)))
            elif dx <= t and dy > t:
                vs.setdefault(round((x0 + x1) / 2), []).append((min(y0, y1), max(y0, y1)))

        def merge(d):
            out = []
            for c, iv in d.items():
                iv.sort()
                a, b = iv[0]
                for s, e in iv[1:]:
                    if s <= b + 2.0:
                        b = max(b, e)
                    else:
                        out.append((c, a, b)); a, b = s, e
                out.append((c, a, b))
            return [o for o in out if o[2] - o[1] >= min_len]
        return merge(hs), merge(vs)                  # (y, x0, x1) and (x, y0, y1)

    # --------------------------------------------------------------- remarks
    def _remarks(self):
        out = []
        for a in self._annots:
            kind = a.type[1]
            if _is_shx(a) or kind not in REMARK_TYPES:
                continue
            bb = _r(a.rect, self.M)
            item = dict(kind=kind, bbox=bb, author=a.info.get("title") or "", text=(a.info.get("content") or "").strip())
            if kind == "Line":
                v = a.vertices or []
                if len(v) >= 2:
                    a0, a1 = pymupdf.Point(v[0]) * self.M, pymupdf.Point(v[-1]) * self.M
                    item["from"] = [round(a0.x, 1), round(a0.y, 1)]
                    item["to"] = [round(a1.x, 1), round(a1.y, 1)]
            if kind in ("Highlight", "Underline", "StrikeOut", "Squiggly"):
                item["marked_text"] = self.page.get_textbox(a.rect).strip().replace("\n", " ")
            out.append(item)
        for i, r in enumerate(out):
            r["id"] = f"r{i:04d}"
        return out

    # ---------------------------------------------------------------- render
    def render(self, scale, clip=None, annots=False):
        """RGB pixmap of the sheet (display orientation). clip is in display coordinates."""
        kw = dict(matrix=pymupdf.Matrix(scale, scale), alpha=False, annots=annots)
        if clip is not None:
            kw["clip"] = pymupdf.Rect(clip)          # get_pixmap takes the clip in display coordinates
        return self.page.get_pixmap(**kw)


def to_pil(pix):
    from PIL import Image
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def page_count(path):
    return len(pymupdf.open(path))


def sheet_id(path, page_no=None):
    import os
    base = os.path.basename(path)
    m = re.search(r"-([A-Z]+-\d{3,4})-20\d\d", base)
    stem = m.group(1) if m else re.sub(r"\W+", "_", base.rsplit(".", 1)[0])[:40]
    return f"{stem}_p{page_no:03d}" if page_no is not None else stem
