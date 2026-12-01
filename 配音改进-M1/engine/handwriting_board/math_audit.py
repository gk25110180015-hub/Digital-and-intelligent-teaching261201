"""Offline audit of the four transcribed screenshots, including independent TeX compilation."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .vector import parse_math, to_svg, vectorize
from .vector_glyphs import TEMPLATE_SOURCE

CATALOG = Path(__file__).with_name("sample_integrals.json")
# Explicit printed inline expressions in the reviewed source, separate from the display equations.
INLINE = (
    ("D = [a,b] × [c,d]", r"D=[a,b]\times[c,d]"),
    ("φ₁(x)", r"\varphi_1(x)"), ("φ₂(x)", r"\varphi_2(x)"),
    ("[a,b]", "[a,b]"), ("y = x²", "y=x^2"), ("y = 2x", "y=2x"),
    ("x² = 2x", "x^2=2x"), ("x = 0, 2", "x=0,2"),
)


def inline_formulae(text):
    found = []
    for printed, tex in INLINE:
        offset = text.find(printed)
        if offset>=0 and not any(i<=offset<j for i,j,_ in found):
            found.append((offset,offset+len(printed),tex))
    return [tex for _,_,tex in sorted(found)]


def reference_check(page, entry):
    """Exact matching catches edits to limits, signs, punctuation, reading order and cropped regions."""
    errors = []
    rows = sorted(page["elements"],key=lambda e:e["reading_order"])
    actual_size = [page["canvas"]["width"],page["canvas"]["height"]]
    if actual_size != [entry["width"],entry["height"]] or page.get("sample_index")!=entry["sample_index"]:
        errors.append("页尺寸或页号与源图不一致")
    if len(rows)!=len(entry["blocks"]):
        errors.append(f"逻辑块数量 {len(rows)}，参考数量 {len(entry['blocks'])}")
    for index,(block,e) in enumerate(zip(entry["blocks"],rows),1):
        math = block["role"] in ("formula","derivation")
        expected = {"content":block["content"], "source_text":block["content"], "bbox":block["bbox"],
                    "source_region":block["bbox"], "reading_order":index, "semantic_role":block["role"],
                    "type":"math" if math else "text"}
        if page.get("phase_c_role") == "pages" and page.get("presentation") == "teaching":
            from .phasec_project import teaching_bbox
            expected["bbox"] = teaching_bbox(entry["sample_index"], index, block)
        if math:
            expected["source_tex"] = block["content"]
        for key,v in expected.items():
            if e.get(key)!=v:
                errors.append(f"第 {index} 块 {key} 与原图校对记录不一致")
    return rows, errors


def compiler_command():
    explicit = os.environ.get("BOARD_TECTONIC")
    candidate = explicit or shutil.which("tectonic")
    if not candidate:
        installed = Path.home()/"codex-workspace/teaching_agent/.tools/bin/tectonic"
        if installed.is_file():
            candidate = str(installed)
    if not candidate or not Path(candidate).is_file():
        return None
    return str(Path(candidate).resolve())


def compile_formula(tex, compiler):
    if not compiler:
        return {"status":"unavailable","reason":"未找到 Tectonic；可设置 BOARD_TECTONIC"}
    env = dict(os.environ)
    cache = Path(compiler).parents[1]/"cache"
    if (cache/"tectonic"/"formats").is_dir() and "TECTONIC_CACHE_DIR" not in env:
        env["TECTONIC_CACHE_DIR"] = str(cache/"tectonic")
        env["XDG_CACHE_HOME"] = str(cache)
    with tempfile.TemporaryDirectory(prefix="board-tex-") as folder:
        path = Path(folder)/"formula.tex"
        # Some existing Tectonic caches only carry the Latin Modern TS1 definition.
        # Supply the standard Computer Modern definition from the project's TeX Live
        # installation when present; keep the original system cache read-only.
        support = Path(__file__).resolve().parents[1]/".tools/texroot/usr/share/texlive/texmf-dist/tex/latex/base/ts1cmr.fd"
        if support.is_file():
            shutil.copyfile(support,path.parent/support.name)
        path.write_text("\\documentclass{article}\n\\usepackage{amsmath,amssymb}\n"
                        "\\pagestyle{empty}\n\\begin{document}\n\\[\n"+tex+
                        "\n\\]\n\\end{document}\n",encoding="utf-8")
        command = [compiler, "--untrusted", "--only-cached", "--reruns","0","--keep-logs"]
        if env.get("BOARD_TEX_BUNDLE"):
            command.extend(["--bundle",env["BOARD_TEX_BUNDLE"]])
        try:
            run = subprocess.run(command+[path.name],cwd=folder,capture_output=True,text=True,
                                 errors="replace",env=env,timeout=60)
        except (OSError,subprocess.TimeoutExpired) as exc:
            return {"status":"failed","reason":str(exc)}
        pdf = path.with_suffix(".pdf")
        log = path.with_suffix(".log")
        diagnostics = log.read_text(errors="replace") if log.is_file() else ""
        failures = [line for line in diagnostics.splitlines() if line.startswith(("!", "Missing character:"))]
        if run.returncode or failures or not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
            return {"status":"failed","reason":"\n".join(failures[:4]) or (run.stdout+run.stderr)[-1600:]}
        return {"status":"compiled","pdf_bytes":pdf.stat().st_size}


def _walk(node):
    yield node
    for child in node.children:
        yield from _walk(child)


def formula_artifact(tex, directory, stem, compiler, mode="auto"):
    ast = parse_math(tex)
    width, height = 1600,240
    strokes = vectorize({"id":stem,"type":"math","source_tex":tex,"bbox":[22,12,width-22,height-12],
                         "style":{"align":"center","font_size":67,"writing_mode":mode}})
    by_object = {s["object_id"]:s["semantic"] for s in strokes}
    available = Counter(by_object.values())
    expected = Counter()
    for n in _walk(ast):
        if n.kind=="glyph":
            expected[n.value] += 1
        elif n.kind=="fraction":
            expected["fraction_bar"] += 1
        elif n.kind=="radical":
            expected["radical"] += 1
    missing = expected-available
    if missing:
        raise ValueError(f"布局中缺少数学对象 {dict(missing)}")
    for n in _walk(ast):
        if n.kind=="script":
            for field,child in zip(("sub","sup"),n.children[1:]):
                if child.kind!="empty" and not any("/"+field in s["object_id"] for s in strokes):
                    raise ValueError(f"布局中缺少 {field} 位置")
    selected = [s for s in strokes if s["semantic"] in ("∫","∬","fraction_bar","radical","=")]
    if any(s["source"]!=TEMPLATE_SOURCE for s in selected):
        raise ValueError("核心运算符缺少笔画模板")
    svg = directory/(stem+".svg")
    svg.write_text(to_svg(strokes,width,height),encoding="utf-8")
    return {"tex":tex, "svg":"qa/formulas/"+svg.name, "ast":asdict(ast),
            "required_objects":dict(expected),"objects":len(by_object), "strokes":len(strokes),
            "compiler":compile_formula(tex,compiler)}


def audit_project(project):
    from .storage import read, save
    project = Path(project).resolve()
    if project.is_dir():
        project = project/"project.yaml"
    root = project.parent
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    config = read(project)
    directory = root/"qa"/"formulas"
    directory.mkdir(parents=True,exist_ok=True)
    compiler = compiler_command()
    report = {"status":"passed","reference":"sample_integrals.json",
              "reference_sha256":hashlib.sha256(CATALOG.read_bytes()).hexdigest(),"compiler":compiler,
              "offline":True,"pages":[],"errors":[]}
    def asset(rel):
        candidate = (root/rel).resolve()
        if not candidate.is_relative_to(root):
            raise ValueError(f"资源位于项目目录外 {rel}")
        return candidate
    for i,ref in enumerate(config["pages"],1):
        page = read(asset(ref))
        src = asset(page["source_file"])
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        entry = catalog.get(digest)
        checkpoint = {"source":page["source_file"],"source_sha256":digest,"page":i,"formulae":[],"errors":[]}
        report["pages"].append(checkpoint)
        if not entry:
            checkpoint["errors"].append("源文件散列不在样例清单中")
            continue
        checkpoint["reference_page"] = entry["sample_index"]
        if page.get("source_sha256")!=digest:
            checkpoint["errors"].append("IR 记录的素材散列不匹配")
        rows,errors = reference_check(page,entry)
        checkpoint["errors"].extend(errors)
        checkpoint["blocks_checked"] = len(rows)
        if errors:
            continue
        for n,e in enumerate(rows,1):
            display = e["type"]=="math"
            excerpts = [e["source_tex"]] if display else inline_formulae(e["source_text"])
            for j,tex in enumerate(excerpts,1):
                stem = f"page{i:02}-block{n:02}" + ("" if display else f"-inline{j:02}")
                try:
                    mode = "phase_c" if config.get("settings",{}).get("mode")=="phase_c" else "auto"
                    f = formula_artifact(tex,directory,stem,compiler,mode)
                    f.update(block=n,role="display" if display else "inline")
                    checkpoint["formulae"].append(f)
                    status = f["compiler"]["status"]
                    if status!="compiled":
                        checkpoint["errors"].append(f"{stem} TeX {status}: "+f["compiler"]["reason"])
                except (OSError,ValueError,ImportError) as exc:
                    checkpoint["errors"].append(f"{stem} {exc}")
    if [p.get("reference_page") for p in report["pages"]] != [1,2,3,4]:
        report["errors"].append("四张样例源图的数量或顺序不符")
    if report["errors"] or any(p["errors"] for p in report["pages"]):
        report["status"] = "failed"
    save(root/"qa"/"math_audit.json",report)
    return report


def main():
    parser = argparse.ArgumentParser(description="核对四页累次积分样例的转写、数学对象及离线 LaTeX 编译结果")
    parser.add_argument("project",type=Path)
    report = audit_project(parser.parse_args().project)
    for p in report["pages"]:
        for message in p["errors"]:
            print(f"page {p['page']}: {message}")
    for message in report["errors"]:
        print(message)
    formulae = [f for p in report["pages"] for f in p["formulae"]]
    print(f"{report['status']}: {len(formulae)} formulas, "
          f"{sum(f['compiler']['status']=='compiled' for f in formulae)} compiled")
    return int(report["status"]!="passed")


if __name__ == "__main__":
    raise SystemExit(main())
