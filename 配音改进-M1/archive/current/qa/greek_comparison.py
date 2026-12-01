"""Produce context proofs from the selected candidate and encode-audited old/new A/B."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
from greek_context import OLD,NEW,SR,TARGET,read,wav,store_wav,summarize,source_rows


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def endpoints(x,a,b):
    # Digital step across each splice (PCM16 full scale). Provide both signs and magnitude.
    def step(t):
        if not 0<t<len(x):return None
        return round(abs(int(x[t])-int(x[t-1]))/32768,6)
    return dict(left_step_fs=step(a),right_step_fs=step(b))


def comparison(mode,files):
    qa=NEW/"qa"
    oldrows,oldclips=source_rows(OLD,"old")
    oldsummary=summarize(oldrows)
    oldrefs={u["utterance_id"]:u for u in read(OLD/"pages/narration/timeline-final.json")["groups"][0]["utterances"]}
    if mode=="candidate":
        candidates=dict(zip(TARGET,[wav(p) for p in files]))
        rows,_=source_rows(OLD,"old",candidates=candidates)
        windows={}
        newclips={}
        for uid,src in oldclips.items():
            u=oldrefs[uid]
            pieces=[];stop=0
            for e in u["events"]:
                if e["text"].lower() not in candidates:continue
                i,j=[round(e[k]*SR) for k in ("start_s","end_s")]
                pieces.extend([src[stop:i],candidates[e["text"].lower()]])
                stop=j
            newclips[uid]=np.concatenate([*pieces,src[stop:]])
        evidence={k:dict(candidate=str(p),unit_sha256=sha_bytes(v.tobytes())) for (k,v),p in zip(candidates.items(),files)}
    else:
        rows,newclips=source_rows(NEW,"final")
        newrefs={u["utterance_id"]:u for u in read(NEW/"pages/narration/timeline-final.json")["groups"][0]["utterances"]}
        audio={u["utterance_id"]:u for u in read(NEW/"pages/narration/audio_bundle.json")["utterances"]}
        windows={}
        for r in rows:
            uid=r["utterance"]
            u=newrefs[uid]
            a=r["sample_in_mp4"]-u["audio_sample_start"]
            n=next(e for e in u["events"] if round(e["start_s"]*SR)==a and e["text"].lower()==r["term"])
            b=round(n["end_s"]*SR)
            ref=wav(NEW/"pages"/audio[uid]["audio_path"])[a:b]
            decoded=newclips[uid][a:b]
            score=float(np.corrcoef(decoded,ref)[0,1]); assert score>.97,(uid,score)
            r["encoded_correlation"]=round(score,6)
            r["cut"]=endpoints(newclips[uid],a,b)
            windows.setdefault(uid,[]).append({"term":r["term"],"start_sample":a,"end_sample":b,"correlation":round(score,6),**r["cut"]})
        evidence={}
        old_audio={u["utterance_id"]:u for u in read(OLD/"pages/narration/audio_bundle.json")["utterances"]}
        for uid in newclips:
            old_wave=wav(OLD/"pages"/old_audio[uid]["audio_path"])
            new_wave=wav(NEW/"pages"/audio[uid]["audio_path"])
            def outside(x,u):
                samples=[];cursor=0
                for ev in u["events"]:
                    if ev["text"].lower() not in TARGET:continue
                    a,b=[round(ev[k]*SR) for k in ("start_s","end_s")]
                    samples.append(x[cursor:a]);cursor=b
                return np.concatenate(samples+[x[cursor:]])
            original=outside(old_wave,oldrefs[uid])
            rebuilt=outside(new_wave,newrefs[uid])
            evidence[uid]=dict(identical_pcm_outside_greek=np.array_equal(original,rebuilt),
                               old_other_samples=len(original),new_other_samples=len(rebuilt))
    summary=summarize(rows)
    thresholds={"f0_improves_for_each_letter":True,"active_rms_gap_db_max":3,"new_atom_max_ms":470}
    checks={}
    for k in TARGET:
        a,b=oldsummary[k],summary[k]
        checks[k]=dict(pitch_gap_improved=abs(b["f0_gap_semitones"])<abs(a["f0_gap_semitones"]),
                       level_matches=bool(abs(b["level_gap_db"])<=3),
                       duration_reduced=b["term"]["duration_ms"]<a["term"]["duration_ms"])
    # Complete phrases as heard, no gain changes or trims. Silence separates editions and letters.
    snippets=[];chapters=[];at=0
    for uid in ("p1_07","p2_06"):
        for edition,clipsin in (("旧版",oldclips),("音库校样" if mode=="candidate" else "新版",newclips)):
            if snippets:
                gap=round((.4 if edition!="旧版" else .8)*SR);snippets.append(np.zeros(gap,np.int16));at+=gap
            src=clipsin[uid]; snippets.append(src)
            chapters.append(dict(label=edition,id=uid,start_s=round(at/SR,3),duration_s=len(src)/SR))
            at+=len(src)
    dest=NEW/("qa/音库原句校样.wav" if mode=="candidate" else "希腊字母原句新旧对照.wav")
    store_wav(dest,np.concatenate(snippets))
    out=dict(method="24 kHz decoded AAC: local speech RMS and normalized-autocorrelation F0 (40 ms/10 ms); exclude numerals and x/y from Mandarin reference. Pool the closest two Mandarin word windows per occurrence and deduplicate within the same utterance.",
             mode=mode,old=oldsummary,new=summary,checks=checks,thresholds=thresholds,windows=windows,chapters=chapters,
             evidence=evidence,wav_sha256=sha_bytes(dest.read_bytes()))
    (qa/f"context-comparison-{mode}.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print(json.dumps({"summary":summary,"checks":checks,"chapters":chapters},ensure_ascii=False,indent=1))

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=["candidate","final"])
    cli.add_argument("files",nargs="*",type=Path)
    a=cli.parse_args(); assert (a.mode=="candidate" and len(a.files)==2) or (a.mode=="final" and not a.files)
    comparison(a.mode,a.files)
