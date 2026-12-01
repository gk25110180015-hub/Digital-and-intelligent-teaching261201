"""Measure semantic objects in em units before assigning their writing order."""
from dataclasses import dataclass, field, replace

from .vector_glyphs import MEDIAN_SOURCE, OUTLINE_SOURCE, TEMPLATE_SOURCE, hanzi, outline, template
from .vector_parser import VectorFallback


@dataclass
class Mark:
    points: list
    owner: str
    semantic: str
    source: str = TEMPLATE_SOURCE
    provenance: str = "handwriting-board/original-centerlines"
    width: float = .054
    shape: object = None

    def bounds(self):
        if self.shape:
            return self.shape.bounds()
        return (min(x for x,y in self.points)-self.width/2, min(y for x,y in self.points)-self.width/2,
                max(x for x,y in self.points)+self.width/2, max(y for x,y in self.points)+self.width/2)


@dataclass
class Box:
    width: float = 0.
    marks: list = field(default_factory=list)

    def at(self, x=0., y=0., sx=1., sy=None):
        sy = sx if sy is None else sy
        return Box(self.width*sx, [
            replace(mark, points=[(x+a*sx, y+b*sy) for a,b in mark.points],
                    width=mark.width*min(sx,sy),
                    shape=mark.shape.placed(sx,sy,x,y) if mark.shape else None) for mark in self.marks
        ])

    @property
    def bounds(self):
        points = [pt for mark in self.marks for pt in mark.points]
        if not points:
            return 0., -.75, self.width, .18
        xs, ys = zip(*points)
        return min(xs), min(ys), max(xs), max(ys)

    @property
    def top(self):
        return self.bounds[1]

    @property
    def bottom(self):
        return self.bounds[3]


def line_box(p, points, role, width=.052):
    return Box(max(x for x,y in points), [Mark(points, p, role, width=width)])


def combine(width, *boxes):
    return Box(width, [m for b in boxes for m in b.marks])


def row(boxes, gap=.055):
    x, marks = 0., []
    for box in boxes:
        marks.extend(box.at(x=x).marks)
        x += box.width + gap
    return Box(max(0., x-gap), marks)


