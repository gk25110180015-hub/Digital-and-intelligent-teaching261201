"""Compose raster and vector elements on one frame-counted timeline."""
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import json
import math
import os
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw

from .render_page import (NEAREST, PageFrame, draw_stroke, ink_color,
                          schedule_strokes, stroke_prefix, vector_strokes, raster_asset)


def resolve_project(path):
    path = Path(path).resolve()
    return path / "project.yaml" if path.is_dir() else path


def load(path):
    text = Path(path).read_text(encoding="utf8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        import yaml
        return yaml.safe_load(text)


def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf8",
                                     delete=False) as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
        name = stream.name
    os.replace(name, path)


def read_project(path):
    path = resolve_project(path)
    project = load(path)
    return path.parent, project, [load(path.parent / p) for p in project["pages"]]


def frame_size(quality):
    return {"preview": (1280, 720), "final": (1920, 1080)}[quality]


def ffmpeg():
    return os.getenv("FFMPEG", "ffmpeg")


@contextmanager
def encoder(path, size, fps, log):
    w, h = size
    cmd = [ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
           "-i", "-", "-an", "-vf", "scale=out_color_matrix=bt709", "-c:v", "libx264",
           "-threads", "4", "-preset", "ultrafast", "-crf", "15", "-pix_fmt", "yuv420p",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-movflags", "+faststart", str(path)]
    with log.open("ab") as logfile:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=logfile)
        try:
            yield lambda arr: proc.stdin.write(memoryview(np.ascontiguousarray(arr)).cast("B"))
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError(f"FFmpeg 编码失败，见 {log}")
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        finally:
            proc.stdin.close()


def concat(clips, dest):
    # All segment basenames inside the private cache are generated hex hashes.
    with tempfile.NamedTemporaryFile("w", dir=clips[0].parent, suffix=".txt",
                                     encoding="utf8") as listing, tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        listing.write("".join(f"file '{p.name}'\n" for p in clips))
        listing.flush()
        output = Path(tmp) / "joined.mp4"
        subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-f", "concat", "-safe", "1",
                        "-i", listing.name, "-c", "copy", "-movflags", "+faststart", str(output)], check=True)
        os.replace(output, dest)


def _identity(element):
    return {k: element[k] for k in ("id", "type", "content", "source_tex", "semantic_role",
                                    "confidence", "source_region", "needs_human_review",
                                    "human_approved") if k in element}


def _duration(element, strokes=None):
    if element.get("duration") is not None:
        return float(element["duration"])
    if strokes:
        return sum(max(.014, float(s.get("duration", .1))) for s in strokes)
    n = len(element.get("content") or element.get("source_tex") or "")
    if element.get("semantic_role") == "title":
        return 1.
    return max(.65, min(6., .17*n))


def _raster_progress(page, element, frame, settings):
    x0, y0, x1, y1 = map(int, element["bbox"])
    if settings.get("mode", "auto") in ("page_reveal", "line", "reveal"):
        progress = np.broadcast_to(np.linspace(.002, 1, x1-x0, dtype=np.float32),
                                   (y1-y0, x1-x0))
        provenance = [{"source": "horizontal_pixel_reveal"}]
    else:
        from .source_motion import source_time_map
        progress, provenance = source_time_map(page, element, frame.source)
    progress = np.asarray(progress, dtype=np.float32)
    if progress.shape != (y1-y0, x1-x0) or not np.isfinite(progress).all():
        raise ValueError(f"{element['id']} 的像素时间图无效")
    l, t, r, b = frame.box(element["bbox"])
    resized = np.asarray(Image.fromarray(progress.clip(0., 1.)).resize((r-l, b-t), NEAREST))
    return resized, provenance


