"""Validate the term recordings and pause against decoded AAC from the release."""
from pathlib import Path
from collections import Counter
import json
import subprocess
import sys
import wave
import numpy as np
from scipy.signal import correlate,find_peaks


def read(p):
    return json.loads(p.read_text())


def samples(p):
    with wave.open(str(p)) as w:
        assert (w.getframerate(),w.getsampwidth(),w.getnchannels())==(24000,2,1)
        return np.frombuffer(w.readframes(w.getnframes()),"<i2").astype(float)


def pitch_trace(x, sr=24000):
    values=[]
    lags=np.arange(round(sr/500),round(sr/95))
    for k in range(480,len(x)-480,240):
        y=x[k-480:k+480].astype(float)
        y-=y.mean()
        if np.sqrt(np.mean(y*y))<100:continue
        d=np.cumsum(np.r_[0,y*y])
        norm=np.sqrt(d[len(y)-lags]*(d[len(y)]-d[lags]))
        ac=correlate(y,y,mode="full",method="fft")[len(y)-1+lags]/np.maximum(1,norm)
        peaks=find_peaks(ac)[0]
        if not len(peaks):continue
        good=peaks[(ac[peaks]>.72)&(ac[peaks]>.96*ac[peaks].max())]
        if len(good):values.append([round(k/sr,3),round(sr/lags[good[0]],1)])
    return values


def run(n, code):
    bank=code/".tools/narration-pronunciation/terms"
    occ=[]
    gaps=[]
    contour={}
    cnt=Counter()
    for p in [n/"pages",n/"probe"]:
        for g in read(p/"narration/timeline-final.json")["groups"]:
            f=p/"video"/g["filename"]
            audio=np.frombuffer(subprocess.check_output(["ffmpeg","-v","error","-nostdin","-i",str(f),
                "-map","0:a:0","-ac","1","-ar","24000","-f","s16le","-"]),"<i2").astype(float)
            for u in g["utterances"]:
                uid=u["utterance_id"]
                loc=p/"narration/term-splices"/(uid+".json")
                if not loc.exists():continue
                for item in read(loc)["placements"]:
                    tok=item["bank_token"]
                    raw=samples(bank/tok/"speech.wav")[item["crop_start_sample"]:item["crop_end_sample"]]
                    a=u["audio_sample_start"]+item["start_sample"]
                    b=u["audio_sample_start"]+item["end_sample"]
                    real=audio[a:b]
                    score=np.corrcoef(raw,real)[0,1]
                    assert score>.97, (uid,tok,score)
                    if tok in {"double-integral","curve","difference","prime","phi","psi"}:
                        cnt[tok]+=1
                        occ.append(dict(utterance_id=uid,token=tok,spoken_phones=item["phonemes"],
                            audio_start_sample=a,audio_end_sample=b,decoded_correlation=round(score,6),
                            file=f.name,source_voice=item["voice"],source_term=item["text"]))
                        if tok in {"double-integral","curve","difference","prime"} and tok not in contour:
                            contour[tok]=dict(utterance_id=uid,token_start_s=a/24000,
                                f0_hz_vs_relative_seconds=pitch_trace(real))
                    if item.get("inserted_silence_samples",0):
                        gap=item["inserted_silence_samples"];center=audio[a-gap+360:a-360]
                        rms=float(np.sqrt(np.mean(center**2)))
                        dbfs=20*np.log10(max(.1,rms)/32768)
                        assert gap>=int(.10*24000) and dbfs < -50
                        gaps.append(dict(utterance_id=uid,length_ms=gap/24,interior_rms_dbfs=round(dbfs,2)))
    assert cnt=={"double-integral":8,"curve":3,"difference":1,"phi":8,"psi":4,"prime":1},cnt
    assert len(gaps)==1 and gaps[0]["utterance_id"]=="p1_02"
    report=dict(passed=True,per_term_count=dict(cnt),occurrences=occ,pauses=gaps,mandarin_pitch_trace=contour,
        scope="First occurrence pitch measurements describe decoded voiced frames. Lexical tones come from the pronunciation entry and the recorded reading carrier.")
    (n/"qa/encoded-terms.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(cnt,gaps,"min_corr",min(v["decoded_correlation"] for v in occ))
if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
