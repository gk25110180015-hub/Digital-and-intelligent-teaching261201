"""Vowel shape comparison with Mandarin 在/再 from the same narrator (different languages)."""
from greek_context import *
from scipy.signal import resample_poly,lfilter
from scipy.linalg import solve_toeplitz

def envelopes(x):
    data=resample_poly(np.asarray(x,dtype=float),1,2)
    pos=[]; envelopes=[]
    for i in range(300,len(data)-300,60):
        y=data[i-300:i+300].copy()
        y-=y.mean()
        if np.sqrt(np.mean(y*y))<150:continue
        d=np.cumsum(np.r_[0,y*y]);lags=np.arange(24,126)
        cc=correlate(y,y,mode="full",method="fft")[len(y)-1+lags]/np.maximum(1,np.sqrt(d[len(y)-lags]*(d[-1]-d[lags])))
        if cc.max()<.70:continue
        y=lfilter([1,-.96],[1],y)*np.hamming(len(y))
        ac=correlate(y,y,mode="full",method="direct")[len(y)-1:len(y)+14]
        a=np.r_[1,solve_toeplitz(ac[:14],-ac[1:15])]
        # Smooth away source pitch; compare relative low-mid spectral envelopes.
        h=-20*np.log10(np.maximum(np.abs(np.fft.rfft(a,n=512)),1e-9))
        h=np.interp(np.arange(400,3500,75),np.arange(257)*12000/512,h)
        pos.append(i);envelopes.append(h-h.mean())
    return np.array([np.median(chunk,axis=0) for chunk in np.array_split(np.asarray(envelopes),3)]) if len(pos)>4 else None

def main():
    base=OLD/"pages/narration"; b=read(base/"audio_bundle.json")["utterances"]
    refs={}
    for u in b:
        x=wav(OLD/"pages"/u["audio_path"] )
        for j,e in enumerate(u["events"]):
            if e['text'] not in ['在','再']:continue
            a,b=round((e["start_s"]+.035)*SR),round((e["end_s"]+.04)*SR)
            z=envelopes(x[a:b])
            if z is not None:refs[sha_tag(x[a:b])]=z
    res={}
    for term in TARGET:
        res[term]={}
        for v in ("native44","preserved","carrier"):
            p=NEW/"voice-candidates"/(term+"-"+v)/"unit.wav"
            z=envelopes(wav(p))
            res[term][v]=round(float(np.median([np.sqrt(np.mean((z-r)**2)) for r in refs.values()])),3)
    print(len(refs),res)
    (NEW/"qa/greek-vowel-shape.json").write_text(json.dumps(dict(method="Source-independent LPC-smoothed spectral envelope, three phases, gain normalized. Mandarin 在/再 and English /aɪ/ are approximate reference vowels. Not an identity score.",unique_windows=len(refs),median_rmse_db=res),indent=2))
def sha_tag(x):
    import hashlib
    return hashlib.sha256(x.tobytes()).hexdigest()
if __name__=="__main__":main()
