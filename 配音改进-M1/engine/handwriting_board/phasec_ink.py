"""Preserve each upstream SVG stroke and reveal its silhouette along its paired median."""
from dataclasses import dataclass
from functools import lru_cache
import math
import re

import numpy as np
from PIL import Image, ImageDraw

from .vector_parser import VectorFallback

HANZI_SOURCE = "makemeahanzi/graphics.txt"
# In the 1024-unit upstream cell, add eight units to each side of the ink.
TEACHING_EDGE_UNITS = 8
BRISK_FRAME_RATIO = .68
ARITY = {"M": 2, "L": 2, "Q": 4, "C": 6, "Z": 0}
TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d*\.\d+|\d+)")


@lru_cache(maxsize=4096)
def commands(path):
    """Parse the absolute M/L/Q/C/Z dialect in graphics.txt; reject unknown syntax."""
    if re.sub(r"[\s,]+", "", TOKEN.sub("", path)):
        raise VectorFallback("无效的上游 SVG 笔画指令")
    tokens = TOKEN.findall(path)
    i, result = 0, []
    while i < len(tokens):
        op = tokens[i]
        if op not in ARITY:
            raise VectorFallback(f"未支持的上游 SVG 笔画指令 {op}")
        n = ARITY[op]
        coords = tuple(map(float, tokens[i+1:i+1+n]))
        if len(coords) != n:
            raise VectorFallback("SVG 笔画参数缺失")
        result.append((op, coords))
        i += n+1
    if not result or result[0][0] != "M" or result[-1][0] != "Z":
        raise VectorFallback("SVG 笔画外形必须闭合")
    return tuple(result)


@lru_cache(maxsize=4096)
def control_bounds(path):
    coords = [v for _, values in commands(path) for v in values]
    return min(coords[::2]), min(coords[1::2]), max(coords[::2]), max(coords[1::2])


@dataclass(frozen=True)
class StrokeShape:
    path: str
    index: int
    a: float = 1/1024
    d: float = -1/1024
    e: float = 0
    f: float = 0

    def placed(self, sx, sy, dx, dy):
        return StrokeShape(self.path, self.index, self.a*sx, self.d*sy, dx+self.e*sx, dy+self.f*sy)

    def bounds(self):
        left, top, right, bottom = control_bounds(self.path)
        xs = (self.a*left+self.e, self.a*right+self.e)
        ys = (self.d*top+self.f, self.d*bottom+self.f)
        return min(xs), min(ys), max(xs), max(ys)

    def ir(self):
        return {"outline_svg": self.path, "source_stroke_index": self.index,
                "outline_transform": [self.a, 0., 0., self.d, self.e, self.f]}


def _round_weight(surface, radius_x, radius_y):
    """Expand in a small ellipse on the supersampled grid before antialiasing."""
    source = np.asarray(surface)
    result = source.copy()
    height,width = source.shape
    for dy in range(-math.ceil(radius_y),math.ceil(radius_y)+1):
        for dx in range(-math.ceil(radius_x),math.ceil(radius_x)+1):
            # Half-pixel fringe weights keep sub-pixel size changes continuous.
            distance = math.hypot(dx/radius_x,dy/radius_y)
            weight = min(1.,max(0.,.5+(1.-distance)*min(radius_x,radius_y)))
            if not weight or (dx==0 and dy==0) or abs(dx)>=width or abs(dy)>=height:
                continue
            xs = slice(max(0,-dx), min(width,width-dx))
            ys = slice(max(0,-dy), min(height,height-dy))
            xt = slice(max(0,dx), min(width,width+dx))
            yt = slice(max(0,dy), min(height,height+dy))
            shifted = source[ys,xs]
            if weight<1:
                shifted = np.rint(shifted*weight).astype(np.uint8)
            np.maximum(result[yt,xt],shifted,out=result[yt,xt])
    return Image.fromarray(result)


def silhouette(stroke, frame, pen_style=None):
    """Antialias the SVG fill in a small video-space tile at 4× resolution."""
    a, b, c, d, e, f = stroke["outline_transform"]
    def video(x, y):
        return frame.point((a*x+c*y+e, b*x+d*y+f))
    xmin,ymin,xmax,ymax = control_bounds(stroke["outline_svg"])
    corners = [video(x,y) for x in (xmin,xmax) for y in (ymin,ymax)]
    radius_x = radius_y = 0.
    if pen_style=="teaching":
        x0,y0 = video(0,0)
        xx,yx = video(TEACHING_EDGE_UNITS,0)
        xy,yy = video(0,TEACHING_EDGE_UNITS)
        radius_x = math.hypot(xx-x0,xy-x0)
        radius_y = math.hypot(yx-y0,yy-y0)
    pad = 2 + math.ceil(max(radius_x,radius_y))
    l = max(0, math.floor(min(x for x,y in corners))-pad)
    t = max(0, math.floor(min(y for x,y in corners))-pad)
    r = min(frame.size[0], math.ceil(max(x for x,y in corners))+pad)
    btm = min(frame.size[1], math.ceil(max(y for x,y in corners))+pad)
    if l >= r or t >= btm:
        raise ValueError("笔画外形超出画布")
    scale = 4
    surface = Image.new("L", ((r-l)*scale,(btm-t)*scale))
    shape = Image.core.outline()
    previous = (0.,0.)
    for op, xy in commands(stroke["outline_svg"]):
        points = [video(x,y) for x,y in zip(xy[::2],xy[1::2])]
        points = [((x-l)*scale,(y-t)*scale) for x,y in points]
        if op == "M":
            shape.move(*points[0])
        elif op == "L":
            shape.line(*points[0])
        elif op == "Q":
            # Exact conversion of a quadratic Bezier to a cubic.
            p, end = points
            c1 = tuple((v + 2*q)/3 for v,q in zip(previous,p))
            c2 = tuple((v + 2*q)/3 for v,q in zip(end,p))
            shape.curve(*c1,*c2,*end)
        elif op == "C":
            shape.curve(*points[0],*points[1],*points[2])
        else:
            shape.close()
        if points:
            previous = points[-1]
    ImageDraw.Draw(surface).shape(shape, fill=255)
    if radius_x>0 and radius_y>0:
        surface = _round_weight(surface,scale*radius_x,scale*radius_y)
    mask = surface.resize((r-l,btm-t), Image.Resampling.LANCZOS)
    return (l,t), mask


