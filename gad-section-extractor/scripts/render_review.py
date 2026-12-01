#!/usr/bin/env python3
"""Render review tiles: the sheet cut into readable tiles, with a coordinate grid
(PDF points) and the proposed section boxes labelled by id. A reviewer (person
or vision model) looks at the tiles and writes an edits file for apply_edits.py.

    python3 render_review.py SHEET.pdf SECTIONS.json OUT_DIR [--tile 1600] [--scale 1.0] [--grid 100]

Writes OUT_DIR/tiles/tile_rRcC.png and OUT_DIR/tiles/index.json (tile -> clip box).
Reviewer markup (comment boxes, circles) is drawn in orange so it is not mistaken
for drawing content.
"""
import argparse, json, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gadpdf
from extract_sections import color_for


def font(size):
    from PIL import ImageFont
    for f in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try: return ImageFont.truetype(f, size)
        except Exception: pass
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("sections"); ap.add_argument("out_dir")
    ap.add_argument("--page", type=int, default=None, help="0-based PDF page (defaults to page from sections.json)")
    ap.add_argument("--tile", type=float, default=1600, help="tile size in PDF points")
    ap.add_argument("--scale", type=float, default=1.0, help="pixels per point")
    ap.add_argument("--grid", type=float, default=100, help="grid spacing in points")
    ap.add_argument("--no-boxes", action="store_true")
    a = ap.parse_args()
    from PIL import ImageDraw
    sec_doc = json.load(open(a.sections, encoding="utf-8"))
    page_no = sec_doc.get("page", 0) if a.page is None else a.page
    sh = gadpdf.Sheet(a.pdf, page_no)
    secs = [] if a.no_boxes else sec_doc["sections"]
    od = os.path.join(a.out_dir, "tiles"); os.makedirs(od, exist_ok=True)
    nc, nr = math.ceil(sh.W / a.tile), math.ceil(sh.H / a.tile)
    tw, th = sh.W / nc, sh.H / nr
    f_grid, f_lab = font(13), font(15)
    index = []
    for r in range(nr):
        for c in range(nc):
            clip = [c * tw, r * th, (c + 1) * tw, (r + 1) * th]
            im = gadpdf.to_pil(sh.render(a.scale, clip=clip, annots=True)).convert("RGBA")
            from PIL import Image
            ov = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
            P = lambda x, y: ((x - clip[0]) * a.scale, (y - clip[1]) * a.scale)
            x = math.floor(clip[0] / a.grid + 1) * a.grid
            while x < clip[2]:
                px, _ = P(x, 0); d.line([px, 0, px, im.height], fill=(0, 120, 255, 60))
                d.text((px + 2, 2), f"{x:.0f}", fill=(0, 60, 200, 255), font=f_grid); d.text((px + 2, im.height - 16), f"{x:.0f}", fill=(0, 60, 200, 255), font=f_grid)
                x += a.grid
            y = math.floor(clip[1] / a.grid + 1) * a.grid
            while y < clip[3]:
                _, py = P(0, y); d.line([0, py, im.width, py], fill=(0, 160, 0, 60))
                d.text((2, py + 1), f"{y:.0f}", fill=(0, 120, 0, 255), font=f_grid); d.text((im.width - 44, py + 1), f"{y:.0f}", fill=(0, 120, 0, 255), font=f_grid)
                y += a.grid
            for s in secs:
                b = s["bbox"]
                if b[2] < clip[0] or b[0] > clip[2] or b[3] < clip[1] or b[1] > clip[3]: continue
                col = color_for(s.get("cls"))
                d.rectangle([*P(b[0], b[1]), *P(b[2], b[3])], outline=col + (255,), width=3)
                lab = f"{s['id']} {s.get('cls')}"
                lx, ly = P(max(b[0], clip[0]), max(b[1], clip[1]))
                tw_ = d.textlength(lab, font=f_lab)
                d.rectangle([lx, ly, lx + tw_ + 6, ly + 18], fill=col + (220,)); d.text((lx + 3, ly + 1), lab, fill=(255, 255, 255, 255), font=f_lab)
            name = f"tile_r{r}c{c}.png"
            Image.alpha_composite(im, ov).convert("RGB").save(os.path.join(od, name))
            index.append(dict(tile=name, clip=[round(v, 1) for v in clip], size_px=list(im.size)))
    json.dump(dict(sheet_id=gadpdf.sheet_id(a.pdf, page_no), scale=a.scale, grid=a.grid, tiles=index), open(os.path.join(od, "index.json"), "w", encoding="utf-8"), indent=1)
    for t in index: print(t["tile"], t["clip"])


if __name__ == "__main__":
    main()
