"""Decode the rendered MP4 and compare both the word mark and the adjacent-word gap."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import numpy as np

from examples.m1.audit_phi_continuity import pcm,quality_profile
from examples.m1.extract_phi_donors import frame_features,groups,locate


def read(path):
    return json.loads(path.read_bytes())


def evaluate(x,controls):
    profile=quality_profile(x)
    result={'samples':len(x),'voiced_frames':profile['voiced_frames']}
    if 'envelope_db' in profile:
        result['distance_db']={k:round(float(np.mean([np.sqrt(np.mean((np.array(profile['envelope_db'])-t)**2)) for t in templates])),3)
                               for k,templates in controls.items()}
    try:
        lo,hi,landmarks=locate(x,False)
        result.update(fricative_plus_voiced_nucleus=landmarks,acoustic_activity_samples=[lo,hi])
    except ValueError as error:
        result['frication_landmark_unresolved']=str(error)
    # The older donor locator rejects nuclei shorter than 12 frames. Keep its
    # verdict intact and expose independent short-word frame observations.
    if len(x)>=480:
        t,level,periodicity,high_fraction=frame_features(x).T
        peak=level.max()
        voiced=groups((level>.12*peak)&(periodicity>.68),2)
        nuclei=[g for g in voiced if len(g)>=4]
        if nuclei:
            core=max(nuclei,key=lambda g:np.sum(level[g]**2))
            before=(t<t[core[0]])&(t>=t[core[0]]-4800)
            noise=before&(level>max(2.,peak*.008))&(periodicity<.64)&(high_fraction>.12)
            active=np.flatnonzero(noise)
            result['word_frame_observations']=dict(voiced_nucleus_frame_count=len(core),
                nucleus_center_ms=[float(t[core[0]]/24),float(t[core[-1]]/24)],
                leading_noise_frame_count=len(active),
                leading_noise_center_ms=[float(t[active[0]]/24),float(t[active[-1]]/24)] if len(active) else None,
                leading_noise_median_high_fraction=round(float(np.median(high_fraction[active])),4) if len(active) else None,
                nucleus_median_high_fraction=round(float(np.median(high_fraction[core])),4))
    return result


def audit(args):
    official=read(args.film_check)
    units={u['utterance_id']:u for u in read(args.bundle)['utterances']}
    movie_hash=hashlib.sha256(args.video.read_bytes()).hexdigest()
    if movie_hash not in [m['sha256'] for m in official['movies']]:
        raise ValueError('Scored MP4 differs from the verified film')
    decoded=np.frombuffer(subprocess.check_output([str(args.ffmpeg),'-nostdin','-v','error','-i',str(args.video),
                         '-map','0:a:0','-ac','1','-ar','24000','-f','s16le','-']),'<i2')
    names={'AY':[args.controls/f'reference-{w}-word.wav' for w in ('fight','five')],
           'IY':[args.controls/f'reference-{w}-word.wav' for w in ('feet','feed')],
           'approved_fai':[args.approved]}
    controls={k:[np.asarray(quality_profile(pcm(path))['envelope_db']) for path in paths] for k,paths in names.items()}
    rows=[]
    for row in official['windows']:
        uid=row['cue']
        unit=units[uid]
        events=unit['events']
        indices=[i for i,e in enumerate(events) if e['spoken_span']==row['spoken_span']]
        if len(indices)!=1 or row['status'] not in ('measured','insufficient_voicing_or_controls'):
            raise ValueError('No independent source token for '+uid)
        i=indices[0]
        if not 0<i<len(events)-1:
            raise ValueError('Expected two timed Chinese neighbors for '+uid)
        start,end=row['encoded_window_samples']
        offset=start-round(events[i]['start_s']*24000)
        if end-offset!=round(events[i]['end_s']*24000):
            raise ValueError('Inconsistent clocks for '+uid)
        a=offset+round(events[i-1]['end_s']*24000)
        b=offset+round(events[i+1]['start_s']*24000)
        if not 0<=a<=start<end<=b<=len(decoded):
            raise ValueError('Out-of-order boundary for '+uid)
        rows.append(dict(cue=uid,symbol='φ'+events[i+1]['text'],before=events[i-1]['text'],after=events[i+1]['text'],
                         marked_film_samples=[start,end],interword_film_samples=[a,b],
                         marked=evaluate(decoded[start:end],controls),interword=evaluate(decoded[a:b],controls),
                         verified_master_correlation=row['correlation'],cue_pcm_sha256=unit['pcm_sha256']))
    if len(rows)!=8 or len(set(r['cue'] for r in rows))!=4:
        raise ValueError('Expected exactly eight occurrences in four full native sentences')
    return dict(movie_sha256=movie_hash,decoded_samples=len(decoded),sample_rate=24000,windows=rows,human_listening='pending',
                controls={k:[dict(file=p.name,pcm_sha256=hashlib.sha256(pcm(p).tobytes()).hexdigest()) for p in paths] for k,paths in names.items()},
                method='Decoded MP4 mono PCM. Compare three-bin voiced LPC spectra with two same-speaker AY and two IY controls and approved /faɪ/. Adjacent-word ranges include possible pauses. Frication plus a voiced nucleus is an acoustic landmark and does not certify consonant identity. A short nominal token may omit real speech.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('video','film_check','bundle','controls','approved','output'):
        parser.add_argument(name,type=Path)
    parser.add_argument('--ffmpeg',default='ffmpeg')
    args=parser.parse_args()
    result=audit(args)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    for row in result['windows']:
        print(row['cue'],row['symbol'],row['marked'].get('distance_db'),row['interword'].get('distance_db'),flush=True)
