"""Compare each Greek insertion with nearby Mandarin in the same utterance."""
import json
import math
import os
import re
import subprocess
import wave
from pathlib import Path

import numpy as np
from scipy.signal import correlate,find_peaks

SR=24000
OLD=Path(os.environ["O"])
NEW=Path(os.environ["N"])
TARGET=("phi","psi")

def read(p):
    return json.loads(p.read_text())

def wav(p):
    with wave.open(str(p)) as w:
        assert w.getframerate()==SR and w.getnchannels()==1 and w.getsampwidth()==2
        return np.frombuffer(w.readframes(w.getnframes()),dtype="<i2").copy()

def store_wav(p,x):
    with wave.open(str(p),"wb") as w:
        w.setparams((1,2,SR,0,"NONE","not compressed"))
        w.writeframes(np.asarray(x).astype("<i2").tobytes())

def db(x):
    return 20*np.log10(max(1e-7,x)/32768)

def acoustic(raw):
    x=raw.astype(float)
    n=len(x)
    frames=[x[i:i+480] for i in range(0,n-479,240)]
    rms=np.array([np.sqrt((f*f).mean()) for f in frames])
    active=np.flatnonzero(rms>max(95,rms.max()*.05)) if len(rms) else []
    pitches=[];tilts=[]
    for i in range(480,n-480,240):
        a=x[i-480:i+480].copy()
        a-=a.mean()
        if np.sqrt(np.mean(a*a))<130:continue
        d=np.cumsum(np.r_[0.,a*a])
        lags=np.arange(47,265)
        cc=correlate(a,a,mode="full",method="fft")[len(a)-1+lags]/np.maximum(1.,np.sqrt(d[len(a)-lags]*(d[-1]-d[lags])))
        peaks=find_peaks(cc)[0]
        if len(peaks):
            good=peaks[(cc[peaks]>.74)&(cc[peaks]>=cc[peaks].max()*.96)]
            if len(good):
                pitches.append(SR/lags[good[0]])
                power=np.abs(np.fft.rfft(a*np.hanning(len(a))))**2
                freqs=np.fft.rfftfreq(len(a),1/SR)
                tilts.append(10*np.log10((1+power[(freqs>=1000)&(freqs<4000)].sum())/(1+power[(freqs>=100)&(freqs<1000)].sum())))
    return dict(duration_ms=round(1000*n/SR,2),active_rms_dbfs=round(db(np.sqrt(np.mean(rms[active]**2))),2) if len(active) else None,
                median_f0_hz=round(float(np.median(pitches)),1) if pitches else None,
                voiced_tilt_db=round(float(np.median(tilts)),2) if tilts else None,
                leading_ms=round(active[0]*10.,1) if len(active) else None,
                trailing_ms=round(1000*n/SR-20-active[-1]*10.,1) if len(active) else None)

def summarize(rows):
    out={}
    for label in TARGET:
        group=[r for r in rows if r["term"]==label]
        term=group[0]["signal"]
        out[label]={"occurrences":len(group),"term":term}
        for field in ("mandarin","numeral","latin"):
            seen={s["key"]:s["signal"] for r in group for s in r[field]}
            data={}
            for k in ("median_f0_hz","active_rms_dbfs","duration_ms","voiced_tilt_db"):
                v=[s[k] for s in seen.values() if s[k] is not None]
                data[k]=round(float(np.median(v)),2) if v else None
            out[label][field]={"windows":len(seen),**data}
        ref=out[label]["mandarin"]
        out[label]["f0_gap_semitones"]=round(12*math.log2(term["median_f0_hz"]/ref["median_f0_hz"]),2)
        out[label]["level_gap_db"]=round(term["active_rms_dbfs"]-ref["active_rms_dbfs"],2)
        out[label]["numeral_gap_semitones"]=round(12*math.log2(term["median_f0_hz"]/out[label]["numeral"]["median_f0_hz"]),2)
        out[label]["latin_gap_semitones"]=round(12*math.log2(term["median_f0_hz"]/out[label]["latin"]["median_f0_hz"]),2)
    return out

def source_rows(project,mode,candidates=None):
    root=project/"pages";base=root/"narration"
    ledger=read(base/"timeline-final.json")
    group=ledger["groups"][0]
    arr=np.frombuffer(subprocess.check_output(["ffmpeg","-v","error","-nostdin","-i",str(root/"video"/group["filename"]),"-map","0:a:0","-ar",str(SR),"-ac","1","-f","s16le","-"]),"<i2")
    audio={u["utterance_id"]:u for u in read(base/"audio_bundle.json")["utterances"]}
    rows=[];clips={}
    for u in group["utterances"]:
        uid=u["utterance_id"];start=u["audio_sample_start"]
        if not any((e["text"].lower() in TARGET) for e in u["events"]): continue
        x=arr[start:start+u["audio_sample_count"]].copy()
        clips[uid]=x
        for j,e in enumerate(u["events"]):
            term=e["text"].lower()
            if term not in TARGET:continue
            lo,hi=[round(e[k]*SR) for k in ("start_s","end_s")]
            seg=x[lo:hi] if candidates is None else candidates[term]
            rec=dict(term=term,utterance=uid,sample_in_mp4=start+lo,signal=acoustic(seg),mandarin=[],numeral=[],latin=[])
            others=sorted(enumerate(u["events"]),key=lambda a:abs(a[0]-j))
            for i,ev in others:
                label=ev["text"]
                if label in ("一","二"): key="numeral"
                elif label in ("x","y"):key="latin"
                elif re.search(r"[\u3400-\u9fff]",label):key="mandarin"
                else:continue
                if len(rec[key])>=2:continue
                a,b=[round(ev[k]*SR) for k in ("start_s","end_s")]
                sig=acoustic(x[a:b])
                if sig["median_f0_hz"] is None:continue
                rec[key].append(dict(key=f"{uid}/{i}",text=label,signal=sig))
            rows.append(rec)
    assert len(rows)==12 and len(clips)==6
    return rows,clips

if __name__=="__main__":
    import sys
    proj=OLD if sys.argv[1]=="old" else NEW
    rows,clips=source_rows(proj,sys.argv[1])
    summary=summarize(rows)
    (NEW/"qa"/f"context-{sys.argv[1]}.json").write_text(json.dumps(dict(summary=summary,rows=rows),ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False))