def phasec_sequence(active, strokes, frame, target_frames, settings, first_frame, write, element=None, *, frame_budgets=None):
    """Emit every pen movement on a shared integer-frame clock."""
    from .phasec_ink import arrival_map, brisk_frame_budgets, standard_frame_budgets, silhouette
    from .render_page import color_tuple, smooth_centerline
    element = element or {}
    style = element.get("style",{})
    if frame_budgets is None:
        baseline = standard_frame_budgets(element,strokes,target_frames,settings)
        allocations = brisk_frame_budgets(element,strokes,baseline,settings)
    else:
        if len(frame_budgets) != len(strokes) or any(type(n) is not int or n < 2 for n in frame_budgets):
            raise ValueError("Invalid synchronized stroke budgets")
        baseline = allocations = frame_budgets
    canvas = Image.fromarray(active)
    cursor = first_frame
    schedule = []
    for stroke, n, standard in zip(strokes, allocations, baseline):
        points = [frame.point(p) for p in stroke["points"]]
        if stroke.get("source") in ("font_outline","source_pixels") or stroke.get("animation_level")!="stroke_template":
            raise ValueError(f"Phase C 含非笔画对象 {stroke['id']}")
        color = ink_color(stroke,frame)
        mask = None
        if "outline_svg" in stroke:
            (x,y),mask = silhouette(stroke,frame,style.get("phasec_pen"))
            box = (x,y,x+mask.width,y+mask.height)
            arrival = arrival_map(mask,(x,y),points)
            alpha = np.asarray(mask)
        record = {key:stroke[key] for key in ("id","source","semantic","object_id")}
        record.update(start_frame=cursor,end_frame=cursor+n)
        if style.get("phasec_pen")=="teaching" or style.get("phasec_pace")=="brisk_text":
            record["standard_frames"]=standard
        if "source_stroke_index" in stroke:
            record["source_stroke_index"]=stroke["source_stroke_index"]
        schedule.append(record)
        for k in range(1,n+1):
            fraction = k/n
            # Only the completed silhouette is committed to the persistent board.
            current = canvas if k==n else canvas.copy()
            partial = stroke_prefix(points,fraction)
            if mask is None:
                smooth_centerline(current,partial,color,stroke["width"]*frame.scale)
            else:
                visible = mask if k==n else Image.fromarray(np.where(arrival<=fraction,alpha,0).astype(np.uint8))
                current.paste(color_tuple(color),box,visible)
            if settings.get("pen",False):
                if k==n:
                    current = canvas.copy()
                px,py = partial[-1]
                ImageDraw.Draw(current).ellipse((px-3,py-3,px+3,py+3),fill="#ae6536")
            write(np.asarray(current))
        cursor += n
    return np.array(canvas), schedule