class Layout:
    def __init__(self, style):
        self.style = style

    def glyph(self, char, p, text=False):
        if char.isspace():
            return Box(.34)
        mode = self.style.get("writing_mode", "auto")
        if mode == "phase_c":
            from .phasec_ink import HANZI_SOURCE
            from .vector_glyphs import phasec_hanzi
            records = phasec_hanzi(char)
            if records:
                return Box(1, [Mark(points,p,char,HANZI_SOURCE,f"graphics.txt/{char}/strokes/{shape.index}",
                                    .061,shape) for points,shape in records])
            from .phasec_symbols import symbol_template, symbol_provenance
            variant = self.style.get("symbol_style","standard")
            design = symbol_template(char,variant)
            if not design:
                raise VectorFallback(f"Phase C 暂缺数学笔画模板 {char!r}")
            width, paths = design
            return Box(width,[Mark(path,p,char,TEMPLATE_SOURCE,symbol_provenance(char,variant)) for path in paths])
        if mode != "glyph_outline":
            paths = hanzi(char)
            if paths:
                return Box(1, [Mark(line, p, char, MEDIAN_SOURCE,
                                    f"hanzi-writer-data/{char}.json#medians", .061) for line in paths])
            design = template(char)
            if design and (not text or char not in ("x", "y")):
                width, paths = design
                return Box(width, [Mark(path,p,char) for path in paths])
        width, paths, font = outline(char, self.style.get("font_path", ""))
        return Box(width, [Mark(path,p,char,OUTLINE_SOURCE,font,.020) for path in paths])

    def fence(self, char, p, body):
        if char == ".":
            return Box()
        fence = self.glyph(char, p)
        height = max(1., body.bottom-body.top+.16)
        factor = height/(fence.bottom-fence.top)
        return fence.at(y=(body.top+body.bottom)/2 - (fence.top+fence.bottom)/2*factor, sy=factor)

    def layout(self, node, p):
        k, v, c = node.kind, node.value, node.children
        if k == "empty":
            return Box()
        if k == "glyph":
            return self.glyph(v, p)
        if k == "row":
            return row([self.layout(child,f"{p}/{i}") for i,child in enumerate(c)])
        if k in ("operator", "literal"):
            return row([self.glyph(ch, f"{p}/{i}", text=True) for i,ch in enumerate(v)], gap=.015)
        if k == "font":
            # The source style is represented in the AST. Content and grouping use the same pen.
            return self.layout(c[0], p+"/"+v)
        if k == "space":
            return Box({"qquad":2., "quad":1., "enspace":.5, "!":-.16, ",":.16}.get(v,.25))
        if k == "script":
            base, low, high = [self.layout(n, p+"/"+s) for n,s in zip(c,("base","sub","sup"))]
            script_scale = self.style.get("script_scale", .62)
            low, high = low.at(sx=script_scale), high.at(sx=script_scale)
            stacked = c[0].value in ("∑", "∏", "lim", "max", "min", "sup", "inf")
            if stacked:
                w = max(base.width,low.width,high.width)
                return combine(w, base.at((w-base.width)/2),
                               low.at((w-low.width)/2,base.bottom+.10-low.top),
                               high.at((w-high.width)/2,base.top-.10-high.bottom))
            # Position scripts relative to their own glyph extents. Prevent superscript overlap.
            x = base.width+.04
            bottom_y = max(.13, base.bottom-.04)
            top_y = min(-.39,base.top+.28)
            return combine(x+max(low.width,high.width), base,
                           low.at(x,bottom_y-low.top), high.at(x,top_y-high.bottom))
        if k == "fraction":
            num = self.layout(c[0],p+"/numerator").at(sx=.85)
            den = self.layout(c[1],p+"/denominator").at(sx=.85)
            width = max(num.width,den.width) + .23
            mid = -.26
            bar = line_box(p+"/bar", [(0,mid),(width,mid)], "fraction_bar")
            top = num.at((width-num.width)/2,mid-.14-num.bottom)
            bottom = den.at((width-den.width)/2,mid+.14-den.top)
            if self.style.get("fraction_order") in ("bar_first", "bar-first"):
                return combine(width,bar,top,bottom)
            return combine(width,top,bottom,bar)
        if k == "radical":
            index = self.layout(c[0],p+"/index").at(sx=.46)
            body = self.layout(c[1],p+"/radicand")
            x = max(.04,index.width-.16)
            y0, y1 = body.top-.12, body.bottom+.04
            height = y1-y0
            offset = x+.65
            width = offset+body.width+.10
            sign = line_box(p+"/root", [(x,y0+.61*height),(x+.13,y0+.54*height),
                           (x+.31,y1),(x+.58,y0),(width,y0)],"radical")
            return combine(width, index.at(y=y0+.31*height-index.bottom), sign, body.at(offset))
        if k == "accent":
            body = self.layout(c[0],p+"/body")
            y = body.bottom+.11 if v=="underline" else body.top-.12
            w = max(.15,body.width)
            if v == "vec":
                pts = [(0,y),(w,y),(w-.16,y-.10),(w,y),(w-.16,y+.10)]
            elif v=="hat":
                pts = [(0,y),(w/2,y-.15),(w,y)]
            elif v in ("dot","ddot"):
                count = 2 if v=="ddot" else 1
                accents = [line_box(f"{p}/{v}{i}", [(w*(i+1)/(count+1),y),
                                      (w*(i+1)/(count+1)+.01,y)],v,.085) for i in range(count)]
                return combine(w,body,*accents)
            else:
                pts = [(0,y),(w,y)]
            return combine(w,body,line_box(p+"/"+v,pts,v))
        if k == "delimited":
            body = self.layout(c[0],p+"/body")
            return row([self.fence(v[0],p+"/left",body),body,self.fence(v[1],p+"/right",body)])
        if k == "grid":
            return self.grid(node,p)
        raise VectorFallback(f"暂未支持节点 {k}")

    def grid(self,node,p):
        cells = [[self.layout(child,f"{p}/r{i}c{j}") for j,child in enumerate(r.children)]
                 for i,r in enumerate(node.children)]
        cols = max(map(len,cells))
        widths = [max(r[j].width for r in cells if j<len(r)) for j in range(cols)]
        aligned = node.value.startswith(("align","split"))
        gap = .11 if aligned else .40
        width = sum(widths) + gap*(cols-1)
        y = 0.
        placed = []
        for r in cells:
            top, bottom = min(b.top for b in r), max(b.bottom for b in r)
            x, column = 0., []
            for j, b in enumerate(r):
                if aligned:
                    pad = (widths[j]-b.width) if j%2==0 else 0
                elif node.value == "cases":
                    pad = 0
                else:
                    pad = (widths[j]-b.width)/2
                column.append(b.at(x+pad,y-top))
                x += widths[j]+gap
            placed.append(column)
            y += bottom-top+.37
        if self.style.get("matrix_order") == "column":
            order = [r[j] for j in range(cols) for r in placed if j<len(r)]
        else:
            order = [cell for r in placed for cell in r]
        body = combine(width,*order).at(y=-(y-.37)/2-.26)
        fences = {"pmatrix":"()", "bmatrix":"[]", "vmatrix":"||", "Vmatrix":"‖‖",
                  "Bmatrix":"{}", "cases":"{."}.get(node.value, "..")
        left,right = [self.fence(ch,p+"/"+side,body) for ch,side in zip(fences,("left","right"))]
        body, right = body.at(left.width+.07), right.at(left.width+.14+width)
        outer = width+left.width+right.width+.14
        if self.style.get("matrix_brackets") == "first":
            return combine(outer,left,right,body)
        return combine(outer,left,body,right)
