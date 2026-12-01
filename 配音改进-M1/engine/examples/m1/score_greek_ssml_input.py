"""Compare real aligned audio with the same-voice AY/IY and approved /faɪ/ recordings.

From engine: PYTHONPATH=. python examples/m1/score_greek_ssml_input.py PROBE_DIR
    --supplement FOLLOW_UP --controls CONTROL_DIR --approved APPROVED_WORD --out REPORT.json
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

from examples.m1.audit_phi_continuity import pcm,quality_profile


def distance(x,y):
    return float(np.sqrt(np.mean((np.asarray(x)-np.asarray(y))**2)))


def load_evidence(folder):
    rows=[]
    for path in sorted(folder.glob('*.json')):
        case=json.loads(path.read_bytes())
        if case.get('case') and 'status' in case:
            rows.append((folder,case))
    return rows


def context_range(words,gap):
    if not gap:
        return None
    a,b=gap
    prev=[w for w in words if w['end_ms']*24==a and w['start_ms']<w['end_ms']]
    after=[w for w in words if w['start_ms']*24==b and w['start_ms']<w['end_ms']]
    if not prev or not after:
        return None
    return [prev[-1]['start_ms']*24,after[0]['end_ms']*24]


def log_mel(x):
    """Fixed analysis filterbank of actual samples for matched-carrier DTW comparisons."""
    frame_size=600
    hz=np.fft.rfftfreq(1024,1/24000)
    mel=lambda f:2595*np.log10(1+f/700)
    freq=700*(10**(np.linspace(mel(80),mel(8000),28)/2595)-1)
    filters=np.asarray([np.maximum(0,np.minimum((hz-a)/(b-a),(c-hz)/(c-b))) for a,b,c in zip(freq,freq[1:],freq[2:])])
    if len(x)<frame_size:
        return np.empty((0,len(filters)))
    windows=np.lib.stride_tricks.sliding_window_view(x.astype(float)/32768,frame_size)[::240]*np.hanning(frame_size)
    power=np.abs(np.fft.rfft(windows,1024))**2
    bands=10*np.log10(np.maximum(power@filters.T,1e-7))
    # Absolute level changes between TTS takes; normalize the overall active level.
    return bands-np.percentile(bands,85)


def dtw(x,y):
    if not len(x) or not len(y):
        return None
    d=np.sqrt(np.mean((x[:,None,:]-y[None,:,:])**2,axis=2))
    acc=np.full((len(x)+1,len(y)+1),np.inf)
    length=np.zeros_like(acc,dtype=int)
    acc[0,0]=0
    for i in range(1,len(x)+1):
        for j in range(1,len(y)+1):
            candidates=[(acc[i-1,j-1],i-1,j-1),(acc[i-1,j],i-1,j),(acc[i,j-1],i,j-1)]
            val,p,q=min(candidates)
            acc[i,j]=d[i-1,j-1]+val
            length[i,j]=length[p,q]+1
    return round(float(acc[-1,-1]/length[-1,-1]),3)


def analyse(primary,supplement,controls,approved):
    groups={'AY':[controls/('reference-'+n+'-word.wav') for n in ('fight','five')],
            'IY':[controls/('reference-'+n+'-word.wav') for n in ('feet','feed')],
            'approved_fai':[approved]}
    control={k:[quality_profile(pcm(f))['envelope_db'] for f in vals] for k,vals in groups.items()}
    evidence=load_evidence(primary)+(load_evidence(supplement) if supplement else [])
    data={}
    windows={}
    cache={}
    for folder,row in evidence:
        case=row['case']
        if case in data:
            raise ValueError('Duplicate probe case '+case)
        data[case]={k:row.get(k) for k in ('status','http_status','expected','provider_transcript','normalized_transcript_matches','sha256_pcm','sample_count')}
        if row['status']!='audio_received':
            data[case]['error']=row.get('error')
            continue
        whole=pcm(folder/(case+'.wav'))
        if hashlib.sha256(whole.tobytes()).hexdigest()!=row['sha256_pcm']:
            raise ValueError('Unverified whole waveform '+case)
        windows[case]=[]
        for i,win in enumerate(row['target_windows']):
            desc=win.copy()
            context=context_range(row['words'],win.get('neighbor_gap_samples'))
            if context:
                s,e=context
                desc['neighbor_inclusive_range']=context
                cache[(case,i,'context')]=log_mel(whole[s:e])
            if win.get('samples'):
                s,e=win['samples']
                clipped=pcm(folder/win['file'])
                if not np.array_equal(clipped,whole[s:e]):
                    raise ValueError('Target differs from its complete sentence '+case)
                desc['word_duration_ms']=round((e-s)/24,2)
                desc['word_sha256_pcm']=hashlib.sha256(clipped.tobytes()).hexdigest()
                cache[(case,i,'target')]=log_mel(clipped)
                prof=quality_profile(clipped)
                desc['voiced_frames']=prof['voiced_frames']
                if 'envelope_db' in prof and win['target'] in ('φ','phi','fight','feet'):
                    desc['distances_db']={k:round(float(np.mean([distance(prof['envelope_db'],r) for r in refs])),3)
                                          for k,refs in control.items()}
                match=[k for k,w in enumerate(row['words']) if w['start_ms']*24==s]
                end=[k for k,w in enumerate(row['words']) if w['end_ms']*24==e]
                gap=win.get('neighbor_gap_samples')
                if not gap and match and end:
                    first,last=match[0],end[-1]
                    gap=[row['words'][first-1]['end_ms']*24 if first>0 else 0,
                         row['words'][last+1]['start_ms']*24 if last+1<len(row['words']) else len(whole)]
                if gap and 0<=gap[0]<gap[1]<=len(whole):
                    # Some Greek graphemes receive a fixed 30-ms tag anywhere
                    # in a much wider two-sided alignment gap. Check the entire
                    # inter-word PCM for speech before drawing any conclusions.
                    a,b=gap
                    gap_sig=whole[a:b]
                    gap_profile=quality_profile(gap_sig)
                    desc.update(interword_samples=gap,interword_voiced_frames=gap_profile['voiced_frames'],
                                interword_rms_dbfs=round(float(10*np.log10(np.mean((gap_sig.astype(float)/32768)**2)+1e-12)),2))
                    if 'envelope_db' in gap_profile and win['target'] in ('φ','phi','fight','feet'):
                        desc['interword_distances_db']={k:round(float(np.mean([distance(gap_profile['envelope_db'],r) for r in refs])),3)
                                                        for k,refs in control.items()}
                    cache[(case,i,'interword')]=log_mel(gap_sig)
            windows[case].append(desc)
    pairs=[]
    comparisons=[('ipa-glyph-typed-AY-v-IY','image-ay-typed','image-iy-typed'),
                 ('ipa-glyph-untyped-AY-v-IY','image-ay-untyped','image-iy-untyped'),
                 ('ipa-glyph-typed-AY-repeat','image-ay-typed','image-ay-typed-repeat'),
                 ('ipa-glyph-typed-IY-repeat','image-iy-typed','image-iy-typed-repeat'),
                 ('AY-add-text_type','image-ay-typed','image-ay-untyped'),('IY-add-text_type','image-iy-typed','image-iy-untyped'),
                 ('ipa-latin-matched-text','image-latin-ipa-ay','image-latin-ipa-iy'),
                 ('cmu-latin-matched-text','image-latin-cmu-ay','image-latin-cmu-iy'),
                 ('cmu-glyph-matched-text','image-glyph-cmu-ay','image-glyph-cmu-iy'),
                 ('classroom-matched-text','classroom-subscript-ay','classroom-subscript-iy'),
                 ('lexical-contrast','image-lexical-fight','image-lexical-feet'),
                 ('plain-glyph-v-omitted','image-glyph-plain-text','image-lexical-omitted'),
                 ('image-AY-v-omitted','image-ay-typed','image-lexical-omitted')]
    for label,a,b in comparisons:
        if a not in windows or b not in windows:
            continue
        for i,(left,right) in enumerate(zip(windows[a],windows[b])):
            pairs.append(dict(contrast=label,cases=[a,b],target_number=i+1,
                    same_entire_pcm=data[a]['sha256_pcm']==data[b]['sha256_pcm'],
                    same_word_pcm=(left['word_sha256_pcm']==right['word_sha256_pcm'] if 'word_sha256_pcm' in left and 'word_sha256_pcm' in right else None),
                    dtw_rms_logmel_db={mode:dtw(cache[(a,i,mode)],cache[(b,i,mode)]) for mode in ('target','interword','context')
                                      if (a,i,mode) in cache and (b,i,mode) in cache}))
    return dict(controls={k:[{'file':f.name,'pcm_sha256':hashlib.sha256(pcm(f).tobytes()).hexdigest()} for f in fs] for k,fs in groups.items()},
                cases=data,windows=windows,pairs=pairs,human_listening='pending',
                method='Compare separately timed words only. Three-bin LPC envelope distances to same-speaker AY/IY and approved /faɪ/. Matched-carrier pairs use 25 ms log-Mel frames and DTW. Variability on repeated requests prevents interpreting every difference as a phoneme. Alignment metadata alone cannot establish pronunciation or omission.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('primary',type=Path)
    p.add_argument('--supplement',type=Path)
    for key in ('controls','approved','out'):
        p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args()
    report=analyse(a.primary,a.supplement,a.controls,a.approved)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    print('cases',len(report['cases']),'comparisons',len(report['pairs']))
