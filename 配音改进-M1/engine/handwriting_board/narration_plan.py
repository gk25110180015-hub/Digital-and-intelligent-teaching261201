"""Project a reviewed spoken script onto existing, ordered Board IR objects."""
import hashlib
import itertools
import json
import os
from pathlib import Path
import tempfile

from .pipeline import check_schema, create_project, storyboard, validate_project
from .render import read_project
from .storage import read, save
from .vector import vectorize

# Reviewed phrase boundaries in the ordered, drawable symbols. Match exact
# glyph sequences; do not apply a phrase template when a board has changed.
PAGE_SEGMENTS = [
"""累次积分
累次积分是把二重积分化成两个定积分依次计算。
关键是把积分区域用不等式准确表示出来。
先积y再积x
若D={(x,y)|
a≤x≤b,
φ1(x)≤y≤φ2(x)},
则称D为x型区域。
固定x后，y从下边界φ1(x)变化到上边界φ2(x)，
先对y积分，再让x在[a,b]上变化，得到
∬Df(x,y)dσ=
∫ab[
∫φ1(x)φ2(x)f(x,y)dy]dx.
也常简写为
∬Df(x,y)dσ=
∫abdx∫φ1(x)φ2(x)f(x,y)dy.""",
"""累次积分
先积x再积y
如果区域可以表示为
D={(x,y)|
c≤y≤d,
ψ1(y)≤x≤ψ2(y)},
则称D为y型区域，相应的计算公式为
∬Df(x,y)dσ=
∫cd[
∫ψ1(y)ψ2(y)f(x,y)dx]dy.
在矩形区域D=[a,b]×[c,d]上，
两种积分次序都可以使用：
∬Df(x,y)dσ=
∫abdx∫cdf(x,y)dy
=∫cddy∫abf(x,y)dx.""",
"""例题
计算I=∬D(x+y)dσ,
其中D是曲线y=x2与y=2x所围成的区域。
解（先积y再积x）：
两条曲线的交点满足x2=2x，所以x=0,2。
区域可表示为
D={(x,y)|0≤x≤2,
x2≤y≤2x}.
因此I=∫02dx∫x22x(x+y)dy
=∫02[
xy+y22―
]x22xdx
=∫02(4x2-x3-12―x4)dx
=5215―.""",
"""例题
计算I=∬D(x+y)dσ,
其中D是曲线y=x2与y=2x所围成的区域。
解（先积x再积y）：
区域也可写成
D={(x,y)|0≤y≤4,
y2―≤x≤√y}.
于是I=∫04dy
∫y/2√y(x+y)dx,
结果相同。
由此可见，确定积分区域的表示方式是计算二重积分的基础，
而积分次序的选择会直接影响计算过程的简洁与复杂。"""]
PROBE_TEX = ["f(x)", "f'(x)", r"\frac{52}{15}", r"\sqrt{x+1}"]
PROBE_IDS = ["probe_fx","probe_prime","probe_fraction","probe_root"]
SYMBOL_NAME = {"fraction_bar":"―","radical":"√"}
SILENT = set("()（）{}[],，。.:：、―")
PROFILE = "zh-classroom-v1"


def build_probe(output):
    """Use the same TeX-to-IR and vectorizer as a normal Phase C page."""
    root = Path(output).resolve()
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        source = Path(tmp)/"数学口读四式.md"
        source.write_text("\n\n".join(f"$$\n{tex}\n$$" for tex in PROBE_TEX), encoding="utf8")
        config_file = create_project([source], Path(tmp)/"work", settings={"mode":"phase_c","pen":True})
        config = read(config_file)
        page_path = config_file.parent/config["pages"][0]
        page = read(page_path)
        if [e.get("source_tex") for e in page["elements"]] != PROBE_TEX:
            raise ValueError("诊断公式导入后与原式不同")
        for i, e in enumerate(page["elements"]):
            e.update(bbox=[240,80+220*i,1680,260+220*i], duration=1.8,
                     style=dict(writing_mode="phase_c", align="center",color="#18355b",symbol_style="teaching"))
            e["strokes"] = vectorize(e)
        config["groups"][0].update(title="数学口读四式",filename="03_数学口读四式.mp4")
        save(page_path,page)
        save(config_file,config)
        storyboard(config_file.parent,config)
        validate_project(config_file,ready=True)
        if root.exists() and any(root.iterdir()):
            raise ValueError(f"工程目录已存在 {root}")
        os.replace(config_file.parent, root)
    return root/"project.yaml"


