"""Offline measurements on actual 24 kHz sentence WAVs; reads no synthesis settings as acoustic evidence.

python audit_phi_continuity.py ORIGINALS CURRENT APPLIED.json approved-donor.wav report.json
    [--previous PREVIOUS --previous-applied OLD-APPLIED.json]
    [--film-wav decoded.mp4.wav --timeline timeline-final.json --group page_01.mp4]
    [--previous-film-wav decoded-before.wav --previous-timeline before-timeline.json --previous-group page_01.mp4]
    [--original-bundle native-audio_bundle.json --quality-controls english-reference-wavs/]
ORIGINALS, CURRENT and PREVIOUS can be project roots or directories containing CUE.wav.
The optional English reference directory contains reference-{fight,five,feet,feed}-word.wav.
"""
import argparse
import hashlib
import json
import wave
from pathlib import Path

import numpy as np

SR = 24000


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def pcm(path):
    with wave.open(str(path)) as w:
        if (w.getframerate(), w.getsampwidth(), w.getnchannels()) != (SR, 2, 1):
            raise ValueError(f"Expected mono 24 kHz PCM16: {path}")
        x=np.frombuffer(w.readframes(w.getnframes()), "<i2")
        if not x.size or x.size!=w.getnframes():
            raise ValueError(f"Truncated audio: {path}")
        return x


def file_for(root,uid):
    path=root/(uid+".wav")
    if path.is_file():
        return path
    bundle=read(root/"narration/audio_bundle.json")
    return root/next(u["audio_path"] for u in bundle["utterances"] if u["utterance_id"]==uid)


def rounded(value):
    return round(float(value),3) if np.isfinite(value) else None


def features(x):
    """Thirty-ms frames, 5-ms hop. Measure periodic speech separately from frication and breath."""
    frames=[]
    n=720
    lags=np.arange(42,205)
    hz=np.fft.rfftfreq(n,1/SR)
    bands=np.array([150,300,550,850,1250,1800,2550,3500,5000,7500,10500])
    for i in range(0,len(x)-n+1,120):
        y=x[i:i+n].astype(float)/32768
        db=10*np.log10(np.mean(y*y)+1e-12)
        z=y-y.mean()
        energy=np.r_[0,np.cumsum(z*z)]
        corr=np.correlate(z,z,"full")[n-1:][lags]
        corr/=np.sqrt(np.maximum(energy[-1-lags]*(energy[-1]-energy[lags]),0))+1e-12
        peak=(corr[1:-1]>corr[:-2])&(corr[1:-1]>=corr[2:])&(corr[1:-1]>=max(.55,corr.max()*.90))
        peaks=np.flatnonzero(peak)+1
        f0=SR/lags[peaks[0]] if peaks.size and db>=-44 else np.nan
        spect=np.abs(np.fft.rfft(z*np.hanning(n)))**2
        spec=np.array([10*np.log10(spect[(hz>=a)&(hz<b)].sum()+1e-12) for a,b in zip(bands,bands[1:])])
        frames.append((f0,db,spec-spec.mean()))
    voice=[f for f in frames if np.isfinite(f[0])]
    if len(voice)<3:
        return {"voiced_frames":len(voice), "voiced_ms":5*len(voice)}
    f0,db,spec=zip(*voice)
    thirds=np.array_split(np.arange(len(voice)),3)
    # End F0 uses several frames and can still include creak, especially at
    # Chinese tone boundaries. It is descriptive, not an intonation target.
    return dict(voiced_frames=len(voice),voiced_ms=5*len(voice),median_f0_hz=rounded(np.median(f0)),
                first_f0_hz=rounded(np.median(f0[:4])),last_f0_hz=rounded(np.median(f0[-4:])),
                voiced_dbfs=rounded(np.median(db)),envelope_db=np.round(np.median(spec,axis=0),2).tolist(),
                f0_thirds_hz=[rounded(np.median(np.asarray(f0)[part])) for part in thirds],
                spectral_thirds_db=[np.round(np.median(np.asarray(spec)[part],axis=0),2).tolist() for part in thirds])


def longest_quiet(x):
    """Longest consecutive 5-ms frames below -50 dBFS. Uses the delivered samples."""
    count=len(x)//120
    if not count:
        return 0
    frames=x[:count*120].astype(float).reshape(-1,120)/32768
    flags=np.sqrt(np.mean(frames**2,axis=1)) < 10**(-50/20)
    transitions=np.flatnonzero(np.diff(np.r_[False,flags,False].astype(int)))
    return int(5*max((b-a for a,b in zip(transitions[::2],transitions[1::2])),default=0))


