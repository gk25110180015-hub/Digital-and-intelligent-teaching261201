"""Independent decode and source-based visual and semantic checks."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess

import numpy as np
from PIL import Image, ImageDraw

from .render import ffmpeg, frame_size, load, read_project, save_json
from .render_page import PageFrame, draw_stroke, ink_color, raster_asset, vector_strokes


def decode(path, index, fps, size):
    command = [ffmpeg(), "-v", "error", "-nostdin", "-ss", f"{index/fps:.8f}",
               "-i", str(path), "-an", "-sn", "-frames:v", "1", "-threads", "1",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    data = subprocess.check_output(command)
    if len(data) != size[0]*size[1]*3:
        raise ValueError(f"帧 {index} 无法按预期尺寸解码")
    return np.frombuffer(data, np.uint8).reshape(size[1],size[0],3)


def contact_sheet(root, groups, timelines, folder, size):
    from .render_page import LANCZOS
    rows = []
    for g in groups:
        position = 0
        for idx in g["pages"]:
            p = timelines[idx]
            samples = [0, p["hold_start"]//2, p["frames"]-1]
            thumbs = [Image.fromarray(decode(folder/g["filename"],position+k,p["fps"],size))
                      .resize((384,216),LANCZOS) for k in samples]
            rows.append((idx, thumbs))
            position += p["frames"]
    tiled = Image.new("RGB",(3*392+8, len(rows)*250+8),"#e4e8ed")
    draw = ImageDraw.Draw(tiled)
    for j,(idx, row) in enumerate(rows):
        opening = "Opening" if any(e.get("display_on_entry") for e in timelines[idx]["elements"]) else "Blank"
        for i,(label,thumb) in enumerate(zip((opening,"Writing","Complete"),row)):
            x,y = 8+392*i, 8+250*j
            draw.text((x+2,y),f"Page {idx+1}  /  {label}", fill="#162c44")
            tiled.paste(thumb,(x,y+23))
    (root/"preview").mkdir(exist_ok=True)
    tiled.save(root/"preview"/"contact_sheet.png")


def difference(a,b):
    return np.abs(a.astype(np.int16)-b.astype(np.int16))


def similarity(observed, target, blank):
    delta = difference(observed,target)
    ink = difference(target,blank).max(axis=2)>43
    recovered = difference(observed,blank).max(axis=2)>19
    recall = float(recovered[ink].mean()) if ink.any() else 1.
    return {"mae":round(float(delta.mean()),3),"ink_pixels":int(ink.sum()),
            "ink_recall":round(recall,5),
            "ink_mae":round(float(delta[ink].mean()),3) if ink.any() else 0.}


def static_reference(frame, elements=None):
    from .render_page import complete_phasec_stroke
    if elements is None and frame.reference is not None:
        return frame.reference
    canvas = Image.fromarray(frame.blank)
    for el in sorted(frame.page["elements"] if elements is None else elements,key=lambda e:e["reading_order"]):
        if el.get("asset_path") and el["type"]=="image":
            bounds = frame.box(el["bbox"])
            patch = raster_asset(frame, el, np.asarray(canvas.crop(bounds)))
            canvas.paste(Image.fromarray(patch), bounds[:2])
            continue
        phase_c = frame.phase_c or el.get("style",{}).get("writing_mode")=="phase_c"
        item = dict(el,style=dict(el.get("style",{}),writing_mode="phase_c")) if phase_c else el
        for s in vector_strokes(item):
            if phase_c:
                complete_phasec_stroke(canvas,s,frame,el.get("style",{}).get("phasec_pen"))
                continue
            points = [frame.point(p) for p in s["points"]]
            draw_stroke(canvas,points,ink_color(s,frame),max(1,round(frame.scale*s["width"])))
    return np.asarray(canvas)


def probe_video(path,expected_frames,fps,size,errors):
    cmd = [os.getenv("FFPROBE","ffprobe"),"-v","error","-show_streams","-show_format",
           "-of","json",str(path)]
    result = json.loads(subprocess.check_output(cmd))
    streams = result["streams"]
    if len(streams)!=1 or streams[0]["codec_type"]!="video":
        raise ValueError("预期仅有一个无声视频流")
    stream = streams[0]
    info = {k:stream.get(k) for k in ("width","height","codec_name","pix_fmt","r_frame_rate",
                                        "avg_frame_rate","nb_frames","duration")}
    if (info["width"],info["height"])!=size or info["codec_name"]!="h264" or info["pix_fmt"]!="yuv420p":
        errors.append("编码、像素格式或尺寸不匹配")
    if Fraction(info["r_frame_rate"])!=fps or int(info["nb_frames"])!=expected_frames:
        errors.append("帧率或总帧数不匹配")
    if abs(float(info["duration"])-expected_frames/fps)>1.1/fps:
        errors.append("视频时长与时间轴不符")
    subprocess.run([ffmpeg(),"-v","error","-xerror","-nostdin","-threads","3",
                    "-i",str(path),"-an","-f","null","-"], check=True, capture_output=True)
    return info


def source_manifest(root,page,errors):
    if not page.get("sample_index"):
        return None
    catalogue = json.loads(Path(__file__).with_name("sample_integrals.json").read_text(encoding="utf8"))
    digest = sha256((root/page["source_file"]).read_bytes()).hexdigest()
    entry = catalogue.get(digest)
    if not entry or entry["sample_index"]!=page["sample_index"]:
        errors.append("输入图片与样例清单指纹不符")
        return None
    reference = [row["content"] for row in entry["blocks"]]
    ir = [e["content"] for e in sorted(page["elements"],key=lambda e:e["reading_order"])]
    if ir!=reference:
        errors.append("IR 转写或阅读顺序与经核对的原图清单不符")
    result = bool(re.search(r"52\s*(?:\}\s*\{|/)\s*15"," ".join(ir)))
    if page["sample_index"]==3 and not result:
        errors.append("例题结果 52/15 缺失")
    return {"sha256":digest,"manifest_blocks":len(reference),"result_52_over_15":result}


def validate_phasec_schedule(element,event,settings,errors):
    item = dict(element,style=dict(element.get("style",{}),writing_mode="phase_c"))
    strokes = vector_strokes(item)
    schedule = event.get("stroke_schedule",[])
    if element.get("style",{}).get("display_on_entry"):
        if (event.get("display_on_entry") is not True or event.get("stroke_schedule") != [] or
                event.get("start_frame") != 0 or event.get("end_frame") != 0 or
                event.get("stroke_count") != len(strokes) or not strokes):
            errors.append(f"{element['id']} 的入场静态笔迹与时间轴不符")
        return
    if event.get("display_on_entry"):
        errors.append(f"{element['id']} 的书写被标记为入场静态笔迹")
    clock = event.get("start_frame")
    if len(strokes)!=len(schedule):
        errors.append(f"{element['id']} 的笔画数量与时间轴不符")
    brisk = element.get("type")=="text" and element.get("style",{}).get("phasec_pace")=="brisk_text"
    minimum = settings.get("phase_c_min_stroke_frames",2 if brisk else 3)
    for stroke, rec in zip(strokes,schedule):
        if rec["start_frame"]!=clock or rec["end_frame"]-rec["start_frame"]<minimum:
            errors.append(f"{stroke['id']} 的帧区间缺失或重叠")
        if any(rec.get(k)!=stroke.get(k) for k in ("id","source","semantic","object_id","source_stroke_index")):
            errors.append(f"{stroke['id']} 的时间轴记录与 IR 不符")
        clock = rec["end_frame"]
    if clock!=event.get("end_frame"):
        errors.append(f"{element['id']} 的时间轴未连续结束")


def visual_page(root, source, page, timeline, start, settings, size, errors, warnings):
    frame = PageFrame(page,root,size,settings)
    target = static_reference(frame)
    fps = int(settings.get("fps",25))
    first = decode(source,start,fps,size)
    last = decode(source,start+timeline["frames"]-1,fps,size)
    held = decode(source,start+timeline["hold_start"],fps,size)
    entry = [e for e in page["elements"] if frame.phase_c and e.get("style",{}).get("display_on_entry")]
    opening = static_reference(frame,entry) if entry else frame.blank
    opening_delta = difference(first,opening)
    blank_error = float(opening_delta.mean())
    hold_error = float(difference(last,held).mean())
    endpoint = similarity(last,target,frame.blank)
    if entry:
        # Compression can shift antialiased edge values. Check background outside
        # those edges at the original blank-page tolerance and each title row in full.
        outside = difference(opening,frame.blank).max(axis=2) == 0
        if blank_error > 1.6 or np.mean((opening_delta.max(axis=2)>38) & outside)>.0002:
            errors.append("入场题面外出现额外内容")
        for el in entry:
            l,t,r,b = frame.box(el["bbox"])
            score = similarity(first[t:b,l:r],opening[t:b,l:r],frame.blank[t:b,l:r])
            if score["ink_recall"]<.97 or score["ink_mae"]>17. or not score["ink_pixels"]:
                errors.append(f"{el['id']} 入场首帧笔迹缺失或错位")
    elif blank_error > 1.6 or np.mean(opening_delta.max(axis=2)>38)>.0002:
        errors.append("页首出现非背景内容")
    if hold_error > .55:
        errors.append("末页停留时画面有变化")
    if (timeline["frames"]-timeline["hold_start"]) < max(1,round(float(settings.get("hold",2))*fps)):
        errors.append("末页停留帧数不足")
    if endpoint["mae"]>3. or endpoint["ink_recall"]<.97 or endpoint["ink_mae"]>17.:
        errors.append("解码末帧与原页或静态矢量图不匹配")
    manifest = source_manifest(root,page,errors)
    boxes, objects, low = [], [], []
    sources = Counter()
    levels = Counter()
    events = {ev["id"]:ev for ev in timeline["elements"]}
    for e in page["elements"]:
        eid = e["id"]
        event = events.get(eid,{})
        if e.get("needs_human_review") or float(e.get("confidence",1))<.85:
            low.append({"id":eid,"reason":e.get("review_reason"),"approved":e.get("human_approved",False)})
            if e.get("needs_human_review") and not e.get("human_approved"):
                errors.append(f"{eid} 存在待确认内容")
        if frame.phase_c:
            validate_phasec_schedule(e,event,settings,errors)
        left,top,right,bottom = frame.box(e["bbox"])
        margin = min(left,top,size[0]-right,size[1]-bottom)
        if margin < min(size)*.015:
            errors.append(f"{eid} 超出视频安全边距")
        overlaps = []
        for name,x0,y0,x1,y1 in boxes:
            area = max(0,min(right,x1)-max(left,x0))*max(0,min(bottom,y1)-max(top,y0))
            if area/max(1,min((right-left)*(bottom-top),(x1-x0)*(y1-y0)))>.10:
                overlaps.append(name)
        if overlaps and not frame.page.get("source_image") and not e.get("allow_overlap"):
            errors.append(f"{eid} 与 {overlaps} 的区域相交")
        boxes.append((eid,left,top,right,bottom))
        element_levels = Counter(event.get("stroke_levels", {}))
        for rec in event.get("provenance",[]):
            element_levels[rec.get("animation_level","page_reveal")] += 1
            sources[rec.get("source","unknown")] += 1
        levels.update(element_levels)
        sources.update(event.get("stroke_sources",{}))
        roi = np.s_[top:bottom,left:right]
        score = similarity(last[roi],target[roi],frame.blank[roi])
        tex = e.get("source_tex") or ""
        if e.get("type")=="math" and event.get("source_tex")!=e.get("source_tex"):
            errors.append(f"{eid} 公式与生成视频时的公式不同")
        if event.get("content")!=e.get("content") and e.get("content"):
            errors.append(f"{eid} 内容与渲染记录不同")
        if score["ink_recall"]<.94 or score["ink_mae"]>19.:
            errors.append(f"{eid} 完成帧笔迹缺失或错位")
        objects.append({"id":eid,"content":e.get("content"),"tex":tex or None,
                        "math_tokens":re.findall(r"\\[A-Za-z]+|\d+|[a-zA-Z_^=<>]",tex),
                        "actual_level":event.get("animation_level"),"motion_levels":dict(element_levels),"overlaps":overlaps,
                        "pixel_comparison":score})
    if "source-remainder" in events:
        levels["page_reveal"] += 1
        sources["residual_source_pixels"] += 1
    return {"page_id":page.get("page_id"),"source_file":page.get("source_file"),"start_frame":start,
            **({"opening_mae":round(blank_error,3),"display_on_entry":[e["id"] for e in entry]}
               if entry else {"blank_mae":round(blank_error,3)}),"hold_mae":round(hold_error,3),
            "hold_seconds":(timeline["frames"]-timeline["hold_start"])/fps,
            "final_frame":endpoint,"verified_sample":manifest,"low_confidence":low,
            "motion_sources":dict(sources),"motion_levels":dict(levels),"elements":objects}


def qa(project_path,quality="final"):
    root, project, pages = read_project(project_path)
    if quality not in ("preview","final"):
        raise ValueError("未知视频质量")
    phase_c = project.get("settings",{}).get("mode")=="phase_c"
    stem = "report-preview" if quality=="preview" else "report"
    videos = "preview" if quality=="preview" else "video"
    directory = root/"qa"
    directory.mkdir(exist_ok=True)
    report = {"passed":False,"errors":[],"warnings":[],"videos":[],
              "reference":"逐页核对解码帧。样例同时核对原图 SHA256、逐项转写、公式 token 和原图像素。"}
    if phase_c:
        report["reference"]="用解码帧核对静态笔画合成、页首、停留和内容清单。截图提供原文与布局坐标。"
    errors = report["errors"]
    try:
        ledger = load(root/"logs"/f"timeline-{quality}.json")
        fps = int(project.get("settings",{}).get("fps",25))
        size = frame_size(quality)
        if len(ledger["groups"])!=len(project["groups"]):
            errors.append("视频数与项目配置不符")
        for group, recorded in zip(project["groups"],ledger["groups"]):
            filename = group["filename"]
            clip = root/videos/filename
            issues, reviews = [], []
            video = {"file":videos+"/"+filename, "errors":issues, "pages":reviews}
            report["videos"].append(video)
            try:
                if group["pages"]!=recorded["pages"] or filename!=recorded["filename"]:
                    issues.append("分组或文件名与渲染记录不符")
                expected = sum(ledger["pages"][i]["frames"] for i in group["pages"])
                video["probe"] = probe_video(clip,expected,fps,size,issues)
                start = 0
                for i in group["pages"]:
                    timeline = ledger["pages"][i]
                    issues_here = []
                    reviews.append(visual_page(root,clip,pages[i],timeline,start,project.get("settings",{}),
                                               size,issues_here,report["warnings"]))
                    issues.extend(f"第 {i+1} 页 {msg}" for msg in issues_here)
                    start += timeline["frames"]
            except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
                issues.append(str(exc))
            errors.extend(f"{filename} · {s}" for s in issues)
        if not errors:
            contact_sheet(root,ledger["groups"],ledger["pages"],root/videos,size)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        errors.append(str(exc))
    report["passed"] = not errors
    save_json(directory/(stem+".json"),report)
    lines = ["# 数学板书视频质量检查","", "结果为 **"+("通过" if report["passed"] else "失败")+"**。","",
             report["reference"],"",
             ("汉字每笔按配对中线渐显上游笔画外形；数学符号按教学模板和公式语法树调度。"
              if phase_c else "截图中的 stroke_template 用已注册路径控制原图笔迹的出现。component_reveal 和剩余像素属于显现。glyph_outline 记录字体外轮廓。"),"",
             "| 成品 | 编码 | 分辨率 | 帧率 | 时长（秒） |",
             "|---|---|---:|---:|---:|"]
    for video in report["videos"]:
        p = video.get("probe",{})
        lines.append(f"| {video['file']} | {p.get('codec_name','—')} | {p.get('width','—')} × {p.get('height','—')} | {p.get('r_frame_rate','—')} | {p.get('duration','—')} |")
    for video in report["videos"]:
        lines += ["","## "+video["file"],""]
        for page in video["pages"]:
            final = page["final_frame"]
            lines.append(f"- {page['page_id']} 核对 {len(page['elements'])} 个元素，笔迹像素召回率 {final['ink_recall']:.2%}，整页平均像素误差 {final['mae']:.2f}，末页停留 {page['hold_seconds']:.2f} 秒。")
            lines.append(f"  按轨迹或显现单元计数，动画等级为 {', '.join(f'{k} ({v})' for k,v in page['motion_levels'].items())}。")
            lines.append(f"  轨迹与显现来源为 {', '.join(f'{k} ({v})' for k,v in page['motion_sources'].items())}。")
            if page.get("display_on_entry"):
                lines.append(f"  页首完整显示 {', '.join(page['display_on_entry'])}，已核对题面与背景。")
            for low in page["low_confidence"]:
                lines.append(f"  {low['id']} 低置信度，确认状态为 {low['approved']}。")
    if errors:
        lines += ["","## 待修复项目",""] + ["- "+issue for issue in errors]
        lines += ["","对照对应页面的 IR、原始输入和编码日志修正后，重新渲染并运行 qa。"]
    lines += ["","完整的分区笔迹指标、上下限与分数等公式 token 见同目录 report.json。"]
    (directory/(stem+".md")).write_text("\n".join(lines)+"\n",encoding="utf8")
    return report
