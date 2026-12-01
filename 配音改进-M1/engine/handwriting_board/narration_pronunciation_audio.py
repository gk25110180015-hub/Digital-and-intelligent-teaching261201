"""Patch reviewed term recordings into measured utterance audio on a PCM clock."""
import re
from pathlib import Path
import numpy as np
from .storage import read, save
from .narration_audio import SR, normalized,read_wave,digest,content_hash

BANK=Path(__file__).resolve().parents[1]/".tools"/"narration-pronunciation"/"terms"
INDEX=Path(__file__).resolve().parents[1]/"references"/"math-lexicon"/"term-audio.json"


def load_term_library(folder):
    """Read an immutable release index once for an entire synthesis job."""
    folder=Path(folder).resolve(strict=True)
    manifest=read(folder/"library.json")
    for key, name in (("recognition_sha256", "greek-letters.json"), ("lexicon_sha256", "zh-calculus.json")):
        if key in manifest and digest((folder/name).read_bytes()) != manifest[key]:
            raise ValueError(f"Term library {name} differs from the release manifest")
    registry=folder/"term-audio.json"
    if digest(registry.read_bytes())!=manifest["registry_sha256"]:
        raise ValueError("Term library registry differs from the release manifest")
    return folder/"terms",read(registry),manifest


def term_spec(span, library=None):
    key=span["term_id"]
    registry=library[1] if library else read(INDEX)
    entry=registry["terms"].get(key)
    if not entry or entry["phonemes"]!=span["phonemes"] or entry["language"]!=span["language"]:
        raise ValueError(f"No verified recording registered for {key} / {span['phonemes']}")
    return entry["recording"],entry["phonemes"]


