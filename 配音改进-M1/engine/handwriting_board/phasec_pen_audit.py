"""Compare the decoded brown cursor with independent arclength samples of the pilot IR."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

import numpy as np

from .storage import read, save

POSITION_TOLERANCE = 2.0


def point_at_distance(points, fraction):
    segments = np.diff(points, axis=0)
    lengths = np.hypot(segments[:,0],segments[:,1])
    positive = lengths>0
    bases = points[:-1][positive]
    segments, lengths = segments[positive], lengths[positive]
    if not len(lengths):
        raise ValueError("轨迹为空")
    ends = np.cumsum(lengths)
    distance = fraction*ends[-1]
    index = min(int(ends.searchsorted(distance)),len(ends)-1)
    start = ends[index]-lengths[index]
    return bases[index] + segments[index]*((distance-start)/lengths[index])


def detected_pen(frame):
    # Search the entire frame, without a positional prior. The writing is navy,
    # the background is neutral, and the red-dominant pen is RGB #ae6536.
    r,g,b = frame.transpose(2,0,1)
    candidate = (r>100)&(r<225)&(g>42)&(g<160)&(b<125)
    y,x = np.nonzero(candidate)
    if not len(y):
        return None
    colors = frame[y,x].astype(np.int16)
    chosen = ((colors[:,0]-colors[:,1])>33)&((colors[:,1]-colors[:,2])>12)
    yy,xx = y[chosen],x[chosen]
    if len(xx)<6 or len(xx)>115 or np.ptp(xx)>13 or np.ptp(yy)>13:
        return None
    return np.array([xx.mean(),yy.mean()])


def sample_slots(a,b):
    n = b-a
    if n<2:
        raise ValueError("笔画区间未含中间帧")
    return sorted({max(1,min(n-1,round(n*q))) for q in (.18,.5,.82)})


def decode_selected(video, indices, width, height):
    ffmpeg = os.getenv("FFMPEG","ffmpeg")
    select = "select=" + "+".join(f"eq(n\\,{frame})" for frame in indices)
    cmd = [ffmpeg,"-nostdin","-loglevel","error","-i",str(video),"-map","0:v:0",
           "-vf",select,"-fps_mode","vfr","-pix_fmt","rgb24","-threads","1",
           "-f","rawvideo","pipe:1"]
    size = width*height*3
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as proc:
        try:
            for index in indices:
                raw = proc.stdout.read(size)
                if len(raw)!=size:
                    raise ValueError(f"未能完整解码帧 {index}")
                yield index,np.frombuffer(raw,np.uint8).reshape(height,width,3)
            if proc.stdout.read(1) or proc.wait():
                raise ValueError("解码输出与抽样帧数不符")
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.stdout.close()


def direction_check(samples):
    """Compare measured progress with chronological chords of the expected arc.

    Test only displacements longer than the two endpoint uncertainty radii.
    For loops the chord is recomputed between each pair; a global projection
    could otherwise misidentify the crossing as a backwards jump.
    """
    checked = 0
    ordered = [s for s in samples if s["observed_px"] is not None]
    for i,a in enumerate(ordered):
        for b in ordered[i+1:]:
            predicted = np.subtract(b["expected_px"],a["expected_px"])
            length = np.linalg.norm(predicted)
            if length<=2*POSITION_TOLERANCE:
                continue
            actual = np.subtract(b["observed_px"],a["observed_px"])
            checked += 1
            if float(actual@predicted)<=0:
                return "reversed",checked
    return ("forward" if checked else "below_resolution"),checked


def audit(project,quality="final"):
    root=Path(project).resolve()
    if root.is_file():
        root=root.parent
    cfg=read(root/"project.yaml")
    ledger=read(root/"logs"/f"timeline-{quality}.json")
    if len(cfg["pages"])!=1 or len(cfg["groups"])!=1 or not cfg["settings"].get("pen"):
        raise ValueError("检查目标须为启用笔尖的单页验证短片")
    page=read(root/cfg["pages"][0])
    if page.get("phase_c_role")!="pilot":
        raise ValueError("请选择逐笔验证工程")
    folder="video" if quality=="final" else "preview"
    video=root/folder/cfg["groups"][0]["filename"]
    probe=json.loads(subprocess.check_output([os.getenv("FFPROBE","ffprobe"),"-v","error",
            "-select_streams","v:0","-show_entries","stream=width,height","-of","json",str(video)]))
    width,height=(probe["streams"][0][k] for k in ("width","height"))
    canvas=np.array([page["canvas"]["width"],page["canvas"]["height"]])
    viewport=np.rint(canvas*min(np.array([width,height])*.96/canvas)).astype(int)
    offset=(np.array([width,height])-viewport)//2
    elements={e["id"]:e for e in page["elements"]}
    targets={}
    records=[]
    errors=[]
    for event in ledger["pages"][0]["elements"]:
        element=elements[event["id"]]
        by_id={s["id"]:s for s in element["strokes"]}
        scheduled=event["stroke_schedule"]
        if len(scheduled)!=len(by_id) or {slot["id"] for slot in scheduled}!=set(by_id):
            raise ValueError("时间轴与 IR 的笔画集合不符")
        for slot in scheduled:
            stroke=by_id[slot["id"]]
            points=offset+np.asarray(stroke["points"])*viewport/canvas
            start,end=slot["start_frame"],slot["end_frame"]
            checks=[]
            row={"id":slot["id"],"semantic":slot["semantic"],"source":slot["source"],
                 "start_frame":start,"end_frame_exclusive":end,"samples":checks}
            records.append(row)
            for k in sample_slots(start,end):
                index=start+k-1
                if index in targets:
                    raise ValueError("不同笔画的时间段重叠")
                expectation=point_at_distance(points,k/(end-start))
                sample={"frame":index,"fraction":round(k/(end-start),6),
                        "expected_px":np.round(expectation,3).tolist(),"observed_px":None}
                targets[index]=sample
                checks.append(sample)
    if len(records)!=65:
        raise ValueError(f"试片需要 65 笔，实际 {len(records)}")
    blanks = {0,ledger["pages"][0]["frames"]-1}
    detected_errors=[]
    for i,frame in decode_selected(video,sorted(set(targets)|blanks),width,height):
        obs=detected_pen(frame)
        if i in blanks:
            if obs is not None:
                errors.append(f"停笔帧 {i} 出现笔尖")
            continue
        sample=targets[i]
        if obs is None:
            errors.append(f"帧 {i} 未找到唯一笔尖")
            continue
        sample["observed_px"]=np.round(obs,3).tolist()
        error=float(np.linalg.norm(obs-sample["expected_px"]))
        sample["error_px"]=round(error,3)
        detected_errors.append(error)
        if error>POSITION_TOLERANCE:
            errors.append(f"帧 {i} 笔尖偏差 {error:.2f} 像素")
    for row in records:
        row["direction"],row["direction_pairs_checked"]=direction_check(row["samples"])
        if row["direction"]=="reversed":
            errors.append(f"{row['id']} 的解码笔尖移动方向相反")
    report={"passed":not errors,"errors":errors,"video":str(video.relative_to(root)),"quality":quality,
            "sha256":hashlib.sha256(video.read_bytes()).hexdigest(),"checked_strokes":len(records),
            "sampled_motion_frames":len(targets),"checked_blank_frames":sorted(blanks),
            "observed_motion_frames":len(detected_errors),"tolerance_px":POSITION_TOLERANCE,
            "max_error_px":round(max(detected_errors),3) if detected_errors else None,
            "mean_error_px":round(float(np.mean(detected_errors)),3) if detected_errors else None,
            "forward_strokes":sum(r["direction"]=="forward" for r in records),
            "below_resolution_strokes":sum(r["direction"]=="below_resolution" for r in records),
            "strokes":records}
    out=root/"qa"/("pen-check.json" if quality=="final" else "pen-check-preview.json")
    save(out,report)
    return report


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project",type=Path)
    cli.add_argument("--quality",choices=["final","preview"],default="final")
    args=cli.parse_args()
    result=audit(args.project,args.quality)
    print(json.dumps({k:v for k,v in result.items() if k!="strokes"},ensure_ascii=False))
    raise SystemExit(int(not result["passed"]))