def bindings_for(e, uid):
    """One binding per drawn object. Preserve inherited IDs including inline runs."""
    strokes = e.get("strokes")
    if not strokes and e.get("style",{}).get("writing_mode") == "phase_c":
        strokes = vectorize(e)
    for oid, seq in itertools.groupby(strokes or [], key=lambda s:s.get("object_id",s["id"])):
        group = list(seq)
        glyph = group[0].get("semantic","")
        symbol = SYMBOL_NAME.get(glyph,glyph)
        policy = "silent_attached" if symbol in SILENT else "semantic_group"
        if symbol=="d" and "/mathrm/" in oid and e.get("type")=="math":
            policy = "semantic_paraphrase"
        b=dict(element_id=e["id"], object_ids=[oid], stroke_ids=[s["id"] for s in group],
               semantic=glyph, policy=policy)
        if policy == "silent_attached":
            b["attach_to"] = uid
        yield symbol,b


def utterance(page,uid,source,spoken,tts,bindings,element_ids,pause=240):
    by_id = {e["id"]:e for e in page["elements"]}
    tex = [by_id[k]["source_tex"] for k in element_ids if by_id[k].get("source_tex")]
    return dict(id=uid,page_id=page["page_id"],source_file=page["source_file"],
                source_text=source,source_latex=tex[0] if len(tex)==1 else None,
                ir_sources=[dict(element_id=k,content=by_id[k]["content"],source_latex=by_id[k].get("source_tex")) for k in element_ids],
                semantic_node_ids=[page["page_id"]+"/"+k for k in element_ids],
                spoken_text=spoken,tts_text=tts,subtitle_text=spoken.rstrip("。"),
                pause_after_ms=pause,bindings=bindings,rule_version=PROFILE)


def reviewed_pages(pages, ref):
    segments = {s["id"]:s for s in ref["narration_project"]["segments"]}
    audio = {c["id"]:c for c in ref["main_audio_segments"]}
    for page in pages:
        index=page["sample_index"]
        phrase_map=PAGE_SEGMENTS[index-1]
        objects = [item for e in page["elements"] for item in bindings_for(e,"")]
        at=0
        for i,expected in enumerate(phrase_map.splitlines(),1):
            uid=f"p{index}_{i:02}"
            sequence=objects[at:at+len(expected)]
            if "".join(g for g,b in sequence)!=expected:
                raise ValueError(f"{uid} 与当前板书对象不同，请重新核对该页口语映射")
            at+=len(sequence)
            binds=[b for _,b in sequence]
            for j,b in enumerate(binds):
                if b["policy"]=="silent_attached":
                    b["attach_to"]=uid
                symbol=b["semantic"]
                if ((symbol=="σ" and j and binds[j-1]["semantic"]=="d")
                    or (uid in ("p1_10","p2_11") and symbol in ("[","]"))
                    or (uid=="p3_05" and symbol==",")
                    or (uid in ("p1_05","p2_04","p3_07","p4_06") and symbol=="|")):
                    b.update(policy="semantic_paraphrase")
                    b.pop("attach_to",None)
            # In bracket notation the outer differential is written last; its
            # spoken explanation occurs in the earlier outer-integral phrase.
            preceding={"p1_13":"p1_12","p2_10":"p2_09","p3_12":"p3_10"}
            if uid in preceding:
                idx=max(i for i,b in enumerate(binds) if b["semantic"]=="d")
                for trailing in binds[idx:idx+2]:
                    trailing.update(policy="semantic_paraphrase",semantic_utterance_id=preceding[uid])
            s=segments[uid]
            yield utterance(page,uid,s["source_text"],s["spoken_text"],audio[uid]["text"],binds,
                            list(dict.fromkeys(b["element_id"] for b in binds)),round(1000*s["pause_after_s"]))
        if at!=len(objects):
            raise ValueError("页面有未分配的对象")