def measure(x, bounds, syllable):
    lo,hi=bounds
    a,b=syllable
    if not (0<=lo<=a<b<=hi<=len(x)):
        raise ValueError("Word and edit bounds do not fit the actual WAV")
    left=features(x[max(0,lo-6000):lo])
    right=features(x[hi:hi+6000])
    term=features(x[a:b])
    neighbors=[f for f in (left,right) if "median_f0_hz" in f]
    distances={}
    if "median_f0_hz" in term and "median_f0_hz" in right:
        distances["pitch_gap_to_following_chinese_st"]=rounded(12*np.log2(term["median_f0_hz"]/right["median_f0_hz"]))
        distances["level_gap_to_following_chinese_db"]=rounded(term["voiced_dbfs"]-right["voiced_dbfs"])
    if neighbors and "median_f0_hz" in term:
        # Use both neighbors, pooling their median estimates on a log pitch
        # scale. Different surrounding tones explain some natural residual gap.
        fref=np.exp(np.median(np.log([f["median_f0_hz"] for f in neighbors])))
        eref=np.median([f["voiced_dbfs"] for f in neighbors])
        # Spectral envelopes differ naturally across vowels. Report the distance
        # separately; it is a description of balance, not a vowel identity test.
        sref=np.median([f["envelope_db"] for f in neighbors],axis=0)
        distances.update(pitch_gap_st=rounded(12*np.log2(term["median_f0_hz"]/fref)),
                         level_gap_db=rounded(term["voiced_dbfs"]-eref),
                         envelope_gap_db=rounded(np.sqrt(np.mean((np.array(term["envelope_db"])-sref)**2))))
    # A seam click is a waveform derivative, independent of the pitch and
    # timbre metrics. Normalize by full scale (not a quiet neighboring frame).
    ds=[abs(int(x[k])-int(x[k-1])) for k in (lo,hi,b) if 0<k<len(x)]
    distances.update(edge_step_dbfs=rounded(20*np.log10(max(ds+[1])/32768)),
                     tail_quiet_ms=longest_quiet(x[max(lo,hi-3360):min(len(x),hi+1200)]))
    return dict(edit_samples=list(bounds),syllable_samples=list(syllable),word=term,
                left=left,right=right,**distances)


def from_applied(applied):
    return {c["cue"]:c["edits"] for c in read(applied)["affected_cues"]}


def corr(x,y):
    a=x.astype(float);b=y.astype(float)
    return rounded(np.dot(a,b)/(np.linalg.norm(a)*np.linalg.norm(b)+1e-12))


