"""Package verified playback copies, listening excerpts and a cue-by-cue review sheet."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def match_rule(row, text, offset):
    return next((r for r in row["submitted_controls"] if r["text"]==text and r["start"]==offset), None)


def stamp(seconds):
    return f"{int(seconds)//60}:{seconds%60:05.2f}"


def collect(project, label, out):
    plan=load(project/"narration/plan.json")
    bundle=load(project/"narration/audio_bundle.json")
    timeline=load(project/"narration/timeline-final.json")
    qa=load(project/"qa/narration-final.json")
    if not qa["passed"]:
        raise ValueError(qa["errors"])
    section=out/"核验"/label
    section.mkdir(parents=True)
    by_id={u["id"]:u for u in plan["utterances"]}
    audios={u["utterance_id"]:u for u in bundle["utterances"]}
    report={"model":next(iter(audios.values()))["model"],"checks":[],"media":[]}
    for u in by_id.values():
        row=audios[u["id"]]
        text=u["spoken_text"]
        if "下标" in text and "上标" not in text:
            raise ValueError(f"{u['id']}: unnecessary spoken subscript")
        for term in ("累次积分","phi"):
            offset=text.find(term)
            while offset!=-1:
                rule=match_rule(row,term,offset)
                if not rule or (term=="累次积分" and rule["value"]!="lei3 ci4 ji1 fen1"):
                    raise ValueError(f"{u['id']}: missing native pronunciation rule for {term}")
                report["checks"].append(dict(cue=u["id"],term=term,rule=rule))
                offset=text.find(term,offset+len(term))
    sheet=["# "+label+"版讲写时间点",""]
    collected=[]
    for group,audit,title in zip(timeline["groups"],qa["groups"],("公式篇","例题篇"),strict=True):
        src=project/"video"/group["filename"]
        dest=out/(label+"-"+title+".mp4")
        with src.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=audit["sha256"]:
                raise ValueError("Video has changed since QA")
        shutil.copyfile(src,dest)
        report["media"].append({k:audit[k] for k in ("duration_s","width","height","fps","sha256")})
        sheet+=["## "+title,"","| 声音起点 | 板书动作 | 实际讲稿 |","|---|---|---|"]
        snippets=[]
        for cue in group["utterances"]:
            u=by_id[cue["utterance_id"]]
            row=audios[u["id"]]
            t=cue["audio_sample_start"]/timeline["sample_rate"]
            dur=row["sample_count"]/row["sample_rate"]
            verb={"observe":"停笔，讲解已写内容"}.get(u.get("visual_policy"),"逐笔书写")
            if label=="豆包" and title=="公式篇" and u.get("visual_policy")=="observe":
                clip_start=max(0, t-4)
                clip_name="豆包-方括号讲写同步复核.mp4"
                subprocess.run(["ffmpeg","-nostdin","-v","error","-ss",f"{clip_start:.6f}",
                                "-i",str(src),"-t",f"{t+dur-clip_start:.6f}","-map","0:v:0",
                                "-map","0:a:0","-c:v","libx264","-preset","fast","-crf","18",
                                "-threads","4","-c:a","aac","-b:a","128k","-movflags","+faststart",
                                str(out/clip_name)],check=True)
                report["observation_clip"]={"file":clip_name,"start_in_film":stamp(clip_start),
                                            "observation_in_film":stamp(t),"observation_text":u["spoken_text"]}
            if group["pages"] and u["bindings"]:
                slots=[s for p in group["pages"] for s in p["strokes"] if s["utterance_id"]==u["id"]]
                if slots and all(s.get("display_on_entry") for s in slots):
                    verb="讲解已显示的题干"
            sheet.append(f"| {stamp(t)} | {verb} | {u['spoken_text']} |")
            if title=="公式篇" and len(snippets)<2:
                wanted="累次积分" if not snippets else "phi"
                if wanted in u["spoken_text"]:
                    snippets.append((t,dur,u["spoken_text"]))
        sheet.append("")
        if snippets:
            # Decode the final muxed AAC, cut by its timeline sample clock, do not re-synthesize.
            pcm=subprocess.check_output(["ffmpeg","-v","error","-i",str(src),"-map","0:a:0","-ar","24000","-ac","1","-f","s16le","-"])
            clips=[pcm[2*round(t*24000):2*round((t+d)*24000)] for t,d,_ in snippets]
            with wave.open(str(out/(label+"-公式篇重点复听.wav")),"wb") as w:
                w.setparams((1,2,24000,0,"NONE","not compressed"))
                w.writeframes(bytes(24000).join(clips))
            collected=[dict(at=stamp(t),spoken_text=txt) for t,_,txt in snippets]
    report["listening_extracts"]=collected
    (section/"讲写时间点.md").write_text("\n".join(sheet)+"\n",encoding="utf8")
    (section/"核验摘要.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    for path in [project/"narration/plan.json",project/"narration/audio_bundle.json",project/"qa/narration-final.json",*sorted((project/"qa").glob("*.md"))]:
        shutil.copy2(path,section/path.name)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.run) as tmp:
        dest=Path(tmp)/"交付"
        dest.mkdir()
        for name,label in (("doubao","豆包"),("qwen","千问")):
            collect(args.run/name,label,dest)
        dest.rename(args.run/"交付")
