"""Geometry and compositing shared by the animator and decoded-frame QA."""
from pathlib import Path
import math

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageOps

LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
NEAREST = getattr(Image, "Resampling", Image).NEAREST


def read_rgb(path):
    with Image.open(path) as im:
        rgba = ImageOps.exif_transpose(im).convert("RGBA")
        white = Image.new("RGBA", rgba.size, "white")
        return np.asarray(Image.alpha_composite(white, rgba).convert("RGB"))


def flat_background(source):
    """Recover large, light rectangular panels; never copy glyphs into the blank."""
    pixels = source[::6, ::6].reshape(-1, 3)
    colors, counts = np.unique(pixels, axis=0, return_counts=True)
    frequent = [(int(n), c) for c, n in zip(colors, counts)
                if n > len(pixels) * .04 and min(c) >= 225]
    blank = np.full_like(source, 255)
    for _, color in sorted(frequent, key=lambda item: -item[0]):
        if np.all(color == 255):
            continue
        mask = (source == color).all(axis=2)
        rows, bounds = [], []
        for y in np.flatnonzero(mask.sum(axis=1) > source.shape[1] * .35):
            xs = np.flatnonzero(mask[y])
            left, right = int(xs[0]), int(xs[-1]) + 1
            if mask[y, left:right].mean() > .63:
                rows.append(int(y))
                bounds.append((left, right))
        if not rows:
            continue
        bounds = np.asarray(bounds)
        # Dense lines of handwriting can cover a whole strip of paper.
        for group in np.split(np.arange(len(rows)), np.where(np.diff(rows) > max(8, len(source)*.04))[0]+1):
            ys = np.asarray(rows)[group]
            band = np.arange(ys[0],ys[-1]+1)
            left = np.rint(np.interp(band, ys, bounds[group,0])).astype(int)
            right = np.rint(np.interp(band, ys, bounds[group,1])).astype(int)
            for y, l, r in zip(band, left, right):
                blank[y, l:r] = color
    return blank


def color_tuple(value):
    if isinstance(value, (list, tuple)):
        return tuple(map(int, value[:3]))
    return ImageColor.getrgb(value)


def background_color(page, settings):
    choice = settings.get("background", "original")
    if choice in ("original", "source", "auto"):
        choice = page["canvas"].get("background", "#ffffff")
    choice = {"blackboard": "#193931", "white": "#ffffff"}.get(choice, choice)
    return color_tuple(choice)


class PageFrame:
    def __init__(self, page, root, size, settings):
        self.root = Path(root).resolve()
        self.size = size
        self.page = page
        self.phase_c = settings.get("mode") == "phase_c"
        self.width, self.height = (int(page["canvas"][k]) for k in ("width", "height"))
        self.scale = min(size[0] * .96 / self.width, size[1] * .96 / self.height)
        self.board_size = tuple(max(1, round(self.scale*x)) for x in (self.width, self.height))
        self.offset = tuple((a-b)//2 for a, b in zip(size, self.board_size))
        self.base_color = background_color(page, settings)
        self.source = None
        self.reference = None
        board = np.empty((self.height, self.width, 3), np.uint8)
        board[:] = self.base_color
        if page.get("source_image"):
            self.source = read_rgb(Path(root) / page["source_image"])
            if self.source.shape != board.shape:
                raise ValueError("源图尺寸与 Page IR 不一致")
            recovered = flat_background(self.source)
            mode = settings.get("background", "original")
            if mode in ("original", "source", "auto"):
                board = recovered
                target = self.source
            else:
                # Treat differences from the recovered paper as ink density.
                ink = (recovered.astype(np.float32)-self.source).clip(0, 255)
                if max(self.base_color) < 150:
                    target = board + ink.max(axis=2, keepdims=True)/255*(255.-board)
                else:
                    target = board.astype(np.float32)-ink
                target = target.clip(0, 255).astype(np.uint8)
            if not self.phase_c:
                self.reference = self.place(target)
        elif self.phase_c and page["canvas"].get("panels") and settings.get("background","original")=="original":
            for panel in page["canvas"]["panels"]:
                l,t,r,b = map(int,panel["bbox"])
                if not (0<=l<r<=self.width and 0<=t<b<=self.height):
                    raise ValueError("底板色块超出边界")
                board[t:b,l:r] = color_tuple(panel["color"])
        self.blank = self.place(board)

    def place(self, arr):
        canvas = Image.new("RGB", self.size, self.base_color)
        canvas.paste(Image.fromarray(arr).resize(self.board_size, LANCZOS), self.offset)
        return np.array(canvas)

    def point(self, pt):
        return tuple(o+v * b/s for o, v, b, s in
                     zip(self.offset, pt, self.board_size, (self.width, self.height)))

    def box(self, bbox):
        l, t = self.point(bbox[:2])
        r, b = self.point(bbox[2:])
        return math.floor(l), math.floor(t), math.ceil(r), math.ceil(b)


def stroke_prefix(points, fraction):
    """Prefix of a polyline measured by arc length, including an interpolated tip."""
    pts = np.asarray(points, dtype=float)
    if len(pts) == 0:
        raise ValueError("空笔画")
    if fraction <= 0 or len(pts) == 1:
        return [tuple(pts[0])]
    if fraction >= 1:
        return [tuple(pt) for pt in pts]
    lengths = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    sums = np.r_[0., np.cumsum(lengths)]
    stop = sums[-1] * fraction
    i = min(int(sums.searchsorted(stop, side="right"))-1, len(pts)-2)
    alpha = (stop-sums[i])/lengths[i] if lengths[i] else 0.
    return [tuple(pt) for pt in pts[:i+1]] + [tuple(pts[i]+alpha*(pts[i+1]-pts[i]))]


def draw_stroke(image, points, color, width):
    draw = ImageDraw.Draw(image)
    rgb = color_tuple(color)
    if len(points) > 1:
        draw.line(points, fill=rgb, width=width, joint="curve")
    radius = max(0., (width-1)*.5)
    for x, y in (points[0], points[-1]):
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=rgb)