def arrival_map(mask, origin, median):
    """Assign each visible pixel the arclength of its closest point on the median."""
    alpha = np.asarray(mask)
    ys, xs = np.nonzero(alpha)
    coords = np.column_stack((xs+origin[0]+.5, ys+origin[1]+.5))
    points = np.asarray(median,dtype=float)
    diffs = np.diff(points,axis=0)
    lengths = np.linalg.norm(diffs,axis=1)
    total = float(lengths.sum())
    if total <= 0:
        raise ValueError("汉字中线长度为零")
    closest = np.full(len(coords),np.inf)
    arrival = np.zeros(len(coords),dtype=np.float32)
    previous = 0.
    for p, delta, length in zip(points,diffs,lengths):
        if length == 0:
            continue
        rel = coords-p
        u = ((rel[:,0]*delta[0]+rel[:,1]*delta[1])/(length*length)).clip(0,1)
        dist = ((rel-u[:,None]*delta)**2).sum(axis=1)
        changed = dist < closest
        arrival[changed] = (previous+u[changed]*length)/total
        closest[changed] = dist[changed]
        previous += length
    result = np.ones(alpha.shape,dtype=np.float32)
    result[ys,xs] = arrival
    return result


def frame_counts(strokes, frames, minimum=3):
    """Integer allocation keeps every stroke visible at an intermediate and a final point."""
    if type(minimum) is not int or minimum < 2:
        raise ValueError("phase_c_min_stroke_frames 需为至少 2 的整数")
    weights = np.array([s["duration"] for s in strokes],dtype=float)
    if (weights<=0).any() or not np.isfinite(weights).all():
        raise ValueError("无效的笔画时长")
    floor_budget = minimum*len(strokes)
    if frames <= floor_budget:
        # At high speed keep a physical length-dependent pace for the long
        # gestures. Only short gestures need the visibility floor.
        ideal = weights * floor_budget / weights.sum()
        return np.maximum(minimum, np.rint(ideal).astype(int)).tolist()
    spare = frames-floor_budget
    ideal = spare*weights/weights.sum()
    rounded = np.floor(ideal).astype(int)
    extra = spare-int(rounded.sum())
    rounded[np.argsort(-(ideal-rounded),kind="stable")[:extra]] += 1
    return (rounded+minimum).tolist()


def standard_frame_budgets(element, strokes, target_frames, settings):
    """Use the unstyled geometry to decouple larger teaching symbols from pen timing."""
    reference = element.get("phasec_timing_reference")
    if reference and element.get("style",{}).get("phasec_pen")=="teaching":
        from .vector import vectorize
        normal = vectorize(dict(element,style=reference["style"],bbox=reference["bbox"]))
        keys=("id","object_id","semantic","source_stroke_index")
        if (len(strokes)!=len(normal) or any(any(s.get(k)!=t.get(k) for k in keys)
                                             for s,t in zip(strokes,normal))):
            raise ValueError(f"{element['id']} 教学版与标准版的笔画无法一一配对")
        strokes=normal
    return frame_counts(strokes,target_frames,settings.get("phase_c_min_stroke_frames",3))


def brisk_frame_budgets(element, strokes, baseline, settings):
    """Shorten prose strokes, retaining the baseline integer slots of each inline formula."""
    if element.get("type")!="text" or element.get("style",{}).get("phasec_pace")!="brisk_text":
        return baseline
    math_runs = {f"run{r['start']}" for r in element.get("inline_runs",[]) if r["kind"]=="math"}
    floor = settings.get("phase_c_min_stroke_frames",2)
    allocated = []
    for stroke, count in zip(strokes,baseline):
        parts = stroke["object_id"].split("/")
        inline_math = len(parts)>1 and parts[0]==element["id"] and parts[1] in math_runs
        allocated.append(count if inline_math else max(floor,round(count*BRISK_FRAME_RATIO)))
    return allocated
