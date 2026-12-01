"""Project-authored mathematical pen trajectories in a ten-unit em square.

Paths use absolute M/L/Q/C coordinates in screen orientation, baseline at y=8.
Each M lifts the pen; successive paths are drawn in authored order. This is one
teaching convention. These curves do not derive from glyph outlines.
"""
from functools import lru_cache
from math import ceil, dist

from .vector_glyphs import template as earlier_centerline
from .vector_parser import VectorFallback

VERSION = "1.0"
STYLES = {"standard", "bottom_up_integrals", "teaching"}

# Both hooks curl back farther in the writing direction. The advance and
# overall height stay close to the original to preserve the room for limits.
TEACHING_INTEGRAL = (
    "M 7.15 -0.95 "
    "C 7.15 -2.15 6.6 -3.05 5.8 -3.05 "
    "C 4.85 -3.05 4.5 -2.10 4.25 -0.75 "
    "C 3.82 1.57 3.60 5.80 3.15 8.18 "
    "C 2.86 9.71 2.60 11.25 1.45 11.25 "
    "C 0.62 11.25 0.25 10.43 0.35 9.16"
)

# advance width in tenths of an em, then the ordered strokes
PENS = {
    "'": (3.7, "M 2.85 -1.10 Q 2.20 0.60 1.05 2.10"),
    "∫": (7.4, "M 7 -2.1 C 6.5 -3.5 4.8 -3.1 4.4 -1.6 C 3.7 0.5 3.6 7.1 2.7 9.6 C 2.1 11.4 0.9 11.4 0.4 10.2"),
    "≤": (8.6, "M 7.8 0.9 L 1.1 3.8 L 7.8 6.6 M 1.2 8.4 L 7.9 8.4"),
    "≥": (8.6, "M 1.1 0.9 L 7.8 3.8 L 1.1 6.6 M 1.1 8.4 L 7.8 8.4"),
    "∈": (8.6, "M 7.8 0.8 C 3.1 0.7 1.0 2.0 1.0 4.5 C 1.0 7.0 3.1 8.1 7.6 8 M 1.2 4.4 L 6.8 4.4"),
    "φ": (8.5, "M 2.4 2.8 C 0 4.4 0.5 7.6 3.7 7.9 C 6.7 8.2 8 5.6 7.1 3.7 C 6.4 2.4 5.1 2.7 4.8 4.3 L 3.3 10.6"),
    "ϕ": (8.2, "M 4.1 2.5 C 1 2.5 0.3 5.2 1.4 7.0 C 2.7 9 6.6 8.1 7.2 5.5 C 7.7 3.7 6.1 2.4 4.1 2.5 M 5.0 0.0 L 3.4 10.7"),
    "ψ": (9.2, "M 0.8 2.6 C 1.5 2.2 1.8 2.8 1.7 4.1 C 1.5 6.7 2.2 7.7 4.2 7.7 C 6.2 7.7 7.4 5.9 7.8 3.5 Q 8.0 2.5 8.6 2.4 M 5.8 1.5 L 3.8 10.7"),
    "Φ": (9.4, "M 4.6 1.7 C 2.2 1.6 1.0 2.8 1.0 4.2 C 1.0 5.8 2.6 6.8 4.7 6.8 C 6.9 6.8 8.4 5.6 8.4 4.2 C 8.4 2.8 7.0 1.6 4.6 1.7 M 4.7 -0.4 L 4.7 9.0"),
    "Ψ": (9.2, "M 0.7 0.4 C 1.8 0.4 1.5 1.8 1.7 3.0 C 2.1 5.7 6.9 5.8 7.4 3.0 C 7.6 1.7 7.4 0.7 8.6 0.4 M 4.6 -0.3 L 4.6 8.6"),
    "σ": (7.8, "M 7.3 2.7 L 4.2 2.7 C 1.9 2.6 0.8 4.3 1.0 6.1 C 1.2 8.3 4.1 8.8 5.6 7.1 C 6.8 5.7 6.7 3.7 4.3 2.8"),
    "0": (7, "M 4.2 0.3 C 1.9 -0.2 0.8 2.9 0.8 5.4 C 0.9 8.4 3.3 9.1 5.0 7.0 C 6.7 4.8 6.9 0.7 4.2 0.3"),
    "1": (6, "M 1.1 2.1 L 3.8 0.3 L 3.5 8.1"),
    "2": (7, "M 0.8 2.0 C 1.8 -0.5 5.8 -0.3 6.0 2.2 C 6.3 4.0 3.0 6.1 0.7 8.0 L 6.3 8.0"),
    "3": (7, "M 1 1.2 C 3.3 -0.3 6.3 0.0 5.8 2.1 C 5.5 3.4 4.0 3.9 2.9 4.1 C 7.6 3.2 7.3 9.9 0.8 7.5"),
    "4": (7.4, "M 4.8 0.1 L 0.5 5.5 L 6.9 5.5 M 5.2 1.3 L 5.1 8.1"),
    "5": (7, "M 6.1 0.5 L 1.9 0.5 L 1.5 3.8 C 4.7 2.2 6.8 4.2 6.0 6.5 C 5.4 8.5 2.6 8.7 0.6 7.5"),
    "6": (7, "M 5.9 0.3 C 2.9 -0.1 0.7 3.4 0.9 6.1 C 1.0 8.9 5.2 9.2 6.0 6.2 C 6.6 3.6 3.1 2.9 1.1 5.1"),
    "7": (7, "M 0.6 0.5 L 6.4 0.5 Q 3.4 5.2 2.5 8.2"),
    "8": (7, "M 3.4 0.3 C 1.1 0.4 0.8 2.7 3.5 4.1 C 6.7 5.8 6.7 8.0 3.7 8.2 C 0.9 8.4 -0.3 5.9 3.3 4.1 C 7.2 2.2 5.9 0.0 3.4 0.3"),
    "9": (7, "M 5.9 2.2 C 5.3 -0.7 1.3 -0.1 1.0 2.7 C 0.7 5.4 4.4 6.0 5.7 3.2 C 6.4 5.2 4.7 8.0 2.2 8.4"),
    "a": (7.2, "M 5.7 3.6 C 4.4 1.6 1.5 3.1 0.9 5.8 C 0.4 8.4 2.7 9.1 4.7 6.7 L 5.9 3.0 C 5.1 5.7 4.4 9.5 6.6 7.4"),
    "b": (7.3, "M 3.1 -0.2 L 1.1 8 C 2.4 4.3 3.9 2.0 5.7 3.0 C 8.1 4.5 4.8 9.2 1.7 7.8"),
    "c": (6.6, "M 5.9 3.4 C 4.2 1.4 1.4 3.5 0.9 5.8 C 0.3 8.5 3.8 9.1 5.7 6.9"),
    "d": (7.4, "M 5.1 3.6 C 3.6 2.0 1.4 3.8 1.0 5.8 C 0.6 8.9 3.4 8.7 4.8 6.1 L 6.6 -0.3 L 4.8 7.0 Q 4.3 9.0 6.6 7.5"),
    "f": (7.0, "M 6.5 0.8 C 6.0 -0.8 4.2 -0.4 3.8 1.3 L 2.0 8.6 Q 1.3 11.3 0.3 9.6 M 1.4 3.2 L 6.1 3.2"),
    "x": (7.4, "M 0.7 3.4 C 2.2 2.1 2.7 3.3 3.4 5.4 C 4.1 7.3 4.7 9.0 6.7 7.5 M 6.6 3.0 C 5.0 2.4 4.4 4.6 3.6 5.7 Q 1.9 8.7 0.7 7.9"),
    "y": (7.4, "M 1.6 2.8 C 1.3 4.9 0.3 7.9 2.4 7.9 C 3.9 8.1 5.8 5.1 6.4 2.7 L 4.7 8.7 C 3.7 11.7 1.6 12.1 0.5 10.3"),
    "D": (8.6, "M 1.4 0.3 L 1.0 8.0 M 1.1 0.3 C 8.5 -0.7 10.1 8.4 1.0 8.0"),
    "I": (5.3, "M 1.1 0.3 L 4.8 0.3 M 3.0 0.3 L 2.7 8.0 M 0.7 8.0 L 4.6 8.0"),
    "(": (4.2, "M 3.6 -0.7 C 0.4 2.0 0.3 6.5 3.0 9.2"),
    ")": (4.2, "M 0.8 -0.7 C 3.9 2.0 4.0 6.5 1.2 9.2"),
    "{": (4.7, "M 4.1 -0.6 C 2.7 -0.6 2.6 0.4 2.5 2.0 C 2.4 3.4 2.2 4.0 0.8 4.2 C 2.0 4.4 2.2 5.3 2.1 6.7 C 2.0 8.3 2.0 9.1 3.8 9.1"),
    "}": (4.7, "M 0.7 -0.6 C 2.2 -0.6 2.4 0.4 2.5 2.0 C 2.6 3.4 2.8 4.0 4.1 4.2 C 2.8 4.4 2.6 5.3 2.7 6.7 C 2.8 8.3 2.8 9.1 1.1 9.1"),
    ".": (2.8, "M 1.0 7.8 L 1.3 8.0"),
    ",": (3.0, "M 1.7 7.4 Q 2.1 8.6 0.7 9.8"),
    ":": (3.1, "M 1.3 3.6 L 1.5 3.7 M 1.3 7.6 L 1.5 7.7"),
    "。": (5.3, "M 2.1 5.9 C 0.2 5.9 0.2 8.5 2.0 8.5 C 3.7 8.5 3.7 5.9 2.1 5.9"),
    "、": (4.0, "M 1.0 6.0 Q 1.3 6.8 3.2 8.0"),
}
ALIASES = {"′": "'", "，": ",", "：": ":", "（": "(", "）": ")"}
SCRIPTS = {"₁": ("1", 0.19), "₂": ("2", 0.19), "²": ("2", -0.46)}