def vector_strokes(element):
    if "strokes" in element:
        return element["strokes"]
    from .vector import vectorize
    return vectorize(element)


def schedule_strokes(strokes):
    """Stable topological sort makes the pen wait for all dependencies."""
    waiting = list(strokes)
    done = set()
    result = []
    while waiting:
        progress = False
        for s in waiting[:]:
            if all(dep in done for dep in s.get("depends_on", [])):
                sid = s.get("id", s.get("stroke_id"))
                if sid in done:
                    raise ValueError(f"重复笔画 ID {sid}")
                result.append(s)
                done.add(sid)
                waiting.remove(s)
                progress = True
        if not progress:
            raise ValueError("笔画依赖缺失或成环")
    return result


def ink_color(stroke, page_frame):
    color = stroke.get("color", "#17283f")
    if max(page_frame.base_color) < 150 and max(color_tuple(color)) < 150:
        return "#f0f1dd"
    return color


def raster_asset(frame, element, current):
    """Place an external figure inside its own box on the current board."""
    left, top, right, bottom = frame.box(element["bbox"])
    path = (frame.root / element["asset_path"]).resolve()
    if not path.is_relative_to(frame.root) or not path.is_file():
        raise ValueError(f"{element['id']} 的图片资源缺失或超出项目目录")
    with Image.open(path) as handle:
        rgba = ImageOps.exif_transpose(handle).convert("RGBA")
        scale = min((right-left)/rgba.width,(bottom-top)/rgba.height)
        rgba = rgba.resize((max(1,round(rgba.width*scale)),max(1,round(rgba.height*scale))), LANCZOS)
        result = Image.fromarray(current.copy())
        x = (right-left-rgba.width)//2
        y = (bottom-top-rgba.height)//2
        result.paste(rgba,(x,y),rgba)
        return np.asarray(result)


def smooth_centerline(canvas, points, color, width):
    """Antialias narrow pen strokes on a local tile, including round end caps."""
    scale = 4
    l = max(0,math.floor(min(x for x,y in points)-width/2)-2)
    t = max(0,math.floor(min(y for x,y in points)-width/2)-2)
    r = min(canvas.width,math.ceil(max(x for x,y in points)+width/2)+2)
    b = min(canvas.height,math.ceil(max(y for x,y in points)+width/2)+2)
    if r<=l or b<=t:
        return
    mask = Image.new("L",((r-l)*scale,(b-t)*scale))
    pen = ImageDraw.Draw(mask)
    xy = [((x-l)*scale,(y-t)*scale) for x,y in points]
    thick = max(1,round(width*scale))
    if len(xy)>1:
        pen.line(xy,fill=255,width=thick,joint="curve")
    radius = (thick-1)/2
    for x,y in (xy[0],xy[-1]):
        pen.ellipse((x-radius,y-radius,x+radius,y+radius),fill=255)
    canvas.paste(color_tuple(color),(l,t,r,b),mask.resize((r-l,b-t),LANCZOS))


def complete_phasec_stroke(canvas, stroke, frame, pen_style=None):
    color = ink_color(stroke,frame)
    if "outline_svg" in stroke:
        from .phasec_ink import silhouette
        (x,y),mask = silhouette(stroke,frame,pen_style)
        canvas.paste(color_tuple(color),(x,y,x+mask.width,y+mask.height),mask)
    else:
        smooth_centerline(canvas,[frame.point(p) for p in stroke["points"]],color,stroke["width"]*frame.scale)