def probe_utterances(page,ref):
    clips={c["id"]:c for c in ref["stroke_probe"]["clips"]}
    for e,uid in zip(page["elements"],PROBE_IDS):
        c=clips[uid]
        bindings=[]
        at=0
        for symbol,b in bindings_for(e,uid):
            if uid in ("probe_fx","probe_prime") and symbol not in SILENT:
                word={"'":"撇"}.get(symbol,symbol)
                start=c["spoken_text"].index(word,at)
                at=start+len(word)
                b.update(policy="word_anchor",spoken_span=[start,at],anchor_text=word)
            bindings.append(b)
        yield utterance(page,uid,e["source_tex"],c["spoken_text"],c["text"],bindings,[e["id"]])


def course_aliases(root,profile,letters=None):
    """Explicit profile path takes precedence over the project course dictionary."""
    from .math_reading import LETTERS
    letters=LETTERS if letters is None else letters
    file=root/"narration"/"pronunciation.json" if profile==PROFILE else Path(profile)
    if profile==PROFILE and not file.exists():
        return dict(letters)
    data=read(file)
    if set(data)!={"aliases"} or not isinstance(data["aliases"],dict):
        raise ValueError("读法词典需要 aliases 对象")
    aliases=data["aliases"]
    if set(aliases)-set(letters) or any(not isinstance(v,str) or not v.strip() for v in aliases.values()):
        raise ValueError("课程希腊字母别名必须是已支持符号和非空读法")
    return letters|aliases


def apply_reviewed_aliases(u,aliases):
    # This transcript is the audited reference script. Only math symbols
    # actually bound to this utterance can authorize rewriting its spoken name.
    import re
    from .math_reading import LETTERS
    glyphs={b["semantic"] for b in u["bindings"]}
    original = LETTERS | {"φ":"斐","ϕ":"斐","ψ":"普赛","π":"派","σ":"西格玛"}
    replacements={original[g]:aliases[g] for g in glyphs if g in original and g in aliases and aliases[g]!=original[g]}
    if replacements:
        pattern=re.compile("|".join(map(re.escape,sorted(replacements,key=len,reverse=True))))
        for field in ("spoken_text","tts_text","subtitle_text"):
            u[field]=pattern.sub(lambda m:replacements[m.group()],u[field])