def term_pcm(name, library=None, *, expected_voice=None):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",name):
        raise ValueError("Invalid pronunciation recording name")
    bank,registry=library[:2] if library else (BANK,read(INDEX))
    base=(bank/name).resolve()
    if not base.is_relative_to(bank.resolve()):
        raise ValueError("Pronunciation recording outside bank")
    meta=read(base/"source.json")
    raw=read_wave(base/"speech.wav")
    info=registry["recordings"][name]
    if expected_voice is not None and info["voice"] != expected_voice:
        raise ValueError(f"Term recording {name} uses {info['voice']}, requested {expected_voice}")
    if digest(raw)!=info["pcm_sha256"] or meta["text"]!=info["source_text"] or meta["voice"]!=info["voice"]:
        raise ValueError(f"Term bank integrity check failed: {name}")
    pcm=np.frombuffer(raw,"<i2").copy()
    # Retain fricatives and plosive releases around the measured active interval.
    block=120
    frames=pcm[:len(pcm)//block*block].astype(float).reshape(-1,block)
    active=np.flatnonzero(np.mean(frames**2,axis=1)>25**2)
    if not len(active):
        raise ValueError(f"Empty pronunciation recording: {name}")
    start=max(0,(active[0]-3)*block)
    end=min(len(pcm),(active[-1]+4)*block)
    meta=dict(meta,bank_token=name,raw_pcm_sha256=digest(pcm.tobytes()),
              crop_start_sample=int(start),crop_end_sample=int(end))
    return pcm[start:end],meta


def quiet_cut(x,t):
    # MP3 onset and plosive closure can follow the service token boundary.
    # Cut at a local low-energy point, close to the expected articulation change.
    lo=max(24,round((t+.025)*SR))
    hi=min(len(x)-24,round((t+.092)*SR))
    if hi<=lo:
        return min(len(x),max(0,round(t*SR)))
    centers=np.arange(lo,hi,24)
    cost=[np.dot(x[k-24:k+24].astype(float),x[k-24:k+24].astype(float)) for k in centers]
    return int(centers[np.argmin(cost)])


def edits(u,ref,library=None):
    events=ref["events"]
    starts=np.cumsum([0]+[len(normalized(e["text"])) for e in events])
    original="".join(normalized(e["text"]) for e in events)
    pos=0
    for span in u.get("pronunciation_spans",[]):
        if not span.get("explicit_pronunciation"):
            continue
        sid=span["term_id"]
        name,phones=term_spec(span,library)
        word=normalized(span["reference_text"])
        at=original.index(word,pos)
        finish=at+len(word)
        first=int(np.searchsorted(starts,at,side="right")-1)
        last=int(np.searchsorted(starts,finish,side="left")-1)
        if starts[first]!=at:
            raise ValueError(f"Cannot splice inside an unmeasured onset: {u['id']} {word}")
        parts=[(name,span["text"],phones,0)]
        pause=next((b for b in u.get("phrase_breaks",[]) if b["after"]==span["end"]),None)
        if pause and original[finish:].startswith("化成"):
            parts.append(("convert","化成","hua4 cheng2",round(.20*SR)))
            finish+=2
            last=int(np.searchsorted(starts,finish,side="left")-1)
        # A provider event such as 斐一 encloses both the name and the subscript.
        tail=original[finish:starts[last+1]]
        if tail in ("一","二"):
            parts.append(({"一":"one","二":"two"}[tail],tail,{"一":"yi1","二":"er4"}[tail],0))
        elif tail:
            raise ValueError(f"Unknown continuation in a merged event: {u['id']} {tail}")
        pos=starts[last+1]
        yield first,last,parts,span


def matches_original(u,ref):
    text=u["spoken_text"]
    for span in reversed(u.get("pronunciation_spans",[])):
        if span.get("explicit_pronunciation"):
            text=text[:span["start"]]+span.get("reference_text",span["text"])+text[span["end"]:]
    return normalized(text)==normalized(ref["text"])


def write_trace(root,uid,meta):
    if not uid or uid in (".","..") or Path(uid).name!=uid or "\\" in uid:
        raise ValueError("Invalid utterance ID")
    save(root/"narration"/"term-splices"/(uid+".json"),meta)


def make_recording(u, source, root, library=None):
    ref,raw=source
    x=np.frombuffer(raw,"<i2")
    old=ref["events"]
    out=bytearray()
    events=[]
    placements=[]
    def event(label,a,b,kind,**extra):
        if b<=a:raise ValueError(f"Empty timing interval {label}")
        events.append(dict(type="WordBoundary",text=label,start_s=a/SR,end_s=b/SR,
                           offset=round(a*1e7/SR),duration=round((b-a)*1e7/SR),
                           timing_source=kind,**extra))
    last_cut=0
    next_old=0
    def original(stop_event,stop_sample):
        shift=len(out)//2-last_cut
        for e in old[next_old:stop_event]:
            a=max(last_cut,round(e["start_s"]*SR))
            b=min(stop_sample,round(e["end_s"]*SR))
            event(e["text"],a+shift,b+shift,"shifted_provider_boundary",
                  original_start_s=e["start_s"],original_end_s=e["end_s"])
        chunk=x[last_cut:stop_sample].copy()
        if len(chunk)>96:
            ramp=np.linspace(0,1,96)
            if last_cut:chunk[:96]=(chunk[:96]*ramp).astype("<i2")
            if stop_sample<len(x):chunk[-96:]=(chunk[-96:]*ramp[::-1]).astype("<i2")
        out.extend(chunk.tobytes())
    for first,last,parts,span in edits(u,ref,library):
        a=quiet_cut(x,old[first]["start_s"])
        b=quiet_cut(x,old[last]["end_s"])
        if first<next_old or a<last_cut:raise ValueError("Overlapping pronunciation spans")
        original(first,a)
        for name,label,phones,gap in parts:
            pcm,meta=term_pcm(name,library,expected_voice=ref["voice"])
            out.extend(bytes(gap*2))
            start=len(out)//2
            out.extend(pcm.tobytes())
            stop=len(out)//2
            event(label,start,stop,"term_pcm_splice",raw_text=meta["text"],phonemes=phones,bank_token=name)
            placements.append(dict(term_id=span["term_id"],label=label,phonemes=phones,start_sample=start,
                                   end_sample=stop,inserted_silence_samples=gap,**meta))
        last_cut=b
        next_old=last+1
    original(len(old),len(x))
    if not placements or normalized("".join(e["text"] for e in events))!=normalized(u["tts_text"]):
        raise ValueError(f"{u['id']}: splice transcription differs from requested narration")
    raw=bytes(out)
    manifest=dict(id=u["id"],version="1",provider="reviewed-term-splice",text=u["tts_text"],
                  voice=ref["voice"],rate=ref["rate"],pcm_sha256=digest(raw),events=events,
                  utterance_id=u["id"],sample_count=len(raw)//2,source_pcm_sha256=ref["pcm_sha256"],
                  placements=placements,events_sha256=content_hash(events))
    write_trace(root,u["id"],manifest)
    return manifest,raw


def authored_reading(u, library=None):
    """Match ordinary protected terms in the actual vendor text; leave the review script intact."""
    if u["spoken_text"]==u["tts_text"]:
        return u
    from .math_lexicon import apply_lexicon
    result={k:v for k,v in u.items() if k not in ("protected_terms","phrase_breaks","pronunciation_spans")}
    result.update(spoken_text=u["tts_text"],bindings=u.get("bindings",[]))
    apply_lexicon([result], library[0].parent if library else None)
    result.pop("pronunciation_spans",None)
    result["tts_text"]=u["tts_text"]
    return result


def compose_new_reading(root,u,voice,rate,provider,library=None):
    """Read new manuscript text in lexical units, keeping recorded terms indivisible."""
    import tempfile
    from .narration_audio import online, synthesize_local, write_wave
    text=u["spoken_text"]
    if normalized(text)!=normalized(u["tts_text"]):
        raise ValueError("Supply synchronized spoken/TTS aliases for a new term-controlled reading")
    cache=root/"narration"/"lexical-chunks"
    cache.mkdir(exist_ok=True)
    from .math_lexicon import lexical_synthesis_units
    units=lexical_synthesis_units(u)
    parts=[]
    rows=[]
    for unit in units:
        cursor=unit["start"]
        fragments=[]
        for span in unit["spans"]:
            a,b=span["start"],span["end"]
            if a<cursor or b>unit["end"]:
                raise ValueError("Conflicting pronunciation spans")
            fragments.extend([(text[cursor:a],None),(text[a:b],span)])
            cursor=b
        fragments.append((text[cursor:unit["end"]],None))
        fragments=[item for item in fragments if normalized(item[0])]
        for i,(raw,span) in enumerate(fragments):
            parts.append((raw,span,unit,i==0,i==len(fragments)-1))
    if provider == "local-auto" and any(s for _,s,*_ in parts) and any(s is None for _,s,*_ in parts):
        if voice != "cmn":
            raise ValueError("Offline Mandarin fragments require matching cmn term recordings")
    out=bytearray()
    events=[]
    labels=[]
    for raw,span,unit,first,last in parts:
        if first:
            rows.append(dict(text=unit["text"],protected=unit["protected"],
                             start_sample=len(out)//2,inner_pauses_samples=[]))
        if not normalized(raw):
            continue
        offset=len(out)//2
        if span:
            name,phones=term_spec(span,library)
            pcm,meta=term_pcm(name,library,expected_voice=voice)
            data=pcm.tobytes()
            local=[dict(text=raw,start_s=0,end_s=len(pcm)/SR,timing_source="term_pcm_splice",
                        raw_text=meta["text"],phonemes=phones,bank_token=name)]
            labels.append(dict(term_id=span["term_id"],label=raw,phonemes=phones,start_sample=offset,
                               end_sample=offset+len(pcm),inserted_silence_samples=0,**meta))
        else:
            key=content_hash([raw,provider,rate,voice,"v1"])
            wav,side=cache/(key+".wav"),cache/(key+".json")
            hit=False
            if wav.exists() and side.exists():
                m=read(side)
                data=read_wave(wav)
                hit=digest(data)==m["pcm_sha256"] and content_hash(m["events"])==m["events_sha256"]
            if hit:
                local=m["events"]
            else:
                with tempfile.TemporaryDirectory(dir=cache) as work:
                    d=Path(work)
                    if provider=="local-auto":
                        synthesize_local(d,raw,rate)
                        local=[]
                    elif provider=="azure":
                        from .narration_azure import synthesize_azure
                        local,_=synthesize_azure(d,raw,voice,rate)
                    else:
                        local=online(d,raw,voice,rate)
                    data=read_wave(d/"speech.wav")
                    if not local:
                        local=[dict(text=raw,start_s=0,end_s=len(data)/2/SR,timing_source="measured_pcm")]
                    (d/"speech.wav").replace(wav)
                    save(side,dict(events=local,pcm_sha256=digest(data),events_sha256=content_hash(local)))
            # Remove provider-added padding from independent fragments. Preserve
            # the speech signal and explicitly insert only the planned inter-unit gaps.
            x=np.frombuffer(data,"<i2")
            block=120
            n=len(x)//block
            if n:
                energy=np.mean(x[:n*block].astype(float).reshape(-1,block)**2,axis=1)
                active=np.flatnonzero(energy>25**2)
                if len(active):
                    a=max(0,(int(active[0])-2)*block)
                    b=min(len(x),(int(active[-1])+3)*block)
                    data=x[a:b].tobytes()
                    local=[dict(e,start_s=max(0,min(b-a-1,round(e["start_s"]*SR)-a))/SR,
                                end_s=max(1,min(b-a,round(e["end_s"]*SR)-a))/SR) for e in local]
        for e in local:
            a=offset+round(e["start_s"]*SR)
            b=offset+round(e["end_s"]*SR)
            events.append(dict(e,type="WordBoundary",start_s=a/SR,end_s=b/SR,
                               offset=round(a*1e7/SR),duration=round((b-a)*1e7/SR)))
        out.extend(data)
        if last:
            rows[-1]["end_sample"]=len(out)//2
            gap=round(unit["pause_after_ms"]*SR/1000)
            rows[-1]["pause_after_samples"]=gap
            out.extend(bytes(2*gap))
    pcm=bytes(out)
    meta=dict(id=u["id"],provider="reviewed-term-splice",version="1",text=u["tts_text"],voice=voice,rate=rate,
              utterance_id=u["id"],pcm_sha256=digest(pcm),events=events,
              events_sha256=content_hash(events),sample_count=len(pcm)//2,placements=labels,lexical_units=rows)
    write_trace(root,u["id"],meta)
    return meta,pcm


def register(term_id, wav, language, phonemes, source_text, voice):
    """Atomically register a reviewed mono PCM16 24 kHz term; keep older recordings."""
    import tempfile
    from .narration_audio import audio_lock, write_wave
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",term_id) or not all((language,phonemes,source_text,voice)):
        raise ValueError("Specify a safe term ID, language, phones, source text and voice")
    pcm=read_wave(wav)
    if len(pcm)>2*SR*20 or not np.any(np.frombuffer(pcm,"<i2")):
        raise ValueError("Expected a non-empty term recording under 20 seconds")
    sha=digest(pcm)
    name=term_id+"-"+content_hash([sha,source_text,voice])[:16]
    BANK.mkdir(parents=True,exist_ok=True)
    with audio_lock(BANK):
        owner=(BANK/name)
        if not owner.exists():
            with tempfile.TemporaryDirectory(dir=BANK) as staging:
                d=Path(staging)/"clip"
                d.mkdir()
                write_wave(d/"speech.wav",pcm)
                save(d/"source.json",dict(text=source_text,voice=voice,events=[],source="reviewed_recording"))
                d.rename(owner)
        index=read(INDEX)
        index["recordings"][name]=dict(pcm_sha256=sha,source_text=source_text,voice=voice)
        index["terms"][term_id]=dict(recording=name,phonemes=phonemes,language=language)
        save(INDEX,index)
    return name


if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser(description="Register a reviewed term WAV (mono, 24000 Hz, PCM16)")
    for opt in ("term-id","wav","language","phonemes","source-text","voice"):
        cli.add_argument("--"+opt,required=True)
    print(register(**vars(cli.parse_args())))
