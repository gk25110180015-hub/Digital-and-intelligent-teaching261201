"""Fit a selected syllable to the surrounding voice without changing its vowel identity.

Pitch uses Praat's pitch-synchronous overlap-add. Duration uses deterministic
waveform-similarity overlap-add, preserving the frequencies of the source
grains. Only the voicing-conditioned tilt and gain stages affect vocal colour.
"""
import numpy as np


def _voice(x, sr, pm):
    sound=pm.Sound(x.astype(float)/32768.,sr)
    pitch=sound.to_pitch_ac(time_step=.005,pitch_floor=105,pitch_ceiling=520)
    t=pitch.xs()
    f=pitch.selected_array["frequency"]
    rms=np.array([sound.get_rms(max(0,z-.012),min(sound.duration,z+.012)) for z in t])
    strength=pitch.selected_array["strength"]
    usable=(f>0)&(strength>=.48)&(rms>=max(.001,float(rms.max())*.065))
    return sound,t[usable],f[usable],rms[usable]


def _robust(x):
    return float(np.median(x))


def _smooth_contour(t,f,r,positions,default):
    # Weight reliable original vowel frames by proximity, softly limiting the
    # influence of a mismatched consonant or an accidental octave excursion.
    values=[]
    for p in positions:
        nearby=np.abs(t-p)<.080
        vals=f[nearby]
        if not len(vals):
            values.append(default)
        else:
            keep=r[nearby]>=np.percentile(r[nearby],25)
            values.append(_robust(vals[keep]))
    return np.asarray(values)


def _harmonic_tilt(sound,times,f0):
    """Median H1–H2 corrected with the local Burg-estimated first two formants."""
    formant=sound.to_formant_burg(.01,5,5500,.025,50)
    x=sound.values[0]
    sr=sound.sampling_frequency
    length=round(.04*sr)
    window=np.hanning(length)
    freq=np.fft.rfftfreq(4096,1/sr)
    result=[]
    for t,f in zip(times[::3],f0[::3]):
        a=round(sr*t)-length//2
        if a<0 or a+length>len(x):
            continue
        spec=np.abs(np.fft.rfft(x[a:a+length]*window,4096))
        harmonic=[np.max(spec[np.abs(freq-n*f)<max(15,.065*n*f)]) for n in (1,2)]
        if min(harmonic)<=1e-8:
            continue
        response=np.zeros(2)
        for n in (1,2):
            pole=formant.get_value_at_time(n,t)
            bw=formant.get_bandwidth_at_time(n,t)
            if not np.isfinite(pole+bw) or not 20<bw<700:
                continue
            hz=np.array([f,2*f])
            response-=10*np.log10((pole*pole-hz*hz)**2+(bw*hz)**2)
        value=20*np.log10(harmonic[0]/harmonic[1])-(response[0]-response[1])
        result.append(float(np.clip(value,-24,24)))
    return _robust(result) if result else None


def _duration_map(t,f,r,duration,target_duration):
    # Preserve every donor region. Give a longer window chiefly to the
    # periodic nucleus and closing vowel, avoiding a stretched breath release.
    reliable=(r>=.25*np.max(r))
    first=t[reliable][0]
    gaps=np.flatnonzero(np.diff(t[reliable])>.025)
    core_end=t[reliable][gaps[0]] if len(gaps) else t[reliable][-1]
    later=t[t>core_end+.035]
    coda_start=later[0] if len(later) else core_end
    axis=np.linspace(0,duration,257)
    kernel=lambda a,b: np.clip((axis-a)/.012,0,1)*np.clip((b-axis)/.012,0,1)
    nucleus=kernel(max(0,first-.016),core_end+.022)
    coda=kernel(max(coda_start-.012,core_end+.022),min(t[-1]+.008,duration))
    friction=np.clip((first-axis)/.012,0,1)
    weights=.52+.20*friction+1.30*nucleus+.94*coda
    integrated=np.r_[0,np.cumsum((weights[:-1]+weights[1:])*.5*np.diff(axis))]
    return axis,target_duration*integrated/integrated[-1],first,core_end


