"""Extract the second syllable of an English -fi compound from same-voice carrier PCM."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import wave
import numpy as np

SR=24000


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def save(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def samples(path):
    with wave.open(str(path),"rb") as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getcomptype())!=(1,2,SR,"NONE"):
            raise ValueError("Expected 24 kHz mono PCM16")
        return np.frombuffer(w.readframes(w.getnframes()),"<i2").copy()


def write_wave(path,x):
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,SR,0,"NONE","not compressed"))
        w.writeframes(x.astype("<i2").tobytes())


def word_window(record):
    norm=lambda t:re.sub(r"[^a-z]","",t.lower())
    word={"wifi":"wifi","scifi":"scifi","hifi":"hifi","rhyme":"fie"}[record["carrier"]]
    tokens=[norm(w["text"]) for w in record["words"]]
    joined="".join(tokens)
    if joined != norm(record["script"]) or joined.count(word)!=1:
        raise ValueError("Carrier alignment text differs")
    at=joined.index(word)
    bounds=np.r_[0,np.cumsum([len(x) for x in tokens])]
    selected=[i for i,t in enumerate(tokens) if t and at<=bounds[i]<bounds[i+1]<=at+len(word)]
    if not selected or bounds[selected[0]]!=at or bounds[selected[-1]+1]!=at+len(word):
        raise ValueError("No complete service interval for carrier word")
    first,last=selected[0],selected[-1]
    # Only extend a sentence-final word into trailing silence to capture its
    # final vowel release. Never reach into the following spoken word.
    begin=max(0,record["words"][first]["start_ms"]*24-round(.22*SR))
    end=record["words"][last]["end_ms"]*24
    if last==max(i for i,t in enumerate(tokens) if t):
        # Some service results put the entire last disyllable at a 30 ms
        # silence near EOF. Search its acoustic suffix following the prior word.
        begin=max(0,record["words"][first-1]["end_ms"]*24-round(.15*SR)) if first else 0
        end=record["samples"]
    return begin,end


def frame_features(x):
    frame,hop=480,120
    rows=[]
    for at in range(0,len(x)-frame+1,hop):
        win=x[at:at+frame].astype(float)
        win-=win.mean()
        rms=float(np.sqrt(np.mean(win**2)))
        # 110–450 Hz voiced speech. Normalize by the energy of overlapping samples.
        ac=np.correlate(win,win,"full")[frame-1:]
        sq=np.r_[0,np.cumsum(win**2)]
        lags=np.arange(54,218)
        rho=np.max(ac[lags]/np.maximum(1,np.sqrt(np.maximum(0,sq[frame-lags]*(sq[-1]-sq[lags])))))
        power=np.abs(np.fft.rfft(win*np.hanning(frame)))**2
        hi=float(power[50:].sum()/max(power.sum(),1))
        rows.append((at+frame//2,rms,rho,hi))
    if not rows:
        raise ValueError("Empty word window")
    return np.array(rows)


def groups(mask,gap):
    on=np.where(mask)[0]
    return [v for v in np.split(on,np.where(np.diff(on)>gap+1)[0]+1) if len(v)]


def locate(x,compound):
    f=frame_features(x)
    centers,rms,pitch,hi=f.T
    peak=rms.max()
    voiced=(rms>peak*.085)&(pitch>.59)
    # A rolling boundary joins a single vowel across weak periodic frames.
    vowels=[run for run in groups(voiced,3) if len(run)>=12 and np.max(rms[run])>=.32*peak]
    if len(vowels)<(2 if compound else 1):
        raise ValueError("Distinct carrier vowels were not located")
    vowel=vowels[-1]
    if compound:
        min_at=vowels[-2][-1]+1
    else:
        min_at=0
    before=(np.arange(len(f))>=min_at)&(np.arange(len(f))<=vowel[0]+1)
    frication=before & (rms>peak*.008) & (hi>.12) & (pitch<.64)
    noise=[run for run in groups(frication,2) if len(run)>=3]
    if not noise:
        raise ValueError("No distinct frication before final vowel")
    fric=noise[-1]
    if (vowel[0]-fric[-1])*5>80:
        raise ValueError("Large gap between frication and vowel")
    lo=max(0,int(centers[fric[0]])-180)
    tail=min(len(f)-1,int(vowel[-1])+60)
    active=np.where(rms[vowel[-1]:tail+1]>peak*.012)[0]
    end_idx=vowel[-1]+(int(active[-1]) if len(active) else 0)
    end=min(len(x),int(centers[end_idx])+240)
    return lo,end,dict(voiced_frame_count=int(len(vowel)), fricative_frame_count=int(len(fric)),
                       vowel_center_span_ms=[round(centers[k]/24,2) for k in (vowel[0],vowel[-1])],
                       fricative_center_span_ms=[round(centers[k]/24,2) for k in (fric[0],fric[-1])])


def extract(folder):
    for name in ("wifi","scifi","hifi","rhyme"):
        record=read(folder/(name+".json"))
        x=samples(folder/(name+".wav"))
        if sha(x.tobytes())!=record["pcm_sha256"]:
            raise ValueError("Changed English recording")
        try:
            a,b=word_window(record)
            lo,hi,evidence=locate(x[a:b],name!="rhyme")
            lo,hi=a+lo,a+hi
            chosen=x[lo:hi]
            if not .15*SR<=len(chosen)<=.85*SR:
                raise ValueError("Extracted duration outside plausible syllable interval")
            write_wave(folder/(name+"-syllable.wav"),chosen)
            row=dict(carrier=name,model=record["model"],voice=record["voice"],speed=record["speed"],
                     target_ipa="faɪ", target_letter="phi",
                     source_pcm_sha256=record["pcm_sha256"], sample_rate=SR,
                     source_span_samples=[lo,hi],word_window_samples=[a,b],syllable_sha256=sha(chosen.tobytes()),
                     acoustic_landmarks=evidence,seconds=len(chosen)/SR,method="english_carrier_final_syllable",
                     human_listening="pending")
            save(folder/(name+"-syllable.json"),row)
            print(name, row["seconds"],evidence,flush=True)
        except ValueError as exc:
            print(name,"unresolved:",str(exc),flush=True)


def compare_controls(folder,controls):
    from examples.m1.score_phi import vowel_features
    templates={}
    for word in ("fight","five","feet","feed"):
        path=controls/f"reference-{word}-word.wav"
        templates[word]=vowel_features(path)[0]
    results=[]
    for path in sorted(folder.glob("*-syllable.wav")):
        profile,stats=vowel_features(path)
        distances={k:round(float(np.sqrt(np.mean((profile-ref)**2))),3) for k,ref in templates.items()}
        results.append(dict(carrier=path.stem.removesuffix("-syllable"),pcm_sha256=sha(samples(path).tobytes()),
                            distances_rms_db=distances,voiced_vowel=stats,
                            nearer_control_group="AY" if distances["fight"]+distances["five"]<distances["feet"]+distances["feed"] else "IY"))
    save(folder/"donor-control-comparison.json",dict(
        method="Three time bins of LPC log-spectral envelopes in periodic frames. Compare same-voice AY and IY controls. "
               "The differential is acoustic evidence; naturalness and perceived pronunciation await listener review.",
        control_hashes={w:sha(samples(controls/f"reference-{w}-word.wav").tobytes()) for w in templates},
        candidates=results,human_listening="pending"))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--controls",type=Path)
    args=p.parse_args()
    extract(args.folder)
    if args.controls:
        compare_controls(args.folder,args.controls)
