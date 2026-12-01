"""Convert one reviewed board element into ordered and addressable page-space strokes."""
import math
import os
from xml.etree import ElementTree as ET

from .vector_geometry import geometry
from .vector_layout import Layout, combine, row
from .vector_glyphs import OUTLINE_SOURCE
from .vector_parser import VectorFallback, parse_math


def _text(content, layout, owner):
    lines = [row([layout.glyph(c,f"{owner}/{i}/{j}",text=True) for j,c in enumerate(line)], gap=.035)
             for i,line in enumerate(content.split("\n"))]
    return combine(max(b.width for b in lines), *(b.at(y=i*1.35) for i,b in enumerate(lines)))


def vectorize(element):
    """Return ordered stroke dicts; raise VectorFallback when the source cannot be represented.

    In style, fit defaults to uniform (start aligned, vertically centered); stretch
    maps tight ink bounds to the given rectangle. writing_speed is a multiplier.
    All stroke geometry is in the page coordinate system, including line widths.
    """
    kind = element["type"]
    owner = str(element.get("id","element"))
    style = dict(element.get("style",{}))
    if "BOARD_FONT" in os.environ:
        style.setdefault("font_path",os.environ["BOARD_FONT"])
    layout = Layout(style)
    if kind=="math":
        source = element.get("source_tex") or element.get("latex") or element.get("content")
        if not source:
            raise VectorFallback("缺少公式源代码")
        try:
            box = layout.layout(parse_math(source),owner)
        except VectorFallback as exc:
            raise VectorFallback(f"{exc} | {source}") from exc
    elif kind=="text" and element.get("inline_runs") and style.get("writing_mode")=="phase_c":
        boxes = []
        at = 0
        for run in element["inline_runs"]:
            start,end = run["start"],run["end"]
            if at!=start or end<=start or run["text"]!=element["content"][start:end]:
                raise VectorFallback("行内对象与转写文本不一致")
            at = end
            key = f"{owner}/run{start}"
            if run["kind"]=="math":
                boxes.append(layout.layout(parse_math(run["source_tex"]),key))
            elif run["kind"]=="text":
                boxes.append(_text(run["text"],layout,key))
            else:
                raise VectorFallback("未知的行内对象类型")
        if at!=len(element["content"]):
            raise VectorFallback("行内对象未完整覆盖转写文本")
        box = row(boxes,gap=.035)
    elif kind=="text":
        box = _text(element.get("content") or element.get("source_text",""), layout, owner)
    elif kind=="diagram":
        try:
            box = geometry(element.get("geometry"),owner,layout)
        except (KeyError,TypeError,ValueError) as exc:
            raise VectorFallback(f"几何路径无效 {exc}") from exc
    else:
        raise VectorFallback(f"此元素使用原始图像 {kind}")
    if not box.marks:
        raise VectorFallback("元素没有可绘制的路径")
    x0,y0,x1,y1 = map(float,element["bbox"])
    w,h = x1-x0,y1-y0
    if not all(math.isfinite(x) for x in (x0,y0,x1,y1)) or min(w,h)<=0:
        raise VectorFallback("元素边界无效")
    # Include cap radii so recorded bounds and final rasterized ink both fit.
    bounds = [mark.bounds() for mark in box.marks]
    xmin, ymin = min(b[0] for b in bounds), min(b[1] for b in bounds)
    xmax, ymax = max(b[2] for b in bounds), max(b[3] for b in bounds)
    sx,sy = w/(xmax-xmin),h/(ymax-ymin)
    if style.get("fit") != "stretch":
        sx = sy = min(sx,sy,float(style.get("font_size",math.inf)))
    dx,dy = x0-xmin*sx,y0-ymin*sy + (h-(ymax-ymin)*sy)/2
    if style.get("align") == "center":
        dx += (w-(xmax-xmin)*sx)/2
    if "align_equals_at" in style:
        first_equals = next((m for m in box.marks if m.semantic == "="), None)
        if first_equals is None:
            raise VectorFallback("等号对齐行缺少等号")
        dx = float(style["align_equals_at"]) - sx*first_equals.points[0][0]
        if dx+xmin*sx < x0 or dx+xmax*sx > x1:
            raise VectorFallback("等号对齐位置使公式超出书写范围")
    speed = float(element.get("writing_speed",1.))
    if not math.isfinite(speed) or speed<=0:
        raise VectorFallback("书写速度需要为正数")
    strokes = []
    for i,mark in enumerate(box.marks):
        points = [[round(dx+x*sx,4),round(dy+y*sy,4)] for x,y in mark.points]
        if len(points)<2 or not all(math.isfinite(v) for pt in points for v in pt):
            raise VectorFallback("路径坐标无效")
        length = sum(math.dist(a,b) for a,b in zip(points,points[1:]))
        if length<=0:
            raise VectorFallback("笔画长度为零")
        is_outline = mark.source==OUTLINE_SOURCE
        ident = f"{owner}:s{i+1}"
        width = round(mark.width*min(sx,sy),4)
        strokes.append({
            "id":ident, "stroke_id":ident, "object_id":mark.owner, "semantic":mark.semantic,
            "order":i+1, "depends_on":[strokes[-1]["id"]] if strokes else [],
            "points":points, "start":points[0], "end":points[-1], "direction":"forward",
            "length":round(length,4), "width":width, "color":style.get("color","#192e41"),
            "cap":"round", "source":mark.source, "provenance":mark.provenance,
            "animation_level":"glyph_outline" if is_outline else "stroke_template",
            "confidence":.75 if is_outline else 1.,
            "duration":round(max(.045, min(.65,length/(max(.001,min(sx,sy))*6.2)))/speed,5),
            "pause_after":0., "easing":"linear",
        })
        if mark.shape:
            strokes[-1].update(mark.shape.placed(sx,sy,dx,dy).ir())
    return strokes


def sample_stroke(stroke, progress):
    """Distance-based prefix for drawing a frame and placing the pen tip."""
    pts = stroke["points"]
    if progress<=0:
        return [pts[0]]
    if progress>=1:
        return pts[:]
    remaining = sum(math.dist(a,b) for a,b in zip(pts,pts[1:]))*progress
    out = [pts[0]]
    for a,b in zip(pts,pts[1:]):
        d = math.dist(a,b)
        if 0<remaining<d:
            t = remaining/d
            out.append([a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1])])
            break
        out.append(b)
        remaining -= d
        if remaining<=0:
            break
    return out


def to_svg(strokes,width,height):
    root = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width=str(width),height=str(height),
                      viewBox=f"0 0 {width} {height}")
    for stroke in strokes:
        if stroke.get("outline_svg"):
            matrix = "matrix("+" ".join(map(str,stroke["outline_transform"]))+")"
            ET.SubElement(root,"path",{"id":stroke["id"],"d":stroke["outline_svg"],"transform":matrix,
                          "fill":stroke["color"],"data-object":stroke["object_id"],"data-source":stroke["source"]})
            continue
        ET.SubElement(root,"polyline", {"id":stroke["id"],"fill":"none","stroke":stroke["color"],
                      "stroke-width":str(stroke["width"]),"stroke-linecap":"round","stroke-linejoin":"round",
                      "data-object":stroke["object_id"],"data-source":stroke["source"],"data-semantic":stroke["semantic"],
                      "points":" ".join(f"{x:.4f},{y:.4f}" for x,y in stroke["points"])})
    return ET.tostring(root,encoding="unicode")