def quality_profile(samples):
    """LPC envelope and excitation proxies on energetic, periodic vowel frames."""
    taps=np.arange(-24,25)
    fir=np.sinc(.47*taps)*np.hamming(len(taps))
    x=np.convolve(samples.astype(float),fir/fir.sum(),mode="same")[::2]
    size=384
    order=14
    rate=12000
    fft=1024
    hz=np.fft.rfftfreq(fft,1/rate)
    edges=np.geomspace(200,4400,21)
    weights=np.array([np.maximum(0,np.minimum((hz-a)/(b-a),(c-hz)/(c-b)))
                      for a,b,c in zip(edges,edges[1:],edges[2:])])
    weights/=weights.sum(axis=1,keepdims=True)
    offsets=np.arange(23,105)
    frames=[]
    for start in range(0,len(x)-size+1,60):
        frame=x[start:start+size]
        frame=frame-frame.mean()
        rms=np.sqrt(np.mean(frame**2))
        if rms<1:
            continue
        ac=np.correlate(frame,frame,"full")[size-1:]
        sums=np.r_[0,np.cumsum(frame**2)]
        rho=ac[offsets]/(np.sqrt(np.maximum(sums[-1-offsets]*(sums[-1]-sums[offsets]),0))+1e-10)
        peaks=np.flatnonzero((rho[1:-1]>rho[:-2])&(rho[1:-1]>=rho[2:])&
                             (rho[1:-1]>=max(.55,.90*rho.max())))+1
        if not len(peaks):
            continue
        lag=int(offsets[peaks[0]])
        pre=frame[1:]-.96*frame[:-1]
        weighted=pre*np.hamming(len(pre))
        ac=np.correlate(weighted,weighted,"full")[len(weighted)-1:len(weighted)+order]
        matrix=ac[np.abs(np.arange(order)[:,None]-np.arange(order))]
        coefficients=np.r_[1.,-np.linalg.solve(matrix+np.eye(order)*ac[0]*1e-7,ac[1:])]
        env=weights@(1/np.maximum(np.abs(np.fft.rfft(coefficients,fft))**2,1e-10))
        env=10*np.log10(np.maximum(env,1e-10)); env-=env.mean()
        # Remove modeled vocal-tract resonances with an inverse LPC filter.
        # Allow a fractional-period mismatch under pitch change. Report NCCF
        # directly; on this residual it is not the Praat HNR measure.
        residual=np.convolve(pre,coefficients,mode="valid")
        def correlation(i):
            a,b=residual[:-i],residual[i:]
            return np.dot(a,b)/(np.linalg.norm(a)*np.linalg.norm(b)+1e-12)
        periodicity=max(correlation(offset) for offset in range(lag-2,lag+3))
        crest=20*np.log10(np.percentile(np.abs(residual),99)/(np.sqrt(np.mean(residual**2))+1e-12))
        frames.append((rms,env,periodicity,crest))
    peak=max((f[0] for f in frames),default=0)
    core=[f for f in frames if f[0]>=.14*peak]
    if len(core)<6:
        return {"voiced_frames":len(core)}
    thirds=np.array_split(np.arange(len(core)),3)
    def trajectory(i):
        return np.round([np.median([core[j][i] for j in indices],axis=0) for indices in thirds],4).tolist()
    return dict(voiced_frames=len(core),envelope_db=trajectory(1),
                residual_nccf=trajectory(2),residual_crest_db=trajectory(3))


def control_distances(profile,controls):
    if "envelope_db" not in profile:
        return None
    result={}
    for group,items in controls.items():
        usable=[item["features"] for item in items if "envelope_db" in item["features"]]
        if usable:
            result[group]={}
            for key in ("envelope_db","residual_nccf","residual_crest_db"):
                # Compare whole trajectories and weight every reference word equally.
                gaps=[np.sqrt(np.mean((np.asarray(profile[key])-np.asarray(ref[key]))**2)) for ref in usable]
                result[group][key+"_rms_gap"]=rounded(np.mean(gaps))
    return result


def quality_controls(args,originals):
    controls={}
    if args.quality_controls:
        for group,names in (("English_AY",("fight","five")),("English_IY",("feet","feed"))):
            controls[group]=[]
            for name in names:
                data=pcm(args.quality_controls/("reference-"+name+"-word.wav"))
                controls[group].append(dict(word=name,pcm_sha256=hashlib.sha256(data.tobytes()).hexdigest(),
                                            features=quality_profile(data)))
    if args.original_bundle:
        controls["Chinese_ai"]=[]
        for cue in read(args.original_bundle)["utterances"]:
            uid=cue["utterance_id"]
            if uid not in originals:
                continue
            data=originals[uid]
            if hashlib.sha256(data.tobytes()).hexdigest()!=cue["pcm_sha256"]:
                raise ValueError("Mandarin references disagree with the original bundle "+uid)
            for event in cue["events"]:
                if event["text"] not in ("在","再","来"):
                    continue
                a,b=[round(event[key]*SR) for key in ("start_s","end_s")]
                control=data[a:b]
                controls["Chinese_ai"].append(dict(cue=uid,word=event["text"],samples=[a,b],
                    pcm_sha256=hashlib.sha256(control.tobytes()).hexdigest(),features=quality_profile(control)))
    return controls


def load_film(path,timeline,group):
    if not path and not timeline:
        return None, {}
    if not (path and timeline and group):
        raise ValueError("Decoded film verification needs its own WAV, timeline, and group name")
    selected=next(g for g in read(timeline)["groups"] if g["filename"]==group)
    return pcm(path), {u["utterance_id"]:u for u in selected["utterances"]}


def decoded_cue(master,film,anchors,uid):
    if film is None:
        return master
    cue=anchors[uid]; a=cue["audio_sample_start"]
    measured=film[a:a+len(master)]
    if cue["audio_sample_count"]!=len(master) or len(measured)!=len(master) or corr(master,measured)<.95:
        raise ValueError("Decoded film disagrees with supplied timeline or master "+uid)
    return measured


