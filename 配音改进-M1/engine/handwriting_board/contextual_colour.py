"""Same-speaker voiced-vowel balance matching after contextual pitch adaptation."""
import hashlib
import numpy as np


BANDS=np.array([150,300,550,850,1250,1800,2550,3500,5000,7500,10500])


def _voiced_spectrum(x,sr):
    import parselmouth as pm
    sound=pm.Sound(x,sr)
    pitch=sound.to_pitch_ac(.005,105,pitch_ceiling=520)
    width=round(.03*sr)
    hz=np.fft.rfftfreq(width,1/sr)
    bins=[(hz>=a)&(hz<b) for a,b in zip(BANDS,BANDS[1:])]
    rows=[]
    for t,f,confidence in zip(pitch.xs(),pitch.selected_array["frequency"],pitch.selected_array["strength"]):
        begin=round(t*sr)-width//2
        frame=x[begin:begin+width] if begin>=0 else []
        if f<=0 or confidence<.63 or len(frame)!=width:
            continue
        level=np.sqrt(np.mean(frame**2))
        spec=np.abs(np.fft.rfft((frame-frame.mean())*np.hanning(width)))**2
        logs=np.array([10*np.log10(max(1e-12,np.sum(spec[use]))) for use in bins])
        rows.append((begin,t,f,level,logs-logs.mean()))
    if not rows:
        raise ValueError("No reliable voiced vowel in reference or target")
    peak=max(r[3] for r in rows)
    rows=[r for r in rows if r[3]>=max(.002,peak*.12)]
    if len(rows)<6:
        raise ValueError("Insufficient voiced reference for vowel balance matching")
    return rows,np.median([r[4] for r in rows],axis=0)


def _shaped(x,gains,sr):
    pad=1024
    padded=np.pad(x,(pad,pad),mode="reflect")
    hz=np.fft.rfftfreq(len(padded),1/sr)
    curve=np.interp(np.log(np.maximum(1,hz)),np.log(np.sqrt(BANDS[:-1]*BANDS[1:])),gains)
    filtered=np.fft.irfft(np.fft.rfft(padded)*10**(curve/20),n=len(padded))
    return filtered[pad:-pad]


def _hf(x,sr):
    # Smooth cutoff confines any copied source noise above the speech formants.
    hz=np.fft.rfftfreq(len(x),1/sr)
    high=np.clip((hz-5900)/1500,0,1)
    high=.5-.5*np.cos(np.pi*high)
    return np.fft.irfft(np.fft.rfft(x)*high,n=len(x))


def _aspiration(reference,rows,count,sr):
    # Cancel the periodic component at each measured local F0. Use only the
    # centres of strictly voiced frames. No reference consonant is copied.
    grain=round(.016*sr)
    hop=grain//2
    grains=[]
    anchor=round(.015*sr)-grain//2
    for begin,_,f,_,_ in rows[::2]:
        pos=begin+anchor
        lag=sr/f
        if pos<lag+1:
            continue
        u=np.arange(pos,pos+grain)
        residual=reference[u]-np.interp(u-lag,np.arange(len(reference)),reference)
        grains.append(_hf(residual*np.hanning(grain),sr))
    if len(grains)<2:
        return np.zeros(count)
    # Scattered deterministic grains avoid reiterating a syllable or transferring
    # its pitch contour. SHA-derived seed stabilizes the build for a fixed input.
    seed=int.from_bytes(hashlib.sha256(reference.tobytes()).digest()[:8],"big")
    rng=np.random.default_rng(seed)
    out=np.zeros(count+2*grain)
    for j in range(0,count+grain,hop):
        out[j:j+grain]+=grains[rng.integers(len(grains))]
    return out[hop:hop+count]


def _band_rms(x,rows,sr):
    width=round(.03*sr)
    return float(np.median([np.sqrt(np.mean(x[r[0]:r[0]+width]**2)) for r in rows]))


def _tract(frame):
    """Whiten the source on a pre-emphasized vowel using a short all-pole model."""
    pre=frame[1:]-.96*frame[:-1]
    weighted=pre*np.hamming(len(pre))
    order=24
    ac=np.correlate(weighted,weighted,'full')[len(pre)-1:len(pre)+order]
    indices=np.arange(order)
    matrix=ac[np.abs(indices[:,None]-indices)]
    coeff=np.r_[1.,-np.linalg.solve(matrix+np.eye(order)*max(1e-12,ac[0]*1e-5),ac[1:])]
    return coeff,pre


