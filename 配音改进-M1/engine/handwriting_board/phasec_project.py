"""Build the stroke-validation pilot and the four registered integral pages."""
import argparse
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import numpy as np
from PIL import Image

from .vector_parser import parse_math

PILOT_HANZI = "累次积分先后积分"
PILOT_TEX = r"\int\quad\iint\quad\leq\quad\varphi\quad\psi"
PILOT_SYMBOLS = "∫∬≤φψ"

# The reviewed slides interleave Chinese punctuation with ASCII mathematical
# expressions. Keep both raw codepoint offsets and the corresponding TeX.
_INLINE_CHAR = r"A-Za-z0-9φψ²₁₂=×,\[\]()"
_INLINE_MATH = re.compile(rf"[{_INLINE_CHAR}](?:[{_INLINE_CHAR} \t]*[{_INLINE_CHAR}])?")
_INLINE_TEX = str.maketrans({"φ": r"\varphi ", "ψ": r"\psi ", "×": r"\times ",
                             "²": "^{2}", "₁": "_{1}", "₂": "_{2}"})


@lru_cache(maxsize=2)
def _catalog(filename):
    return json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))


def inline_runs(content):
    runs = []
    start = 0
    for match in _INLINE_MATH.finditer(content):
        left, right = match.span()
        if left > start:
            runs.append(dict(kind="text", start=start, end=left, text=content[start:left]))
        raw = match.group()
        tex = raw.translate(_INLINE_TEX).strip()
        parse_math(tex)
        runs.append(dict(kind="math", start=left, end=right, text=raw, source_tex=tex))
        start = right
    if start < len(content):
        runs.append(dict(kind="text", start=start, end=len(content), text=content[start:]))
    return runs


def _color(rgb):
    return "#" + "".join(f"{int(channel):02x}" for channel in rgb)


