"""Measure voiced F0 contours from the delivered AAC, never infer a tone from spelling alone."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy.signal import find_peaks


def extract(group_root, uid, term_start, term_end):
    groups=json.loads((group_root/"narration/timeline-final.json").read_text())["groups"]
    for g in groups:
        for u in g["utterances"]:
            if u["utterance_id"]!=uid:
                continue
            rate=24000
            a=u["audio_sample_start"]+term_start
            b=u["audio_sample_start"]+term_end
            audio=np.frombuffer(subprocess.check_output([
                "ffmpeg","-nostdin","-v","error","-i",str(group_root/"video"/g["filename"]),
                "-map","0:a:0","-ar",str(rate),"-f","s16le","-"]),"<i2").astype(float)
            points=[]
            for i in range(a,b-960,240):
                x=audio[i:i+960]
                x=x-x.mean()
                if np.mean(x**2)<50**2:
                    continue
                first=x[:720]
                lags=np.arange(48,229)
                strength=np.array([np.dot(first,x[l:l+720])/
                    (np.linalg.norm(first)*np.linalg.norm(x[l:l+720])+1e-15) for l in lags])
                peaks=find_peaks(strength,height=.70)[0]
                plausible=[p for p in peaks if strength[p]>.90*strength.max()]
                if plausible:
                    period=lags[plausible[0]]
                    points.append([round((i+480-a)/rate,4),round(rate/period,1)])
            return dict(uid=uid,video=g["filename"],start_s=a/rate,end_s=b/rate,voiced_f0=points)
    raise ValueError(uid)


if __name__=="__main__":
    new,old=map(Path,sys.argv[1:])
    results={}
    for label,root in [("original_prime",old),("corrected_prime",new)]:
        g=json.loads((root/"probe/narration/timeline-final.json").read_text())["groups"][0]
        u=next(u for u in g["utterances"] if u["utterance_id"]=="probe_prime")
        event=next(e for e in u["events"] if e["text"]=="撇")
        results[label]=extract(root/"probe","probe_prime",round(24000*event["start_s"]),round(24000*event["end_s"]))
    if (new/"pages/qa/narration-final.json").exists():
        rows=json.loads((new/"qa/pronunciation-pages.json").read_text())
        for uid,term in [("p1_02","double_integral"),("p3_03","curve"),("p3_12","difference")]:
            row=next(s for s in rows if s["id"]==uid)
            placement=next(p for p in row["placements"] if p["term_id"]==term)
            start,end=placement["start_sample"],placement["end_sample"]
            if term=="double_integral":
                event=next(e for e in placement["events"] if e["text"]=="虫")
                start+=round(event["start_s"]*24000)-placement["crop_start_sample"]
                end=start+round((event["end_s"]-event["start_s"])*24000)
            results[term]=extract(new/"pages",uid,start,end)
    report=dict(method="AAC decode; 24 kHz; 40 ms window, 10 ms hop; normalized autocorrelation; voiced frames only.",
                note="These are acoustic measurements; phoneme identity and tone are not inferred automatically.",
                results=results)
    (new/"qa/decoded-tone-check.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
