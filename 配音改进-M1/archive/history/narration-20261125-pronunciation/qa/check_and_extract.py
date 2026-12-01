"""Verify the revised videos and assemble a listening strip from their encoded AAC."""
import hashlib
import json
import re
import subprocess
import sys
import wave
from pathlib import Path
import numpy as np

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def run(new, old):
    terms={"二重积分":"二重积分","曲线":"曲线","作差":"作差","phi":"斐","psi":"普赛","撇":"撇"}
    review={"p1_02":"二重积分／化成","p3_03":"曲线","p3_12":"作差","p1_07":"φ · phi",
            "p2_06":"ψ · psi","probe_prime":"f 撇 x"}
    rows={}
    groups=[]
    count={k:0 for k in terms}
    changed=[]
    extra=[]
    for k in ("pages","probe"):
        before,after=old/k,new/k
        for p in (before/"ir").glob("*.json"):
            assert p.read_bytes()==(after/"ir"/p.name).read_bytes(), f"Board changed: {k}/{p.name}"
        prev_plan=read(before/"narration/plan.json")["utterances"]
        plan=read(after/"narration/plan.json")["utterances"]
        assert [u["id"] for u in prev_plan]==[u["id"] for u in plan]
        aud={u["utterance_id"]:u for u in read(after/"narration/audio_bundle.json")["utterances"]}
        prev={u["utterance_id"]:u for u in read(before/"narration/audio_bundle.json")["utterances"]}
        for u in prev_plan:
            uid=u["id"]
            counts={key:u["spoken_text"].count(v) for key,v in terms.items()}
            for key,n in counts.items():
                count[key]+=n
            different=aud[uid]["pcm_sha256"]!=prev[uid]["pcm_sha256"]
            if any(counts.values()):
                assert different, f"Original pronunciation remains: {uid}"
                changed.append(uid)
            elif different:
                extra.append(uid)
        assert not list((after/"video").glob("*.srt"))
        qa=read(after/"qa/narration-final.json")
        assert qa["passed"],qa["errors"]
        for group in read(after/"narration/timeline-final.json")["groups"]:
            file=after/"video"/group["filename"]
            meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(file)]))
            assert [s["codec_type"] for s in meta["streams"]]==["video","audio"]
            groups.append(dict(filename=file.name,duration_s=group["frames"]/25,sha256=digest(file)))
            samples=np.frombuffer(subprocess.check_output(["ffmpeg","-v","error","-nostdin","-i",str(file),
                "-map","0:a:0","-ac","1","-ar","24000","-f","s16le","-"]),dtype="<i2")
            for u in group["utterances"]:
                uid=u["utterance_id"]
                if uid not in review:continue
                a=u["audio_sample_start"];b=a+u["audio_sample_count"]
                rows[uid]=(file.name,a,samples[a:b].copy())
    assert set(review)==set(rows)
    clip=new/"重点发音连听.wav"
    chapters=[]
    with wave.open(str(clip),"wb") as w:
        w.setparams((1,2,24000,0,"NONE","not compressed"))
        for uid,label in review.items():
            filename,offset,samples=rows[uid]
            if chapters:w.writeframes(bytes(2*int(.45*24000)))
            chapters.append(dict(term=label,utterance_id=uid,compilation_s=round(w.getnframes()/24000,3),
                                 filename=filename,video_s=round(offset/24000,3),duration_s=len(samples)/24000))
            w.writeframes(samples.tobytes())
    result=dict(passed=True,affected_utterances=changed,other_changed_utterances=extra,
                original_occurrences=count,groups=groups,chapters=chapters,listen_sha256=digest(clip))
    (new/"qa/encoded-listening-check.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    return result

if __name__=="__main__":
    print(json.dumps(run(*map(Path,sys.argv[1:])),ensure_ascii=False,indent=2))