def plan(project,reference=None,profile=PROFILE):
    from .math_reading import COURSE_ALIASES, LETTERS, greek_aliases
    root,config,pages=read_project(project)
    snapshot=root/"narration"/"term-library"
    folder=snapshot.resolve(strict=True) if snapshot.exists() or snapshot.is_symlink() else None
    letters=greek_aliases(folder/"greek-letters.json") if folder else LETTERS
    aliases=course_aliases(root,profile,letters)
    validate_project(root/"project.yaml",ready=True)
    if config["settings"].get("mode")=="phase_c" and any(not e.get("strokes") for p in pages for e in p["elements"]):
        from .pipeline import prepare_vectors
        prepare_vectors(root/"project.yaml")
        root,config,pages=read_project(root)
    key=hashlib.sha256(json.dumps([config,pages],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    ref=None
    if reference:
        path=Path(reference)
        if path.is_dir():
            path=path/"数学配音样例_口语与时间轴.json"
        ref=read(path)
    sample_ids=[p.get("sample_index") for p in pages]
    if ref and all(i in (1,2,3,4) for i in sample_ids) and len(set(sample_ids))==len(pages):
        # Pair the reviewed dataset only with its known math source, then verify
        # every glyph in the concrete stroke sequence independently.
        from .math_audit import reference_check, CATALOG
        catalog=read(CATALOG)
        for page in pages:
            authoritative=next(v for v in catalog.values() if v["sample_index"]==page["sample_index"])
            _,errors=reference_check(page,authoritative)
            if errors:
                raise ValueError(f"样例数学真值不一致：{errors}")
        utterances=list(reviewed_pages(pages,ref))
        for u in utterances:
            apply_reviewed_aliases(u,aliases)
    elif ref and len(pages)==1 and [e.get("source_tex") for e in pages[0]["elements"]]==PROBE_TEX:
        utterances=list(probe_utterances(pages[0],ref))
    else:
        active=COURSE_ALIASES.set(aliases)
        try:
            utterances=list(generic_utterances(pages))
        finally:
            COURSE_ALIASES.reset(active)
    overrides=root/"narration"/"overrides.json"
    if overrides.exists():
        updates=read(overrides)
        unknown=set(updates)-{u["id"] for u in utterances}
        if unknown:
            raise ValueError(f"读法覆盖引用未知短语 {sorted(unknown)}")
        for u in utterances:
            change=updates.get(u["id"],{})
            if set(change)-{"spoken_text","tts_text","subtitle_text","anchors"}:
                raise ValueError("读法覆盖只能调整口语、供应商文本、字幕或锚点")
            if "spoken_text" in change:
                u.update(spoken_text=change["spoken_text"],tts_text=change["spoken_text"],subtitle_text=change["spoken_text"].rstrip("。"))
                last=0
                for b in u["bindings"]:
                    if b["policy"]=="word_anchor":
                        word=change.get("anchors",{}).get(b["object_ids"][0],b["anchor_text"])
                        start=u["spoken_text"].find(word,last)
                        if not word or start<0:
                            raise ValueError("修改读法后需显式提供该对象的新锚词")
                        last=start+len(word)
                        b.update(anchor_text=word,spoken_span=[start,last])
            for k in ("tts_text","subtitle_text"):
                if k in change:
                    u[k]=change[k]
            if change.get("spoken_text"):
                u.pop("needs_reading_review",None)
            if not all(isinstance(u[k],str) and u[k].strip() for k in ("tts_text","spoken_text")):
                raise ValueError("口语和 TTS 文本不能为空")
    from .math_lexicon import apply_lexicon
    dictionary_version=apply_lexicon(utterances,folder)
    from .reading_retrieval import enable_reading_retrieval
    enable_reading_retrieval(utterances)
    result=dict(pronunciation_lexicon_version=dictionary_version, schema_version="1.0",board_revision=key,mode="read_only",
                reading_profile=PROFILE,default_provider="doubao",utterances=utterances)
    if aliases!=letters:
        result["pronunciation_aliases"]=aliases
    check_schema("narration_plan",result)
    save(root/"narration"/"plan.json",result)
    return result


def generic_utterances(pages):
    from .math_reading import read_math
    import re
    for page in pages:
        for e in sorted(page["elements"],key=lambda row:row["reading_order"]):
            if not e.get("content","").strip():
                continue
            uid=f"{page['page_id']}_{e['id']}"
            binds=[b for _,b in bindings_for(e,uid)]
            issue=None
            try:
                if e.get("type")=="math":
                    spoken=read_math(e.get("source_tex") or e["content"],e.get("speech_semantics"))
                elif e.get("inline_runs"):
                    spoken="".join(read_math(run["source_tex"]) if run["kind"]=="math" else run["text"]
                                   for run in e["inline_runs"])
                elif re.fullmatch(r"(?:[fgF]['′]*\(.+\)|[0-9]+/[0-9]+)",e["content"].strip()):
                    spoken=read_math(e["content"].strip())
                else:
                    # Ingested Markdown and plain text retain inline TeX delimiters.
                    chunks=re.split(r"(\$[^$\n]+\$|\\\(.+?\\\))",e["content"])
                    spoken="".join(read_math(c) if c.startswith(("$",r"\(")) else c for c in chunks)
                spoken=spoken.strip()
                if not spoken.endswith(("。","！","？")):
                    spoken+="。"
            except ValueError as err:
                spoken=""
                issue=str(err)
            u=utterance(page,uid,e["content"],spoken,spoken,binds,[e["id"]])
            if not issue and e.get("source_tex") in ("f(x)", "f'(x)", "f′(x)"):
                offset=0
                for b in binds:
                    if b["policy"]=="silent_attached":
                        continue
                    token={"'":"撇","′":"撇"}.get(b["semantic"], b["semantic"])
                    begin=spoken.index(token,offset)
                    offset=begin+len(token)
                    b.update(policy="word_anchor",anchor_text=token,spoken_span=[begin,offset])
            if issue:
                u["needs_reading_review"]=issue
            yield u
