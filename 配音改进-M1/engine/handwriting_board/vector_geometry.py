"""Parametric figures in unit-square coordinates. Labels reference preceding anchors."""
import math
from .vector_layout import Box, Mark, combine, row
from .vector_parser import VectorFallback


def _xy(value):
    if len(value)!=2 or not all(math.isfinite(float(x)) for x in value):
        raise VectorFallback("几何对象坐标无效")
    return tuple(map(float,value))


def _extend(a,b,kind):
    dx,dy = b[0]-a[0],b[1]-a[1]
    if dx==dy==0:
        raise VectorFallback("直线的两点重合")
    lo, hi = (0., math.inf) if kind=="ray" else (-math.inf,math.inf)
    for pos, delta in zip(a,(dx,dy)):
        if delta:
            t1,t2 = sorted((-pos/delta, (1-pos)/delta))
            lo,hi = max(lo,t1),min(hi,t2)
        elif not 0<=pos<=1:
            raise VectorFallback("直线在图形边界以外")
    if lo>=hi:
        raise VectorFallback("直线未穿过图形")
    return [(a[0]+lo*dx,a[1]+lo*dy),(a[0]+hi*dx,a[1]+hi*dy)]


def geometry(primitives,p,layout):
    if isinstance(primitives, dict):
        primitives = primitives.get("primitives", [primitives])
    if not isinstance(primitives,list) or not primitives:
        raise VectorFallback("图形缺少可执行的几何路径")
    layers, anchors = [], {}
    for i,item in enumerate(primitives):
        kind = item["type"]
        name = str(item.get("id",i))
        if name in anchors:
            raise VectorFallback("图形标识重复 "+name)
        owner = f"{p}/{name}"
        if kind=="label":
            anchor = item.get("anchor")
            if anchor is not None and anchor not in anchors:
                raise VectorFallback("标注缺少已绘制的锚点 "+str(anchor))
            pos = anchors[anchor] if anchor is not None else _xy(item["position"])
            dx,dy = _xy(item.get("offset",[.02,-.02]))
            box = row([layout.glyph(c,f"{owner}/{j}",text=True) for j,c in enumerate(item["text"])])
            layers.append(box.at(pos[0]+dx,pos[1]+dy,sx=float(item.get("size",.075))))
            anchors[name] = pos
            continue
        width = float(item.get("width",.008))
        if kind in ("point","circle","arc"):
            cx,cy = _xy(item["center"])
            if kind=="point":
                paths = [[(cx,cy),(cx+.0001,cy)]]
                width = float(item.get("width",.018))
            else:
                radius = float(item["radius"])
                start,end = (0,360) if kind=="circle" else item["angles"]
                if radius<=0 or abs(end-start)>360 or start==end:
                    raise VectorFallback("圆弧参数无效")
                n = max(2,math.ceil(abs(end-start)/4))
                angles = [math.radians(start+(end-start)*j/n) for j in range(n+1)]
                paths = [[(cx+radius*math.cos(t),cy-radius*math.sin(t)) for t in angles]]
            pos = (cx,cy)
        elif kind=="axes":
            x,y = _xy(item.get("origin",[.12,.85]))
            paths = [[(0,y),(1,y)],[(x,1),(x,0)]]
            pos = (x,y)
        elif kind in ("segment","ray","line","curve","polyline","angle"):
            pts = [_xy(q) for q in item["points"]]
            if len(pts)<2:
                raise VectorFallback("几何路径至少需要两点")
            if kind in ("line","ray"):
                paths = [_extend(*pts, kind)] if len(pts)==2 else []
                if not paths:
                    raise VectorFallback("射线和直线需要两个控制点")
            else:
                paths = [pts]
            pos = pts[1] if kind=="angle" else pts[-1]
        else:
            raise VectorFallback(f"不支持的几何类型 {kind}")
        layers.append(Box(1,[Mark(line,owner,kind,"parametric_geometry","handwriting-board/geometry",width) for line in paths]))
        anchors[name] = pos
    return combine(1,*layers)
