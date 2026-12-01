"""Verify Phase C IR against upstream strokes and decoded video against librsvg."""
import argparse
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from itertools import groupby
import os
from pathlib import Path
import subprocess
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import binary_dilation

from .phasec_ink import TEACHING_EDGE_UNITS
from .qa import decode
from .render import frame_size, read_project
from .render_page import PageFrame
from .storage import read, save

DATA = Path(os.environ.get("PHASEC_HANZI_DIR",Path(__file__).with_name("phasec_data")))
HANZI = "makemeahanzi/graphics.txt"


def require(ok, message):
    if not ok:
        raise ValueError(message)


@lru_cache(maxsize=512)
def original(char):
    path = DATA/(char+".json")
    require(sha256(path.read_bytes()).hexdigest()==index()["records"][char]["sha256"],
            f"字形文件与数据索引不一致 {char}")
    return read(path)


@lru_cache(maxsize=1)
def index():
    return read(DATA/"manifest.json")


def verify_object(strokes):
    first = strokes[0]
    if first["source"] != HANZI:
        require(all(s["source"] in ("designed_symbol_template","parametric_geometry") for s in strokes),
                f"缺少 Phase C 路径 {first['object_id']}")
        return
    char = first["semantic"]
    rec = original(char)
    require(len(strokes)==len(rec["strokes"]), f"{char} 笔画数量不符")
    for i,s in enumerate(strokes):
        require(s["source_stroke_index"]==i and s["outline_svg"]==rec["strokes"][i], f"{char} 第 {i+1} 笔与原始轮廓不符")
        a,b,c,d,e,f = s["outline_transform"]
        points=np.asarray(rec["medians"][i])@np.array([[a,b],[c,d]])+[e,f]
        require(points.shape==np.shape(s["points"]) and np.allclose(points,s["points"],rtol=0,atol=.006),
                f"{char} 第 {i+1} 笔方向或笔尖路径不符")


def reference(strokes,page,size):
    """Independently rasterize the original curve strings at target resolution."""
    w,h=page["canvas"]["width"],page["canvas"]["height"]
    factor=min(.96*size[0]/w,.96*size[1]/h)
    bw,bh=round(w*factor),round(h*factor)
    off=[(sz-b)//2 for sz,b in zip(size,(bw,bh))]
    svg=ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width=str(size[0]),height=str(size[1]))
    g=ET.SubElement(svg,"g",transform=f"translate({off[0]} {off[1]}) scale({bw/w} {bh/h})")
    teaching_ids = {s["id"] for e in page["elements"] if e.get("style",{}).get("phasec_pen")=="teaching"
                    for s in e["strokes"] if s["source"]==HANZI}
    for s in strokes:
        if s["source"]==HANZI:
            raw=original(s["semantic"])["strokes"][s["source_stroke_index"]]
            attrs = {}
            if s["id"] in teaching_ids:
                attrs = {"stroke":"black","stroke-width":str(2*TEACHING_EDGE_UNITS),"stroke-linejoin":"round"}
            ET.SubElement(g,"path",attrs,d=raw,transform="matrix("+" ".join(map(str,s["outline_transform"]))+")")
        else:
            ET.SubElement(g,"polyline",{"fill":"none","stroke":"black","stroke-width":str(s["width"]),
                "stroke-linecap":"round","stroke-linejoin":"round","points":" ".join(f"{x},{y}" for x,y in s["points"])})
    buf=subprocess.check_output(["rsvg-convert"],input=ET.tostring(svg))
    return np.asarray(Image.open(BytesIO(buf)).convert("RGBA"))[:,:,3].copy()


def scores(expected, observed):
    # All distances in decoded video pixels. The one-pixel allowance covers differences
    # in antialiasing between librsvg, the compositor and H.264 chroma resampling.
    e=expected>96
    o=observed
    n=max(1,int(e.sum()))
    missing=int((e & ~binary_dilation(o)).sum())
    extra=int((o & ~binary_dilation(e)).sum())
    return dict(reference_pixels=int(e.sum()),observed_pixels=int(o.sum()),missing=missing,extra=extra,
                tolerant_recall=round(1-missing/n,5),tolerant_precision=round(1-extra/max(1,int(o.sum())),5))


