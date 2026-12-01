"""Compare encoded narration with the individual PCM clips and Phase C page IR."""
import hashlib
import json
import re
import subprocess
import wave
from fractions import Fraction
from pathlib import Path
import numpy as np
from scipy.ndimage import binary_dilation
from scipy.signal import correlate
from .phasec_audit import ink, reference, scores
from .qa import decode
from .render import frame_size, read_project
from .render_page import PageFrame, schedule_strokes, vector_strokes
from .storage import read, save


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def audio_checks(clip, stream, group, bundle, root, sr, fps):
    pcm = np.frombuffer(subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(clip), "-map", "0:a:0",
        "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]), dtype="<i2")
    size = group["sample_count"]
    check(len(pcm)>=size-1 and abs(float(stream["duration"])-size/sr)<=1/fps,
          f"{clip.name} 音轨长度与时间轴不符")
    expected = np.zeros(size, dtype=np.int16)
    end = 0
    per_phrase = []
    for u in group["utterances"]:
        uid = u["utterance_id"]
        a = bundle[uid]
        pos, count = u["audio_sample_start"], u["audio_sample_count"]
        check(end<=pos and pos+count<=size and count==a["sample_count"], uid+" 样本窗口错误")
        wav = (root / a["audio_path"]).resolve()
        check(wav.is_relative_to(root) and sha(wav)==a["audio_sha256"], uid+" 音频哈希错误")
        with wave.open(str(wav)) as w:
            check((w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getnframes()) ==
                  (sr,1,2,count), uid+" PCM 格式错误")
            src = np.frombuffer(w.readframes(count), dtype="<i2")
        check(np.abs(src.astype(int)).max()<32767 and np.any(src),uid+" 空音频或削波")
        expected[pos:pos+count] = src
        end = pos+count
        # Locate a high-energy section independently in the decoded AAC.
        n = min(count, sr//8)
        energy = np.convolve(np.square(src[::24].astype(float)), np.ones(max(1,n//24)), "valid")
        i = min(count-n, 24*int(np.argmax(energy)))
        template = src[i:i+n].astype(float)
        left = max(0, pos+i-sr//5)
        right = min(len(pcm), pos+i+n+sr//5)
        cross = correlate(pcm[left:right].astype(float), template, mode="valid", method="fft")
        lag = left+int(np.argmax(cross))-(pos+i)
        rendered = pcm[pos:pos+count].astype(float)
        check(len(rendered)==count,uid+" 编码后语段被截断")
        coeff = float(np.dot(rendered,src)/(np.linalg.norm(rendered)*np.linalg.norm(src.astype(float))))
        check(coeff>.90 and abs(lag)<=sr/fps, f"{uid} 音轨失配 r={coeff:.3f}, lag={lag}")
        per_phrase.append(dict(utterance_id=uid,correlation=round(coeff,5),offset_samples=lag))
    return dict(expected_samples=size,decoded_samples=len(pcm),sample_rate=sr,
                pcm_peak_dbfs=round(20*np.log10(np.max(np.abs(expected.astype(int)))/32768),2),
                max_offset_ms=max(abs(x["offset_samples"]) for x in per_phrase)*1000/sr,
                utterances=per_phrase)


def stamp_ms(stamp):
    h,m,s,ms = map(int,re.split("[:,]",stamp))
    return ((h*60+m)*60+s)*1000+ms


def subtitle_checks(text, group, sr):
    blocks=text.strip().split("\n\n")
    check(len(blocks)==len(group["utterances"]), "字幕段数不匹配")
    prev=0
    for block,u in zip(blocks,group["utterances"]):
        lines=block.splitlines()
        a,b=map(stamp_ms,lines[1].split(" --> "))
        start=1000*u["audio_sample_start"]/sr
        end=start+1000*u["audio_sample_count"]/sr
        check(prev<=a<b and abs(a-start)<=1 and abs(b-end)<=1 and
              "".join(lines[2:]).strip()==u["subtitle_text"].strip(),u["utterance_id"]+" 字幕与语音不符")
        prev=b


def visual_checks(clip, page, entry, fps, size, root, settings, utterances, sr):
    frame=PageFrame(page, root, size, settings)
    slots=entry["strokes"]
    lookup={}
    for e in sorted(page["elements"],key=lambda e:e["reading_order"]):
        for s in schedule_strokes(vector_strokes(e)):
            lookup[e["id"],s["id"]]=(e,s)
    keys=[(s["element_id"],s["stroke_id"]) for s in slots]
    check(list(lookup)==keys, str(entry["page_id"])+" 笔画顺序或覆盖错误")
    start,end=entry["start_frame"],entry["end_frame"]
    prev=start
    still=set()
    gaps=[start,end-1]
    for key,slot in zip(keys,slots):
        e,s=lookup[key]
        a,b=slot["start_frame"],slot["end_frame"]
        check(slot["object_id"]==s["object_id"] and slot["utterance_id"] in utterances,
              str(key)+" 语音与笔画对象不符")
        check(s["source"] in ("makemeahanzi/graphics.txt","designed_symbol_template","parametric_geometry"),
              str(key)+" 非 Phase C 笔画来源")
        if e.get("style",{}).get("display_on_entry"):
            check(a==b==start, str(key)+" 题干未在首帧呈现")
            still.add(key)
        else:
            check(prev<=a and b-a>=2 and b<=end, str(key)+" 笔尖时间冲突")
            if a>prev:
                gaps.extend([prev,a-1])
            prev=b
    mid=min(gaps,key=lambda n:abs(n-(start+end-1)/2))
    frames=[]
    for t in sorted({start,mid,end-1}):
        completed=[lookup[k][1] for k,s in zip(keys,slots) if k in still or s["end_frame"]<=t]
        ref=reference(completed,page,size)
        observed=ink(decode(clip,t,fps,size),frame.blank)
        observed[round(.97*size[1]):,round(.88*size[0]):]=False
        met=scores(ref,observed)
        if not completed:
            check(met["observed_pixels"]<90, f"第 {t} 帧有意外笔迹")
        else:
            check(min(met["tolerant_recall"],met["tolerant_precision"])>=.96,
                  f"第 {t} 帧与独立 SVG 不符 {met}")
        frames.append(dict(frame=t,completed_strokes=len(completed),**met))
    prime_checks=[]
    for key,slot in zip(keys,slots):
        _,s=lookup[key]
        if slot.get("policy")!="word_anchor" or s["semantic"] not in ("'","′","prime","撇"):
            continue
        u=utterances[slot["utterance_id"]]
        words=[ev for ev in u["events"] if ev["text"]=="撇"]
        check(len(words)==1,"撇缺少独立语音边界")
        anchor=u["audio_sample_start"]/sr+words[0]["start_s"]
        mask=reference([s],page,size)>80
        a=slot["start_frame"]
        lo=max(start,a-2)
        hits=[]
        for t in range(lo,min(end,slot["end_frame"]+2)):
            n=int((ink(decode(clip,t,fps,size),frame.blank)&mask).sum())
            if n>=max(2,int(mask.sum()*.03)):
                hits.append(t)
        check(hits and hits[0]>=a and abs(hits[0]/fps-anchor)<=.25,
              "撇落笔与独立语音边界不符")
        prime_checks.append(dict(word="撇",anchor_s=anchor,anchor_timing_source=slot["timing_source"],
                                 first_visible_frame=hits[0],
                                 offset_ms=round(1000*(hits[0]/fps-anchor),2)))
    result=dict(page=entry["page_id"],strokes=len(slots),on_entry=len(still),frames=frames,prime=prime_checks)
    if not settings.get("narration",{}).get("subtitles",True):
        # Compare actual speech frames against the union of all legitimate board ink.
        # Allow the moving pen tip, H.264 antialiasing, and the disclosure in the corner.
        possible=binary_dilation(reference([s for _,s in lookup.values()],page,size)>32,iterations=5)
        possible[round(.97*size[1]):,round(.88*size[0]):]=True
        samples=[]
        for u in utterances.values():
            if u["page_id"]!=entry["page_id"]:
                continue
            moment=(u["audio_sample_start"]+.5*u["audio_sample_count"])/sr
            t=min(end-1,max(start,round(moment*fps)))
            extra=int((ink(decode(clip,t,fps,size),frame.blank) & ~possible).sum())
            check(extra<100, f"第 {t} 帧出现未登记的图文像素 {extra}")
            samples.append(dict(frame=t,utterance_id=u["utterance_id"],unexpected_ink_pixels=extra))
        result["spoken_frame_overlay_checks"]=samples
    return result


def audit(project, quality="final"):
    root,config,pages=read_project(project)
    out=root/"qa"/f"narration-{quality}.json"
    report=dict(passed=False,errors=[],quality=quality,groups=[])
    try:
        base=root/"narration"
        timeline=read(base/f"timeline-{quality}.json")
        audio=read(base/"audio_bundle.json")
        plan=read(base/"plan.json")
        bundle={u["utterance_id"]:u for u in audio["utterances"]}
        utterances=[u for g in timeline["groups"] for u in g["utterances"]]
        check([u["id"] for u in plan["utterances"]]==[u["utterance_id"] for u in utterances]
              and len(utterances)==len(bundle),"语段缺失、重复或乱序")
        revision=hashlib.sha256(json.dumps([config,pages],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        check(all(x["board_revision"]==revision for x in (audio,plan,timeline)), "工程内容与配音版本不一致")
        for u,t in zip(plan["utterances"],utterances):
            a=bundle[u["id"]]
            check(a["tts_text"]==u["tts_text"] and t["subtitle_text"]==u["subtitle_text"] and
                  t["events"]==a["events"], u["id"]+" 口语、字幕或录音边界版本不匹配")
        bindings={(u["id"],b["element_id"],sid):b for u in plan["utterances"]
                  for b in u["bindings"] for sid in b["stroke_ids"]}
        for g in timeline["groups"]:
            for page in g["pages"]:
                for s in page["strokes"]:
                    b=bindings[s["utterance_id"],s["element_id"],s["stroke_id"]]
                    check(b["policy"]==s["policy"] and s["object_id"] in b["object_ids"],
                          s["stroke_id"]+" 时间轴与口语对象绑定不同")
        size=frame_size(quality)
        fps,sr=timeline["fps"],timeline["sample_rate"]
        page_by_id={p["page_id"]:p for p in pages}
        check([g["filename"] for g in timeline["groups"]]==[g["filename"] for g in config["groups"]],
              "成片分组不符")
        for g,spec in zip(timeline["groups"],config["groups"]):
            folder=root/("video" if quality=="final" else "preview")
            clip=folder/g["filename"]
            meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(clip)]))
            v,=[s for s in meta["streams"] if s["codec_type"]=="video"]
            a,=[s for s in meta["streams"] if s["codec_type"]=="audio"]
            check(v["codec_name"]=="h264" and a["codec_name"]=="aac" and (v["width"],v["height"])==size and
                  Fraction(v["avg_frame_rate"])==fps and int(v["nb_frames"])==g["frames"] and
                  int(a["sample_rate"])==sr and abs(g["sample_count"]/sr-g["frames"]/fps)<1/sr,
                  clip.name+" 媒体流与时间轴不符")
            subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-threads","3","-i",str(clip),
                            "-map","0:v:0","-map","0:a:0","-f","null","-"],check=True)
            has_subtitles=config["settings"].get("narration",{}).get("subtitles",True)
            types=[stream["codec_type"] for stream in meta["streams"]]
            expected=["video","audio","subtitle"] if has_subtitles else ["video","audio"]
            check(types==expected, f"{clip.name} 媒体轨道与项目不符 {types}")
            sidecar=clip.with_suffix(".srt")
            if has_subtitles:
                subtitle_checks(sidecar.read_text(encoding="utf-8-sig"),g,sr)
                embedded=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-i",str(clip),
                    "-map","0:s:0","-c:s","srt","-f","srt","-"],text=True)
                subtitle_checks(embedded,g,sr)
            else:
                check(not sidecar.exists(), f"{sidecar.name} 意外生成字幕文件")
            info=dict(filename=clip.name,stream_types=types,subtitle_sidecar=sidecar.exists(),sha256=sha(clip),duration_s=g["frames"]/fps,frames=g["frames"],
                      width=v["width"],height=v["height"],fps=fps,audio=audio_checks(clip,a,g,bundle,root,sr,fps),
                      pages=[])
            report["groups"].append(info)
            timed={u["utterance_id"]:u for u in g["utterances"]}
            check([e["page_id"] for e in g["pages"]]==[pages[i]["page_id"] for i in spec["pages"]],
                  "缺页或页序错误")
            for e in g["pages"]:
                info["pages"].append(visual_checks(clip,page_by_id[e["page_id"]],e,fps,size,root,
                                                   config["settings"],timed,sr))
        report["passed"]=True
    except (ValueError,KeyError,OSError,subprocess.SubprocessError) as exc:
        report["errors"].append(str(exc))
    save(out,report)
    return report