def _voiced_breath(x,reference,rows,sr):
    """Apply unpitched reference excitation through the donor's evolving vowel tract."""
    width=round(.03*sr)
    hop=width//4
    harmonics=[]
    for begin,_,f,_,_ in rows[::2]:
        frame=reference[begin:begin+width]
        coeff,pre=_tract(frame)
        residual=np.convolve(pre,coeff,'valid')
        lag=sr/f
        t=np.arange(int(np.ceil(lag)),len(residual))
        # Subtract the previous glottal period to retain predominantly turbulent
        # excitation. Reconstruction uses the donor tract rather than /zai/.
        grain=residual[t]-np.interp(t-lag,np.arange(len(residual)),residual)
        grain/=max(np.sqrt(np.mean(grain**2)),1e-8)
        harmonics.append(grain)
    seed=int.from_bytes(hashlib.sha256(reference.tobytes()).digest()[8:16],'big')
    rng=np.random.default_rng(seed)
    hz=np.fft.rfftfreq(width,1/sr)
    # Keep the dominant low harmonics, including F0/F1, out of the added noise.
    band=np.interp(hz,[0,600,1400,2500,8000,11500,12000],[0,0,.25,1,1,.3,0])
    taper=np.hanning(width)
    padded=np.pad(x,(width,width),mode='reflect')
    result=np.zeros(len(padded))
    weights=np.zeros_like(result)
    for pos in range(0,len(padded)-width+1,hop):
        frame=padded[pos:pos+width]
        level=np.sqrt(np.mean(frame**2))
        coeff,_=_tract(frame)
        transfer=1/np.maximum(np.abs(np.fft.rfft(coeff,width)),.02)
        transfer/=np.maximum(np.abs(1-.96*np.exp(-2j*np.pi*hz/sr)),.05)
        # Randomized phase inhibits residual pitch transfer; spectral shape and
        # excitation are derived from the selected native vowel, frame by frame.
        grain=harmonics[rng.integers(len(harmonics))]
        spectrum=np.fft.rfft(grain*np.hanning(len(grain)),width)
        phase=np.exp(2j*np.pi*rng.random(len(spectrum)))
        shaped=np.fft.irfft(np.abs(spectrum)*phase*band*transfer,width)
        shaped*=level/max(1e-8,np.sqrt(np.mean(shaped**2)))
        result[pos:pos+width]+=shaped*taper
        weights[pos:pos+width]+=taper
    return result[width:width+len(x)]/np.maximum(weights[width:width+len(x)],1e-8)


def match_vowel_colour(adapted_pcm,reference_pcm,sample_rate=24000):
    """Match broad voiced bands to a Chinese /ai/ reference, maintaining the input clock."""
    src,ref=np.asarray(adapted_pcm),np.asarray(reference_pcm)
    if sample_rate!=24000 or any(x.ndim!=1 or x.dtype!=np.int16 or len(x)<1800 for x in (src,ref)):
        raise ValueError("Expected 24 kHz mono PCM16 and a complete vowel window")
    sr=sample_rate
    x=src.astype(float)/32768
    r=ref.astype(float)/32768
    rows,profile=_voiced_spectrum(x,sr)
    native,goal=_voiced_spectrum(r,sr)
    delta=goal-profile
    # Each band is much wider than a harmonic. Below 2.5 kHz limit gains to
    # preserve the F1/F2 trajectory that distinguishes /aɪ/ from /iː/.
    limits=np.array([2.5,3.5,4.,4.5,6.,4.,4.,4.5,4.5,5.5])
    gains=np.clip(.78*delta,-limits,limits)
    smoothed=.8*gains+.2*np.convolve(np.pad(gains,(1,1),mode="edge"),[.25,.5,.25],"valid")
    filtered=_shaped(x,smoothed,sr)
    grid=np.arange(len(x))/sr
    first=rows[0][1]
    unmodified_end=max(.080,first)
    gate=np.clip((grid-unmodified_end)/.023,0,1)
    # Match speech levels for a fair before/after comparison.
    level=_band_rms(x,rows,sr)
    filtered*=level/max(1e-9,_band_rms(filtered,rows,sr))
    native_hf=_band_rms(_hf(r,sr),native,sr)/max(1e-9,_band_rms(r,native,sr))
    filtered_hf=_band_rms(_hf(filtered,sr),rows,sr)/level
    noise=_aspiration(r,native,len(x),sr)
    # Recover only part of the missing high-frequency energy; a small absolute
    # ceiling prevents a noisy reference segment from adding an audible hiss.
    desired=min(native_hf*.77,filtered_hf*2.4,.075)
    extra=np.sqrt(max(0.,desired**2-filtered_hf**2))
    env=np.sqrt(np.convolve(filtered**2,np.ones(361)/361,mode="same"))
    modulated=noise*np.minimum(env/level,2.)
    actual=_band_rms(modulated,rows,sr)
    noise_gain=min(2.5,extra*level/max(1e-9,actual)) if actual>1e-9 else 0.
    breath=_voiced_breath(filtered,r,native,sr)
    breath_rms=_band_rms(breath,rows,sr)
    breath_gain=.077*level/max(1e-8,breath_rms)
    rendered=x+gate*(filtered+noise_gain*modulated+breath_gain*breath-x)
    peak=np.max(np.abs(rendered))
    if peak>0.97:
        rendered=x+gate*((rendered*.97/peak)-x)
    output=np.rint(rendered*32768).astype("<i2")
    _,after=_voiced_spectrum(output.astype(float)/32768,sr)
    info=dict(method="broad voiced-band correction plus bounded same-speaker periodic-residual aspiration",
              reference="Chinese /ai/ from a separate 在 word interval",selected_reference_frames=len(native),
              reference_voiced_center_range_ms=[round(native[0][1]*1000),round(native[-1][1]*1000)],
              source_vowel_starts_ms=round(1000*first),unchanged_prefix_samples=int(unmodified_end*sr),
              reference_word_pcm_sha256=hashlib.sha256(ref.tobytes()).hexdigest(),
              band_edges_hz=BANDS.tolist(),band_gain_db=np.round(smoothed,3).tolist(),
              same_vowel_gap_before_db=float(np.sqrt(np.mean(delta**2))),
              same_vowel_gap_after_db=float(np.sqrt(np.mean((goal-after)**2))),
              original_high_to_full_rms=float(_band_rms(_hf(x,sr),rows,sr)/level),
              reference_high_to_full_rms=native_hf,filtered_high_to_full_rms=filtered_hf,
              aspiration_rms_to_vowel=float(noise_gain*actual/level),
              tract_shaped_residual_rms_to_vowel=float(breath_gain*breath_rms/level),human_listening="pending")
    return output,info