def animate_page(root, page, settings, quality, emit):
    frame = PageFrame(page, root, frame_size(quality), settings)
    active = frame.blank.copy()
    fps = int(settings.get("fps", 25))
    speed = float(settings.get("speed", 1))
    if fps < 1 or not math.isfinite(speed) or speed <= 0:
        raise ValueError("帧率和速度必须大于零")
    count = 0
    events = []

    def write(arr, repeats=1):
        nonlocal count
        for _ in range(repeats):
            emit(arr)
        count += repeats

    opening_frames = max(1, round(.22*fps))
    prompt_pause = 0
    for e in sorted(page["elements"], key=lambda el: el["reading_order"]):
        if e.get("needs_human_review") and not e.get("human_approved"):
            raise ValueError(f"{e['id']} 需要确认后才能渲染")
        x0,y0,x1,y1 = map(int, e["bbox"])
        if not (0 <= x0 < x1 <= frame.width and 0 <= y0 < y1 <= frame.height):
            raise ValueError(f"{e['id']} 的元素越界")
        event = _identity(e)
        event["start_frame"] = count
        writing_speed = float(e.get("writing_speed", 1))
        if not math.isfinite(writing_speed) or writing_speed <= 0:
            raise ValueError("元素书写速度必须大于零")
        is_asset = e.get("type") == "image" and e.get("asset_path")
        line_mode = settings.get("mode") == "page_reveal"
        source_pixels = frame.reference is not None and e.get("animation_level") == "page_reveal"
        phase_c = frame.phase_c or e.get("style",{}).get("writing_mode")=="phase_c"
        on_entry = e.get("style", {}).get("display_on_entry") is True
        if on_entry and (not phase_c or count):
            raise ValueError("Only leading Phase C elements may be displayed on page entry")
        if not on_entry and count == 0:
            write(active, opening_frames + prompt_pause)
            event["start_frame"] = count
        if phase_c:
            if is_asset:
                raise ValueError(f"Phase C 无法将未矢量化图片 {e['id']} 作为笔画绘制")
            item = dict(e,style=dict(e.get("style",{}),writing_mode="phase_c"))
            strokes = schedule_strokes(vector_strokes(item))
            if not strokes:
                raise ValueError(f"Phase C 空笔画对象 {e['id']}")
            if on_entry:
                from .render_page import complete_phasec_stroke
                canvas = Image.fromarray(active)
                for stroke in strokes:
                    complete_phasec_stroke(canvas, stroke, frame, item["style"].get("phasec_pen"))
                active = np.array(canvas)
                schedule = []
                event["display_on_entry"] = True
            else:
                target_frames = max(1, round(_duration(e,strokes)*fps/(speed*writing_speed)))
                active, schedule = phasec_sequence(active,strokes,frame,target_frames,settings,count,write,e)
            event.update(animation_level="stroke_template",stroke_levels={"stroke_template":len(strokes)},
                         stroke_count=len(strokes),stroke_schedule=schedule,
                         stroke_sources=dict(Counter(s["source"] for s in strokes)))
        elif is_asset or (line_mode and not source_pixels):
            left, top, right, bottom = frame.box(e["bbox"])
            patch = active[top:bottom,left:right]
            if is_asset:
                target = raster_asset(frame,e,patch)
                source = "embedded_image_reveal"
            else:
                drawing = Image.fromarray(active)
                for stroke in schedule_strokes(vector_strokes(e)):
                    draw_stroke(drawing, [frame.point(q) for q in stroke["points"]],
                                ink_color(stroke,frame),max(1,round(frame.scale*stroke["width"])))
                target = np.asarray(drawing)[top:bottom,left:right]
                source = "typeset_line_reveal"
            n = max(1, round(_duration(e)*fps/(speed*writing_speed)))
            for k in range(1,n+1):
                end = round(patch.shape[1]*k/n)
                patch[:,:end] = target[:,:end]
                write(active)
            event.update(animation_level="page_reveal", provenance=[{"source":source}])
        elif source_pixels:
            times, sources = _raster_progress(page, e, frame, settings)
            left, top, right, bottom = frame.box(e["bbox"])
            patch = active[top:bottom,left:right]
            target = frame.reference[top:bottom,left:right]
            n = max(1, round(_duration(e)*fps/(speed*writing_speed)))
            for k in range(1,n+1):
                np.copyto(patch, target, where=(times <= k/n)[...,None])
                current = None
                if settings.get("pen", False) and k<n:
                    current = next((obj for obj in sources if obj.get("points")
                                    and obj["start_fraction"] <= k/n < obj["end_fraction"]), None)
                if current:
                    portion = (k/n-current["start_fraction"])/(current["end_fraction"]-current["start_fraction"])
                    x, y = frame.point(stroke_prefix(current["points"], portion)[-1])
                    marked = Image.fromarray(active)
                    ImageDraw.Draw(marked).ellipse((x-3,y-3,x+3,y+3), fill="#ae6536")
                    write(np.asarray(marked))
                else:
                    write(active)
            event.update(animation_level="page_reveal", provenance=sources)
        else:
            strokes = schedule_strokes(vector_strokes(e))
            if not strokes and (e.get("content") or e.get("source_tex") or "").strip():
                raise ValueError(f"{e['id']} 缺少可绘制的笔画")
            if not strokes:
                continue
            n = max(1, round(_duration(e, strokes)*fps/(speed*writing_speed)))
            weights = np.cumsum([max(.014, float(s.get("duration", .1))) for s in strokes])
            edges = np.r_[0., weights/weights[-1]]
            mapped = [[frame.point(p) for p in s["points"]] for s in strokes]
            canvas = Image.fromarray(active)
            next_s = 0
            for k in range(1, n+1):
                time = k/n
                while next_s < len(strokes) and edges[next_s+1] <= time:
                    s = strokes[next_s]
                    draw_stroke(canvas, mapped[next_s], ink_color(s, frame),
                                max(1,round(s.get("width", 2)*frame.scale)))
                    next_s += 1
                if next_s == len(strokes):
                    write(np.asarray(canvas))
                else:
                    s = strokes[next_s]
                    fraction = (time - edges[next_s])/(edges[next_s+1]-edges[next_s])
                    partial = stroke_prefix(mapped[next_s], fraction)
                    transient = canvas.copy()
                    draw_stroke(transient, partial, ink_color(s, frame),
                                max(1,round(s.get("width", 2)*frame.scale)))
                    if settings.get("pen", False):
                        x, y = partial[-1]
                        ImageDraw.Draw(transient).ellipse((x-3,y-3,x+3,y+3), fill="#ae6536")
                    write(np.asarray(transient))
            active = np.array(canvas)
            used_levels = Counter(s.get("animation_level", e.get("animation_level")) for s in strokes)
            event.update(animation_level=next(iter(used_levels)) if len(used_levels)==1 else "mixed",
                         stroke_levels=dict(used_levels), stroke_count=len(strokes),
                         stroke_sources=dict(Counter(s["source"] for s in strokes)))
        event["end_frame"] = count
        # Project pause sets the base rhythm; each storyboard row keeps its relative pause.
        pause = float(settings.get("pause", .45)) * float(e.get("pause_after", .45)) / .45
        pause_frames = max(0, round(pause*fps))
        if on_entry:
            # The whole question appears together and uses its last row's pause.
            prompt_pause = pause_frames
        else:
            write(active, pause_frames)
        events.append(event)
    if count == 0:
        write(active, opening_frames + prompt_pause)

    # Restore uncovered source details such as page rules and decorations.
    # Only missing pixels fade in; already complete equations remain stationary.
    if frame.reference is not None and not np.array_equal(active, frame.reference):
        delta = np.any(active != frame.reference, axis=2)
        before, after = active[delta].astype(float), frame.reference[delta]
        start = count
        n = max(1, round(.35*fps))
        for k in range(1,n+1):
            active[delta] = np.rint(before + (after-before)*k/n).astype(np.uint8)
            write(active)
        events.append({"id":"source-remainder","animation_level":"page_reveal",
                       "pixel_count":int(delta.sum()),"start_frame":start,"end_frame":count})
    hold_start = count
    write(active, max(1, round(float(settings.get("hold",2))*fps)))
    return {"frames":count, "hold_start":hold_start, "fps":fps, "elements":events}


