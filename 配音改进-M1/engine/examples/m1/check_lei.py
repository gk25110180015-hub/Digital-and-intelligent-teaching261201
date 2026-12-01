"""Compare the actual encoded title with the same Doubao request forced to fourth tone."""
import argparse
import hashlib
import json
import subprocess
import wave
from pathlib import Path

import numpy as np
from scipy.signal import find_peaks
from handwriting_board.native_sentence import compile_request
from handwriting_board.providers import doubao
from handwriting_board.narration_audio import write_wave

SR=24000


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def pitch_summary(pcm,start,end):
    """Windowed ACF, restricted to voiced frames, after the initial consonant."""
    samples=np.frombuffer(pcm,"<i2").astype(float)
    times=[]; hz=[]
    n=round(.038*SR)
    for t in np.arange(start+.025,end-.019,.008):
        i=round(t*SR)-n//2
        frame=samples[i:i+n].copy()
        if len(frame)!=n: continue
        frame-=np.mean(frame)
        if np.sqrt(np.mean(frame**2))<75: continue
        weights=np.hanning(n)
        x=frame*weights
        scores=[]
        for lag in range(48,202):
            a,b=x[lag:],x[:-lag]
            scores.append(np.dot(a,b)/(np.linalg.norm(a)*np.linalg.norm(b)+1e-8))
        peaks=find_peaks(scores)[0]
        if not len(peaks): continue
        best=max(scores[p] for p in peaks)
        if best<.55: continue
        lag=48+next(p for p in peaks if scores[p]>=.92*best)
        times.append(round(t-start,3)); hz.append(round(SR/lag,1))
    return {"center_times_s":times,"f0_hz":hz,"voiced_median_hz":round(float(np.median(hz)),1) if hz else None}


def main(root,out):
    out.mkdir(parents=True,exist_ok=True)
    group=load(root/"narration/timeline-final.json")["groups"][0]
    plan=load(root/"narration/plan.json")["utterances"]
    row=next(u for u in plan if "累次积分" in u["spoken_text"])
    uid=row["id"]
    cue=next(u for u in group["utterances"] if u["utterance_id"]==uid)
    audio=next(u for u in load(root/"narration/audio_bundle.json")["utterances"] if u["utterance_id"]==uid)
    req,_,rules=compile_request(row,"doubao",audio["voice"],audio["rate"])
    rule=next(r for r in rules if r["text"]=="累次积分")
    if rule["value"]!="lei3 ci4 ji1 fen1": raise ValueError("Missing course tone in production request")
    rule=dict(rule,value="lei4 ci4 ji1 fen1")
    other=dict(row,native_controls=[rule])
    reference=compile_request(other,"doubao",audio["voice"],audio["rate"])[0]
    words=req["body"]["pronunciation_dictionary"]["tone"]
    check=reference["body"]["pronunciation_dictionary"]["tone"]
    if [s.replace("(lei3)","(lei4)") for s in words]!=check:
        raise ValueError("Fourth-tone control should differ only in target pronunciation")
    meta=out/"lei4-control.json"
    control=out/"lei4-control.wav"
    if meta.exists() and load(meta)["request"]==reference and hashlib.sha256(control.read_bytes()).hexdigest()==load(meta)["audio_sha256"]:
        with wave.open(str(control),"rb") as w: pcm=w.readframes(w.getnframes())
        events=load(meta)["events"]
    else:
        pcm,events=doubao.synthesize(reference)
        write_wave(control,pcm)
        meta.write_text(json.dumps(dict(request=reference,events=events,audio_sha256=hashlib.sha256(control.read_bytes()).hexdigest()),ensure_ascii=False),encoding="utf8")
    mp4=root/"video"/group["filename"]
    decoded=subprocess.check_output(["ffmpeg","-v","error","-i",str(mp4),"-map","0:a:0","-ac","1","-ar",str(SR),"-f","s16le","-"])
    offset=cue["audio_sample_start"]
    actual=decoded[2*offset:2*(offset+cue["audio_sample_count"])]
    write_wave(out/"lei3-production.wav",actual)
    prod=next((w for w in audio["events"] if w["text"]=="累"),None)
    neg=next((w for w in events if w["text"]=="累"),None)
    result={"cue":uid,"production_text":row["spoken_text"],"production_rule":"lei3 ci4 ji1 fen1",
            "contrast_rule":"lei4 ci4 ji1 fen1","actual_source":"decoded AAC","human_review":"pending"}
    if prod and neg:
        result["production"]=pitch_summary(actual,prod["start_s"],prod["end_s"])
        result["negative_control"]=pitch_summary(pcm,neg["start_ms"]/1000,neg["end_ms"]/1000)
    (out/"lei-comparison.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path); parser.add_argument("out",type=Path)
    args=parser.parse_args(); main(args.project,args.out)