def _page_panels(rgb):
    # These exact paper and frame colours are present in the registered slides.
    # A panel carries only a flat colour and rectangle, never source-image ink.
    h, w = rgb.shape[:2]
    paper = np.all(rgb == [246, 248, 251], axis=2)
    ys, xs = np.nonzero(paper)
    panels = []
    if len(xs):
        panels.append(dict(bbox=[int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
                           color="#f6f8fb"))
    for y in (*range(min(h, 5)), *range(max(5, h-5), h)):
        line = rgb[y]
        color = np.median(line, axis=0).astype(np.uint8)
        if int(color[2]) - int(color[0]) < 40 or int(color[0]) >= 150:
            continue
        # Screenshots may carry a one-pixel antialiased border. Keep only the
        # solid, broad horizontal rule for this row.
        x = np.flatnonzero(np.max(np.abs(line.astype(int) - color), axis=1) < 14)
        if len(x) >= w*.6:
            panels.append(dict(bbox=[int(x[0]), y, int(x[-1])+1, y+1], color=_color(color)))
    return panels


def _ink_color(rgb, bbox):
    x, y, r, b = bbox
    row = rgb[y:b, x:r]
    solid = row[row.max(axis=2) < 150]
    if not len(solid):
        raise ValueError(f"源行 {bbox} 缺少可定位的墨迹")
    colors, counts = np.unique(solid, axis=0, return_counts=True)
    return _color(colors[counts.argmax()])


def _hanzi_registration(content, registered):
    positions = [(i, c) for i, c in enumerate(content) if "\u3400" <= c <= "\u9fff"]
    if [c for _, c in positions] != [c for c, _ in registered]:
        raise ValueError("已核对的汉字框与原文字符顺序不一致")
    return [dict(offset=index, character=char, bbox=box)
            for (index, char), (_, box) in zip(positions, registered)]


# Available slide height is distributed by logical row. Bounds use each
# registered source's pixel coordinates. Source regions remain immutable.
_TEACHING_BANDS = {
    1: [(32,96),(116,165),(167,213),(241,291),(303,348),(355,439),
        (454,509),(515,565),(582,806),(828,873),(891,1112)],
    2: [(37,100),(146,199),(212,266),(280,381),(397,452),(472,698),
        (744,811),(847,1090)],
    3: [(20,60),(66,105),(110,240),(246,293),(309,361),(370,451),
        (459,501),(513,666),(710,911),(957,1119)],
    4: [(24,69),(82,130),(137,278),(291,339),(376,426),(436,484),
        (500,650),(668,713),(727,910),(933,979),(990,1044),(1052,1105)],
}
_PANEL_VERTICAL_BOUNDS = {1: (228,1128), 2: (129,715), 3: (10,301), 4: (13,353)}


def teaching_bbox(page_index, row_number, block):
    """Registered position in the teaching version, independent of the source crop."""
    top, bottom = _TEACHING_BANDS[page_index][row_number-1]
    if block["role"] == "formula":
        left, right = 148, 2028
    elif block["role"] == "derivation":
        left, right = 410, 1940
    else:
        left, right = block["bbox"][0], 2040
    return [left, top, right, bottom]


def _teaching_style(element):
    # Keep pen trajectories and layout adjustable without changing maths timing.
    element["phasec_timing_reference"] = dict(bbox=list(element["bbox"]),
                                               style=dict(element["style"]))
    style = element["style"]
    style.update(phasec_pen="teaching", symbol_style="teaching")
    if element["type"] == "math":
        style["script_scale"] = .80
    else:
        style["phasec_pace"] = "brisk_text"


def to_phasec_page(page, root, presentation="original"):
    """Promote one recognised original image into source-traceable semantic rows."""
    root = Path(root)
    source = root / page["source_file"]
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    entry = _catalog("sample_integrals.json").get(digest)
    if not entry or page.get("sample_index") != entry["sample_index"]:
        raise ValueError("此完整页转换需要四张已校对的累次积分原图之一")
    if len(page["elements"]) != len(entry["blocks"]):
        raise ValueError("页面行数与校对稿不符")
    if presentation not in ("original", "teaching"):
        raise ValueError(f"未知的板书排版 {presentation}")
    registered = _catalog("sample_registration.json")[digest]
    result = deepcopy(page)
    result["reference_image"] = result.pop("source_image")
    result["phase_c_role"] = "pages"
    result["source_sha256"] = digest
    with Image.open(root / result["reference_image"]) as image:
        rgb = np.asarray(image.convert("RGB"))
    result["canvas"]["panels"] = _page_panels(rgb)

    for e, block in zip(result["elements"], entry["blocks"]):
        if (e["content"], e["semantic_role"], e["bbox"]) != (block["content"], block["role"], block["bbox"]):
            raise ValueError(f"{e['id']} 与经校对的内容或区域不一致")
        e.pop("stroke_source", None)
        e["animation_level"] = "stroke_template"
        e["style"] = dict(writing_mode="phase_c", color=_ink_color(rgb, e["bbox"]))
        if e["type"] == "math":
            if e["source_tex"] != block["content"]:
                raise ValueError(f"{e['id']} 的 LaTeX 与原图转写不符")
            parse_math(e["source_tex"])
            e["style"]["align"] = "left" if e["semantic_role"] == "derivation" else "center"
        else:
            e["inline_runs"] = inline_runs(e["content"])
            e["source_hanzi_boxes"] = _hanzi_registration(e["content"], registered.get(e["id"], []))
    if presentation == "teaching":
        result["presentation"] = presentation
        page_index = result["sample_index"]
        for i, (e, block) in enumerate(zip(result["elements"], entry["blocks"]), 1):
            _teaching_style(e)
            e["bbox"] = teaching_bbox(page_index, i, block)
            if e["semantic_role"] == "derivation":
                e["style"].update(align_equals_at=525, font_size=57.8)
        panel = result["canvas"]["panels"][0]
        if panel["color"] != "#f6f8fb":
            raise ValueError("样例缺少浅灰色背景框")
        panel["bbox"][1], panel["bbox"][3] = _PANEL_VERTICAL_BOUNDS[page_index]
    return result


def build_pilot(output, presentation="original"):
    from .pipeline import create_project, storyboard, validate_project
    from .storage import read, save

    if presentation not in ("original", "teaching"):
        raise ValueError(f"未知的板书排版 {presentation}")
    root = Path(output).resolve()
    root.parent.mkdir(parents=True, exist_ok=True)
    if root.exists() and any(root.iterdir()):
        raise ValueError(f"输出目录已有文件 {root}")
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".phasec-pilot-") as tmp:
        temp = Path(tmp)
        source = temp/"笔画验证.md"
        source.write_text(f"{PILOT_HANZI}\n\n$$\n{PILOT_TEX}\n$$\n", encoding="utf-8")
        project = create_project([source], temp/"work", settings=dict(mode="phase_c", pen=True))
        config = read(project)
        file = project.parent / config["pages"][0]
        page = read(file)
        hanzi, symbols = page["elements"]
        if hanzi["content"] != PILOT_HANZI or symbols["source_tex"] != PILOT_TEX:
            raise ValueError("短片分镜和输入顺序不符")
        page["phase_c_role"] = "pilot"
        hanzi.update(bbox=[155, 240, 1765, 433], duration=15., pause_after=.75,
                     style=dict(writing_mode="phase_c", color="#17365c", align="center"))
        symbols.update(bbox=[270, 625, 1650, 830], duration=7., pause_after=.35,
                       style=dict(writing_mode="phase_c", color="#17212a", align="center"))
        if presentation == "teaching":
            page["presentation"] = presentation
            config["settings"]["presentation"] = presentation
            for e in page["elements"]:
                _teaching_style(e)
            hanzi["bbox"] = [130, 189, 1790, 391]
            symbols["bbox"] = [112, 536, 1808, 850]
        config["groups"][0].update(title="汉字与数学符号逐笔验证", filename="汉字与数学符号逐笔验证.mp4")
        save(file, page)
        save(project, config)
        validate_project(project, ready=True)
        storyboard(project.parent, config)
        os.replace(project.parent, root)
    return root / "project.yaml"


def build_pages(inputs, output, presentation="original"):
    from .pipeline import collect_inputs, create_project

    catalog = _catalog("sample_integrals.json")
    selected = collect_inputs(inputs)
    indexed = []
    for path in selected:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest not in catalog:
            raise ValueError(f"四页样例目录含未登记素材 {path.name}")
        indexed.append((catalog[digest]["sample_index"], path))
    if sorted(i for i, _ in indexed) != [1, 2, 3, 4]:
        raise ValueError("需要四张不同的已校对原图")
    settings = dict(mode="phase_c", pen=True)
    if presentation != "original":
        settings["presentation"] = presentation
    return create_project([p for _, p in sorted(indexed)], output, grouping=[[0, 1], [2, 3]],
                          settings=settings)


def main():
    cli = argparse.ArgumentParser(description="生成 Phase C 笔画审阅工程")
    sub = cli.add_subparsers(dest="kind", required=True)
    for name in ("pilot", "pages"):
        p = sub.add_parser(name)
        p.add_argument("--output", type=Path, required=True)
        p.add_argument("--presentation", choices=["original", "teaching"], default="original")
        if name == "pages":
            p.add_argument("--input", nargs="+", type=Path, required=True)
    args = cli.parse_args()
    if args.kind == "pilot":
        project = build_pilot(args.output, args.presentation)
    else:
        project = build_pages(args.input, args.output, args.presentation)
    print(project)


if __name__ == "__main__":
    main()