def cache_key(page, settings, quality, root):
    digest = sha256(json.dumps([page, settings, quality], ensure_ascii=False,
                               sort_keys=True).encode())
    for name in ("source_image",):
        if page.get(name):
            digest.update((root/page[name]).read_bytes())
    for e in page["elements"]:
        if e.get("asset_path"):
            digest.update((root/e["asset_path"]).read_bytes())
    mod = Path(__file__).parent
    if page.get("sample_index") and settings.get("mode")!="page_reveal":
        registration = mod/"sample_registration.json"
        if registration.is_file():
            digest.update(registration.read_bytes())
        data = Path(os.environ.get("HANZI_DATA_DIR", mod/"hanzi_data"))
        chars = {c for e in page["elements"] for c in e.get("content","") if "\u3400"<=c<="\u9fff"}
        for char in sorted(chars):
            file = data/(char+".json")
            digest.update(char.encode())
            if file.is_file():
                digest.update(file.read_bytes())
    if settings.get("mode") == "phase_c" or any(e.get("style",{}).get("writing_mode")=="phase_c" for e in page["elements"]):
        for dep in ("phasec_ink.py","phasec_symbols.py"):
            digest.update((mod/dep).read_bytes())
        data = Path(os.environ.get("PHASEC_HANZI_DIR", mod/"phasec_data"))
        for char in sorted({c for e in page["elements"] for c in e.get("content","") if "㐀"<=c<="鿿"}):
            path = data/(char+".json")
            if path.is_file():
                digest.update(path.read_bytes())
    for p in sorted([*mod.glob("render*.py"), *mod.glob("vector*.py"), *mod.glob("source_motion*.py")]):
        digest.update(p.read_bytes())
    return digest.hexdigest()


def render(project_path, quality="final"):
    size = frame_size(quality)
    root, project, pages = read_project(project_path)
    settings = project.get("settings", {})
    if settings.get("mode") == "glyph_outline" and any(p.get("source_image") for p in pages):
        raise ValueError("截图/PDF 保真模式由原图像素与注册路径组成。请使用 auto，或提供经校对的 LaTeX/Markdown 进行 glyph_outline 描边。")
    folder = root / ("video" if quality == "final" else "preview")
    logs = root / "logs"
    cache = logs / "page-cache"
    for p in (folder, cache):
        p.mkdir(exist_ok=True, parents=True)
    clips, sheets = [], []
    for page in pages:
        key = cache_key(page, settings, quality, root)
        clip, meta = cache/(key+".mp4"), cache/(key+".json")
        if not (clip.is_file() and meta.is_file()):
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                output = Path(tmp)/"page.mp4"
                with encoder(output, size, int(settings.get("fps",25)),
                             logs/(f"ffmpeg-{quality}.log")) as emit:
                    timeline = animate_page(root, page, settings, quality, emit)
                os.replace(output, clip)
                save_json(meta, timeline)
        sheets.append(load(meta))
        clips.append(clip)
    published = []
    groups = []
    for g in project["groups"]:
        ids = g["pages"]
        dest = folder/g["filename"]
        concat([clips[i] for i in ids], dest)
        published.append(dest)
        groups.append({"filename":g["filename"],"pages":ids,
                       "frames":sum(sheets[i]["frames"] for i in ids)})
    if quality == "preview":
        sequence = [clips[i] for g in groups for i in g["pages"]]
        concat(sequence,folder/"preview.mp4")
    save_json(logs/f"timeline-{quality}.json", {"quality":quality,"groups":groups,"pages":sheets})
    if quality == "preview":
        from .qa import contact_sheet
        contact_sheet(root, groups, sheets, folder, size)
    return published