def ink(rgb,blank):
    return (blank.astype(np.int16)-rgb).max(axis=2)>79


def object_strip(crops, path):
    width,height=180,105
    strip=Image.new("RGB",(4*width+12,len(crops)*(height+5)+28),"#f1f3f6")
    draw=ImageDraw.Draw(strip)
    titles=("起笔", "书写中", "完成帧", "原始轮廓／符号模板")
    try:
        filename=subprocess.check_output(["fc-match","-f","%{file}","Noto Sans CJK SC"],text=True)
        font=ImageFont.truetype(filename,14)
    except (OSError,subprocess.SubprocessError):
        titles=("First stroke","During writing","Completed","Upstream / template")
        font=ImageFont.load_default()
    for col,title in enumerate(titles):
        draw.text((8+col*width,5),title,font=font,fill="#244163")
    for row,tiles in enumerate(crops):
        for col,tile in enumerate(tiles):
            im=Image.fromarray(tile)
            im.thumbnail((width-15,height-10),Image.Resampling.LANCZOS)
            x=6+col*width+(width-im.width)//2
            y=26+row*(height+5)+(height-im.height)//2
            strip.paste(im,(x,y))
        draw.text((7,28+row*(height+5)),str(row+1),fill="#526a84")
    strip.save(path)


def audit(project,quality):
    root,config,pages=read_project(project)
    ledger=read(root/"logs"/f"timeline-{quality}.json")
    sizes=frame_size(quality)
    out=root/"qa"
    out.mkdir(exist_ok=True)
    result={"quality":quality,"upstream_commit":index()["commit"],"raw_sha256":index()["graphics_sha256"],
            "method":"Upstream SVG paths rasterized independently by librsvg, checked against H.264 decoded frames.",
            "pages":[],"passed":False,"errors":[]}
    try:
        for group in config["groups"]:
            clip=root/("preview" if quality=="preview" else "video")/group["filename"]
            offset=0
            for pi in group["pages"]:
                page=pages[pi]
                if page.get("sample_index"):
                    from .phasec_project import inline_runs
                    for element in page["elements"]:
                        if element["type"]=="text":
                            require(element.get("inline_runs")==inline_runs(element["content"]),
                                    f"{element['id']} 的行内公式与原文不符")
                timing=ledger["pages"][pi]
                fps=timing["fps"]
                first=decode(clip,offset,fps,sizes)
                last=decode(clip,offset+timing["frames"]-1,fps,sizes)
                events={ev["id"]:ev for ev in timing["elements"]}
                objects=[]
                all_strokes=[]
                entry_strokes=[]
                source_counts=Counter()
                hanzi_sequence=[]
                min_frames=None
                prev_end=0
                for el in sorted(page["elements"],key=lambda el:el["reading_order"]):
                    strokes=el["strokes"]
                    event=events[el["id"]]
                    schedule=event["stroke_schedule"]
                    on_entry = bool(el.get("style",{}).get("display_on_entry"))
                    require(bool(event.get("display_on_entry"))==on_entry,"入场显示标记不符")
                    require(strokes,"笔画形状缺失")
                    source_counts.update(s["source"] for s in strokes)
                    if on_entry:
                        require(schedule==[] and event["start_frame"]==event["end_frame"]==0 and
                                event["stroke_count"]==len(strokes),"入场题干含动画或缺少笔迹")
                        entry_strokes.extend(strokes)
                    else:
                        require(len(schedule)==len(strokes),"笔画记录缺失")
                        require(schedule[0]["start_frame"]>=prev_end,"时间轴交叠")
                        for s,slot in zip(strokes,schedule):
                            frames=slot["end_frame"]-slot["start_frame"]
                            require(s["id"]==slot["id"] and frames>=2 and slot["start_frame"]>=prev_end,"笔画时序错误")
                            prev_end=slot["end_frame"]
                            min_frames=frames if min_frames is None else min(min_frames,frames)
                    start=0
                    for oid,it in groupby(strokes,key=lambda s:s["object_id"]):
                        parts=list(it)
                        verify_object(parts)
                        if parts[0]["source"]==HANZI:
                            hanzi_sequence.append(parts[0]["semantic"])
                        if not on_entry:
                            objects.append((parts,schedule[start:start+len(parts)]))
                        start+=len(parts)
                    all_strokes.extend(strokes)
                expected_chars="".join(c for el in sorted(page["elements"],key=lambda e:e["reading_order"]) for c in el["content"] if "\u3400"<=c<="\u9fff")
                require("".join(hanzi_sequence)==expected_chars,"可见中文序列与转写不一致")
                ref=reference(all_strokes,page,sizes)
                blank = PageFrame(page,root,sizes,config.get("settings",{})).blank if entry_strokes else first
                match=scores(ref,ink(last,blank))
                page_result=dict(page=pi+1,characters=len(hanzi_sequence),strokes=len(all_strokes),
                                 sources=dict(source_counts),min_frames_per_stroke=min_frames,final_mask=match)
                if entry_strokes:
                    opening = scores(reference(entry_strokes,page,sizes),ink(first,blank))
                    page_result.update(opening_mask=opening,entry_strokes=len(entry_strokes),
                                       animated_strokes=len(all_strokes)-len(entry_strokes))
                    require(min(opening["tolerant_recall"],opening["tolerant_precision"])>=.96,
                            f"第 {pi+1} 页首帧与题干独立 SVG 参考图不符 {opening}")
                result["pages"].append(page_result)
                require(min(match["tolerant_recall"],match["tolerant_precision"])>=.96,
                        f"第 {pi+1} 页解码末帧与独立 SVG 参考图差异过大 {match}")
                if page.get("phase_c_role")=="pilot":
                    prior=entry_strokes.copy()
                    rows=[]
                    trace=[]
                    for parts,slots in objects:
                        obj_ref=reference(parts,page,sizes)
                        ys,xs=np.where(obj_ref>32)
                        require(len(xs)>0,"笔画参考为空")
                        x0,x1=max(0,xs.min()-6),min(sizes[0],xs.max()+7)
                        y0,y1=max(0,ys.min()-6),min(sizes[1],ys.max()+7)
                        roi=np.s_[y0:y1,x0:x1]
                        begin=slots[0]["start_frame"]
                        first_step=begin+max(0,(slots[0]["end_frame"]-begin)//4-1)
                        middle=(slots[0]["start_frame"]+slots[-1]["end_frame"]-1)//2
                        times=(first_step,middle,slots[-1]["end_frame"]-1)
                        tiles=[decode(clip,offset+t,fps,sizes)[roi].copy() for t in times]
                        tiles.append(np.repeat((255-obj_ref[roi])[:,:,None],3,axis=2))
                        rows.append(tiles)
                        for j,slot in enumerate(slots):
                            arr=decode(clip,offset+slot["end_frame"]-1,fps,sizes)
                            target=reference(prior+parts[:j+1],page,sizes)[roi]
                            m=scores(target,ink(arr[roi],blank[roi]))
                            trace.append(dict(id=slot["id"],frame=slot["end_frame"]-1,**m))
                            # A pen marker can cover the stroke end on a boundary frame.
                            require(m["missing"]+m["extra"] <= 100+.045*m["reference_pixels"],
                                    f"试片笔画终点帧 {slot['id']} 与上游顺序不匹配 {m}")
                        prior.extend(parts)
                    object_strip(rows,out/"pilot-stroke-review.png")
                    page_result["decoded_stroke_boundaries"]=trace
                offset+=timing["frames"]
        result["passed"]=True
    except (KeyError,ValueError,OSError,subprocess.SubprocessError) as err:
        result["errors"].append(str(err))
    save(out/f"phasec-{quality}.json",result)
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("project",type=Path)
    cli.add_argument("--quality",choices=("preview","final"),required=True)
    args=cli.parse_args()
    report=audit(args.project,args.quality)
    print(report["passed"],report["errors"])
    raise SystemExit(int(not report["passed"]))