def audit(args):
    current=from_applied(args.applied)
    prev=from_applied(args.previous_applied) if args.previous_applied else {}
    if bool(args.previous)!=bool(args.previous_applied):
        raise ValueError("Provide both --previous and --previous-applied")
    if args.previous and set(prev)!=set(current):
        raise ValueError("Previous and current reports cover different cues")
    film,anchors=load_film(args.film_wav,args.timeline,args.group)
    old_film,old_anchors=load_film(args.previous_film_wav,args.previous_timeline,args.previous_group or args.group)
    if old_film is not None and not (args.previous and film is not None):
        raise ValueError("Provide the previous master and both decoded editions for a film-to-film comparison")
    donor_pcm=pcm(args.donor)
    donor_features=features(donor_pcm)
    donor_sha=hashlib.sha256(donor_pcm.tobytes()).hexdigest()
    if read(args.applied)["donor"]["syllable_sha256"]!=donor_sha:
        raise ValueError("Supplied donor differs from applied.json")
    originals={uid:pcm(file_for(args.originals,uid)) for uid in current}
    controls=quality_controls(args, originals)
    rows=[]
    for uid,edits in current.items():
        original=originals[uid]; master=pcm(file_for(args.current,uid))
        measured=decoded_cue(master,film,anchors,uid)
        old_master=pcm(file_for(args.previous,uid)) if args.previous else None
        old=decoded_cue(old_master,old_film,old_anchors,uid) if old_master is not None else None
        old_by_span={tuple(e["spoken_span"]):e for e in prev.get(uid,[])}
        last_src=last_out=0
        for e in edits:
            lo,hi=e["source_window_samples"]; a,b=e["output_window_samples"]
            if not np.array_equal(original[last_src:lo],master[last_out:a]):
                raise ValueError("Unrelated master PCM changed "+uid)
            last_src,last_out=hi,b
            row=dict(cue=uid,span=e["spoken_span"],source=measure(original,[lo,hi],[lo,hi]),
                     current=measure(measured,[a,b],e["actual_inserted_syllable_samples"]),
                     cue_pcm_sha256=hashlib.sha256(measured.tobytes()).hexdigest())
            if film is not None:
                row["decoded_edit_pcm_correlation"]=corr(master[a:b],measured[a:b])
                if row["decoded_edit_pcm_correlation"] < .95:
                    raise ValueError("Decoded film has different audio in edited interval "+uid)
            if old is not None:
                previous=old_by_span[tuple(e["spoken_span"])]
                row["same_calibrated_source_window"]=previous["source_window_samples"]==[lo,hi]
                row["previous_source_window_samples"]=previous["source_window_samples"]
                row["previous"]=measure(old,previous["output_window_samples"],previous["actual_inserted_syllable_samples"])
                row["previous_cue_pcm_sha256"]=hashlib.sha256(old.tobytes()).hexdigest()
                if old_film is not None:
                    oa,ob=previous["output_window_samples"]
                    row["previous_decoded_edit_pcm_correlation"]=corr(old_master[oa:ob],old[oa:ob])
                    if row["previous_decoded_edit_pcm_correlation"] < .95:
                        raise ValueError("Previous film differs in edited interval "+uid)
            local_reference = e.get("context_match",{}).get("vowel_reference")
            local_spectrum = None
            if local_reference:
                ra, rb = local_reference["samples"]
                ref = original[ra:rb]
                if (local_reference["text"] != "在" or
                        hashlib.sha256(ref.tobytes()).hexdigest() != local_reference["pcm_sha256"]):
                    raise ValueError("Changed same-sentence Chinese vowel reference")
                local_spectrum = features(ref).get("envelope_db")
                row["reference_word_samples"] = [ra,rb]
            for variant in ("source","previous","current"):
                desc=row.get(variant,{})
                spectrum = desc.get("word",{}).get("envelope_db")
                if local_spectrum is not None and spectrum is not None:
                    desc["same_sentence_zai_band_gap_db"] = rounded(np.sqrt(np.mean(
                        (np.asarray(spectrum)-np.asarray(local_spectrum))**2)))
                curve=desc.get("word",{}).get("spectral_thirds_db")
                if curve and "spectral_thirds_db" in donor_features:
                    desc["donor_envelope_trajectory_distance_db"]=rounded(np.sqrt(np.mean(
                        (np.array(curve)-np.array(donor_features["spectral_thirds_db"]))**2)))
                if controls and desc:
                    start,end=desc["syllable_samples"]
                    audio={"source":original,"previous":old,"current":measured}[variant]
                    profile=quality_profile(audio[start:end])
                    desc["vowel_quality"]=profile
                    desc["comparable_vowel_distances"]=control_distances(profile,controls)
            rows.append(row)
        if not np.array_equal(original[last_src:],master[last_out:]):
            raise ValueError("Unrelated master tail changed "+uid)
    def med(k,label):
        vals=[abs(row[k][label]) for row in rows if label in row[k] and row[k][label] is not None]
        return rounded(np.median(vals)) if vals else None
    summary={}
    for label in ["pitch_gap_st","pitch_gap_to_following_chinese_st","level_gap_db","envelope_gap_db","tail_quiet_ms",
                  "same_sentence_zai_band_gap_db"]:
        summary[label]={k:med(k,label) for k in (("source","previous","current") if prev else ("source","current"))}
        if prev:
            pairs=[(abs(r["previous"][label]),abs(r["current"][label])) for r in rows
                   if label in r["previous"] and label in r["current"]]
            summary[label].update(measured_pairs=len(pairs),reduced=sum(n<o for o,n in pairs))
    quality_summary={}
    for group in controls:
        quality_summary[group]={}
        for key in ("envelope_db_rms_gap","residual_nccf_rms_gap","residual_crest_db_rms_gap"):
            values={}
            for edition in (("source","previous","current") if prev else ("source","current")):
                values[edition]=[r[edition]["comparable_vowel_distances"][group][key] for r in rows
                                 if group in (r[edition]["comparable_vowel_distances"] or {})]
            stats={k:rounded(np.median(v)) if v else None for k,v in values.items()}
            if prev:
                pairs=[(r["previous"].get("comparable_vowel_distances") or {},
                        r["current"].get("comparable_vowel_distances") or {}) for r in rows]
                pairs=[(old[group][key],new[group][key]) for old,new in pairs if group in old and group in new]
                stats.update(measured_pairs=len(pairs),reduced=sum(new<old for old,new in pairs))
            quality_summary[group][key]=stats
    return dict(sample_rate=SR, approved_donor_pcm_sha256=donor_sha,donor=donor_features,
                quality_reference_controls=controls,quality_median_distances=quality_summary,
                quality_method="32-ms frames, 5-ms hop, downsampled to 12 kHz. Three voiced vowel phases. "
                "Compare mean-normalized LPC-14 envelopes (200–4400 Hz), inverse-LPC residual periodicity "
                "(NCCF at each frame's own F0) and residual 99th-percentile crest relative to RMS. "
                "Each reference word is equally weighted. Chinese /ai/ and English /aɪ/ are approximate counterparts. "
                "Residual proxies remain sensitive to pitch, register and vowel segmentation; neither identifies a speaker.",
                measured_audio="decoded_film_wav" if film is not None else "complete_cue_wav",
                previous_audio=("decoded_film_wav" if old_film is not None else "complete_cue_wav") if prev else None,
                timeline_sha256=hashlib.sha256(args.timeline.read_bytes()).hexdigest() if film is not None else None,
                previous_timeline_sha256=hashlib.sha256(args.previous_timeline.read_bytes()).hexdigest() if old_film is not None else None,
                occurrence_count=len(rows),outside_master_edits_pcm="identical",median_absolute_local_gaps=summary,
                human_listening="pending",limitations="F0 tracks strongly periodic speech. Breath and frication may be energetic yet unvoiced. "
                "Spectral balance varies with vowels. A smaller pitch or silence step does not establish that a splice sounds natural.",
                occurrences=rows)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ("originals","current","applied","donor","report"):
        p.add_argument(k,type=Path)
    for k in ("previous","previous-applied","film-wav","timeline","previous-film-wav","previous-timeline",
              "quality-controls","original-bundle"):
        p.add_argument("--"+k,type=Path)
    p.add_argument("--group")
    p.add_argument("--previous-group")
    args=p.parse_args()
    report=audit(args)
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf8")
    print(json.dumps(report["median_absolute_local_gaps"]))
