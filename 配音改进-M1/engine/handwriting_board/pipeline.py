"""Public API and orchestration. All paths in published projects are relocatable."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

import jsonschema

from .ingest_figures import copy_figures, dependencies
from .ingest import adapt, IMAGE_SUFFIXES, SOURCE_SUFFIXES
from .storage import project_lock, read, save

DEFAULTS = dict(speed=1., fps=25, pause=.45, hold=2., mode="auto",
                background="original", pen=False)
SCHEMAS = Path(__file__).with_name("schemas")
EXTENSIONS = IMAGE_SUFFIXES | SOURCE_SUFFIXES | {".pdf"}


def check_schema(name, value):
    try:
        jsonschema.Draft202012Validator(json.loads((SCHEMAS/f"{name}.json").read_text())).validate(value)
    except jsonschema.ValidationError as err:
        raise ValueError(f"{name} /{'/'.join(str(k) for k in err.absolute_path)}: {err.message}") from err


def local_asset(root, value):
    candidate = (root/value).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise ValueError(f"项目资源缺失或路径无效 {value}")
    return candidate


def collect_inputs(inputs):
    if isinstance(inputs,(str,Path)):
        inputs = [inputs]
    found = []
    for src in map(Path,inputs):
        if src.is_dir():
            candidates = sorted(p for p in src.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS)
            embedded = {(p.parent/rel).resolve() for p in candidates for rel in dependencies(p)}
            found.extend(p for p in candidates if p.resolve() not in embedded)
        elif src.is_file() and src.suffix.lower() in EXTENSIONS:
            found.append(src)
        else:
            raise ValueError(f"输入无效 {src}")
    if not found:
        raise ValueError("没有找到支持的输入文件")
    return found


def storyboard(root, config):
    scenes = []
    for index, ref in enumerate(config["pages"],1):
        page = read(root/ref)
        rows = [{k:e[k] for k in ("id","content","source_tex","semantic_role","reading_order","bbox",
                 "animation_level","duration","pause_after","confidence","needs_human_review","human_approved","review_reason")
                 if k in e} for e in sorted(page["elements"],key=lambda e:e["reading_order"])]
        entry_ids = {e["id"] for e in page["elements"] if e.get("style", {}).get("display_on_entry") is True}
        for row in rows:
            if row["id"] in entry_ids:
                row["display_on_entry"] = True
        scenes.append({"page":index,"editable_ir":ref,"source":page["source_file"],"rows":rows})
    save(root/"storyboard.json",{"groups":config["groups"],"pages":scenes})


def create_project(inputs, output_dir, grouping=None, settings=None, vision=False, planner=False):
    selected = collect_inputs(inputs)
    root = Path(output_dir).resolve()
    root.parent.mkdir(parents=True,exist_ok=True)
    if root.exists() and any(root.iterdir()):
        raise ValueError(f"输出目录已有文件，请指定新的项目目录 {root}")
    with tempfile.TemporaryDirectory(dir=root.parent,prefix=".board-plan-") as tmp:
        stage = Path(tmp)/"project"
        stage.mkdir()
        pages = []
        for i,src in enumerate(selected,1):
            target = stage/"input"/f"{i:03}"/src.name
            target.parent.mkdir(parents=True)
            shutil.copyfile(src,target)
            copy_figures(src,target)
            batch = adapt(target,stage)
            for page in batch:
                page["source_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
                if vision and page.get("source_image") and not page.get("sample_index"):
                    from .model_review import transcribe_page
                    transcribe_page(page,stage)
            if planner and src.suffix.lower()==".txt":
                from .model_review import plan_text
                batch = plan_text(target,stage,batch)
            pages.extend(batch)
        sample = sorted(p.get("sample_index",0) for p in pages)==[1,2,3,4]
        # Directory order is incidental, explicit file order is authoritative.
        if sample and (isinstance(inputs,(str,Path)) and Path(inputs).is_dir() or
                       isinstance(inputs,(list,tuple)) and len(inputs)==1 and Path(inputs[0]).is_dir()):
            pages.sort(key=lambda p:p["sample_index"])
        standard = [p.get("sample_index") for p in pages]==[1,2,3,4]
        if grouping is None:
            grouping = [[0,1],[2,3]] if standard else [list(range(len(pages)))]
        groups = []
        for i,group in enumerate(grouping,1):
            title = ("累次积分公式" if group==[0,1] else "累次积分例题") if standard and group in ([0,1],[2,3]) else f"板书{i}"
            groups.append(dict(title=title,filename=f"{i:02}_{title}.mp4",pages=list(group)))
        refs = []
        for i,page in enumerate(pages,1):
            if (settings or {}).get("mode") == "phase_c" and page.get("source_image"):
                if not page.get("sample_index"):
                    raise ValueError("Phase C 需要已校对的汉字、数学对象和版面。请提供结构化讲义，或先校对图片转写。")
                from .phasec_project import to_phasec_page
                page = to_phasec_page(page, stage, (settings or {}).get("presentation", "original"))
            ref = f"ir/{i:02}.json"
            page["page_id"] = f"page_{i:02}"
            for e in page["elements"]:
                e.setdefault("duration",duration(e))
                e.setdefault("writing_speed",1.)
            save(stage/ref,page)
            refs.append(ref)
        config = dict(version=1,pages=refs,groups=groups,settings=DEFAULTS|dict(settings or {}))
        save(stage/"project.yaml",config)
        validate_project(stage/"project.yaml")
        storyboard(stage,config)
        for folder in ("video","preview","qa","logs"):
            (stage/folder).mkdir(exist_ok=True)
        os.replace(stage,root)
    return root/"project.yaml"


def duration(e):
    if e.get("semantic_role")=="title":
        return 1.3
    if e["type"]=="math":
        import re
        tokens=re.findall(r"\\[A-Za-z]+|[0-9A-Za-z+\-=]",e.get("source_tex") or e["content"])
        return max(1.5,len(tokens)*.21)
    return max(.8,len(e.get("content",""))*.17)


def review_fingerprint(element):
    fields = ("id", "type", "content", "source_tex", "source_text", "source_region",
              "bbox", "reading_order", "geometry", "asset_path")
    if "inline_runs" in element:
        fields += ("inline_runs",)
    payload = json.dumps({k:element.get(k) for k in fields},ensure_ascii=False,sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def validate_project(project, ready=False):
    project=Path(project).resolve()
    root=project.parent
    config=read(project)
    check_schema("project",config)
    pages=config["pages"]
    members=[i for group in config["groups"] for i in group["pages"]]
    if sorted(members)!=list(range(len(pages))):
        raise ValueError("每一页必须且只能出现在一个分组中")
    names=[g["filename"] for g in config["groups"]]
    if len(set(names))!=len(names):
        raise ValueError("视频文件名重复")
    pending=[]
    for i,ref in enumerate(pages,1):
        p=read(local_asset(root,ref))
        check_schema("page",p)
        source=local_asset(root,p["source_file"])
        if p.get("source_sha256") and hashlib.sha256(source.read_bytes()).hexdigest()!=p["source_sha256"]:
            raise ValueError(f"第 {i} 页原始素材的 SHA-256 已变化")
        if p.get("source_image"):
            local_asset(root,p["source_image"])
        w,h=p["canvas"]["width"],p["canvas"]["height"]
        ids,orders=set(),set()
        for e in p["elements"]:
            x0,y0,x1,y1=e["bbox"]
            if not (0<=x0<x1<=w and 0<=y0<y1<=h):
                raise ValueError(f"第 {i} 页 {e['id']} 超出页面或为空")
            if e["id"] in ids or e["reading_order"] in orders:
                raise ValueError(f"第 {i} 页对象 ID 或书写序号重复")
            ids.add(e["id"])
            orders.add(e["reading_order"])
            if e["needs_human_review"] and (not e.get("human_approved") or
                    e.get("approval_digest") != review_fingerprint(e)):
                pending.append(f"{i}/{e['id']}")
    if ready and pending:
        raise ValueError("请先核对 storyboard.json 与 IR，待确认对象 " + ", ".join(pending))
    return pending


def prepare_vectors(project):
    from .vector import vectorize
    config=read(project)
    for ref in config["pages"]:
        file=project.parent/ref
        page=read(file)
        if page.get("source_image"):
            if config["settings"]["mode"]=="phase_c":
                raise ValueError("该项目仍使用原图显现。请先用 phase_c 模式重新生成结构化页面。")
            continue
        for e in page["elements"]:
            if e.get("asset_path") and e["type"]=="image":
                if config["settings"]["mode"] == "phase_c":
                    raise ValueError(f"{ref} {e['id']} 是栅格插图。请提供可绘制的几何对象，或使用混合模式。")
                continue
            # Rebuild from the current reviewed source and layout after every edit.
            try:
                request = dict(e)
                mode = config["settings"]["mode"]
                if mode in ("glyph_outline","phase_c"):
                    request["style"] = dict(e.get("style",{}),writing_mode=mode)
                e["strokes"]=vectorize(request)
                levels=sorted({s["animation_level"] for s in e["strokes"]})
                e["stroke_levels"]=levels
                if len(levels)==1:
                    e["animation_level"]=levels[0]
            except ValueError as exc:
                raise ValueError(f"{ref} {e['id']}: {exc}。可修改 IR 或提供排版后的图片/PDF。") from exc
        check_schema("page",page)
        save(file,page)


def render_project(project,quality="preview"):
    from .render import render
    project=Path(project).resolve()
    with project_lock(project.parent):
        validate_project(project,ready=True)
        prepare_vectors(project)
        storyboard(project.parent,read(project))
        return render(project,quality)


def approve(project, references):
    project=Path(project).resolve()
    with project_lock(project.parent):
        pending=validate_project(project)
        wanted=set(pending if references==["all"] else references)
        if wanted-set(pending):
            raise ValueError(f"未找到待确认对象 {wanted-set(pending)}")
        config=read(project)
        for i,ref in enumerate(config["pages"],1):
            page=read(project.parent/ref)
            for e in page["elements"]:
                if f"{i}/{e['id']}" in wanted:
                    e["human_approved"]=True
                    e["approval_digest"]=review_fingerprint(e)
            save(project.parent/ref,page)
        storyboard(project.parent,config)