def _curve_samples(polygon):
    # de Casteljau handles the quadratic and cubic cases uniformly. A curved
    # segment gets denser samples as the length of its control polygon grows.
    length = sum(dist(a,b) for a,b in zip(polygon,polygon[1:]))
    count = max(4, ceil(length / .29))
    for i in range(1, count+1):
        t = i/count
        points = polygon
        while len(points)>1:
            points = [((1-t)*a[0]+t*b[0], (1-t)*a[1]+t*b[1])
                      for a,b in zip(points,points[1:])]
        yield points[0]


def _paths(spec):
    tokens = iter(spec.split())
    strokes = []
    sizes = {"M":1,"L":1,"Q":2,"C":3}
    for op in tokens:
        points = [(float(next(tokens)),float(next(tokens))) for _ in range(sizes[op])]
        if op=="M":
            strokes.append(points)
        elif op=="L":
            strokes[-1].extend(points)
        else:
            strokes[-1].extend(_curve_samples([strokes[-1][-1],*points]))
    return [[(x/10, y/10-.8) for x,y in stroke] for stroke in strokes]


@lru_cache(maxsize=512)
def symbol_template(char, variant="standard"):
    """Return (advance in em, forward polylines), or None for an unauthored symbol."""
    if variant not in STYLES:
        raise VectorFallback(f"未收录的数学符号风格 {variant}")
    char = ALIASES.get(char,char)
    if char in ("∬","∭"):
        single_style = "standard" if char=="∭" and variant=="teaching" else variant
        width,paths = symbol_template("∫",single_style)
        count = 2 if char=="∬" else 3
        stride = .43
        return width+(count-1)*stride, [
            [(x+i*stride,y) for x,y in paths[0]] for i in range(count)]
    if char in SCRIPTS:
        base,dy = SCRIPTS[char]
        width,paths = symbol_template(base,variant)
        return .6*width, [[(.6*x,.6*y+dy) for x,y in path] for path in paths]
    if char not in PENS:
        return earlier_centerline(char)
    width,spec = PENS[char]
    if char=="∫" and variant=="teaching":
        spec = TEACHING_INTEGRAL
    paths = _paths(spec)
    if char=="∫" and variant=="bottom_up_integrals":
        paths = [list(reversed(path)) for path in paths]
    return width/10, paths


def symbol_provenance(char,variant="standard"):
    return f"handwriting-board/math-stroke-templates/{VERSION}/{variant}/U+{ord(char):04X}"


def template_metadata(char,variant="standard"):
    """Trace and normalized input space for independently inspecting a template."""
    design = symbol_template(char,variant)
    if design is None:
        raise VectorFallback(f"Phase C 缺少中心线模板 {char}")
    points = [point for stroke in design[1] for point in stroke]
    xs,ys = zip(*points)
    # Pad by half the default 0.054-em nib so an exported symbol also contains
    # the endpoints of a perfectly vertical stroke or a thin horizontal bar.
    pad = .027
    return {"author":"handwriting-board project", "version":VERSION,
            "source":"designed_symbol_template","provenance":symbol_provenance(char,variant),
            "review_status":"project_authored_geometry_checked",
            "convention":"teaching handwriting","glyph":char,"variant":variant,
            "units_per_em":10, "design_baseline_y":8,"y_direction":"down",
            "viewbox_em":[min(xs)-pad,min(ys)-pad,max(xs)-min(xs)+2*pad,max(ys)-min(ys)+2*pad],
            "advance_em":design[0], "stroke_count":len(design[1]),
            "stroke_order":list(range(1,len(design[1])+1))}
