"""Symbol skeletons, optional licensed median paths, and explicitly labelled outlines."""
import json
import math
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from .vector_parser import VectorFallback


# Original centerline templates in a nominal 10 by 10 writing cell. y grows down.
PATTERNS = {
    "+": "1,5 9,5;5,1 5,9", "-": "1,5 9,5", "−": "1,5 9,5",
    "=": "1,3.5 9,3.5;1,6.5 9,6.5", "≠":"1,3 9,3;1,7 9,7;7,0 3,10",
    "<": "8,1 2,5 8,9", ">": "2,1 8,5 2,9",
    "≤": "8,0 2,4 8,7;2,9 8,9", "≥":"2,0 8,4 2,7;2,9 8,9",
    "×":"2,2 8,8;8,2 2,8", "±":"1,3 9,3;5,0 5,6;1,9 9,9",
    "÷":"4.9,1 5.1,1;1,5 9,5;4.9,9 5.1,9", "·":"4.9,5 5.1,5",
    "/": "1,10 8,0", "|":"2,0 2,10", "‖":"2,0 2,10;5,0 5,10",
    "[":"4,0 1,0 1,10 4,10", "]":"1,0 4,0 4,10 1,10",
    "(":"4,0 2.7,1.5 1.7,3.3 1.4,5 1.7,6.7 2.7,8.5 4,10",
    ")":"1,0 2.3,1.5 3.3,3.3 3.6,5 3.3,6.7 2.3,8.5 1,10",
    "{":"4.7,0 3.2,0.2 2.6,1.3 2.6,3.5 2.1,4.6 1,5 2.1,5.4 2.6,6.5 2.6,8.7 3.2,9.8 4.7,10",
    "}":"1,0 2.5,0.2 3.1,1.3 3.1,3.5 3.6,4.6 4.7,5 3.6,5.4 3.1,6.5 3.1,8.7 2.5,9.8 1,10",
    "∫":"8,-2 7.6,-2.7 6.7,-3 5.7,-2.5 5.1,-1 4.8,1 4.4,4 3.8,8 3.3,11 2.8,12.3 2,13 1.2,12.9 0.7,12.4",
    "∑":"9,0 1,0 6,5 1,10 9,10", "∂":"2,1.5 3.5,0.6 5.4,0.7 6.6,2 7.2,4.6 7,7 5.9,9 4.1,9.7 2.2,9.3 1.2,7.7 1.6,5.7 3.2,4.1 5.3,3.8 7,4.7",
    "∞":"5,5 3.8,3.4 2.4,2.7 1.1,3.2 0.5,4.7 0.8,6.4 2,7.2 3.2,6.8 5,5 6.8,3.2 8,2.8 9.2,3.5 9.6,5.2 9,6.7 7.7,7.2 6.4,6.6 5,5",
    "√":"0,6 1.3,5 3.2,9.7 6,-0.2 10,-0.2",
    "0":"4,0 2.3,0.7 1.2,3 0.8,6 1.2,8.4 2.8,9.7 4.8,9.5 6.4,7.3 7,4.5 6.7,1.6 5.6,0.3 4,0",
    "1":"1.5,2.2 4.3,0.2 4.3,9.6", "2":"0.8,2.5 2,0.7 4,0.2 5.9,0.9 6.6,2.7 6,4.6 0.9,9.5 7,9.5",
    "3":"1.1,1.2 3,0.2 5.3,0.3 6.5,1.5 6.2,3.3 4.4,4.8 2.9,5 4.8,4.9 6.5,6 6.7,7.8 5.6,9.4 3.5,9.9 1,8.9",
    "4":"5.2,0 0.5,6.5 7.5,6.5;5.4,0 5.4,10",
    "5":"6.5,0.4 1.6,0.4 1.3,4.7 3.7,4 5.7,4.4 6.8,5.9 6.8,7.6 5.8,9.2 3.5,9.8 1,8.9",
    "6":"6.3,0.3 4.4,0.3 2.6,1.6 1.3,4.4 1.1,7.1 1.9,9 3.7,9.8 5.6,9.2 6.6,7.6 6.5,5.6 5.3,4.6 3.4,4.4 1.3,5.8",
    "7":"0.7,0.5 7,0.5 2.6,9.7", "8":"4,0.2 2.3,0.6 1.4,2 1.8,3.5 5.8,6.1 6.5,7.5 5.8,9 4.1,9.8 2.1,9.3 1.2,7.9 1.4,6.6 5.7,3.5 6.2,2.1 5.6,0.7 4,0.2",
    "9":"6.5,4.1 5.3,5.3 3.5,5.6 1.8,5 1,3.4 1.4,1.6 3,0.4 4.7,0.3 6.1,1.2 6.6,3.3 6.2,6.4 5.1,8.7 3.5,9.7 1.8,9.5",
    "x":"1,3.8 2.5,3.4 3.7,4.9 5.5,8.8 6.7,9.4 7.7,8.8;7.6,3.7 6.3,3.7 2,9.3 0.9,9.4",
    "y":"1.4,3.5 1.2,7.2 1.7,8.6 2.9,9 4.4,8.1 6.3,3.6 5.1,10 4.3,12.2 3,13.2 1.6,12.9",
    ".":"1.9,9.5 2.1,9.5", ",":"2.5,8.7 2.4,9.7 1.5,11.2",
    ":":"2,3.7 2.2,3.7;2,8.7 2.2,8.7", "→":"0.4,5 9.5,5;6.6,2.3 9.5,5 6.6,7.7",
}
TEMPLATE_SOURCE = "designed_symbol_template"
OUTLINE_SOURCE = "font_outline"
MEDIAN_SOURCE = "hanzi-writer-data/make-me-a-hanzi"