def _wsola(x,source_times,target_times,count,sr):
    # Fixed-size grains retain the vocal-tract response. Search around the
    # inverse time map for the phase that agrees with the already placed grain.
    hop=round(.008*sr)
    width=4*hop
    search=round(.0055*sr)
    win=np.hanning(width+2)[1:-1]
    source=np.pad(x,(width,width),mode="reflect")
    mix=np.zeros(count+2*width)
    weights=np.zeros_like(mix)
    for center in range(0,count+width//2,hop):
        dst=center+width//2
        nominal=round(sr*np.interp(center/sr,target_times,source_times))+width//2
        low=max(0,nominal-search)
        high=min(len(source)-width,nominal+search)
        ref=mix[dst:dst+width-hop]
        weight=weights[dst:dst+width-hop]
        idx=nominal
        if center and np.count_nonzero(weight>.2)>hop:
            known=weight>.2
            start=np.flatnonzero(known)[0]
            stop=np.flatnonzero(known)[-1]+1
            previous=ref[start:stop]/weight[start:stop]
            region=source[low+start:high+stop]
            cross=np.correlate(region,previous,"valid")
            sq=np.r_[0.,np.cumsum(region*region)]
            energy=np.maximum(sq[len(previous):]-sq[:-len(previous)],1e-12)
            corr=cross/(np.sqrt(energy)*max(1e-7,np.linalg.norm(previous)))
            # Avoid a large repeated/skipped transient on near-ties.
            choice=np.argmax(corr-.012*(np.abs(np.arange(len(corr))+low-nominal)/search)**2)
            idx=low+int(choice)
        mix[dst:dst+width]+=source[idx:idx+width]*win
        weights[dst:dst+width]+=win
    return mix[width:width+count]/np.maximum(weights[width:width+count],1e-9)


def adapt_syllable(donor,left_context,right_context,original_window,sample_rate=24000):
    """Return an exact-window mono PCM16 and provenance. No adjoining samples are modified."""
    sr=sample_rate
    arrays=[np.asarray(s) for s in (donor,left_context,right_context,original_window)]
    if sr!=24000 or any(a.ndim!=1 or a.dtype!=np.int16 for a in arrays):
        raise ValueError("Expected separate mono 24 kHz signed 16-bit PCM segments")
    donor,left,right,original=arrays
    if min(len(left),len(right))<.07*sr or min(len(donor),len(original))<.12*sr:
        raise ValueError("Insufficient speech context")
    try:
        import parselmouth as pm
        from parselmouth.praat import call
    except ImportError as exc:
        raise RuntimeError("Contextual pitch adaptation requires praat-parselmouth==0.4.6") from exc
    ds,dt,df,dr=_voice(donor,sr,pm)
    ls,lt,lf,lr=_voice(left[-int(.6*sr):],sr,pm)
    rs,rt,rf,rr=_voice(right[:int(.6*sr)],sr,pm)
    os,ot,of,orr=_voice(original,sr,pm)
    if min(map(len,[df,lf,rf,of]))<4:
        raise ValueError("Insufficient reliable voiced frames in donor or context")
    # Use the last/first voiced frames on either side, including across pauses.
    lmask=lt>=lt[-1]-.18
    rmask=rt<=rt[0]+.18
    left_f=_robust(lf[lmask])
    right_f=_robust(rf[rmask])
    orig_f=_robust(of)
    register=float(np.exp(np.dot([.17,.25,.58],np.log([left_f,right_f,orig_f]))))
    source_axis,target_axis,first,core_end=_duration_map(dt,df,dr,ds.duration,os.duration)
    positions=np.linspace(0,os.duration,9)
    old=_smooth_contour(ot,of,orr,positions,orig_f)
    bridge=np.exp(np.linspace(np.log(left_f),np.log(right_f),len(positions)))
    trajectory=np.exp(.50*np.log(old)+.30*np.log(bridge)+.20*np.log(register))
    trajectory=np.clip(trajectory,register*.85,register*1.17)
    manipulation=call(ds,"To Manipulation",.005,105,520)
    tier=call(manipulation,"Extract pitch tier")
    call(tier,"Remove points between",0,ds.duration)
    for pos,target in zip(positions,trajectory):
        call(tier,"Add point",float(np.interp(pos,target_axis,source_axis)),float(target))
    call([tier,manipulation],"Replace pitch tier")
    pitched=call(manipulation,"Get resynthesis (overlap-add)").values[0]
    warped=_wsola(pitched,source_axis,target_axis,len(original),sr)
    donor_tilt=_harmonic_tilt(ds,dt,df)
    context_tilt=[_harmonic_tilt(s,t,f) for s,t,f in (
        (ls,lt[lmask],lf[lmask]),(rs,rt[rmask],rf[rmask]),(os,ot,of))]
    tilts=[k for k in context_tilt if k is not None]
    # Mild slope at harmonic frequencies only. It cannot move formants, and
    # the fricative retains its original high-frequency spectral shape.
    tilt=0. if donor_tilt is None or not tilts else float(np.clip(.30*(_robust(tilts)-donor_tilt),-1.8,1.8))
    output_time=np.arange(len(warped))/sr
    source_time=np.interp(output_time,target_axis,source_axis)
    vowel_gate=np.clip((source_time-first+.012)/.025,0,1)
    padded=np.pad(warped,(1024,1024),mode="reflect")
    hz=np.fft.rfftfreq(len(padded),1/sr)
    amplitude=10**(-tilt*np.clip(np.log2(np.maximum(hz,100)/900),-1.4,1.8)/20)
    filtered=np.fft.irfft(np.fft.rfft(padded)*amplitude,len(padded))[1024:-1024]
    warped+=vowel_gate*(filtered-warped)
    # Match the syllabic energy level and its later vowel release to the
    # local narration without copying Chinese phonetic content.
    ws,wt,wf,wr=_voice(np.rint(np.clip(warped,-.99,.99)*32768).astype("<i2"),sr,pm)
    if len(wr)<4:
        raise ValueError("Pitch resynthesis lost the voiced vowel")
    reference_level=float(np.exp(np.mean(np.log([_robust(lr[lmask]),_robust(rr[rmask]),_robust(orr)]))))
    core=np.interp(core_end,source_axis,target_axis)
    early=wr[wt<=core+.03]
    base_gain=float(np.clip(reference_level/max(1e-5,_robust(early if len(early) else wr)),.65,1.9))
    late=wr[wt>=os.duration*.68]
    tail_gain=float(np.clip(.80*_robust(rr[rmask])/max(1e-5,_robust(late) if len(late) else reference_level),
                            base_gain,base_gain*2.10))
    if core<os.duration*.85:
        gain=np.interp(output_time,[0,core,os.duration*.85,os.duration],
                       [base_gain,base_gain,tail_gain,tail_gain])
    else:
        gain=base_gain
    output=warped*gain
    peak=float(np.abs(output).max())
    limiter=min(1,.94/max(peak,1e-8))
    result=np.rint(output*limiter*32768).astype("<i2")
    final_sound,at,af,ar=_voice(result,sr,pm)
    if len(af)<4:
        raise ValueError("Adaptation lost the voiced target")
    reliable=lambda f,r: _robust(f[r>=.16*np.max(r)])
    rms_threshold=max(.0008,.025*float(ar.max()))
    env=np.sqrt(np.convolve((result.astype(float)/32768.)**2,np.ones(121)/121,"same"))
    audible=np.flatnonzero(env>=rms_threshold)
    if not len(audible):
        raise ValueError("Invalid resynthesis amplitude")
    details=dict(method="Praat pitch-synchronous overlap-add; deterministic WSOLA duration; vowel-only spectral tilt",
                 praat_version=pm.PRAAT_VERSION,layout="full_calibrated_window",sample_rate=sr,
                 onset_sample=int(audible[0]),end_sample=int(audible[-1]+1),
                 donor_samples=len(donor),output_samples=len(result),donor_f0_hz=reliable(df,dr),
                 left_edge_f0_hz=left_f,right_edge_f0_hz=right_f,native_window_f0_hz=orig_f,
                 target_register_hz=register,output_f0_hz=reliable(af,ar),
                 target_pitch_hz=np.round(trajectory,2).tolist(),
                 donor_corrected_h1_h2_db=donor_tilt,context_corrected_h1_h2_db=context_tilt,
                 output_corrected_h1_h2_db=_harmonic_tilt(final_sound,at,af),
                 donor_voiced_rms_dbfs=float(20*np.log10(_robust(dr))),
                 context_target_voiced_rms_dbfs=float(20*np.log10(reference_level)),
                 output_voiced_rms_dbfs=float(20*np.log10(_robust(ar))),
                 applied_vowel_tilt_db_per_octave=tilt,core_gain_db=float(20*np.log10(base_gain*limiter)),
                 release_gain_db=float(20*np.log10(tail_gain*limiter)),
                 source_core_s=[first,core_end],output_core_s=np.interp([first,core_end],source_axis,target_axis).tolist(),
                 human_listening="pending")
    return result,details