@lru_cache(maxsize=256)
def template(char):
    if char in ("∬", "∭"):
        copies = 2 if char == "∬" else 3
        _, lines = template("∫")
        return .48 * (copies - 1) + .86, [[(x+.48*i,y) for x,y in lines[0]] for i in range(copies)]
    if char not in PATTERNS:
        return None
    paths = []
    for stroke in PATTERNS[char].split(";"):
        line = []
        for pair in stroke.split():
            x, y = map(float, pair.split(","))
            line.append((x / 10, y / 10 - .8))
        paths.append(line)
    width = max(x for line in paths for x, y in line) + .10
    if char.isdigit():
        width = .80
    return width, paths


@lru_cache(maxsize=16)
def font_path(cjk, preferred=""):
    if preferred:
        path = Path(preferred)
        if path.is_file():
            return path
        raise VectorFallback(f"字体不存在 {path}")
    if shutil.which("fc-match"):
        pattern = "sans-serif:lang=zh-cn" if cjk else "DejaVu Sans"
        path = subprocess.check_output(["fc-match", "-f", "%{file}", pattern], text=True)
        if path and Path(path).is_file():
            return Path(path)
    names = ("/System/Library/Fonts/Hiragino Sans GB.ttc",) if cjk else (
        "/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc")
    for path in names:
        if Path(path).is_file():
            return Path(path)
    raise VectorFallback("未找到可用字体，请设置 BOARD_FONT")


@lru_cache(maxsize=8)
def load_font(path):
    try:
        from fontTools.ttLib import TTFont
    except ImportError as exc:
        raise VectorFallback("轮廓回退需要安装 fontTools") from exc
    return TTFont(str(path), fontNumber=0, lazy=True)


@lru_cache(maxsize=4096)
def outline(char, preferred=""):
    from_cjk = ord(char) >= 0x2e80
    for is_cjk in (from_cjk, not from_cjk):
        selected = font_path(is_cjk, preferred)
        font = load_font(selected)
        name = font.getBestCmap().get(ord(char))
        if name:
            break
    else:
        raise VectorFallback(f"选用的字体缺少字形 {char!r} U+{ord(char):04X}")
    from fontTools.pens.basePen import BasePen
    glyphs = font.getGlyphSet()
    unit = font["head"].unitsPerEm

    class GeometryPen(BasePen):
        def __init__(self):
            super().__init__(glyphs)
            self.paths = []

        def _moveTo(self, point):
            self.paths.append([point])

        def _lineTo(self, point):
            self.paths[-1].append(point)

        def _curve(self, controls):
            pts = [self.paths[-1][-1], *controls]
            length = sum(math.dist(a,b) for a,b in zip(pts,pts[1:]))
            samples = min(64, max(4, math.ceil(length / unit * 24)))
            for i in range(1, samples + 1):
                t = i / samples
                blend = pts
                while len(blend) > 1:
                    blend = [((1-t)*a[0]+t*b[0], (1-t)*a[1]+t*b[1]) for a,b in zip(blend,blend[1:])]
                self.paths[-1].append(blend[0])

        def _curveToOne(self, *controls):
            self._curve(controls)

        def _qCurveToOne(self, *controls):
            self._curve(controls)

        def _closePath(self):
            if self.paths[-1][-1] != self.paths[-1][0]:
                self.paths[-1].append(self.paths[-1][0])

        def _endPath(self):
            pass

    pen = GeometryPen()
    glyphs[name].draw(pen)
    paths = [[(x/unit, -y/unit) for x,y in p] for p in pen.paths if len(p)>1]
    if not paths:
        raise VectorFallback(f"空字形 {char!r}")
    return font["hmtx"][name][0]/unit, paths, str(selected)


def hanzi(char):
    directory = Path(os.environ.get("HANZI_DATA_DIR", Path(__file__).with_name("hanzi_data")))
    # Files are looked up only for Han ideographs, preventing path traversal.
    n = ord(char)
    if not (0x3400 <= n <= 0x9fff or 0xf900 <= n <= 0xfaff or 0x20000 <= n <= 0x323af):
        return None
    path = directory / (char + ".json")
    if not path.is_file():
        return None
    return _read_hanzi(str(path), path.stat().st_mtime_ns)


@lru_cache(maxsize=2048)
def _read_hanzi(path, timestamp):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    medians = data.get("medians", [])
    if not medians or any(len(p)<2 for p in medians):
        raise VectorFallback(f"笔顺文件缺少有效中线 {path}")
    return [[(x/1024, -y/1024) for x,y in line] for line in medians]


def phasec_hanzi(char):
    n = ord(char)
    if not (0x3400 <= n <= 0x9fff or 0xf900 <= n <= 0xfaff or 0x20000 <= n <= 0x323af):
        return None
    directory = Path(os.environ.get("PHASEC_HANZI_DIR", Path(__file__).with_name("phasec_data")))
    file = directory / (char + ".json")
    if not file.is_file():
        raise VectorFallback(f"Phase C 字库中缺少 {char}，请从 graphics.txt 建立索引")
    return _read_phasec_hanzi(str(file), file.stat().st_mtime_ns, char)


@lru_cache(maxsize=2048)
def _read_phasec_hanzi(path, modified, char):
    from .phasec_ink import StrokeShape
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    paths, medians = data.get("strokes",[]), data.get("medians",[])
    if data.get("character") != char or not paths or len(paths) != len(medians):
        raise VectorFallback(f"字库记录的字值、笔画外形与中线不匹配 {char}")
    result = []
    for i,(path,median) in enumerate(zip(paths,medians)):
        if not isinstance(path,str) or len(median)<2:
            raise VectorFallback(f"无效的字库笔画 {char} 第 {i+1} 笔")
        result.append(([(x/1024,-y/1024) for x,y in median], StrokeShape(path,i)))
    return result
